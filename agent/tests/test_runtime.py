"""The cloud container's code (D59). No network, no AWS, no Docker: fakes only."""

import io
import json
import socket
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from agent.budget import MAX_CALLS_PER_DAY, MAX_CALLS_PER_INCIDENT, BudgetExceeded
from agent.propose import ask
from agent.rag.search import index as build_index
from agent.rag.store import MemoryStore
from agent.runtime import app as runtime_app
from agent.runtime import egress, index
from agent.runtime.app import Config, Runtime, create_app
from agent.runtime.github_http import HttpGitHub
from agent.runtime.ledger import S3CallLedger
from agent.runtime.logs import JsonFormatter
from agent.runtime.schemas import Invocation
from agent.runtime.scrub import Scrubber
from agent.runtime.secrets import SecretError, load_secret
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from helpers.agent_flow import FakeGitHub, Scripted, WordEmbedder
from mcp_server.access import Allowlist
from mcp_server.errors import ToolFailure

NOON = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
TOKEN = "ghs_" + "a1B2c3D4" * 4
KEY = "gsk_" + "k9X8y7Z6" * 4


def client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "arn:aws:..."}}, "op")


class FakeS3:
    """One object with an ETag. put_object honours If-Match and If-None-Match."""

    def __init__(self) -> None:
        self.body: bytes | None = None
        self.version = 0
        self.puts: list[dict[str, Any]] = []
        self.before_put: Callable[[], None] | None = None
        self.fail: str | None = None
        self.fail_put: str | None = None
        self.denied_reads_while_missing = False

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        if self.fail:
            raise client_error(self.fail)
        if self.body is None:
            raise client_error(
                "AccessDenied" if self.denied_reads_while_missing else "NoSuchKey"
            )
        return {"ETag": f'"v{self.version}"', "Body": io.BytesIO(self.body)}

    def put_object(self, **options: Any) -> None:
        if self.fail_put:
            raise client_error(self.fail_put)
        if self.before_put:
            hook, self.before_put = self.before_put, None
            hook()
        self.puts.append(options)
        etag = f'"v{self.version}"' if self.body is not None else None
        if "IfNoneMatch" in options and self.body is not None:
            raise client_error("PreconditionFailed")
        if "IfMatch" in options and options["IfMatch"] != etag:
            raise client_error("PreconditionFailed")
        self.body = options["Body"]
        self.version += 1

    def lines(self) -> list[dict[str, str]]:
        return [json.loads(x) for x in (self.body or b"").decode().splitlines()]


def ledger(s3: FakeS3, now: datetime = NOON) -> S3CallLedger:
    return S3CallLedger(s3, "bucket", now=lambda: now)


# ---- egress


@pytest.mark.parametrize(
    "host",
    ["api.groq.com", "api.github.com", "127.0.0.1", "localhost", "169.254.169.254",
     "productionresultssa1.blob.core.windows.net"],
)  # fmt: skip
def test_allowed_hosts(host: str) -> None:
    assert egress.host_allowed(host)


@pytest.mark.parametrize(
    "host",
    ["example.com", "evil.com", "api.groq.com.evil.com", "amazonaws.com.evil.com",
     "github.com", "10.0.0.5", "8.8.8.8", "huggingface.co", "notamazonaws.com",
     "s3.us-east-1.amazonaws.com", "secretsmanager.us-east-1.amazonaws.com",
     "169.254.170.2", "sts.us-east-1.amazonaws.com", "evil.s3.us-east-1.amazonaws.com"],
)  # fmt: skip
def test_refused_hosts(host: str) -> None:
    assert not egress.host_allowed(host)


def test_only_the_named_aws_hosts_are_reachable() -> None:
    named = egress.aws_hosts("us-east-1", "my-bucket")
    assert "secretsmanager.us-east-1.amazonaws.com" in named
    assert "my-bucket.s3.us-east-1.amazonaws.com" in named
    assert not any("bedrock" in h for h in named)
    assert "bedrock-runtime.us-east-1.amazonaws.com" in egress.aws_hosts(
        "us-east-1", "b", bedrock=True
    )
    assert egress.host_allowed("my-bucket.s3.us-east-1.amazonaws.com", named)
    # Another bucket, another service, another region: all refused
    for other in (
        "other-bucket.s3.us-east-1.amazonaws.com",
        "ec2.us-east-1.amazonaws.com",
        "secretsmanager.eu-west-1.amazonaws.com",
    ):
        assert not egress.host_allowed(other, named)


def test_the_platform_credential_address_is_allowed_only_when_it_names_one() -> None:
    assert egress.credential_hosts({}) == set()
    assert egress.credential_hosts(
        {"AWS_CONTAINER_CREDENTIALS_RELATIVE_URI": "/v2/credentials/x"}
    ) == {"169.254.170.2"}
    assert egress.credential_hosts(
        {"AWS_CONTAINER_CREDENTIALS_FULL_URI": "http://169.254.170.23/creds"}
    ) == {"169.254.170.23"}


def test_the_app_builds_its_list_from_its_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AWS_CONTAINER_CREDENTIALS_FULL_URI", raising=False)
    monkeypatch.delenv("AWS_CONTAINER_CREDENTIALS_RELATIVE_URI", raising=False)
    hosts = Config(ledger_bucket="b1").allowed_hosts()
    assert "b1.s3.us-east-1.amazonaws.com" in hosts
    assert not any(
        "amazonaws.com" in h
        and "b1" not in h
        and "secrets" not in h
        and not h.startswith("s3.")
        for h in hosts
    )


def test_extra_hosts_are_only_what_the_deployer_names() -> None:
    assert not egress.host_allowed("host.docker.internal")
    assert egress.host_allowed("host.docker.internal", ["host.docker.internal"])


def test_guard_refuses_a_lookup_and_can_be_removed() -> None:
    original = socket.getaddrinfo
    restore = egress.install()
    try:
        with pytest.raises(egress.EgressDenied):
            socket.getaddrinfo("evil.example.com", 443)
        with pytest.raises(egress.EgressDenied):
            socket.getaddrinfo(b"evil.example.com", 443)
    finally:
        restore()
    assert socket.getaddrinfo is original


def test_guard_stops_httpx_before_it_connects() -> None:
    restore = egress.install()
    try:
        with pytest.raises(httpx.ConnectError):
            httpx.get("https://evil.example.com/", timeout=2)
    finally:
        restore()


# ---- the ledger in S3


def test_first_write_only_if_none_exists_then_only_if_unchanged() -> None:
    s3 = FakeS3()
    ledger(s3).reserve("1@a")
    ledger(s3).reserve("1@a")
    assert s3.puts[0]["IfNoneMatch"] == "*" and "IfMatch" not in s3.puts[0]
    assert s3.puts[1]["IfMatch"] == '"v1"' and "IfNoneMatch" not in s3.puts[1]
    assert len(s3.lines()) == 2


def test_three_calls_per_incident_then_no_more() -> None:
    s3 = FakeS3()
    for _ in range(MAX_CALLS_PER_INCIDENT):
        ledger(s3).reserve("7@abc")
    with pytest.raises(BudgetExceeded, match="this incident"):
        ledger(s3).reserve("7@abc")
    ledger(s3).reserve("8@abc")  # another incident still may


def test_fifty_calls_per_day() -> None:
    s3 = FakeS3()
    for n in range(MAX_CALLS_PER_DAY):
        ledger(s3).reserve(f"{n}@x")
    with pytest.raises(BudgetExceeded, match="daily"):
        ledger(s3).reserve("new@x")


def test_a_write_that_loses_the_race_is_counted_again() -> None:
    s3 = FakeS3()
    ledger(s3).reserve("9@z")
    # Between our read and our write, another run takes a call: our write is refused
    s3.before_put = lambda: ledger(s3).reserve("9@z")
    ledger(s3).reserve("9@z")
    assert [e["incident"] for e in s3.lines()] == ["9@z"] * 3


def test_a_lost_race_cannot_take_the_last_call() -> None:
    s3 = FakeS3()
    for _ in range(MAX_CALLS_PER_INCIDENT - 1):
        ledger(s3).reserve("9@z")
    s3.before_put = lambda: ledger(s3).reserve("9@z")
    with pytest.raises(BudgetExceeded, match="this incident"):
        ledger(s3).reserve("9@z")
    assert len(s3.lines()) == MAX_CALLS_PER_INCIDENT


def test_no_ledger_no_call() -> None:
    s3 = FakeS3()
    s3.fail = "InternalError"
    with pytest.raises(BudgetExceeded, match="cannot be used"):
        ledger(s3).reserve("1@a")


def test_without_list_permission_a_missing_ledger_is_made_but_never_replaced() -> None:
    # S3 says AccessDenied (not NoSuchKey) for a missing key when the role cannot list
    s3 = FakeS3()
    s3.denied_reads_while_missing = True
    ledger(s3).reserve("1@a")
    assert s3.puts[0]["IfNoneMatch"] == "*" and len(s3.lines()) == 1


def test_a_role_with_no_write_access_makes_no_call() -> None:
    s3 = FakeS3()
    s3.fail_put = "AccessDenied"
    s3.denied_reads_while_missing = True
    with pytest.raises(BudgetExceeded, match="cannot be used"):
        ledger(s3).reserve("1@a")


def test_a_damaged_ledger_stops_calls() -> None:
    s3 = FakeS3()
    s3.body, s3.version = b"not json\n", 1
    with pytest.raises(BudgetExceeded, match="unreadable"):
        ledger(s3).reserve("1@a")


def test_old_entries_are_dropped_on_write() -> None:
    s3 = FakeS3()
    ledger(s3, NOON - timedelta(days=9)).reserve("old@x")
    ledger(s3).reserve("new@x")
    assert [e["incident"] for e in s3.lines()] == ["new@x"]


def test_the_ledger_wraps_a_provider_like_the_local_one() -> None:
    s3, model = FakeS3(), Scripted()
    wrapped = ledger(s3).wrap(model, "5@s")
    wrapped.complete([{"role": "user", "content": "hi"}])
    assert len(s3.lines()) == 1 and len(model.asked) == 1


# ---- reading GitHub


def github(handler: Callable[[httpx.Request], httpx.Response]) -> HttpGitHub:
    return HttpGitHub(TOKEN, httpx.MockTransport(handler))


def test_github_sends_the_token_to_api_github_only() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text="{}")

    github(handler).get("biswadip98/shoplite", "pulls/1")
    assert (
        str(seen[0].url) == "https://api.github.com/repos/biswadip98/shoplite/pulls/1"
    )
    assert seen[0].method == "GET"
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"


def test_github_log_link_is_followed_without_the_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "api.github.com":
            link = "https://productionresultssa1.blob.core.windows.net/x?sig=1"
            return httpx.Response(302, headers={"location": link})
        return httpx.Response(200, text="the log")

    text = github(handler).get("biswadip98/shoplite", "actions/jobs/1/logs", raw=True)
    assert text == "the log"
    assert "authorization" not in seen[1].headers


@pytest.mark.parametrize(
    "link", ["https://evil.example.com/log", "http://x.blob.core.windows.net/a", ""]
)
def test_github_log_link_to_another_host_is_refused(link: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": link})

    with pytest.raises(ToolFailure, match="not allowed"):
        github(handler).get("biswadip98/shoplite", "actions/jobs/1/logs", raw=True)


def test_a_redirect_is_not_followed_for_other_calls() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://evil.example.com/"})

    with pytest.raises(ToolFailure, match="failed"):
        github(handler).get("biswadip98/shoplite", "pulls/1")


def test_github_errors_never_hold_the_token_or_the_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"bad credentials {TOKEN}")

    with pytest.raises(ToolFailure) as caught:
        github(handler).get("biswadip98/shoplite", "pulls/1")
    assert TOKEN not in str(caught.value) and "bad credentials" not in str(caught.value)


def test_github_only_reads_the_shoplite_repo_and_checks_the_token() -> None:
    with pytest.raises(Exception, match="allowlist"):
        github(lambda r: httpx.Response(200)).get("someone/else", "pulls/1")
    with pytest.raises(ToolFailure):
        HttpGitHub("bad\ntoken")


# ---- the secret


class FakeSecrets:
    def __init__(self, value: str | None = KEY, error: str | None = None) -> None:
        self.value, self.error = value, error

    def get_secret_value(self, SecretId: str) -> dict[str, str | None]:
        if self.error:
            raise client_error(self.error)
        return {"SecretString": self.value}


def test_the_key_is_read_and_trimmed() -> None:
    assert load_secret(FakeSecrets(f" {KEY}\n"), "id") == KEY


@pytest.mark.parametrize("value", [None, "", "  "])
def test_an_empty_secret_stops_start_up(value: str | None) -> None:
    with pytest.raises(SecretError, match="empty"):
        load_secret(FakeSecrets(value), "id")


def test_a_failed_read_gives_only_the_code() -> None:
    with pytest.raises(SecretError) as caught:
        load_secret(FakeSecrets(error="AccessDeniedException"), "id")
    assert "AccessDeniedException" in str(caught.value)
    assert "arn:" not in str(caught.value)


# ---- the baked index


@pytest.fixture
def shoplite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Allowlist:
    (tmp_path / "shoplite").mkdir()
    monkeypatch.setenv("SHOPLITE_DIR", str(tmp_path / "shoplite"))
    return Allowlist(tmp_path / "shoplite")


def test_the_index_round_trips_and_gives_the_same_search(
    shoplite: Allowlist, tmp_path: Path
) -> None:
    path = tmp_path / "runbooks.json"
    count = index.build(shoplite, _ModelNamed(WordEmbedder()), path)
    loaded = index.load(path)
    direct = MemoryStore()
    build_index(shoplite, _ModelNamed(WordEmbedder()), direct)
    assert count == len(loaded.rows) == len(direct.rows) > 8
    probe = _ModelNamed(WordEmbedder()).embed(["ModuleNotFoundError: no module x"])[0]
    a, b = loaded.similarities(probe), direct.similarities(probe)
    assert [c for c, _ in a] == [c for c, _ in b]
    assert [x for _, x in a] == pytest.approx([x for _, x in b])


class _ModelNamed:
    """The word counter makes 64 numbers, not 384: pad so that the size check passes."""

    def __init__(self, inner: WordEmbedder) -> None:
        self.inner = inner

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [v + [0.0] * (384 - len(v)) for v in self.inner.embed(texts)]


def test_an_index_from_another_model_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "i.json"
    path.write_text(json.dumps({"model": "other", "rows": []}))
    with pytest.raises(ValueError, match="another model"):
        index.load(path)


def test_the_image_index_covers_every_runbook(shoplite: Allowlist) -> None:
    ids = {c.runbook_id for c in index.load_chunks(shoplite)}
    assert len(ids) == len(list(shoplite.runbooks.glob("RB-*.md")))


# ---- the request


def test_the_request_is_strict() -> None:
    ok = {"pr_number": 3, "github_token": TOKEN}
    assert Invocation.model_validate(ok).past_incidents == []
    for bad in (
        {**ok, "pr_number": 0},
        {**ok, "pr_number": "3"},
        {**ok, "github_token": "short"},
        {**ok, "repo": "someone/else"},
        {**ok, "past_incidents": [{"memory_id": "m", "score": 2, "text": "t"}]},
        {**ok, "past_incidents": [{"memory_id": "m", "score": 0.5, "text": "t"}] * 6},
    ):
        with pytest.raises(ValueError):
            Invocation.model_validate(bad)


def test_the_token_is_not_in_a_repr() -> None:
    assert TOKEN not in repr(Invocation(pr_number=1, github_token=TOKEN))  # type: ignore[arg-type]


# ---- logs and scrubbing


def test_logs_are_one_json_line_and_scrubbed() -> None:
    import logging

    record = logging.LogRecord("agent.runtime", 20, "", 0, f"key {KEY}", None, None)
    record.pr = 4
    line = JsonFormatter(Scrubber(KEY)).format(record)
    entry = json.loads(line)
    assert entry["pr"] == 4 and entry["level"] == "INFO" and KEY not in line


def test_the_scrubber_ignores_very_short_values() -> None:
    assert Scrubber("abc")("abc def") == "abc def"


# ---- the app

HINT = {
    "memory_id": "m1",
    "score": 0.8,
    "incident_id": "i1",
    "runbook_id": "RB-003",
    "service": "catalog",
    "text": "Earlier fix: removed the unused import.",
}


@pytest.fixture
def served(shoplite: Allowlist, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    s3 = FakeS3()
    store = MemoryStore()
    build_index(shoplite, WordEmbedder(), store)
    seen: dict[str, Any] = {"evidence": []}

    def propose(evidence: str, settings: Any, *, incident: str, ledger: Any):
        seen["evidence"].append(evidence)
        seen["settings"] = dict(settings)
        return ask(ledger.wrap(Scripted(), incident), evidence)

    monkeypatch.setattr(runtime_app, "propose", propose)
    runtime = Runtime(
        Config(ledger_bucket="bucket"),
        s3=s3,
        secrets=FakeSecrets(),
        embedder=WordEmbedder(),
        store=store,
        github=lambda token: FakeGitHub("py-lint"),
    )
    with TestClient(create_app(runtime)) as client:
        yield client, s3, seen


def call(client: TestClient, **extra: Any) -> Any:
    body = {"pr_number": 8, "github_token": TOKEN, **extra}
    return client.post("/invocations", json=body)


def test_ping_says_healthy(served: Any) -> None:
    client, _, _ = served
    assert client.get("/ping").json() == {"status": "Healthy"}


def test_a_diagnosis_comes_back_as_the_saved_record(served: Any) -> None:
    client, s3, seen = served
    reply = call(client, past_incidents=[HINT])
    body = reply.json()
    assert reply.status_code == 200 and body["status"] == "success"
    record = body["result"]
    assert record["outcome"] == "proposed" and record["runbook_id"] == "RB-003"
    assert record["proposal"]["files_changed"]
    # The hint reached the model's prompt, as data; the call was counted in S3
    assert "Earlier fix: removed the unused import." in seen["evidence"][0]
    assert [e["incident"].split("@")[0] for e in s3.lines()] == ["8"]


def test_the_cloud_settings_name_the_key_and_the_cloud(served: Any) -> None:
    client, _, seen = served
    call(client)
    assert seen["settings"]["GROQ_API_KEY"] == KEY
    assert seen["settings"]["AGENT_RUNTIME"] == "cloud"


def test_neither_secret_is_in_the_answer(served: Any, monkeypatch: Any) -> None:
    client, _, _ = served

    def leaky(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(f"{KEY} {TOKEN}")

    monkeypatch.setattr(runtime_app, "diagnose", leaky)
    reply = call(client)
    assert reply.status_code == 500
    assert reply.json() == {"status": "error", "error": "RuntimeError"}
    assert KEY not in reply.text and TOKEN not in reply.text


def test_hints_do_not_matter_without_a_runbook_match(served: Any) -> None:
    client, _, seen = served
    call(client, past_incidents=[HINT])
    assert len(seen["evidence"]) == 1  # one diagnosis, one prompt


def test_a_bad_request_is_refused_before_anything_runs(served: Any) -> None:
    client, s3, _ = served
    assert client.post("/invocations", json={"pr_number": 1}).status_code == 422
    assert s3.puts == []


def test_a_bad_request_does_not_echo_the_token_back(served: Any) -> None:
    client, _, _ = served
    reply = client.post(
        "/invocations", json={"pr_number": "x", "github_token": TOKEN, "extra": 1}
    )
    assert reply.status_code == 422 and TOKEN not in reply.text
    assert reply.json()["fields"] == ["pr_number", "extra"]


def test_the_app_has_no_write_route(served: Any) -> None:
    client, _, _ = served
    paths = {r.path for r in client.app.routes}  # type: ignore[attr-defined]
    assert {"/ping", "/invocations"} <= paths
    assert not {p for p in paths if "merge" in p or "apply" in p or "approve" in p}


def test_start_up_fails_without_the_key(shoplite: Allowlist) -> None:
    with pytest.raises(SecretError):
        Runtime(
            Config(ledger_bucket="b"),
            s3=FakeS3(),
            secrets=FakeSecrets(None),
            embedder=WordEmbedder(),
            store=MemoryStore(),
        )


def test_config_needs_a_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LEDGER_BUCKET", raising=False)
    with pytest.raises(SystemExit):
        Config.from_env()
    monkeypatch.setenv("LEDGER_BUCKET", "b")
    monkeypatch.setenv("EGRESS_EXTRA_HOSTS", "a,b")
    assert Config.from_env().extra_hosts == ("a", "b")

"""Traces of an agent run (D51): what is recorded, that secrets never leave, and that
a missing Phoenix changes nothing. No network beyond 127.0.0.1."""

import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import httpx
import pytest
from agent.flow import State
from agent.providers import GroqProvider, Usage
from helpers.agent_flow import Scripted, saved
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agent import tracing

SECRET = "ghp_" + "Zx9" * 14
Run = Callable[..., State]


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replaces the agent tests' guard: here this machine is allowed, nothing else."""
    real_connect, real_lookup = socket.socket.connect, socket.getaddrinfo

    def connect(self: socket.socket, address: Any) -> Any:
        if address[0] not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"tests must stay on this machine: {address[0]}")
        return real_connect(self, address)

    def lookup(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"tests must stay on this machine: {host}")
        return real_lookup(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", lookup)


@pytest.fixture
def spans() -> Iterator[InMemorySpanExporter]:
    tracing.reset()
    exporter = InMemorySpanExporter()
    tracing.attach(exporter, batch=False)
    yield exporter
    tracing.reset()


class Metered(Scripted):
    """A scripted model that reports a name and the tokens it 'used'."""

    model = "test/model:free"
    last_usage = Usage(prompt=123, completion=45)


def by_name(exporter: InMemorySpanExporter) -> dict[str, ReadableSpan]:
    return {s.name: s for s in exporter.get_finished_spans()}


def test_one_run_is_one_trace_with_a_span_for_each_part(
    run: Run, spans: InMemorySpanExporter
) -> None:
    recalled: list[str] = []

    def recall(signature: str) -> list:
        recalled.append(signature)
        return []

    state = run(model=Metered(), recall=recall)
    assert state["outcome"] == "proposed"
    found = by_name(spans)
    assert {
        "agent.diagnose",
        "step.collect",
        "step.search",
        "step.propose",
        "step.guard",
        "step.save",
        "mcp.get_failed_run_logs",
        "mcp.get_pr_changed_files",
        "mcp.get_pr_head_commit",
        "mcp.read_file",
        "runbook.search",
        "memory.recall",
        "llm.complete",
        "guardrail",
    } <= set(found)
    # One trace, as one tree: only the root has no parent
    assert len({s.context.trace_id for s in found.values()}) == 1
    assert [n for n, s in found.items() if s.parent is None] == ["agent.diagnose"]
    # The evidence tools run in "collect"; the guardrail reads files itself, in "guard"
    steps = {found[f"step.{n}"].context.span_id: n for n in ("collect", "guard")}
    parents = {
        steps.get(s.parent.span_id)
        for s in spans.get_finished_spans()
        if s.name == "mcp.read_file"
    }
    assert parents == {"collect", "guard"}
    assert found["llm.complete"].parent.span_id == found["step.propose"].context.span_id
    assert found["guardrail"].parent.span_id == found["step.guard"].context.span_id
    assert recalled


def test_the_trace_id_is_in_the_saved_record_and_matches_the_root(
    run: Run, spans: InMemorySpanExporter
) -> None:
    state = run(model=Metered())
    root = by_name(spans)["agent.diagnose"]
    record = saved(state)
    assert record["trace_id"] == f"{root.context.trace_id:032x}"
    assert state["trace_id"] == record["trace_id"]


def test_the_model_call_has_name_tokens_and_time(
    run: Run, spans: InMemorySpanExporter
) -> None:
    run(model=Metered())
    attrs = by_name(spans)["llm.complete"].attributes
    assert attrs["llm.model_name"] == "test/model:free"
    assert attrs["llm.token_count.prompt"] == 123
    assert attrs["llm.token_count.completion"] == 45
    assert attrs["llm.token_count.total"] == 168
    assert attrs["llm.latency_ms"] >= 0 and attrs["openinference.span.kind"] == "LLM"


def test_the_guardrail_result_is_recorded(
    run: Run, spans: InMemorySpanExporter
) -> None:
    run(model=Scripted(runbook_id="RB-002"))
    attrs = by_name(spans)["guardrail"].attributes
    assert attrs["guardrail.passed"] is False and attrs["guardrail.failure_count"] >= 1
    assert any("RB-003" in f for f in attrs["guardrail.failures"])
    assert by_name(spans)["step.guard"].attributes["agent.outcome"] == "rejected"


def test_runbook_search_records_scores_not_runbook_text(
    run: Run, spans: InMemorySpanExporter
) -> None:
    run(model=Scripted())
    attrs = by_name(spans)["runbook.search"].attributes
    assert attrs["retrieval.match_count"] >= 1
    assert attrs["retrieval.documents.0.document.id"].startswith("RB-003")
    assert 0 <= attrs["retrieval.documents.0.document.score"] <= 1
    # Ids and numbers only: no runbook text
    assert all(len(v) < 60 for v in attrs.values() if isinstance(v, str))


def test_memory_recall_records_scores_not_memory_text(
    run: Run, spans: InMemorySpanExporter
) -> None:
    from agent.memory.recall import PastIncident

    past = [PastIncident("m1", 0.41, "i1", "RB-003", "catalog", "PRIVATE-NOTE")]
    run(model=Scripted(), recall=lambda signature: past)
    attrs = by_name(spans)["memory.recall"].attributes
    assert attrs["retrieval.match_count"] == 1
    assert attrs["retrieval.documents.0.document.score"] == 0.41
    assert "PRIVATE-NOTE" not in json.dumps(dict(attrs))


def test_tools_are_traced_by_arguments_and_size_not_content(
    run: Run, spans: InMemorySpanExporter
) -> None:
    run(model=Scripted())
    attrs = by_name(spans)["mcp.get_failed_run_logs"].attributes
    assert json.loads(attrs["input.value"]) == {"pr_number": 8}
    assert attrs["output.length"] > 0 and "output.value" not in attrs


def every_text(exporter: InMemorySpanExporter) -> str:
    """All the text of all exported spans, as one string to search."""
    parts: list[str] = []
    for s in exporter.get_finished_spans():
        parts += [s.name, json.dumps(dict(s.attributes or {}), default=str)]
        parts += [s.status.description or ""]
        parts += [json.dumps(dict(e.attributes or {}), default=str) for e in s.events]
    return "\n".join(parts)


def test_a_secret_in_the_model_reply_and_the_logs_is_not_in_any_span(
    run: Run, spans: InMemorySpanExporter
) -> None:
    run(model=Scripted(reason=f"leaked token {SECRET} password=hunter2hunter2"))
    text = every_text(spans)
    assert SECRET not in text and "hunter2hunter2" not in text
    assert "[REDACTED]" in text


def test_set_attrs_redacts_texts_and_lists_and_cuts_long_ones(
    spans: InMemorySpanExporter,
) -> None:
    with tracing.span("x", "CHAIN") as span:
        tracing.set_attrs(
            span, text=f"a {SECRET}", items=[f"b {SECRET}"], big="y" * 10_000, n=3
        )
    [done] = spans.get_finished_spans()
    assert SECRET not in json.dumps(dict(done.attributes))
    assert len(done.attributes["big"]) == tracing.MAX_TEXT and done.attributes["n"] == 3


def test_the_exporter_redacts_what_set_attrs_never_saw(
    spans: InMemorySpanExporter,
) -> None:
    # A span name, a raw attribute, an event and an error text all skip set_attrs
    with (
        pytest.raises(RuntimeError),
        tracing.span(f"name {SECRET}", "CHAIN") as span,
    ):
        span.set_attribute("raw", f"value {SECRET}")
        span.add_event(f"event {SECRET}", {"k": f"v {SECRET}"})
        span.set_status(tracing.Status(tracing.StatusCode.ERROR, f"d {SECRET}"))
        raise RuntimeError(SECRET)
    assert SECRET not in every_text(spans)
    [done] = spans.get_finished_spans()
    # An exception is marked by its type only, and still reaches the caller
    assert done.status.status_code == tracing.StatusCode.ERROR


def test_a_failing_step_still_raises_to_its_caller_and_is_marked(
    spans: InMemorySpanExporter,
) -> None:
    with pytest.raises(ValueError, match="boom"), tracing.span("s", "CHAIN"):
        raise ValueError("boom")
    assert spans.get_finished_spans()[0].status.description == "ValueError"


# ---- Phoenix is optional, and only the local one


def test_the_agent_works_when_phoenix_is_down(run: Run) -> None:
    tracing.reset()
    closed = free_port()
    tracing.setup({"TRACE_ENDPOINT": f"http://127.0.0.1:{closed}/v1/traces"})
    state = run(model=Scripted())
    assert state["outcome"] == "proposed"
    # Still a trace id, so the proposal has one even though nothing was sent
    assert len(saved(state)["trace_id"]) == 32
    assert tracing._exporting is False
    tracing.reset()


def test_an_exporter_that_cannot_connect_never_breaks_or_slows_the_run(
    run: Run,
) -> None:
    tracing.reset()
    port = free_port()
    tracing.attach(tracing._local_exporter(f"http://127.0.0.1:{port}/v1/traces"))
    started = time.monotonic()
    state = run(model=Scripted())
    assert state["outcome"] == "proposed"
    assert time.monotonic() - started < 15
    tracing.reset()


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://phoenix.example.com/v1/traces",
        "http://example.com:6006/v1/traces",
        "http://127.0.0.1.evil.example/v1/traces",
        "http://user:pw@127.0.0.1:6006/v1/traces",
        "https://127.0.0.1:6006/v1/traces",
        "ftp://127.0.0.1/x",
        "not a url",
    ],
)
def test_traces_are_never_sent_to_another_machine(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracing.reset()

    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("tracing tried to connect")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    tracing.setup({"TRACE_ENDPOINT": endpoint})
    assert tracing._exporting is False
    tracing.reset()


def test_tracing_off_means_no_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    tracing.reset()
    monkeypatch.setattr(
        socket, "create_connection", lambda *a, **k: pytest.fail("connected")
    )
    tracing.setup({"TRACING": "off"})
    assert tracing._exporting is False


def test_a_redirect_does_not_take_the_traces_anywhere_else(
    run: Run,
) -> None:
    Receiver.bodies = []
    elsewhere = HTTPServer(("127.0.0.1", 0), Receiver)
    threading.Thread(target=elsewhere.serve_forever, daemon=True).start()
    Redirect.target = f"http://127.0.0.1:{elsewhere.server_port}/v1/traces"
    first = HTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=first.serve_forever, daemon=True).start()
    tracing.reset()
    try:
        tracing.setup(
            {"TRACE_ENDPOINT": f"http://127.0.0.1:{first.server_port}/v1/traces"}
        )
        run(model=Scripted())
        tracing.flush()
    finally:
        first.shutdown()
        elsewhere.shutdown()
        tracing.reset()
    assert Receiver.bodies == []


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Receiver(BaseHTTPRequestHandler):
    bodies: list[bytes] = []  # noqa: RUF012 - a test double

    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        Receiver.bodies.append(self.rfile.read(length))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args: Any) -> None:
        pass


class Redirect(BaseHTTPRequestHandler):
    target = ""

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(307)
        self.send_header("Location", self.target)
        self.end_headers()

    def log_message(self, *args: Any) -> None:
        pass


def test_what_reaches_a_local_receiver_has_no_secret_and_ignores_proxies(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real exporter, the real wire format, a receiver on 127.0.0.1."""
    Receiver.bodies = []
    server = HTTPServer(("127.0.0.1", 0), Receiver)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # A proxy setting must not take the traces anywhere else
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{free_port()}")
    monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{free_port()}")
    tracing.reset()
    try:
        tracing.setup(
            {"TRACE_ENDPOINT": f"http://127.0.0.1:{server.server_port}/v1/traces"}
        )
        assert tracing._exporting is True
        run(model=Scripted(reason=f"token {SECRET}"))
        tracing.flush()
    finally:
        server.shutdown()
        tracing.reset()
    body = b"".join(Receiver.bodies)
    assert b"agent.diagnose" in body and b"llm.complete" in body
    assert SECRET.encode() not in body


# ---- token counts from the provider


def groq(body: dict[str, Any]) -> GroqProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    return GroqProvider("test-key", "openai/gpt-oss-20b", httpx.MockTransport(handler))


def reply(**extra: Any) -> dict[str, Any]:
    return {"choices": [{"message": {"content": "{}"}}], **extra}


def test_the_provider_keeps_the_tokens_the_service_reports() -> None:
    provider = groq(reply(usage={"prompt_tokens": 10, "completion_tokens": 4}))
    provider.complete([{"role": "user", "content": "x"}])
    assert provider.last_usage == Usage(10, 4)


@pytest.mark.parametrize(
    "usage",
    [
        None,
        "many",
        {},
        {"prompt_tokens": "10", "completion_tokens": 4},
        {"prompt_tokens": True, "completion_tokens": 4},
        {"prompt_tokens": -1, "completion_tokens": 1},
    ],
)
def test_odd_usage_data_is_ignored_not_trusted(usage: Any) -> None:
    provider = groq(reply(usage=usage))
    provider.complete([{"role": "user", "content": "x"}])
    assert provider.last_usage is None

"""The container's recipe, read as text (D59). No Docker needed: these guard the rules
that must not be undone by a later edit."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = (ROOT / "agent" / "Dockerfile").read_text()
IGNORE = (ROOT / ".dockerignore").read_text().splitlines()


def test_bases_are_pinned_by_digest() -> None:
    froms = re.findall(r"^(?:FROM|COPY --from=)(\S+)", DOCKERFILE, re.MULTILINE)
    external = [f for f in froms if f not in ("build",)]
    assert external and all("@sha256:" in f for f in external)


def test_it_runs_as_a_normal_user_on_the_contract_port() -> None:
    assert re.search(r"^USER agent$", DOCKERFILE, re.MULTILINE)
    assert "EXPOSE 8080" in DOCKERFILE
    assert 'CMD ["python", "-m", "agent.runtime"]' in DOCKERFILE


def test_no_key_is_baked_in() -> None:
    env_lines = [ln for ln in DOCKERFILE.splitlines() if "ENV" in ln or "ARG" in ln]
    text = "\n".join(env_lines).upper()
    assert not re.search(r"KEY|TOKEN|SECRET|PASSWORD|GROQ_API", text)
    assert "\nCOPY .env" not in DOCKERFILE and "--build-arg" not in DOCKERFILE


def test_tracing_is_off_and_the_model_is_not_downloaded_at_start() -> None:
    assert "TRACING=off" in DOCKERFILE
    assert "HF_HUB_OFFLINE=1" in DOCKERFILE
    assert DOCKERFILE.index("agent.runtime.index") < DOCKERFILE.index(
        "HF_HUB_OFFLINE=1"
    )


def test_the_locked_versions_are_installed_with_hashes_and_no_extras() -> None:
    assert "--frozen" in DOCKERFILE and "--require-hashes" in DOCKERFILE
    # The memory library is the agent's "memory" extra: asking for any extra brings it in
    assert "--extra" not in DOCKERFILE and "--all-extras" not in DOCKERFILE
    assert "--all-packages" not in DOCKERFILE


def test_only_the_needed_files_enter_the_build() -> None:
    assert IGNORE[IGNORE.index("*")] == "*"
    allowed = {ln for ln in IGNORE if ln.startswith("!")}
    for secret in ("!.env", "!logs", "!docs", "!chaos-lab/src", "!backend/src"):
        assert secret not in allowed
    assert {"!agent/src", "!mcp_server/src", "!runbooks"} <= allowed


def test_the_guardrail_has_its_git() -> None:
    assert "install -y --no-install-recommends git" in DOCKERFILE


def test_the_runtime_code_never_imports_the_memory_library() -> None:
    for path in (ROOT / "agent" / "src" / "agent" / "runtime").glob("*.py"):
        assert not re.search(
            r"^\s*(import|from)\s+(mem0|agent\.memory\.mem0)",
            path.read_text(),
            re.MULTILINE,
        ), path.name

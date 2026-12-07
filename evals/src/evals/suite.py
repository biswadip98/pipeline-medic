"""Run every case, in one of two modes, and score the results."""

import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from agent.budget import CallLedger
from agent.propose import load_settings
from agent.providers import MockProvider, Provider, ProviderError, build_provider
from agent.rag.embed import Embedder

from evals.cases import RECORDINGS, Case
from evals.fixcheck import FixResult, Runner, check_fix, run_command
from evals.replay import Recorder, Recording, Replay, load_recording, save_recording
from evals.runner import Index, Run, run_case
from evals.score import CaseResult


def _judge(case: Case, run: Run, check: Runner) -> FixResult | None:
    """Fixes that passed the guardrail are applied and checked; nothing else is."""
    if run.outcome != "proposed" or not run.proposed_fix:
        return None
    return check_fix(case, run.diff, run.files_changed, check)


def offline(
    cases: list[Case],
    embedder: Embedder,
    check: Runner = run_command,
    recordings: Path = RECORDINGS,
    progress: Callable[[str], None] = lambda text: None,
) -> list[CaseResult]:
    """Replay the saved answers. No network for the model, and it costs nothing."""
    results = []
    with tempfile.TemporaryDirectory() as scratch:
        shared = Index(embedder, Path(scratch))
        for case in cases:
            progress(case.name)
            replay = Replay(load_recording(case.name, recordings))
            run = run_case(case, shared, lambda incident, r=replay: r)
            model = replay.recording.model if replay.recording and replay.asked else ""
            results.append(
                CaseResult(case, run, _judge(case, run, check), replay.stale, model)
            )
    return results


def live(
    cases: list[Case],
    embedder: Embedder,
    run_id: str,
    ledger: CallLedger | None = None,
    check: Runner = run_command,
    recordings: Path = RECORDINGS,
    provider: Provider | None = None,
    progress: Callable[[str], None] = lambda text: None,
    only: set[str] | None = None,
    pause: float = 0.0,
    sleep: Callable[[float], None] = time.sleep,
) -> list[CaseResult]:
    """Ask the real model, within the call cap, and save its answers."""
    real = provider or build_provider(load_settings())
    if isinstance(real, MockProvider):
        raise ProviderError("LLM_PROVIDER is mock: set a real provider in .env")
    ledger = ledger or CallLedger()
    model = str(getattr(real, "model", "unknown"))
    results: list[CaseResult] = []
    with tempfile.TemporaryDirectory() as scratch:
        shared = Index(embedder, Path(scratch))
        for case in cases:
            if only is not None and case.name not in only:
                continue
            progress(case.name)
            made: list[Recorder] = []

            def provider_for(incident: str, made: list[Recorder] = made) -> Provider:
                # A new name for each run: the cap counts a name's calls for good
                recorder = Recorder(
                    ledger.wrap(real, f"eval:{run_id}:{incident}"), model
                )
                made.append(recorder)
                return recorder

            run = run_case(case, shared, provider_for)
            recording: Recording | None = made[0].recording() if made else None
            if recording:
                save_recording(case.name, recording, recordings)
            asked = bool(made)
            errored = any(r.failed for r in made)
            results.append(
                CaseResult(
                    case,
                    run,
                    _judge(case, run, check),
                    False,
                    model if asked else "",
                    errored,
                )
            )
            # The service limits tokens per minute, and a prompt holds whole files
            if asked:
                sleep(pause)
    return results

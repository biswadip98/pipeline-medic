"""Traces of agent runs, for the local Phoenix (D51).

A trace is the story of one run: a tree of timed steps ("spans"). Phoenix draws it
so a person can see which step was slow, what the model was asked and what it cost.

Rules this file keeps:
- Traces go to Phoenix on this machine and nowhere else. The address must be a
  loopback one, redirects and proxy settings are ignored.
- Secrets are redacted in every span, twice: when a value is set, and again in the
  exporter, the last stop before the data leaves the process.
- Tracing can never break the agent. If Phoenix is down, nothing is sent, and a
  failure inside this file is swallowed.
- Only our own provider is used, never OpenTelemetry's global one, so a library
  that happens to use OpenTelemetry cannot send anything through our exporter.
"""

import logging
import socket
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any
from urllib.parse import urlsplit

from mcp_server.redact import redact
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.trace import Span, Status, StatusCode

DEFAULT_ENDPOINT = "http://127.0.0.1:6006/v1/traces"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
# Prompts and replies are cut so that a trace stays small
MAX_TEXT = 4000
# Short: a Phoenix that hangs must not hold up the end of a run
EXPORT_TIMEOUT_SECONDS = 2
FLUSH_MILLIS = 2000
SERVICE_NAME = "pipeline-medic-agent"
PROJECT = "pipeline-medic"

logger = logging.getLogger(__name__)

# One provider for the process. It always exists, so a run has a trace id even
# when nothing is exported; an exporter is attached only when Phoenix answers
_provider: TracerProvider | None = None
_exporting = False


def _make_provider() -> TracerProvider:
    from opentelemetry.sdk.resources import Resource

    # The project name is what Phoenix groups traces under
    attributes = {"service.name": SERVICE_NAME, "openinference.project.name": PROJECT}
    return TracerProvider(resource=Resource.create(attributes))


def _get_provider() -> TracerProvider:
    global _provider
    if _provider is None:
        _provider = _make_provider()
    return _provider


def _tracer() -> trace.Tracer:
    return _get_provider().get_tracer("agent")


# ---- redaction

_SKIP = (int, float, bool)


def _clean(value: Any) -> Any:
    """Redact a span value: a text, or a list of texts. Numbers pass as they are."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, Sequence) and not isinstance(value, bytes | bytearray):
        return type(value)(_clean(item) for item in value) if value else value
    return value


def _cleaned(attributes: Mapping[str, Any] | None) -> dict[str, Any]:
    return {key: _clean(value) for key, value in (attributes or {}).items()}


class RedactingExporter(SpanExporter):
    """Wraps the real exporter and redacts every text of every span first.

    Spans set through `set_attrs` are already redacted; this catches anything that
    skipped it (a span name, an event, an error description, a future attribute).
    """

    def __init__(self, inner: SpanExporter) -> None:
        self.inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        try:
            return self.inner.export([_redacted_span(s) for s in spans])
        except Exception:  # noqa: BLE001 - tracing never breaks the agent
            return SpanExportResult.FAILURE

    def shutdown(self) -> None:
        try:
            self.inner.shutdown()
        except Exception:  # noqa: BLE001, S110 - nothing to do about it
            pass

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        try:
            return self.inner.force_flush(timeout_millis)
        except Exception:  # noqa: BLE001
            return False


def _redacted_span(span: ReadableSpan) -> ReadableSpan:
    from opentelemetry.sdk.trace import Event

    status = span.status
    if status.description:
        status = Status(status.status_code, redact(status.description))
    events = tuple(
        Event(
            redact(event.name),
            _cleaned(event.attributes),
            event.timestamp,
        )
        for event in span.events
    )
    return ReadableSpan(
        name=redact(span.name),
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=_cleaned(span.attributes),
        events=events,
        links=span.links,
        kind=span.kind,
        instrumentation_scope=span.instrumentation_scope,
        status=status,
        start_time=span.start_time,
        end_time=span.end_time,
    )


# ---- setting up


def _loopback_endpoint(endpoint: str) -> tuple[str, int] | None:
    """(host, port) if the address is http on this machine, else None."""
    try:
        parts = urlsplit(endpoint)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None
    if parts.scheme != "http" or host not in LOOPBACK or parts.username:
        return None
    return host, port or 80


def _reachable(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except OSError:
        return False


def _local_exporter(endpoint: str) -> SpanExporter:
    import requests
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    session = requests.Session()
    # No proxy from the environment, and no redirect to somewhere else
    session.trust_env = False
    session.max_redirects = 0
    return OTLPSpanExporter(
        endpoint=endpoint,
        headers={"x-source": "pipeline-medic"},
        timeout=EXPORT_TIMEOUT_SECONDS,
        session=session,
    )


def attach(exporter: SpanExporter, *, batch: bool = True) -> None:
    """Send finished spans to this exporter, redacted. Tests give an in-memory one."""
    global _exporting
    safe = RedactingExporter(exporter)
    processor = BatchSpanProcessor(safe) if batch else SimpleSpanProcessor(safe)
    _get_provider().add_span_processor(processor)
    _exporting = True


def setup(settings: Mapping[str, str | None]) -> None:
    """Start sending traces to Phoenix if it is running. Never raises.

    Called for every run, so a Phoenix started later is found. TRACING=off turns
    it off; TRACE_ENDPOINT may only name a loopback address.
    """
    try:
        if _exporting or (settings.get("TRACING") or "").strip().lower() == "off":
            return
        endpoint = (settings.get("TRACE_ENDPOINT") or "").strip() or DEFAULT_ENDPOINT
        found = _loopback_endpoint(endpoint)
        if found is None:
            logger.warning("tracing off: TRACE_ENDPOINT must be http on this machine")
            return
        if _reachable(*found):
            attach(_local_exporter(endpoint))
    except Exception as error:  # noqa: BLE001 - the agent works without traces
        logger.warning("tracing off: %s", type(error).__name__)


def flush() -> None:
    """Send what is waiting, at most a couple of seconds. Never raises."""
    try:
        _get_provider().force_flush(FLUSH_MILLIS)
    except Exception:  # noqa: BLE001, S110
        pass


def reset() -> TracerProvider:
    """A fresh provider with no exporter. For tests."""
    global _provider, _exporting
    _provider, _exporting = _make_provider(), False
    return _provider


# ---- making spans


def _text(value: object) -> str:
    """Redact first, then cut: a cut could split a secret so that it is not seen."""
    return redact(str(value))[:MAX_TEXT]


def set_attrs(span: Span, **attributes: Any) -> None:
    """Put values on a span. Texts are redacted and cut; None is skipped."""
    try:
        for key, value in attributes.items():
            if value is None:
                continue
            if isinstance(value, str):
                span.set_attribute(key, _text(value))
            elif isinstance(value, _SKIP):
                span.set_attribute(key, value)
            elif isinstance(value, Sequence):
                span.set_attribute(key, [_text(item) for item in value])
            else:
                span.set_attribute(key, _text(value))
    except Exception:  # noqa: BLE001, S110 - tracing never breaks the agent
        pass


class _NoSpan:
    """What `span` gives when tracing itself failed, so callers need no checks."""

    def set_attribute(self, *args: Any, **kwargs: Any) -> None:
        pass


@contextmanager
def span(name: str, kind: str, **attributes: Any) -> Iterator[Span]:
    """A timed step. `kind` is an OpenInference kind (CHAIN, TOOL, LLM, ...).

    An exception passing through marks the span as an error with its type only
    (a message could hold a secret) and then continues: the caller still sees it.
    """
    try:
        manager = _tracer().start_as_current_span(
            name,
            record_exception=False,
            set_status_on_exception=False,
            attributes={"openinference.span.kind": kind},
        )
        current = manager.__enter__()
    except Exception:  # noqa: BLE001
        yield _NoSpan()  # type: ignore[misc]
        return
    set_attrs(current, **attributes)
    try:
        yield current
    except BaseException as error:
        try:
            current.set_status(Status(StatusCode.ERROR, type(error).__name__))
        except Exception:  # noqa: BLE001, S110
            pass
        raise
    finally:
        try:
            manager.__exit__(None, None, None)
        except Exception:  # noqa: BLE001, S110
            pass


def current_trace_id() -> str | None:
    """The id of the trace we are in, as 32 hex characters (what Phoenix shows)."""
    try:
        context = trace.get_current_span().get_span_context()
        return f"{context.trace_id:032x}" if context.is_valid else None
    except Exception:  # noqa: BLE001
        return None


def step(name: str, function: Callable[[Any], Any]) -> Callable[[Any], Any]:
    """Wrap one graph step in a span that also records how it ended."""

    def traced(state: Any) -> Any:
        with span(f"step.{name}", "CHAIN", **{"agent.step": name}) as current:
            result = function(state)
            if isinstance(result, dict) and "outcome" in result:
                set_attrs(
                    current,
                    **{
                        "agent.outcome": result["outcome"],
                        "agent.reason": result.get("reason"),
                    },
                )
            return result

    traced.__name__ = name
    return traced

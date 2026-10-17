"""OpenTelemetry setup. Nothing is exported unless the environment asks for it."""

import logging
import os
import sys
from collections.abc import Mapping

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)

_log = logging.getLogger("agent_desk.telemetry")


def select_exporter(env: Mapping[str, str]) -> SpanExporter | None:
    """Pick the exporter from the environment.

    A non-empty `OTEL_EXPORTER_OTLP_ENDPOINT` switches to OTLP. Otherwise
    `OTEL_TRACES_EXPORTER` chooses `console` (the default) or `none`.
    """
    if env.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return OTLPSpanExporter()
    choice = env.get("OTEL_TRACES_EXPORTER") or "console"
    if choice == "none":
        return None
    if choice != "console":
        _log.warning("unknown OTEL_TRACES_EXPORTER %r; using console", choice)
    # stderr, never stdout: `agent-desk hook` answers Claude Code on stdout.
    return ConsoleSpanExporter(out=sys.stderr)


def setup_telemetry(env: Mapping[str, str] | None = None) -> TracerProvider:
    """Build a tracer provider. It is returned, not installed globally."""
    e = os.environ if env is None else env
    resource = Resource.create({SERVICE_NAME: e.get("OTEL_SERVICE_NAME") or "agent-desk"})
    provider = TracerProvider(resource=resource)
    exporter = select_exporter(e)
    if isinstance(exporter, OTLPSpanExporter):
        provider.add_span_processor(BatchSpanProcessor(exporter))
    elif exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider

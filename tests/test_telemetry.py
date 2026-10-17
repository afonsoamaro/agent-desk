import pytest
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace.export import ConsoleSpanExporter

from agent_desk.telemetry import select_exporter, setup_telemetry


def test_console_is_the_default() -> None:
    assert isinstance(select_exporter({}), ConsoleSpanExporter)


def test_endpoint_switches_to_otlp() -> None:
    env = {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4318"}
    assert isinstance(select_exporter(env), OTLPSpanExporter)


def test_empty_endpoint_stays_on_console() -> None:
    assert isinstance(select_exporter({"OTEL_EXPORTER_OTLP_ENDPOINT": ""}), ConsoleSpanExporter)


def test_none_disables_export() -> None:
    assert select_exporter({"OTEL_TRACES_EXPORTER": "none"}) is None


def test_default_spans_go_to_stderr_not_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    provider = setup_telemetry({})
    with provider.get_tracer("t").start_as_current_span("hello"):
        pass
    out, err = capsys.readouterr()
    assert out == ""
    assert '"hello"' in err


def test_no_exporter_means_nothing_is_printed(capsys: pytest.CaptureFixture[str]) -> None:
    provider = setup_telemetry({"OTEL_TRACES_EXPORTER": "none"})
    with provider.get_tracer("t").start_as_current_span("hello"):
        pass
    assert capsys.readouterr() == ("", "")

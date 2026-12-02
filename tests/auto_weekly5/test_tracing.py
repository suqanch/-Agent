"""app5 OpenTelemetry trace/log 装配的离线测试。"""

import logging
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from apps.auto_weekly5.tracing import setup_telemetry


class FakeTraceProvider:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.processors = []
        self.shutdown_calls = 0

    def add_span_processor(self, processor):
        self.processors.append(processor)

    def shutdown(self):
        self.shutdown_calls += 1


class FakeLoggerProvider:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.processors = []
        self.shutdown_calls = 0

    def add_log_record_processor(self, processor):
        self.processors.append(processor)

    def shutdown(self):
        self.shutdown_calls += 1


class FakeLoggingHandler(logging.Handler):
    def __init__(self, level, logger_provider):
        super().__init__(level)
        self.logger_provider = logger_provider
        self.records = []

    def emit(self, record):
        self.records.append(record)


def settings(**overrides):
    values = {
        "tracing_enabled": True,
        "otel_file_dir": Path("logs/otel"),
        "log_level": "INFO",
        "mlflow_tracking_uri": "",
        "mlflow_experiment_id": "",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class TelemetryTests(unittest.TestCase):
    def test_setup_bridges_root_and_agentscope_and_shutdowns_once(self):
        root = logging.getLogger()
        official = logging.getLogger("as")
        output_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with (
            patch(
                "apps.auto_weekly5.tracing.TracerProvider",
                FakeTraceProvider,
            ),
            patch(
                "apps.auto_weekly5.tracing.LoggerProvider",
                FakeLoggerProvider,
            ),
            patch(
                "apps.auto_weekly5.tracing.LoggingHandler",
                FakeLoggingHandler,
            ),
            patch("apps.auto_weekly5.tracing.ConsoleSpanExporter") as span_exporter,
            patch("apps.auto_weekly5.tracing.OTLPSpanExporter") as otlp_exporter,
            patch("apps.auto_weekly5.tracing.ConsoleLogRecordExporter") as log_exporter,
            patch(
                "apps.auto_weekly5.tracing.BatchSpanProcessor",
                side_effect=lambda exporter: ("span-processor", exporter),
            ),
            patch(
                "apps.auto_weekly5.tracing.BatchLogRecordProcessor",
                side_effect=lambda exporter: ("log-processor", exporter),
            ),
            patch(
                "apps.auto_weekly5.tracing.trace.get_tracer_provider",
                return_value=object(),
            ),
            patch("apps.auto_weekly5.tracing.trace.set_tracer_provider") as set_trace,
            patch(
                "apps.auto_weekly5.tracing.otel_logs.get_logger_provider",
                return_value=object(),
            ),
            patch(
                "apps.auto_weekly5.tracing.otel_logs.set_logger_provider"
            ) as set_logs,
        ):
            previous_level = official.level
            official.setLevel(logging.INFO)
            telemetry = setup_telemetry(
                settings(),
                "session-1",
                output_dir,
            )
            try:
                self.assertIn(telemetry.logging_handler, root.handlers)
                self.assertIn(telemetry.logging_handler, official.handlers)
                official.info("otel-agent-log-probe")
                logging.getLogger("opentelemetry.test").warning("must-not-feed-back")
                self.assertTrue(
                    any(
                        record.name == "as"
                        and record.getMessage() == "otel-agent-log-probe"
                        for record in telemetry.logging_handler.records
                    )
                )
                self.assertFalse(
                    any(
                        record.name.startswith("opentelemetry")
                        for record in telemetry.logging_handler.records
                    )
                )
                self.assertIs(
                    telemetry.tracer_provider.kwargs["resource"],
                    telemetry.logger_provider.kwargs["resource"],
                )
                self.assertEqual(
                    telemetry.tracer_provider.kwargs["resource"].attributes[
                        "session.id"
                    ],
                    "session-1",
                )
                self.assertFalse(telemetry.tracer_provider.kwargs["shutdown_on_exit"])
                self.assertFalse(telemetry.logger_provider.kwargs["shutdown_on_exit"])
                self.assertEqual(
                    Path(telemetry.output_streams[0].name),
                    output_dir / "logs/otel/traces.jsonl",
                )
                self.assertEqual(
                    Path(telemetry.output_streams[1].name),
                    output_dir / "logs/otel/logs.jsonl",
                )
                session_processor = telemetry.tracer_provider.processors[0]
                span = Mock()
                session_processor.on_start(span)
                span.set_attribute.assert_any_call("session.id", "session-1")
                span_exporter.assert_called_once()
                otlp_exporter.assert_not_called()
                log_exporter.assert_called_once()
                set_trace.assert_called_once_with(telemetry.tracer_provider)
                set_logs.assert_called_once_with(telemetry.logger_provider)
            finally:
                telemetry.shutdown()
                telemetry.shutdown()
                official.setLevel(previous_level)

            self.assertNotIn(telemetry.logging_handler, root.handlers)
            self.assertNotIn(telemetry.logging_handler, official.handlers)
            self.assertEqual(telemetry.logger_provider.shutdown_calls, 1)
            self.assertEqual(telemetry.tracer_provider.shutdown_calls, 1)

    def test_mlflow_adds_otlp_exporter_with_experiment_header(self):
        output_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with (
            patch(
                "apps.auto_weekly5.tracing.TracerProvider",
                FakeTraceProvider,
            ),
            patch(
                "apps.auto_weekly5.tracing.LoggerProvider",
                FakeLoggerProvider,
            ),
            patch(
                "apps.auto_weekly5.tracing.LoggingHandler",
                FakeLoggingHandler,
            ),
            patch("apps.auto_weekly5.tracing.ConsoleSpanExporter"),
            patch("apps.auto_weekly5.tracing.ConsoleLogRecordExporter"),
            patch("apps.auto_weekly5.tracing.OTLPSpanExporter") as exporter,
            patch(
                "apps.auto_weekly5.tracing.BatchSpanProcessor",
                side_effect=lambda value: ("span-processor", value),
            ),
            patch(
                "apps.auto_weekly5.tracing.BatchLogRecordProcessor",
                side_effect=lambda value: ("log-processor", value),
            ),
            patch(
                "apps.auto_weekly5.tracing.trace.get_tracer_provider",
                return_value=object(),
            ),
            patch("apps.auto_weekly5.tracing.trace.set_tracer_provider"),
            patch(
                "apps.auto_weekly5.tracing.otel_logs.get_logger_provider",
                return_value=object(),
            ),
            patch("apps.auto_weekly5.tracing.otel_logs.set_logger_provider"),
        ):
            telemetry = setup_telemetry(
                settings(
                    mlflow_tracking_uri="http://127.0.0.1:5000",
                    mlflow_experiment_id="1",
                ),
                "session-1",
                output_dir,
            )
            telemetry.shutdown()

        exporter.assert_called_once_with(
            endpoint="http://127.0.0.1:5000/v1/traces",
            headers={"x-mlflow-experiment-id": "1"},
        )

    def test_disabled_does_not_register_providers(self):
        with (
            patch("apps.auto_weekly5.tracing.trace.set_tracer_provider") as set_trace,
            patch(
                "apps.auto_weekly5.tracing.otel_logs.set_logger_provider"
            ) as set_logs,
        ):
            self.assertIsNone(
                setup_telemetry(
                    settings(tracing_enabled=False),
                    "session-1",
                    Path("unused"),
                )
            )
            set_trace.assert_not_called()
            set_logs.assert_not_called()


if __name__ == "__main__":
    unittest.main()

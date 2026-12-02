"""OpenTelemetry trace and log setup for app5."""

import logging
import os
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

from opentelemetry import _logs as otel_logs
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
    OTLPSpanExporter,
)
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import (
    BatchLogRecordProcessor,
    ConsoleLogRecordExporter,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

logger = logging.getLogger(__name__)


class _ExcludeOpenTelemetryLogs(logging.Filter):
    """Prevent exporter diagnostics from feeding back into the exporter."""

    def filter(self, record):
        return not record.name.startswith("opentelemetry")


class _SessionAttributesSpanProcessor(SpanProcessor):
    """Attach standard session metadata to every span before export."""

    def __init__(self, session_id):
        self.session_id = session_id

    def on_start(self, span, parent_context=None):
        del parent_context
        span.set_attribute("session.id", self.session_id)


@dataclass
class Telemetry:
    """Own app5's process-wide trace/log providers and logging bridge."""

    tracer_provider: TracerProvider
    logger_provider: LoggerProvider
    logging_handler: LoggingHandler
    logging_targets: tuple[logging.Logger, ...]
    output_streams: tuple[TextIO, TextIO]
    _closed: bool = field(default=False, init=False)

    def shutdown(self):
        """Detach the bridge, flush both signals and close both files once."""
        if self._closed:
            return
        self._closed = True
        for target in self.logging_targets:
            target.removeHandler(self.logging_handler)
        self.logging_handler.close()
        try:
            self.logger_provider.shutdown()
        finally:
            try:
                self.tracer_provider.shutdown()
            finally:
                for stream in self.output_streams:
                    stream.close()


def _json_line(record):
    """Serialize one SDK record as a compact JSON Lines entry."""
    return record.to_json(indent=None) + os.linesep


def setup_telemetry(settings, session_id, session_dir):
    """Register providers that persist JSONL and optionally export to MLflow."""
    if not settings.tracing_enabled:
        logger.info("OpenTelemetry trace/log exporters disabled")
        return None
    current_tracer = trace.get_tracer_provider()
    if isinstance(current_tracer, TracerProvider):
        raise RuntimeError(  # noqa: TRY004 - this is process state, not an argument type
            "OpenTelemetry TracerProvider 已在当前进程注册",
        )
    current_logger = otel_logs.get_logger_provider()
    if isinstance(current_logger, LoggerProvider):
        raise RuntimeError(  # noqa: TRY004 - this is process state, not an argument type
            "OpenTelemetry LoggerProvider 已在当前进程注册",
        )
    if bool(settings.mlflow_tracking_uri) != bool(settings.mlflow_experiment_id):
        raise ValueError(
            "AUTO_WEEKLY5_MLFLOW_TRACKING_URI 与 "
            "AUTO_WEEKLY5_MLFLOW_EXPERIMENT_ID 必须同时配置或同时留空",
        )

    output_dir = Path(session_dir) / settings.otel_file_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    trace_path = output_dir / "traces.jsonl"
    log_path = output_dir / "logs.jsonl"
    trace_stream = trace_path.open("a", encoding="utf-8", buffering=1)
    try:
        log_stream = log_path.open("a", encoding="utf-8", buffering=1)
    except BaseException:
        trace_stream.close()
        raise
    try:
        resource = Resource.create(
            {
                "service.name": "auto_weekly5",
                "service.instance.id": session_id,
                "session.id": session_id,
                "deployment.environment.name": "local",
            },
        )
        tracer_provider = TracerProvider(
            resource=resource,
            shutdown_on_exit=False,
        )
        tracer_provider.add_span_processor(
            _SessionAttributesSpanProcessor(session_id),
        )
        tracer_provider.add_span_processor(
            BatchSpanProcessor(
                ConsoleSpanExporter(out=trace_stream, formatter=_json_line),
            ),
        )
        if settings.mlflow_tracking_uri:
            tracer_provider.add_span_processor(
                BatchSpanProcessor(
                    OTLPSpanExporter(
                        endpoint=(f"{settings.mlflow_tracking_uri}/v1/traces"),
                        headers={
                            "x-mlflow-experiment-id": (settings.mlflow_experiment_id),
                        },
                    ),
                ),
            )
        logger_provider = LoggerProvider(
            resource=resource,
            shutdown_on_exit=False,
        )
        logger_provider.add_log_record_processor(
            BatchLogRecordProcessor(
                ConsoleLogRecordExporter(out=log_stream, formatter=_json_line),
            ),
        )
    except BaseException:
        trace_stream.close()
        log_stream.close()
        raise

    trace.set_tracer_provider(tracer_provider)
    otel_logs.set_logger_provider(logger_provider)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="`LoggingHandler` in `opentelemetry-sdk` is deprecated.*",
            category=DeprecationWarning,
        )
        logging_handler = LoggingHandler(
            level=getattr(logging, settings.log_level),
            logger_provider=logger_provider,
        )
    logging_handler.addFilter(_ExcludeOpenTelemetryLogs())
    logging_targets = (logging.getLogger(), logging.getLogger("as"))
    for target in logging_targets:
        target.addHandler(logging_handler)

    logger.info(
        "OpenTelemetry exporters enabled: traces=%s logs=%s mlflow=%s "
        "experiment=%s service=auto_weekly5 session=%s",
        trace_path,
        log_path,
        settings.mlflow_tracking_uri or "disabled",
        settings.mlflow_experiment_id or "disabled",
        session_id,
    )
    return Telemetry(
        tracer_provider=tracer_provider,
        logger_provider=logger_provider,
        logging_handler=logging_handler,
        logging_targets=logging_targets,
        output_streams=(trace_stream, log_stream),
    )

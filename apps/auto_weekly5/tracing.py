"""OpenTelemetry provider setup for AgentScope TracingMiddleware."""

import logging

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
    OTLPSpanExporter,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

logger = logging.getLogger(__name__)


def setup_tracing(settings, session_id):
    """Register one process-wide OTLP/HTTP provider, or return ``None``."""
    if not settings.tracing_enabled:
        logger.info("OpenTelemetry exporter disabled")
        return None
    if not settings.otel_endpoint:
        raise ValueError("AUTO_WEEKLY5_OTEL_ENDPOINT 不能为空")
    current = trace.get_tracer_provider()
    if isinstance(current, TracerProvider):
        raise RuntimeError(  # noqa: TRY004 - this is process state, not an argument type
            "OpenTelemetry TracerProvider 已在当前进程注册",
        )
    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": "auto_weekly5",
                "service.instance.id": session_id,
                "deployment.environment.name": "local",
            },
        ),
    )
    provider.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(endpoint=settings.otel_endpoint),
        ),
    )
    trace.set_tracer_provider(provider)
    logger.info(
        "OpenTelemetry exporter enabled: endpoint=%s service=auto_weekly5 session=%s",
        settings.otel_endpoint,
        session_id,
    )
    return provider

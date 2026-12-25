import copy
import logging
import sys
import uuid
from collections.abc import Generator
from contextlib import contextmanager

import loguru
from fastapi import FastAPI
from loguru import logger
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.logging.handler import LoggingHandler
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from pydantic_settings import BaseSettings, SettingsConfigDict


class OpenTelemetryConfig(BaseSettings):
    """Configure OTLP/gRPC telemetry.

    Settings can be supplied via OTEL_-prefixed environment variables.
    Endpoint overrides take precedence over standard OpenTelemetry exporter
    settings. Logs use the general override unless a logs override is set.
    With no override, exporters use their environment settings or localhost:4317.
    """

    model_config = SettingsConfigDict(env_prefix="OTEL_")

    enabled: bool = True
    endpoint_override: str | None = None
    logs_endpoint_override: str | None = None
    service_name: str = "bellhop"


def _add_trace_context(record: loguru.Record) -> None:
    context = trace.get_current_span().get_span_context()
    if context.is_valid:
        record["extra"]["trace_id"] = f"{context.trace_id:032x}"
        record["extra"]["span_id"] = f"{context.span_id:016x}"


def configure_logging() -> None:
    logger.configure(patcher=_add_trace_context)
    logger.remove()
    logger.add(sys.stderr, format=loguru._defaults.LOGURU_FORMAT + " | {extra}", colorize=True)


def _resource(config: OpenTelemetryConfig) -> Resource:
    return Resource.create({"service.name": config.service_name})


class _LoguruOtelHandler(LoggingHandler):
    def emit(self, record: logging.LogRecord) -> None:
        record = copy.copy(record)
        extra = record.__dict__.get("extra", {})
        record.__dict__["extra"] = {
            key: str(value) if isinstance(value, uuid.UUID) else value for key, value in extra.items()
        }
        super().emit(record)


@contextmanager
def export_logs(config: OpenTelemetryConfig) -> Generator[None, None, None]:
    provider = LoggerProvider(resource=_resource(config), shutdown_on_exit=False)
    try:
        endpoint = config.logs_endpoint_override or config.endpoint_override
        provider.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter(endpoint=endpoint)))
        sink = logger.add(_LoguruOtelHandler(logger_provider=provider), format="{message}", catch=False)
        try:
            yield
        finally:
            logger.remove(sink)
    finally:
        provider.shutdown()


def start_tracing(config: OpenTelemetryConfig) -> TracerProvider:
    provider = TracerProvider(resource=_resource(config), shutdown_on_exit=False)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=config.endpoint_override)))
    return provider


def instrument_api(app: FastAPI, provider: TracerProvider) -> None:
    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider, exclude_spans=["send", "receive"])

import subprocess
import sys
import threading
import time
import uuid
from concurrent import futures
from contextlib import nullcontext
from datetime import datetime

import grpc
import pytest
from bellhop_models.specifications import CommandTask, JobSpecification, RunProgramParams
from fastapi import FastAPI
from fastapi.testclient import TestClient
from loguru import logger
from opentelemetry.proto.collector.logs.v1 import logs_service_pb2, logs_service_pb2_grpc
from opentelemetry.proto.collector.trace.v1 import trace_service_pb2, trace_service_pb2_grpc
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from bellhop import api
from bellhop.config import Config
from bellhop.engine import Engine
from bellhop.telemetry import _add_trace_context, export_logs, instrument_api


def test_enabled_logging_includes_active_trace_and_span_ids():
    code = """
from loguru import logger
from opentelemetry.sdk.trace import TracerProvider
from bellhop.telemetry import configure_logging

configure_logging()
provider = TracerProvider()
with provider.get_tracer("test").start_as_current_span("test") as span:
    logger.info("correlated")
    context = span.get_span_context()
    print(f"{context.trace_id:032x} {context.span_id:016x}")
provider.shutdown()
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    trace_id, span_id = result.stdout.strip().split()
    assert f"'trace_id': '{trace_id}'" in result.stderr
    assert f"'span_id': '{span_id}'" in result.stderr


def test_api_spans_and_log_correlation():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    app = FastAPI()
    records = []
    sink = logger.add(lambda message: records.append(message.record))

    @app.get("/example")
    def example():
        logger.patch(_add_trace_context).info("request")
        return {"ok": True}

    instrument_api(app, provider)
    try:
        with TestClient(app) as client:
            response = client.get(
                "/example",
                headers={"traceparent": "00-0123456789abcdef0123456789abcdef-0123456789abcdef-01"},
            )
        assert response.json() == {"ok": True}
        (span,) = exporter.get_finished_spans()
        assert span.parent.span_id == 0x0123456789ABCDEF
        assert records[-1]["extra"]["trace_id"] == f"{span.context.trace_id:032x}"
        assert records[-1]["extra"]["span_id"] == f"{span.context.span_id:016x}"
    finally:
        logger.remove(sink)
        provider.shutdown()


def test_main_starts_and_shuts_down_api_tracing(tmp_path, monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider(shutdown_on_exit=False)
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    app = FastAPI()
    shutdown = []
    original_shutdown = provider.shutdown

    @app.get("/")
    def endpoint():
        return {"ok": True}

    def stop_provider():
        shutdown.append(True)
        original_shutdown()

    def run(test_app, **kwargs):
        with TestClient(test_app) as client:
            assert client.get("/").status_code == 200
        assert any(span.name == "GET /" for span in exporter.get_finished_spans())

    monkeypatch.setattr(api, "app", app)

    def start_tracing(config):
        assert config.endpoint_override == "http://localhost:4317"
        assert config.service_name == "api-test"
        return provider

    monkeypatch.setattr(api, "start_tracing", start_tracing)
    monkeypatch.setattr(api, "configure_logging", lambda: None)
    monkeypatch.setattr(api, "export_logs", lambda config: nullcontext())
    monkeypatch.setattr(api.uvicorn, "run", run)
    monkeypatch.setattr(provider, "shutdown", stop_provider)
    api.main(
        data_dir=tmp_path,
        serve_ui=False,
        otel={"enabled": True, "endpoint_override": "http://localhost:4317", "service_name": "api-test"},
    )
    assert shutdown == [True]


def test_log_endpoint_overrides_trace_endpoint_and_flushes_on_error(tmp_path, caplog):
    requests = []

    class LogCollector(logs_service_pb2_grpc.LogsServiceServicer):
        def Export(self, request, context):
            requests.append(request)
            return logs_service_pb2.ExportLogsServiceResponse()

    server = grpc.server(futures.ThreadPoolExecutor(max_workers=1))
    logs_service_pb2_grpc.add_LogsServiceServicer_to_server(LogCollector(), server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    job_id = uuid.uuid4()
    config = Config(
        data_dir=tmp_path,
        otel={"endpoint_override": "http://127.0.0.1:1", "logs_endpoint_override": f"http://127.0.0.1:{port}"},
    )
    try:
        with pytest.raises(RuntimeError, match="failure"):
            with export_logs(config.otel):
                logger.bind(job_id=job_id).info("export before failure")
                raise RuntimeError("failure")
        logger.info("after exporter shutdown")
        (request,) = requests
        (resource_logs,) = request.resource_logs
        (scope_logs,) = resource_logs.scope_logs
        (record,) = scope_logs.log_records
        assert record.body.string_value.strip() == "export before failure"
        extra = next(attribute.value.kvlist_value for attribute in record.attributes if attribute.key == "extra")
        assert any(attribute.key == "job_id" and attribute.value.string_value == str(job_id) for attribute in extra.values)
        assert "Invalid type" not in caplog.text
    finally:
        server.stop(0).wait()


@pytest.mark.parametrize("fails", [False, True])
def test_spawned_job_exports_task_spans_and_keeps_logs(tmp_path, monkeypatch, fails):
    trace_requests = []
    log_requests = []
    traces_received = threading.Event()
    logs_received = threading.Event()

    class TraceCollector(trace_service_pb2_grpc.TraceServiceServicer):
        def Export(self, request, context):
            trace_requests.append(request)
            traces_received.set()
            return trace_service_pb2.ExportTraceServiceResponse()

    class LogCollector(logs_service_pb2_grpc.LogsServiceServicer):
        def Export(self, request, context):
            log_requests.append(request)
            logs_received.set()
            return logs_service_pb2.ExportLogsServiceResponse()

    server = grpc.server(futures.ThreadPoolExecutor(max_workers=2))
    trace_service_pb2_grpc.add_TraceServiceServicer_to_server(TraceCollector(), server)
    logs_service_pb2_grpc.add_LogsServiceServicer_to_server(LogCollector(), server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    endpoint = f"http://127.0.0.1:{port}"
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", endpoint if fails else "http://127.0.0.1:1")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT", endpoint if fails else "http://127.0.0.1:1")
    monkeypatch.setenv("OTEL_SERVICE_NAME", "environment-name")
    config = Config(
        data_dir=tmp_path,
        serve_ui=False,
        otel={"enabled": True, "endpoint_override": None if fails else endpoint, "service_name": "bellhop-test"},
    )
    engine = Engine(db_file=str(tmp_path / "test.db"), config=config).start()
    try:
        command = "print('task output', flush=True)"
        if fails:
            command += "; raise SystemExit(1)"
        spec = JobSpecification(
            name="Traced Job",
            tasks=[
                CommandTask(
                    name="Traced Task",
                    parameters=RunProgramParams(program=sys.executable, arguments=["-c", command]),
                )
            ],
            time_scheduled=datetime.now(),
        )
        job_id = engine.submit_job(spec)
        assert traces_received.wait(30), "worker did not export its spans"
        assert logs_received.wait(30), "worker did not export its logs"
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            job = engine.db.get_job(job_id)
            if job.state in ("Completed", "Errored"):
                break
            time.sleep(0.05)
        assert job.state == ("Errored" if fails else "Completed")
        assert "task output" in job.history[0].logs

        assert len(trace_requests) == 1
        request = trace_requests[0]
        (resource_spans,) = request.resource_spans
        assert any(
            a.key == "service.name" and a.value.string_value == "bellhop-test"
            for a in resource_spans.resource.attributes
        )
        spans = {span.name: span for scope in resource_spans.scope_spans for span in scope.spans}
        assert set(spans) == {"bellhop.job", "bellhop.task"}
        job_span, task_span = spans["bellhop.job"], spans["bellhop.task"]
        assert task_span.trace_id == job_span.trace_id
        assert task_span.parent_span_id == job_span.span_id
        assert any(a.key == "bellhop.job.id" and a.value.string_value == str(job_id) for a in job_span.attributes)
        assert any(
            a.key == "bellhop.task.id" and a.value.string_value == str(job.tasks[0].id) for a in task_span.attributes
        )
        if fails:
            assert job_span.status.code == StatusCode.ERROR.value
            assert task_span.status.code == StatusCode.ERROR.value
            assert any(event.name == "exception" for event in task_span.events)
        else:
            assert job_span.status.code == StatusCode.UNSET.value
            assert task_span.status.code == StatusCode.UNSET.value

        logs = [
            record
            for request in log_requests
            for resource_logs in request.resource_logs
            for scope in resource_logs.scope_logs
            for record in scope.log_records
        ]
        task_log = next(record for record in logs if "Starting task 'Traced Task'" in record.body.string_value)
        assert task_log.trace_id == task_span.trace_id
        assert task_log.span_id == task_span.span_id
        assert any(
            a.key == "service.name" and a.value.string_value == "bellhop-test"
            for request in log_requests
            for resource_logs in request.resource_logs
            for a in resource_logs.resource.attributes
        )
    finally:
        engine.shutdown()
        server.stop(0).wait()

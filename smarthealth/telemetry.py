"""Corrélation locale et export facultatif de traces OpenTelemetry sur loopback."""

from contextlib import contextmanager
from contextvars import ContextVar
import os
import secrets

context = ContextVar("smarthealth_traceparent", default="")
tracer = None
propagation = None


def configure():
    global tracer, propagation
    if os.environ.get("SMARTHEALTH_OTEL") != "1":
        return
    from opentelemetry import trace
    from opentelemetry.trace.propagation.tracecontext import (
        TraceContextTextMapPropagator,
    )
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    provider = TracerProvider(
        resource=Resource.create({"service.name": "smarthealth-local"})
    )
    provider.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(endpoint="http://127.0.0.1:4318/v1/traces", timeout=2)
        )
    )
    trace.set_tracer_provider(provider)
    tracer = trace.get_tracer("smarthealth")
    propagation = TraceContextTextMapPropagator()


@contextmanager
def span(name, parent=""):
    if tracer:
        remote = propagation.extract({"traceparent": parent}) if parent else None
        with tracer.start_as_current_span(
            name, context=remote, record_exception=False, set_status_on_exception=False
        ) as active:
            carrier = {}
            propagation.inject(carrier)
            token = context.set(carrier["traceparent"])
            try:
                yield active
            finally:
                context.reset(token)
    else:
        trace_id = parent.split("-")[1] if parent else secrets.token_hex(16)
        token = context.set(f"00-{trace_id}-{secrets.token_hex(8)}-01")
        try:
            yield None
        finally:
            context.reset(token)

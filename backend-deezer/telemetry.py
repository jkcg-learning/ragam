"""Optional OpenTelemetry for the Deezer process.

Export stays off until ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set on the real
process. The store behind that endpoint is chosen by the operator. Spans
carry the route and the model operation name, not prompts, tokens, or cookies.
"""
from contextlib import contextmanager

from flask import g, request
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

_tracer = None


def install(app, endpoint):
    """Attach one span per request when ``endpoint`` is a non-empty OTLP URL."""
    global _tracer
    endpoint = (endpoint or '').strip()
    if not endpoint:
        return
    provider = TracerProvider(resource=Resource.create({'service.name': 'ragam-deezer'}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint.rstrip('/') + '/v1/traces')))
    trace.set_tracer_provider(provider)
    _tracer = trace.get_tracer('ragam.deezer')

    @app.before_request
    def begin_span():
        g.otel_span = _tracer.start_span(request.endpoint or request.path)
        g.otel_span.set_attribute('http.request.method', request.method)
        g.otel_span.set_attribute('http.route', request.url_rule.rule if request.url_rule else request.path)

    @app.after_request
    def record_status(response):
        span = getattr(g, 'otel_span', None)
        if span is not None:
            span.set_attribute('http.response.status_code', response.status_code)
        return response

    @app.teardown_request
    def finish_span(exc):
        span = getattr(g, 'otel_span', None)
        if span is None:
            return
        if exc is not None:
            span.record_exception(exc)
        span.end()


@contextmanager
def model_span():
    """Span around one chat-completions call. No prompt or credential attributes."""
    if _tracer is None:
        yield
        return
    with _tracer.start_as_current_span('llm.chat') as span:
        span.set_attribute('gen_ai.operation.name', 'chat')
        yield

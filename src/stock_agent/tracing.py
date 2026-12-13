"""OpenTelemetry tracing exported to Langfuse (self-hosted by default) — no-op without keys.

Langfuse ingests OTLP/HTTP at ``{LANGFUSE_HOST}/api/public/otel`` with basic auth
(public key : secret key). Every graph node, tool call and LLM call opens a span; LLM spans carry
``gen_ai.*`` attributes (model, tokens, cost, latency) that Langfuse renders as generations.
"""

from __future__ import annotations

import base64
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace

from stock_agent.config import Settings

_CONFIGURED = False


def init_tracing(settings: Settings, service: str = "stock-agent") -> bool:
    """Install an OTLP exporter when Langfuse keys are set. Returns True if tracing is live."""
    global _CONFIGURED  # noqa: PLW0603 - process-wide tracer provider
    if _CONFIGURED or not settings.tracing_enabled:
        return _CONFIGURED
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # noqa: PLC0415
        OTLPSpanExporter,
    )
    from opentelemetry.sdk.resources import Resource  # noqa: PLC0415
    from opentelemetry.sdk.trace import TracerProvider  # noqa: PLC0415
    from opentelemetry.sdk.trace.export import BatchSpanProcessor  # noqa: PLC0415

    assert settings.langfuse_public_key is not None  # noqa: S101 - guarded by tracing_enabled
    assert settings.langfuse_secret_key is not None  # noqa: S101
    token = base64.b64encode(
        f"{settings.langfuse_public_key.get_secret_value()}:"
        f"{settings.langfuse_secret_key.get_secret_value()}".encode()
    ).decode()
    exporter = OTLPSpanExporter(
        endpoint=settings.langfuse_host.rstrip("/") + "/api/public/otel/v1/traces",
        headers={"Authorization": f"Basic {token}"},
    )
    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    _CONFIGURED = True
    return True


def _clean(value: Any) -> Any:
    if isinstance(value, str | bool | int | float):
        return value
    if isinstance(value, list | tuple) and all(
        isinstance(v, str | bool | int | float) for v in value
    ):
        return list(value)
    return str(value)


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[trace.Span]:
    tracer = trace.get_tracer("stock_agent")
    with tracer.start_as_current_span(name) as sp:
        for k, v in attributes.items():
            if v is not None:
                sp.set_attribute(k, _clean(v))
        yield sp


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None

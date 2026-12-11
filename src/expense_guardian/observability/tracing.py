"""OpenTelemetry distributed tracing setup for agent spans and tool calls."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

try:
  from opentelemetry import trace  # type: ignore[import-untyped]
  from opentelemetry.sdk.resources import Resource  # type: ignore[import-untyped]
  from opentelemetry.sdk.trace import TracerProvider  # type: ignore[import-untyped]
  from opentelemetry.sdk.trace.export import (  # type: ignore[import-untyped]
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
  )

  _OTEL_AVAILABLE = True
except ImportError:
  _OTEL_AVAILABLE = False

_TRACER_INITIALIZED = False


class _FallbackSpan:
  """Minimal no-op span used only if opentelemetry-sdk is not installed."""

  def __init__(self, name: str) -> None:
    self.name = name
    self.attributes: dict[str, Any] = {}

  def set_attribute(self, key: str, value: Any) -> None:
    self.attributes[key] = value


def init_tracing(
  service_name: str = "expense-guardian-agent",
  environment: str = "local",
  enable_console_export: bool = False,
  otlp_endpoint: str | None = None,
) -> None:
  """Initialize OpenTelemetry TracerProvider with console or OTLP exporter."""
  global _TRACER_INITIALIZED
  if _TRACER_INITIALIZED or not _OTEL_AVAILABLE:
    return

  resource = Resource.create(
    {
      "service.name": service_name,
      "deployment.environment": environment,
    }
  )
  provider = TracerProvider(resource=resource)

  if otlp_endpoint:
    try:
      from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (  # type: ignore[import-untyped]
        OTLPSpanExporter,
      )

      provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint))
      )
    except ImportError:
      pass
  elif enable_console_export:
    provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

  trace.set_tracer_provider(provider)
  _TRACER_INITIALIZED = True


def get_current_trace_context() -> dict[str, str]:
  """Return active OpenTelemetry trace_id and span_id for log correlation."""
  if not _OTEL_AVAILABLE:
    return {"trace_id": "0" * 32, "span_id": "0" * 16}

  span = trace.get_current_span()
  ctx = span.get_span_context() if span else None
  if ctx and ctx.is_valid:
    return {
      "trace_id": f"{ctx.trace_id:032x}",
      "span_id": f"{ctx.span_id:016x}",
    }
  return {"trace_id": "0" * 32, "span_id": "0" * 16}


@contextmanager
def start_agent_span(
  span_name: str,
  attributes: dict[str, Any] | None = None,
) -> Iterator[Any]:
  """Context manager linking nested agent and tool spans in OpenTelemetry."""
  if not _OTEL_AVAILABLE:
    span = _FallbackSpan(span_name)
    for k, v in (attributes or {}).items():
      span.set_attribute(k, v)
    yield span
    return

  tracer = trace.get_tracer("expense_guardian")
  with tracer.start_as_current_span(span_name) as span:
    for key, value in (attributes or {}).items():
      span.set_attribute(key, str(value))
    yield span

"""Structured JSON logging with automatic PII redaction and trace correlation."""

from __future__ import annotations

import datetime as dt
import json
import logging
import sys
from typing import Any

from expense_guardian.observability.pii_redactor import PiiRedactor
from expense_guardian.observability.tracing import get_current_trace_context


class StructuredJsonFormatter(logging.Formatter):
  """Formats log records as single-line JSON with PII scrubbing."""

  def __init__(self, redactor: PiiRedactor) -> None:
    super().__init__()
    self._redactor = redactor

  def format(self, record: logging.LogRecord) -> str:
    trace_ctx = get_current_trace_context()
    payload: dict[str, Any] = {
      "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
      "severity": record.levelname,
      "logger": record.name,
      "message": self._redactor.redact_text(record.getMessage()),
      "trace_id": trace_ctx["trace_id"],
      "span_id": trace_ctx["span_id"],
    }
    extra_fields = getattr(record, "structured_fields", None)
    if isinstance(extra_fields, dict):
      payload.update(self._redactor.redact_payload(extra_fields))
    return json.dumps(payload, default=str)


class StructuredJsonLogger:
  """Application logger capturing rich metadata, intent, and outcome events."""

  def __init__(
    self,
    name: str = "expense_guardian",
    level: str = "INFO",
    redactor: PiiRedactor | None = None,
    stream: Any = None,
  ) -> None:
    self._redactor = redactor or PiiRedactor()
    self._logger = logging.getLogger(name)
    self._logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    self._logger.propagate = False
    if not self._logger.handlers:
      handler = logging.StreamHandler(stream or sys.stdout)
      handler.setFormatter(StructuredJsonFormatter(self._redactor))
      self._logger.addHandler(handler)

  def log_event(
    self,
    event_type: str,
    message: str,
    level: str = "INFO",
    **metadata: Any,
  ) -> dict[str, Any]:
    """Emit a structured JSON log event with PII automatically redacted."""
    fields = {"event_type": event_type, **metadata}
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    self._logger.log(
      numeric_level,
      message,
      extra={"structured_fields": fields},
    )
    return self._redactor.redact_payload({"message": message, **fields})

  def log_tool_intent(
    self,
    agent_name: str,
    tool_name: str,
    intended_args: dict[str, Any],
    session_id: str = "",
  ) -> dict[str, Any]:
    """Record the agent's intended tool invocation BEFORE execution."""
    return self.log_event(
      event_type="tool_intent",
      message=f"Agent '{agent_name}' intends to invoke tool '{tool_name}'.",
      agent_name=agent_name,
      tool_name=tool_name,
      intended_args=intended_args,
      session_id=session_id,
    )

  def log_tool_outcome(
    self,
    agent_name: str,
    tool_name: str,
    outcome_status: str,
    latency_ms: float,
    outcome_summary: Any,
    session_id: str = "",
  ) -> dict[str, Any]:
    """Record the actual tool execution outcome AFTER execution."""
    return self.log_event(
      event_type="tool_outcome",
      message=f"Tool '{tool_name}' completed with status '{outcome_status}'.",
      agent_name=agent_name,
      tool_name=tool_name,
      outcome_status=outcome_status,
      latency_ms=round(latency_ms, 2),
      outcome_summary=outcome_summary,
      session_id=session_id,
    )

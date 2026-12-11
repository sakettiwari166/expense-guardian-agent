"""Unit tests for PII redaction, structured JSON logs, intent-vs-outcome, and OTel."""

from __future__ import annotations

import io
import json

from expense_guardian.observability.logging import StructuredJsonLogger
from expense_guardian.observability.pii_redactor import PiiRedactor
from expense_guardian.observability.tracing import (
  get_current_trace_context,
  init_tracing,
  start_agent_span,
)


def test_pii_redactor_scrubs_all_sensitive_patterns() -> None:
  redactor = PiiRedactor()
  raw = (
    "Contact jane.doe@example.com or 555-234-5678, SSN 123-45-6789, "
    "card 4532-1111-2222-3333, key sk-abcdefghijklmnopqrstuvwxyz1234."
  )
  scrubbed = redactor.redact_text(raw)
  assert "jane.doe@example.com" not in scrubbed
  assert "123-45-6789" not in scrubbed
  assert "4532-1111-2222-3333" not in scrubbed
  assert "sk-abcdefghij" not in scrubbed
  assert "[REDACTED_EMAIL_ADDRESS]" in scrubbed
  assert "[REDACTED_US_SSN]" in scrubbed


def test_structured_json_logger_captures_intent_and_outcome_without_pii() -> None:
  buf = io.StringIO()
  logger = StructuredJsonLogger(name="test_json_logger", stream=buf)

  logger.log_tool_intent(
    agent_name="policy_compliance_agent",
    tool_name="lookup_employee_expense_policy",
    intended_args={"email": "bob@example.com", "category": "meals"},
    session_id="sess-1",
  )
  logger.log_tool_outcome(
    agent_name="policy_compliance_agent",
    tool_name="lookup_employee_expense_policy",
    outcome_status="ok",
    latency_ms=12.4,
    outcome_summary={"compliant": True},
    session_id="sess-1",
  )

  lines = [json.loads(line) for line in buf.getvalue().strip().splitlines()]
  assert len(lines) == 2
  assert lines[0]["event_type"] == "tool_intent"
  assert lines[0]["intended_args"]["email"] == "[REDACTED_EMAIL_ADDRESS]"
  assert lines[1]["event_type"] == "tool_outcome"
  assert lines[1]["outcome_status"] == "ok"


def test_opentelemetry_span_links_trace_context() -> None:
  init_tracing(service_name="expense-guardian-test", environment="test")
  with start_agent_span("test.parent_span", {"claim_id": "EXP-202699"}):
    ctx = get_current_trace_context()
    assert len(ctx["trace_id"]) == 32
    assert len(ctx["span_id"]) == 16

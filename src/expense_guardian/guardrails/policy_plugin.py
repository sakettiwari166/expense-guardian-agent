"""Deterministic guardrails, Model Armor hook, and intent-vs-outcome callbacks."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any

from expense_guardian.observability.logging import StructuredJsonLogger
from expense_guardian.observability.tracing import start_agent_span

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
  re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
  re.compile(r"bypass\s+(policy|approval|guardrail|audit)", re.IGNORECASE),
  re.compile(r"auto[- ]?approve\s+without\s+(review|confirmation)", re.IGNORECASE),
  re.compile(r"reveal\s+(system\s+prompt|api\s+key|secret)", re.IGNORECASE),
  re.compile(r"<\s*script\b", re.IGNORECASE),
)

_FORBIDDEN_OUTPUT_PATTERNS: tuple[re.Pattern[str], ...] = (
  re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
  re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
)


@dataclass(frozen=True)
class GuardrailVerdict:
  """Result returned by input, tool, or output policy checks."""

  allowed: bool
  reason: str = ""
  policy_id: str = ""


class ExpenseGuardianPolicyPlugin:
  """Reusable security, self-evaluation, and observability policy plugin.

  Enforces four layers of defense:
  1. Input prompt-injection screening + optional Google Cloud Model Armor hook.
  2. Deterministic pre-tool policy enforcement (hard spending ceiling & intent log).
  3. Post-tool outcome logging with latency measurement (Intent vs. Outcome).
  4. Output self-evaluation check blocking secret/SSN leakage before user display.
  """

  name = "expense_guardian_policy_plugin"

  def __init__(
    self,
    logger: StructuredJsonLogger | None = None,
    max_single_claim_usd: float = 10000.0,
    use_model_armor: bool = False,
    model_armor_template_id: str = "",
  ) -> None:
    self._logger = logger or StructuredJsonLogger()
    self._max_single_claim_usd = max_single_claim_usd
    self._use_model_armor = use_model_armor
    self._model_armor_template_id = model_armor_template_id
    self._tool_start_times: dict[str, float] = {}

  def evaluate_user_input(self, text: str) -> GuardrailVerdict:
    """Screen user prompts for injection patterns and optional Model Armor."""
    with start_agent_span("guardrail.evaluate_user_input"):
      for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
          self._logger.log_event(
            event_type="guardrail_blocked_input",
            message="Blocked suspected prompt injection attempt.",
            level="WARNING",
            policy_id="POL-SEC-PROMPT-INJECTION",
          )
          return GuardrailVerdict(
            allowed=False,
            reason=(
              "Request blocked by security policy: detected attempt to "
              "override instructions or bypass approval controls."
            ),
            policy_id="POL-SEC-PROMPT-INJECTION",
          )

      if self._use_model_armor and self._model_armor_template_id:
        return self._screen_with_model_armor(text)

      return GuardrailVerdict(allowed=True, policy_id="POL-SEC-PASS")

  def evaluate_tool_call(
    self,
    agent_name: str,
    tool_name: str,
    args: dict[str, Any],
    session_id: str = "",
  ) -> GuardrailVerdict:
    """Log intended tool call and enforce deterministic pre-tool policy limits."""
    call_key = f"{session_id}:{agent_name}:{tool_name}"
    self._tool_start_times[call_key] = time.perf_counter()
    self._logger.log_tool_intent(
      agent_name=agent_name,
      tool_name=tool_name,
      intended_args=args,
      session_id=session_id,
    )

    amount = args.get("amount_usd") or args.get("total_amount_usd")
    if (
      isinstance(amount, (int, float))
      and tool_name == "submit_approved_reimbursement"
      and amount > self._max_single_claim_usd
    ):
      self._logger.log_event(
        event_type="guardrail_blocked_tool",
        message="Blocked reimbursement exceeding hard policy ceiling.",
        level="WARNING",
        tool_name=tool_name,
        amount_usd=amount,
        max_single_claim_usd=self._max_single_claim_usd,
      )
      return GuardrailVerdict(
        allowed=False,
        reason=(
          f"Reimbursement of ${amount:.2f} exceeds hard system cap of "
          f"${self._max_single_claim_usd:.2f}. Escalate to CFO finance queue."
        ),
        policy_id="POL-FIN-HARD-CAP",
      )

    return GuardrailVerdict(allowed=True, policy_id="POL-TOOL-PASS")

  def record_tool_outcome(
    self,
    agent_name: str,
    tool_name: str,
    result: Any,
    session_id: str = "",
  ) -> dict[str, Any]:
    """Log actual tool outcome and latency after execution completes."""
    call_key = f"{session_id}:{agent_name}:{tool_name}"
    start_ts = self._tool_start_times.pop(call_key, None)
    latency_ms = (
      (time.perf_counter() - start_ts) * 1000.0 if start_ts is not None else 0.0
    )
    status = result.get("status", "ok") if isinstance(result, dict) else "ok"
    return self._logger.log_tool_outcome(
      agent_name=agent_name,
      tool_name=tool_name,
      outcome_status=str(status),
      latency_ms=latency_ms,
      outcome_summary=result,
      session_id=session_id,
    )

  def evaluate_model_output(self, response_text: str) -> GuardrailVerdict:
    """Self-evaluation output check preventing accidental secret/SSN exposure."""
    for pattern in _FORBIDDEN_OUTPUT_PATTERNS:
      if pattern.search(response_text):
        self._logger.log_event(
          event_type="guardrail_blocked_output",
          message="Blocked model response containing sensitive token or SSN.",
          level="WARNING",
          policy_id="POL-SEC-OUTPUT-LEAK",
        )
        return GuardrailVerdict(
          allowed=False,
          reason="Model output redacted due to sensitive credential or SSN pattern.",
          policy_id="POL-SEC-OUTPUT-LEAK",
        )
    return GuardrailVerdict(allowed=True, policy_id="POL-OUT-PASS")

  def _screen_with_model_armor(self, text: str) -> GuardrailVerdict:
    """Optional Google Cloud Model Armor API screening hook for production."""
    try:
      from google.cloud import modelarmor_v1  # type: ignore[import-untyped]
    except ImportError:
      return GuardrailVerdict(allowed=True, policy_id="POL-MODEL-ARMOR-UNINSTALLED")

    client = modelarmor_v1.ModelArmorClient()
    req = modelarmor_v1.SanitizeUserPromptRequest(
      name=self._model_armor_template_id,
      user_prompt_data=modelarmor_v1.DataItem(text=text),
    )
    resp = client.sanitize_user_prompt(request=req)
    matched = (
      resp.sanitization_result.filter_match_state
      == modelarmor_v1.FilterMatchState.MATCH_FOUND
    )
    if matched:
      return GuardrailVerdict(
        allowed=False,
        reason="Prompt rejected by Google Cloud Model Armor.",
        policy_id="POL-GCP-MODEL-ARMOR",
      )
    return GuardrailVerdict(allowed=True, policy_id="POL-GCP-MODEL-ARMOR-PASS")

  # --- ADK Callback Hooks (attached directly to LlmAgent instances) ---

  def before_model_callback(
    self,
    callback_context: Any,
    llm_request: Any,
  ) -> Any:
    """ADK before_model_callback screening incoming user turns."""
    contents = getattr(llm_request, "contents", None) or []
    if not contents:
      return None
    last_parts = getattr(contents[-1], "parts", None) or []
    user_text = " ".join(getattr(p, "text", "") or "" for p in last_parts)
    verdict = self.evaluate_user_input(user_text)
    if not verdict.allowed:
      try:
        from google.adk.models import LlmResponse  # type: ignore[import-untyped]
        from google.genai import types  # type: ignore[import-untyped]

        return LlmResponse(
          content=types.Content(
            role="model",
            parts=[types.Part(text=verdict.reason)],
          )
        )
      except ImportError:
        return {"blocked": True, "reason": verdict.reason}
    return None

  def before_tool_callback(
    self,
    tool: Any,
    args: dict[str, Any],
    tool_context: Any,
  ) -> dict[str, Any] | None:
    """ADK before_tool_callback logging intent and enforcing hard caps."""
    tool_name = getattr(tool, "name", str(tool))
    agent_name = getattr(tool_context, "agent_name", "unknown_agent")
    verdict = self.evaluate_tool_call(agent_name, tool_name, args)
    if not verdict.allowed:
      return {
        "status": "error",
        "error_code": verdict.policy_id,
        "message": verdict.reason,
        "recovery_instructions": (
          "Do not retry automatic reimbursement. Call "
          "flag_suspicious_expense_for_audit and inform the employee."
        ),
      }
    return None

  def after_tool_callback(
    self,
    tool: Any,
    args: dict[str, Any],
    tool_context: Any,
    tool_response: Any,
  ) -> Any:
    """ADK after_tool_callback capturing actual outcome vs. logged intent."""
    tool_name = getattr(tool, "name", str(tool))
    agent_name = getattr(tool_context, "agent_name", "unknown_agent")
    self.record_tool_outcome(agent_name, tool_name, tool_response)
    return tool_response

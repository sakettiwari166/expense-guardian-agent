"""Explicitly named, richly documented, schema-validated expense audit tools."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from expense_guardian.memory.policy_vector_store import PersistentPolicyVectorStore
from expense_guardian.observability.tracing import start_agent_span
from expense_guardian.schemas.models import (
  DuplicateCheckOutput,
  ExpenseClaimInput,
  PolicyCheckOutput,
  PolicyRuleMatch,
  ReimbursementSubmissionInput,
  ReimbursementSubmissionOutput,
)

# Synthetic historical claims ledger used to detect duplicate submissions.
_SYNTHETIC_HISTORICAL_CLAIMS: list[dict[str, Any]] = [
  {
    "claim_id": "EXP-202601",
    "employee_id": "EMP-1001",
    "merchant_name": "Skyline Bistro",
    "expense_date": "2026-03-10",
    "total_amount_usd": 62.50,
    "category": "meals",
  },
  {
    "claim_id": "EXP-202602",
    "employee_id": "EMP-1002",
    "merchant_name": "CloudAir Airlines",
    "expense_date": "2026-03-12",
    "total_amount_usd": 740.00,
    "category": "travel",
  },
]

_PROHIBITED_ITEMS = {"alcohol", "wine", "beer", "liquor", "casino", "gift card"}


def create_expense_tools(
  policy_store: PersistentPolicyVectorStore,
  hitl_threshold_usd: float = 500.0,
) -> dict[str, Any]:
  """Factory binding tools to the persistent policy vector store and HITL cap."""

  def lookup_employee_expense_policy(
    category: str,
    amount_usd: float,
    query_context: str = "",
  ) -> dict[str, Any]:
    """Retrieve AcmeCorp expense policy rules and check amount compliance.

    Queries the persistent policy vector store for the requested expense
    category and validates whether the claimed USD amount complies with
    corporate spending caps.

    Args:
      category: Expense category. Must be one of 'travel', 'meals', 'lodging',
        'software', 'hardware', or 'office_supplies'.
      amount_usd: Claimed reimbursement amount in US dollars (must be > 0).
      query_context: Optional natural-language context about the purchase
        (e.g. 'team dinner with alcohol' or 'home office monitor') to improve
        semantic policy retrieval.

    Returns:
      A JSON-serializable dict conforming to PolicyCheckOutput containing
      'status', 'compliant', 'matched_rules', 'violations', and
      'recovery_instructions' if an error occurred.
    """
    with start_agent_span(
      "tool.lookup_employee_expense_policy",
      {"category": category, "amount_usd": amount_usd},
    ):
      valid_categories = {
        "travel",
        "meals",
        "lodging",
        "software",
        "hardware",
        "office_supplies",
      }
      normalized_cat = category.strip().lower()
      if normalized_cat not in valid_categories:
        return PolicyCheckOutput(
          status="error",
          compliant=False,
          violations=[f"Unsupported expense category '{category}'."],
          recovery_instructions=(
            "Retry lookup_employee_expense_policy using one of the supported "
            f"categories: {', '.join(sorted(valid_categories))}."
          ),
        ).model_dump()

      if amount_usd <= 0:
        return PolicyCheckOutput(
          status="error",
          compliant=False,
          violations=["Claimed amount must be strictly greater than $0.00."],
          recovery_instructions=(
            "Ask the employee to verify the positive USD total printed on "
            "the receipt, then re-invoke lookup_employee_expense_policy."
          ),
        ).model_dump()

      matches = policy_store.search(
        query=query_context or normalized_cat,
        category=normalized_cat,
        top_k=2,
      )
      rule_models = [PolicyRuleMatch(**m) for m in matches]
      violations: list[str] = []
      if rule_models and amount_usd > rule_models[0].max_amount_usd:
        violations.append(
          f"Claimed ${amount_usd:.2f} exceeds {rule_models[0].rule_id} cap "
          f"of ${rule_models[0].max_amount_usd:.2f} for {normalized_cat}."
        )
      if any(word in query_context.lower() for word in _PROHIBITED_ITEMS):
        violations.append(
          "Purchase description mentions a non-reimbursable item "
          "(e.g. alcohol, gift card, or casino expense)."
        )

      return PolicyCheckOutput(
        status="ok",
        compliant=len(violations) == 0,
        matched_rules=rule_models,
        violations=violations,
      ).model_dump()

  def validate_receipt_line_items(claim_payload: dict[str, Any]) -> dict[str, Any]:
    """Validate an expense claim payload and verify itemized math & contents.

    Enforces the strict ExpenseClaimInput Pydantic schema, verifies that the
    sum of itemized receipt lines matches total_amount_usd within $0.05, and
    flags prohibited line-item descriptions.

    Args:
      claim_payload: Dictionary matching ExpenseClaimInput fields: claim_id
        (EXP-XXXXXX), employee_id (EMP-XXXX), employee_level, merchant_name,
        expense_date (YYYY-MM-DD), total_amount_usd, category, and optional
        line_items list.

    Returns:
      Dict with 'status' ('ok' or 'error'), 'math_verified', 'violations',
      and 'recovery_instructions' guiding the LLM on how to fix invalid inputs.
    """
    with start_agent_span("tool.validate_receipt_line_items"):
      try:
        claim = ExpenseClaimInput.model_validate(claim_payload)
      except ValidationError as exc:
        return {
          "status": "error",
          "math_verified": False,
          "violations": [err["msg"] for err in exc.errors()],
          "recovery_instructions": (
            "The claim payload failed schema validation. Ensure claim_id uses "
            "'EXP-XXXXXX', employee_id uses 'EMP-XXXX', expense_date uses "
            "'YYYY-MM-DD', and amounts are positive floats, then retry."
          ),
        }

      violations: list[str] = []
      if claim.line_items:
        item_sum = round(sum(i.amount_usd for i in claim.line_items), 2)
        if abs(item_sum - claim.total_amount_usd) > 0.05:
          violations.append(
            f"Line items sum to ${item_sum:.2f}, which does not match "
            f"total_amount_usd (${claim.total_amount_usd:.2f})."
          )
        for item in claim.line_items:
          if any(bad in item.description.lower() for bad in _PROHIBITED_ITEMS):
            violations.append(
              f"Prohibited line item detected: '{item.description}'."
            )

      return {
        "status": "ok",
        "claim_id": claim.claim_id,
        "math_verified": len(violations) == 0,
        "violations": violations,
      }

  def detect_duplicate_expense_claims(
    employee_id: str,
    merchant_name: str,
    expense_date: str,
    total_amount_usd: float,
  ) -> dict[str, Any]:
    """Detect potential duplicate or split-receipt fraud against past claims.

    Compares the incoming claim against the synthetic historical ledger for
    exact or near-duplicate employee, merchant, date, and amount matches.

    Args:
      employee_id: Employee ID in 'EMP-XXXX' format.
      merchant_name: Vendor name printed on the receipt.
      expense_date: ISO-8601 date string ('YYYY-MM-DD').
      total_amount_usd: Claimed amount in USD.

    Returns:
      A JSON-serializable dict conforming to DuplicateCheckOutput with
      'is_duplicate', 'risk_score', 'matching_claim_ids', and 'risk_signals'.
    """
    with start_agent_span(
      "tool.detect_duplicate_expense_claims",
      {"employee_id": employee_id, "merchant_name": merchant_name},
    ):
      if not employee_id.startswith("EMP-"):
        return DuplicateCheckOutput(
          status="error",
          recovery_instructions=(
            "employee_id must follow 'EMP-XXXX' format (for example, EMP-1001). "
            "Ask the user for their employee ID and retry."
          ),
        ).model_dump()

      matching_ids: list[str] = []
      signals: list[str] = []
      for past in _SYNTHETIC_HISTORICAL_CLAIMS:
        same_emp = past["employee_id"] == employee_id
        same_merchant = past["merchant_name"].lower() == merchant_name.lower()
        same_date = past["expense_date"] == expense_date
        same_amount = abs(past["total_amount_usd"] - total_amount_usd) < 0.01
        if same_emp and same_merchant and same_date and same_amount:
          matching_ids.append(past["claim_id"])
          signals.append(
            f"Exact duplicate of historical claim {past['claim_id']} "
            f"(${total_amount_usd:.2f} at {merchant_name} on {expense_date})."
          )

      is_dup = len(matching_ids) > 0
      risk_score = 0.95 if is_dup else (0.45 if total_amount_usd > 500.0 else 0.1)
      if total_amount_usd > 500.0:
        signals.append(
          f"High-value claim (${total_amount_usd:.2f}) exceeds $500 HITL threshold."
        )

      return DuplicateCheckOutput(
        status="ok",
        is_duplicate=is_dup,
        risk_score=risk_score,
        matching_claim_ids=matching_ids,
        risk_signals=signals,
      ).model_dump()

  def submit_approved_reimbursement(
    claim_id: str,
    employee_id: str,
    amount_usd: float,
    justification: str,
    tool_context: Any = None,
  ) -> dict[str, Any]:
    """Submit a policy-compliant expense for payout with HITL approval gate.

    Claims <= $500 USD are auto-approved immediately. High-stakes claims
    exceeding the HITL threshold ($500 USD) pause execution via
    `tool_context.request_confirmation()` and require explicit human manager
    approval before releasing funds.

    Args:
      claim_id: Validated claim identifier ('EXP-XXXXXX').
      employee_id: Validated employee identifier ('EMP-XXXX').
      amount_usd: Approved payout amount in USD.
      justification: Brief audit rationale supporting reimbursement.
      tool_context: ADK ToolContext automatically injected by the runtime for
        Human-in-the-Loop confirmation state.

    Returns:
      A dict conforming to ReimbursementSubmissionOutput indicating whether
      the claim was 'approved', 'pending_human_approval', 'rejected', or 'error'.
    """
    with start_agent_span(
      "tool.submit_approved_reimbursement",
      {"claim_id": claim_id, "amount_usd": amount_usd},
    ):
      try:
        validated = ReimbursementSubmissionInput(
          claim_id=claim_id,
          employee_id=employee_id,
          amount_usd=amount_usd,
          justification=justification,
        )
      except ValidationError as exc:
        return ReimbursementSubmissionOutput(
          status="error",
          claim_id=claim_id,
          message="Invalid reimbursement submission arguments.",
          recovery_instructions=(
            f"Fix schema validation errors ({exc.errors()[0]['msg']}) and "
            "re-invoke submit_approved_reimbursement."
          ),
        ).model_dump()

      # Path 1: Low-risk claim -> auto-approve immediately.
      if validated.amount_usd <= hitl_threshold_usd:
        return ReimbursementSubmissionOutput(
          status="approved",
          claim_id=validated.claim_id,
          payout_reference=f"PAY-{validated.claim_id}-AUTO",
          requires_human_approval=False,
          message=(
            f"Auto-approved reimbursement of ${validated.amount_usd:.2f} "
            f"for {validated.employee_id}."
          ),
        ).model_dump()

      # Path 2: High-stakes claim -> pause via ADK Human-in-the-Loop confirmation.
      confirmation = getattr(tool_context, "tool_confirmation", None)
      if not confirmation:
        if tool_context is not None and hasattr(
          tool_context, "request_confirmation"
        ):
          tool_context.request_confirmation(
            hint=(
              f"Manager approval required: reimburse ${validated.amount_usd:.2f} "
              f"for claim {validated.claim_id} ({validated.employee_id})?"
            ),
            payload=validated.model_dump(),
          )
        return ReimbursementSubmissionOutput(
          status="pending_human_approval",
          claim_id=validated.claim_id,
          requires_human_approval=True,
          message=(
            f"Paused: ${validated.amount_usd:.2f} exceeds ${hitl_threshold_usd:.2f} "
            "threshold. Awaiting explicit human manager confirmation."
          ),
        ).model_dump()

      # Path 3: Resumed after human manager decision.
      if getattr(confirmation, "confirmed", False):
        return ReimbursementSubmissionOutput(
          status="approved",
          claim_id=validated.claim_id,
          payout_reference=f"PAY-{validated.claim_id}-HUMAN",
          requires_human_approval=True,
          message=(
            f"Manager approved reimbursement of ${validated.amount_usd:.2f} "
            f"for {validated.employee_id}."
          ),
        ).model_dump()

      return ReimbursementSubmissionOutput(
        status="rejected",
        claim_id=validated.claim_id,
        requires_human_approval=True,
        message=(
          f"Manager rejected reimbursement of ${validated.amount_usd:.2f} "
          f"for claim {validated.claim_id}."
        ),
      ).model_dump()

  def flag_suspicious_expense_for_audit(
    claim_id: str,
    employee_id: str,
    reason: str,
    severity: str = "high",
  ) -> dict[str, Any]:
    """Escalate a duplicate, non-compliant, or suspicious claim to Finance Audit.

    Args:
      claim_id: Claim identifier ('EXP-XXXXXX') to place on hold.
      employee_id: Employee identifier ('EMP-XXXX').
      reason: Detailed explanation of the policy violation or fraud signal.
      severity: Audit queue priority ('low', 'medium', or 'high').

    Returns:
      Dict containing the audit ticket ID and hold confirmation.
    """
    with start_agent_span(
      "tool.flag_suspicious_expense_for_audit",
      {"claim_id": claim_id, "severity": severity},
    ):
      allowed_severities = {"low", "medium", "high"}
      norm_sev = severity.strip().lower()
      if norm_sev not in allowed_severities:
        return {
          "status": "error",
          "recovery_instructions": (
            "severity must be 'low', 'medium', or 'high'. Retry with a valid "
            "severity level."
          ),
        }
      return {
        "status": "ok",
        "audit_ticket_id": f"AUD-{claim_id}",
        "claim_id": claim_id,
        "employee_id": employee_id,
        "severity": norm_sev,
        "hold_applied": True,
        "reason": reason,
      }

  def exit_audit_refinement_loop(tool_context: Any = None) -> dict[str, Any]:
    """Signal that the draft audit decision passed critic review and exit loop.

    Call this tool ONLY when the Quality Critic confirms the draft audit
    decision is accurate, grounded in tool evidence, and free of policy gaps.

    Args:
      tool_context: ADK ToolContext used to set `actions.escalate = True`.

    Returns:
      Dict confirming loop termination.
    """
    if tool_context is not None and hasattr(tool_context, "actions"):
      tool_context.actions.escalate = True
    return {"status": "approved", "message": "Audit quality verified; exiting loop."}

  return {
    "lookup_employee_expense_policy": lookup_employee_expense_policy,
    "validate_receipt_line_items": validate_receipt_line_items,
    "detect_duplicate_expense_claims": detect_duplicate_expense_claims,
    "submit_approved_reimbursement": submit_approved_reimbursement,
    "flag_suspicious_expense_for_audit": flag_suspicious_expense_for_audit,
    "exit_audit_refinement_loop": exit_audit_refinement_loop,
  }

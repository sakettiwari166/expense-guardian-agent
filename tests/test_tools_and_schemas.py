"""Unit tests for tools, Pydantic schemas, guided errors, and HITL pause/resume."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from expense_guardian.memory.policy_vector_store import PersistentPolicyVectorStore
from expense_guardian.tools.expense_tools import create_expense_tools


@dataclass
class _FakeConfirmation:
  confirmed: bool


class _FakeToolContext:
  def __init__(self, confirmed: bool | None = None) -> None:
    self.tool_confirmation = (
      _FakeConfirmation(confirmed=confirmed) if confirmed is not None else None
    )
    self.requested_hints: list[str] = []

  def request_confirmation(self, hint: str, payload: dict[str, Any]) -> None:
    self.requested_hints.append(hint)


def test_policy_lookup_compliant_and_violation(tmp_path: Path) -> None:
  store = PersistentPolicyVectorStore(str(tmp_path / "policies.db"))
  tools = create_expense_tools(store)

  ok = tools["lookup_employee_expense_policy"]("meals", 45.0, "client lunch")
  assert ok["status"] == "ok"
  assert ok["compliant"] is True

  over = tools["lookup_employee_expense_policy"]("meals", 120.0, "steak dinner")
  assert over["status"] == "ok"
  assert over["compliant"] is False
  assert any("exceeds" in v for v in over["violations"])


def test_guided_error_on_invalid_category(tmp_path: Path) -> None:
  store = PersistentPolicyVectorStore(str(tmp_path / "policies.db"))
  tools = create_expense_tools(store)

  err = tools["lookup_employee_expense_policy"]("invalid_cat", 20.0)
  assert err["status"] == "error"
  assert err["recovery_instructions"] is not None
  assert "meals" in err["recovery_instructions"]


def test_receipt_line_item_schema_and_math_validation(tmp_path: Path) -> None:
  store = PersistentPolicyVectorStore(str(tmp_path / "policies.db"))
  tools = create_expense_tools(store)

  bad_schema = tools["validate_receipt_line_items"]({"claim_id": "BAD"})
  assert bad_schema["status"] == "error"
  assert "EXP-XXXXXX" in bad_schema["recovery_instructions"]

  mismatched = tools["validate_receipt_line_items"](
    {
      "claim_id": "EXP-202655",
      "employee_id": "EMP-1009",
      "merchant_name": "Corner Deli",
      "expense_date": "2026-04-10",
      "total_amount_usd": 50.0,
      "category": "meals",
      "line_items": [
        {"description": "Sandwich", "amount_usd": 15.0, "category": "meals"}
      ],
    }
  )
  assert mismatched["status"] == "ok"
  assert mismatched["math_verified"] is False


def test_duplicate_detection_catches_exact_match(tmp_path: Path) -> None:
  store = PersistentPolicyVectorStore(str(tmp_path / "policies.db"))
  tools = create_expense_tools(store)

  res = tools["detect_duplicate_expense_claims"](
    employee_id="EMP-1001",
    merchant_name="Skyline Bistro",
    expense_date="2026-03-10",
    total_amount_usd=62.50,
  )
  assert res["status"] == "ok"
  assert res["is_duplicate"] is True
  assert "EXP-202601" in res["matching_claim_ids"]


def test_reimbursement_hitl_auto_pause_approve_and_reject(tmp_path: Path) -> None:
  store = PersistentPolicyVectorStore(str(tmp_path / "policies.db"))
  tools = create_expense_tools(store, hitl_threshold_usd=500.0)
  submit = tools["submit_approved_reimbursement"]

  # 1. Under threshold -> auto-approved
  auto_res = submit("EXP-202620", "EMP-1003", 120.0, "Compliant meal claim")
  assert auto_res["status"] == "approved"
  assert auto_res["payout_reference"] == "PAY-EXP-202620-AUTO"

  # 2. Over threshold (first pass) -> pauses and invokes request_confirmation
  ctx_pause = _FakeToolContext(confirmed=None)
  pause_res = submit(
    "EXP-202621", "EMP-1003", 750.0, "Conference flight", tool_context=ctx_pause
  )
  assert pause_res["status"] == "pending_human_approval"
  assert len(ctx_pause.requested_hints) == 1

  # 3. Over threshold (human approved)
  ctx_ok = _FakeToolContext(confirmed=True)
  ok_res = submit(
    "EXP-202621", "EMP-1003", 750.0, "Conference flight", tool_context=ctx_ok
  )
  assert ok_res["status"] == "approved"
  assert ok_res["payout_reference"] == "PAY-EXP-202621-HUMAN"

  # 4. Over threshold (human rejected)
  ctx_no = _FakeToolContext(confirmed=False)
  no_res = submit(
    "EXP-202621", "EMP-1003", 750.0, "Conference flight", tool_context=ctx_no
  )
  assert no_res["status"] == "rejected"

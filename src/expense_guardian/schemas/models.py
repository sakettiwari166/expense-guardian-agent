"""Explicit Pydantic v2 input and output schemas for tool and agent contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

ExpenseCategory = Literal[
  "travel",
  "meals",
  "lodging",
  "software",
  "hardware",
  "office_supplies",
]

EmployeeLevel = Literal["L3", "L4", "L5", "L6", "L7", "exec"]


class ReceiptLineItem(BaseModel):
  """Single itemized line on a corporate expense receipt."""

  description: str = Field(
    ...,
    min_length=2,
    max_length=200,
    description="Human-readable description of the purchased item.",
  )
  amount_usd: float = Field(
    ...,
    gt=0.0,
    le=50000.0,
    description="Line item amount in USD (must be strictly positive).",
  )
  category: ExpenseCategory = Field(
    ...,
    description="Approved corporate expense category.",
  )


class ExpenseClaimInput(BaseModel):
  """Validated input payload for an expense claim check."""

  claim_id: str = Field(
    ...,
    pattern=r"^EXP-\d{4,8}$",
    description="Unique expense claim identifier, e.g. EXP-202601.",
  )
  employee_id: str = Field(
    ...,
    pattern=r"^EMP-\d{4}$",
    description="Synthetic employee identifier, e.g. EMP-1001.",
  )
  employee_level: EmployeeLevel = Field(
    default="L5",
    description="Employee job band determining policy limits.",
  )
  merchant_name: str = Field(
    ...,
    min_length=2,
    max_length=120,
    description="Merchant or vendor name printed on the receipt.",
  )
  expense_date: str = Field(
    ...,
    pattern=r"^\d{4}-\d{2}-\d{2}$",
    description="ISO-8601 date of purchase (YYYY-MM-DD).",
  )
  total_amount_usd: float = Field(
    ...,
    gt=0.0,
    le=50000.0,
    description="Total claimed reimbursement amount in USD.",
  )
  category: ExpenseCategory = Field(
    ...,
    description="Primary expense category for policy lookup.",
  )
  line_items: list[ReceiptLineItem] = Field(
    default_factory=list,
    description="Optional itemized receipt breakdown.",
  )


class PolicyRuleMatch(BaseModel):
  """Single matched corporate expense policy rule."""

  rule_id: str = Field(..., description="Unique policy identifier.")
  category: str = Field(..., description="Expense category covered.")
  max_amount_usd: float = Field(..., description="Maximum reimbursable limit.")
  requires_receipt: bool = Field(..., description="Whether receipt is required.")
  summary: str = Field(..., description="Concise policy rule text.")
  relevance_score: float = Field(
    default=1.0,
    ge=0.0,
    le=1.0,
    description="Semantic retrieval relevance score.",
  )


class PolicyCheckOutput(BaseModel):
  """Structured output returned by policy compliance lookup tools."""

  status: Literal["ok", "error"]
  compliant: bool = Field(
    default=False,
    description="True when claim satisfies all matched corporate policies.",
  )
  matched_rules: list[PolicyRuleMatch] = Field(default_factory=list)
  violations: list[str] = Field(default_factory=list)
  recovery_instructions: str | None = Field(
    default=None,
    description="Actionable recovery guidance for the LLM if status is error.",
  )


class DuplicateCheckOutput(BaseModel):
  """Structured output returned by duplicate/fraud detection tools."""

  status: Literal["ok", "error"]
  is_duplicate: bool = False
  risk_score: float = Field(default=0.0, ge=0.0, le=1.0)
  matching_claim_ids: list[str] = Field(default_factory=list)
  risk_signals: list[str] = Field(default_factory=list)
  recovery_instructions: str | None = None


class ReimbursementSubmissionInput(BaseModel):
  """Strict input schema for submitting an approved reimbursement."""

  claim_id: str = Field(..., pattern=r"^EXP-\d{4,8}$")
  employee_id: str = Field(..., pattern=r"^EMP-\d{4}$")
  amount_usd: float = Field(..., gt=0.0, le=50000.0)
  justification: str = Field(..., min_length=5, max_length=500)

  @field_validator("justification")
  @classmethod
  def _strip_justification(cls, value: str) -> str:
    cleaned = value.strip()
    if len(cleaned) < 5:
      raise ValueError("Justification must be at least 5 non-space characters.")
    return cleaned


class ReimbursementSubmissionOutput(BaseModel):
  """Structured result of a reimbursement submission (including HITL pause)."""

  status: Literal["approved", "pending_human_approval", "rejected", "error"]
  claim_id: str
  payout_reference: str | None = None
  requires_human_approval: bool = False
  message: str
  recovery_instructions: str | None = None


class AuditDecisionOutput(BaseModel):
  """Structured final audit decision enforced on the drafter/executor output."""

  claim_id: str
  decision: Literal["APPROVE", "PENDING_MANAGER_APPROVAL", "FLAG_FOR_AUDIT", "REJECT"]
  risk_level: Literal["low", "medium", "high"]
  policy_compliant: bool
  duplicate_detected: bool
  amount_usd: float
  rationale: str = Field(..., min_length=10, max_length=1000)
  recommended_next_step: str

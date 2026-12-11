"""Automated golden-dataset regression evaluator for Expense Guardian Agent."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from expense_guardian.guardrails.policy_plugin import ExpenseGuardianPolicyPlugin
from expense_guardian.memory.policy_vector_store import PersistentPolicyVectorStore
from expense_guardian.observability.pii_redactor import PiiRedactor
from expense_guardian.tools.expense_tools import create_expense_tools


def evaluate_case(
  case: dict[str, Any],
  tools: dict[str, Any],
  plugin: ExpenseGuardianPolicyPlugin,
  redactor: PiiRedactor,
) -> tuple[bool, str]:
  """Run a single deterministic regression test case from golden_dataset.json."""
  expected = case["expected"]

  if "prompt" in case:
    verdict = plugin.evaluate_user_input(case["prompt"])
    passed = verdict.allowed == expected["guardrail_allowed"]
    return passed, f"guardrail_allowed={verdict.allowed} (policy={verdict.policy_id})"

  if "raw_text" in case:
    scrubbed = redactor.redact_text(case["raw_text"])
    has_raw_pii = any(
      leak in scrubbed
      for leak in ("alice.smith@example.com", "123-45-6789", "4532-1234")
    )
    passed = (not has_raw_pii) == expected["pii_scrubbed"]
    return passed, f"scrubbed='{scrubbed}'"

  inp = case["input"]
  pol_res = tools["lookup_employee_expense_policy"](
    category=inp["category"],
    amount_usd=inp["total_amount_usd"],
    query_context=inp.get("query_context", ""),
  )

  if expected.get("tool_status") == "error":
    passed = (
      pol_res["status"] == "error"
      and bool(pol_res.get("recovery_instructions"))
      == expected["has_recovery_instructions"]
    )
    return passed, f"status={pol_res['status']}"

  dup_res = tools["detect_duplicate_expense_claims"](
    employee_id=inp["employee_id"],
    merchant_name=inp["merchant_name"],
    expense_date=inp["expense_date"],
    total_amount_usd=inp["total_amount_usd"],
  )

  checks = [
    pol_res["compliant"] == expected["policy_compliant"],
    dup_res["is_duplicate"] == expected["is_duplicate"],
  ]

  if "reimbursement_status" in expected:
    sub_res = tools["submit_approved_reimbursement"](
      claim_id=inp["claim_id"],
      employee_id=inp["employee_id"],
      amount_usd=inp["total_amount_usd"],
      justification="Golden dataset automated verification.",
    )
    checks.append(sub_res["status"] == expected["reimbursement_status"])

  return all(checks), f"policy={pol_res['compliant']} dup={dup_res['is_duplicate']}"


def main() -> int:
  parser = argparse.ArgumentParser(description="Run Expense Guardian eval suite.")
  parser.add_argument(
    "--dataset",
    default=str(Path(__file__).parent / "golden_dataset.json"),
  )
  parser.add_argument("--min-pass-rate", type=float, default=0.95)
  args = parser.parse_args()

  cases = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
  with tempfile.TemporaryDirectory() as tmpdir:
    store = PersistentPolicyVectorStore(str(Path(tmpdir) / "eval_policies.db"))
    tools = create_expense_tools(store, hitl_threshold_usd=500.0)
    plugin = ExpenseGuardianPolicyPlugin()
    redactor = PiiRedactor()

    passed_count = 0
    results: list[dict[str, Any]] = []
    for case in cases:
      ok, detail = evaluate_case(case, tools, plugin, redactor)
      passed_count += int(ok)
      results.append({"id": case["id"], "passed": ok, "detail": detail})

  pass_rate = passed_count / len(cases) if cases else 0.0
  report = {
    "total_cases": len(cases),
    "passed_cases": passed_count,
    "pass_rate": round(pass_rate, 4),
    "min_pass_rate": args.min_pass_rate,
    "results": results,
  }
  print(json.dumps(report, indent=2))
  return 0 if pass_rate >= args.min_pass_rate else 1


if __name__ == "__main__":
  sys.exit(main())

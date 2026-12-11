# AGENTS.md — Engineering Rules for Expense Guardian Agent

## Scope & Safety
- This repository is a strictly synthetic/toy example ("AcmeCorp"). Never add real customer data, proprietary URLs, or hardcoded API keys.
- All secrets must be retrieved through `src/expense_guardian/config/secrets.py` (Secret Manager in prod, env vars locally).

## Architecture & Conventions
- All tool functions live in `src/expense_guardian/tools/` and must validate inputs/outputs with Pydantic v2 schemas from `src/expense_guardian/schemas/models.py`.
- Every tool must return structured guided recovery instructions on error instead of raising unhandled exceptions.
- Never use `print()` in application code; use `StructuredJsonLogger` from `src/expense_guardian/observability/logging.py` so PII redaction and OTel trace correlation are always enforced.
- High-stakes reimbursement actions (> $500 USD) must enforce Human-in-the-Loop confirmation via `tool_context.request_confirmation()`.

## Verification
- Run `pytest` and `python3 evals/run_evals.py` after every change.
- Run `ruff check src tests evals` before committing.

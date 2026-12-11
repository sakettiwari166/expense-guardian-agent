# Expense Guardian Agent (AI in 5 Days Assessment Project)

> **Synthetic Example Notice:** This repository is a strictly synthetic/toy project built for the *AI in 5 Days* Agent Assessment ("AcmeCorp" corporate expense policies and synthetic employee IDs). It contains zero real customer data, internal code, or hardcoded credentials.

## Problem & Solution

Manual corporate expense auditing is slow, inconsistent, and vulnerable to duplicate receipts or out-of-policy claims. **Expense Guardian Agent** is a multi-agent Google ADK system that automates end-to-end expense intake, policy verification, duplicate fraud screening, iterative quality review, and Human-in-the-Loop (HITL) reimbursement execution.

## Multi-Agent Architecture

```text
User Expense Claim
       │
       ▼
[ExpenseGuardianPolicyPlugin: Prompt Injection + Model Armor Check]
       │
       ▼
SequentialAgent: expense_audit_pipeline
  ├── 1. ParallelAgent: parallel_intake_checks (Gemini Flash)
  │        ├── policy_compliance_agent ──► PersistentPolicyVectorStore
  │        └── fraud_duplicate_agent   ──► Duplicate Claims Ledger
  │
  ├── 2. LoopAgent: audit_refinement_loop (max_iterations=3)
  │        ├── audit_decision_drafter (Gemini Pro)
  │        └── quality_critic_agent   (Gemini Flash -> exit_audit_refinement_loop)
  │
  └── 3. reimbursement_executor_agent (Gemini Flash)
           ├── <= $500 USD -> Auto-Approve Payout
           ├── >  $500 USD -> Pause via ADK tool_context.request_confirmation()
           └── Violation/Duplicate -> flag_suspicious_expense_for_audit
       │
       ▼
[after_agent_callback -> AsyncMemoryBank (PII-scrubbed background consolidation)]
```

## AgentOps Code Review Matrix (95-Point Evidence Map)

| Category | Criterion | Implementation Evidence |
| --- | --- | --- |
| **1. Tool & Interface Design** | Comprehensive Tool Docstrings | `src/expense_guardian/tools/expense_tools.py` |
| | Descriptive Naming | `lookup_employee_expense_policy`, `validate_receipt_line_items`, `detect_duplicate_expense_claims`, `submit_approved_reimbursement`, `flag_suspicious_expense_for_audit` |
| | Explicit JSON Schemas | Pydantic v2 models in `src/expense_guardian/schemas/models.py` |
| | Guided Error Handling | Structured `status="error"` + `recovery_instructions` in `src/expense_guardian/tools/expense_tools.py` |
| **2. Context & Memory** | Robust System Instructions | Role constitutions & rules in `src/expense_guardian/prompts/constitutions.py` |
| | History Compaction | ADK `EventsCompactionConfig` + `HistoryCompactor` in `src/expense_guardian/memory/session_store.py` |
| | Persistent Session State | `DatabaseSessionService` (SQLite/Postgres) + `PersistentPolicyVectorStore` in `src/expense_guardian/memory/` |
| | Async Memory Operations | Non-blocking `asyncio.create_task` consolidation in `src/expense_guardian/memory/async_memory_bank.py` |
| **3. Orchestration & Logic** | Multi-Agent Patterns | Composed `SequentialAgent(ParallelAgent + LoopAgent + Executor)` in `src/expense_guardian/orchestration/pipeline.py` |
| | Strategic Model Routing | `ModelRouter` (Gemini Flash vs. Gemini Pro) in `src/expense_guardian/orchestration/model_router.py` |
| | Guardrails & Policy Plugins | `ExpenseGuardianPolicyPlugin` + Model Armor hook in `src/expense_guardian/guardrails/policy_plugin.py` |
| | Human-in-the-Loop Hooks | `ResumabilityConfig(is_resumable=True)` + `tool_context.request_confirmation()` in `expense_tools.py` & `app.py` |
| **4. Observability & Tracing** | Structured JSON Logging | `StructuredJsonLogger` in `src/expense_guardian/observability/logging.py` |
| | Intent vs. Outcome Capture | `before_tool_callback` (`tool_intent`) & `after_tool_callback` (`tool_outcome`) in `policy_plugin.py` & `logging.py` |
| | Distributed Tracing | OpenTelemetry `TracerProvider` & `start_agent_span()` in `src/expense_guardian/observability/tracing.py` |
| | PII Redaction | `PiiRedactor` (regex + Google Cloud DLP hook) in `src/expense_guardian/observability/pii_redactor.py` |
| **5. Infrastructure & CI/CD** | Automated Evaluation Suites | `evals/golden_dataset.json`, `evals/expense_guardian.evalset.json`, `evals/run_evals.py`, `tests/` |
| | Infrastructure as Code | `infra/terraform/` (`main.tf`, `variables.tf`, `outputs.tf`), `Dockerfile`, `agents-cli-manifest.yaml`, `.github/workflows/ci.yml` |
| | Secure Secret Management | `SecretProvider` (Google Cloud Secret Manager + env fallback) in `src/expense_guardian/config/secrets.py` |

## Quickstart

```bash
# 1. Create virtual environment & install dependencies
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# 2. Configure local environment (never commit .env)
cp .env.example .env
# Edit .env and set GOOGLE_API_KEY=<your-gemini-api-key>

# 3. Run unit & integration tests
PYTHONPATH=src pytest -v

# 4. Run automated golden-dataset evaluation suite
PYTHONPATH=src python3 evals/run_evals.py --min-pass-rate 1.0

# 5. Run synthetic end-to-end demo workflow
PYTHONPATH=src python3 -m expense_guardian.app
```

## Production Deployment (Terraform / Agents CLI)

```bash
# Provision GCP APIs, least-privilege SA, Secret Manager, Artifact Registry, and Cloud Run
cd infra/terraform
terraform init
terraform plan -var="project_id=<YOUR_GCP_PROJECT_ID>"

# Or deploy to Vertex AI Agent Runtime via Google Agents CLI
# agents-cli deploy --manifest agents-cli-manifest.yaml
```

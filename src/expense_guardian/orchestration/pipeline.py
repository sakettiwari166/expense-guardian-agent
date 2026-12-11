"""ADK multi-agent pipeline: Sequential(Parallel + Loop + HITL Executor)."""

from __future__ import annotations

from typing import Any

from expense_guardian.config.settings import Settings
from expense_guardian.guardrails.policy_plugin import ExpenseGuardianPolicyPlugin
from expense_guardian.memory.async_memory_bank import AsyncMemoryBank
from expense_guardian.memory.policy_vector_store import PersistentPolicyVectorStore
from expense_guardian.memory.session_store import build_events_compaction_config
from expense_guardian.observability.logging import StructuredJsonLogger
from expense_guardian.orchestration.model_router import ModelRouter
from expense_guardian.prompts.constitutions import (
  AUDIT_DRAFTER_CONSTITUTION,
  EXECUTOR_COORDINATOR_CONSTITUTION,
  FRAUD_DUPLICATE_CONSTITUTION,
  POLICY_COMPLIANCE_CONSTITUTION,
  QUALITY_CRITIC_CONSTITUTION,
)
from expense_guardian.tools.expense_tools import create_expense_tools


def build_expense_guardian_app(
  settings: Settings | None = None,
  policy_store: PersistentPolicyVectorStore | None = None,
  memory_bank: AsyncMemoryBank | None = None,
  policy_plugin: ExpenseGuardianPolicyPlugin | None = None,
  logger: StructuredJsonLogger | None = None,
) -> Any:
  """Construct the full resumable ADK App with multi-agent workflow & compaction.

  Architecture:
    SequentialAgent (expense_audit_pipeline)
      1. ParallelAgent (parallel_intake_checks)
           - policy_compliance_agent (Gemini Flash) -> output_key='policy_report'
           - fraud_duplicate_agent   (Gemini Flash) -> output_key='fraud_report'
      2. LoopAgent (audit_refinement_loop, max_iterations=3)
           - audit_decision_drafter  (Gemini Pro)   -> output_key='draft_audit_decision'
           - quality_critic_agent    (Gemini Flash) -> output_key='critic_feedback'
      3. reimbursement_executor_agent (Gemini Flash) -> HITL confirmation > $500
  """
  from google.adk.agents import (  # type: ignore[import-untyped]
    LlmAgent,
    LoopAgent,
    ParallelAgent,
    SequentialAgent,
  )
  from google.adk.apps.app import App, ResumabilityConfig  # type: ignore[import-untyped]
  from google.genai import types  # type: ignore[import-untyped]

  cfg = settings or Settings.from_env()
  log = logger or StructuredJsonLogger(level=cfg.log_level)
  store = policy_store or PersistentPolicyVectorStore(cfg.policy_vector_db_path)
  mem_bank = memory_bank or AsyncMemoryBank(cfg.memory_db_path, logger=log)
  plugin = policy_plugin or ExpenseGuardianPolicyPlugin(
    logger=log,
    use_model_armor=cfg.use_model_armor,
    model_armor_template_id=cfg.model_armor_template_id,
  )
  router = ModelRouter(cfg)
  tools = create_expense_tools(store, hitl_threshold_usd=cfg.hitl_approval_threshold_usd)

  retry_cfg = types.GenerateContentConfig(
    http_options=types.HttpOptions(
      retry_options=types.HttpRetryOptions(attempts=5, initial_delay=1.0)
    )
  )

  def _after_executor_callback(callback_context: Any) -> None:
    """Schedule non-blocking async memory consolidation after audit finishes."""
    state = getattr(callback_context, "state", {}) or {}
    decision_summary = str(state.get("draft_audit_decision", ""))
    if decision_summary:
      user_id = str(getattr(callback_context, "user_id", "default_user"))
      session_id = str(getattr(callback_context, "session_id", "default_session"))
      mem_bank.schedule_consolidation(
        user_id=user_id,
        session_id=session_id,
        raw_summary=decision_summary,
        memory_type="audit_decision",
      )

  policy_compliance_agent = LlmAgent(
    name="policy_compliance_agent",
    model=router.select_model("fast_intake"),
    instruction=POLICY_COMPLIANCE_CONSTITUTION,
    tools=[
      tools["lookup_employee_expense_policy"],
      tools["validate_receipt_line_items"],
    ],
    output_key="policy_report",
    generate_content_config=retry_cfg,
    before_model_callback=plugin.before_model_callback,
    before_tool_callback=plugin.before_tool_callback,
    after_tool_callback=plugin.after_tool_callback,
  )

  fraud_duplicate_agent = LlmAgent(
    name="fraud_duplicate_agent",
    model=router.select_model("fast_intake"),
    instruction=FRAUD_DUPLICATE_CONSTITUTION,
    tools=[tools["detect_duplicate_expense_claims"]],
    output_key="fraud_report",
    generate_content_config=retry_cfg,
    before_tool_callback=plugin.before_tool_callback,
    after_tool_callback=plugin.after_tool_callback,
  )

  parallel_intake = ParallelAgent(
    name="parallel_intake_checks",
    sub_agents=[policy_compliance_agent, fraud_duplicate_agent],
  )

  audit_drafter_agent = LlmAgent(
    name="audit_decision_drafter",
    model=router.select_model("complex_synthesis"),
    instruction=AUDIT_DRAFTER_CONSTITUTION,
    output_key="draft_audit_decision",
    generate_content_config=retry_cfg,
  )

  quality_critic_agent = LlmAgent(
    name="quality_critic_agent",
    model=router.select_model("critic"),
    instruction=QUALITY_CRITIC_CONSTITUTION,
    tools=[tools["exit_audit_refinement_loop"]],
    output_key="critic_feedback",
    generate_content_config=retry_cfg,
    before_tool_callback=plugin.before_tool_callback,
    after_tool_callback=plugin.after_tool_callback,
  )

  refinement_loop = LoopAgent(
    name="audit_refinement_loop",
    sub_agents=[audit_drafter_agent, quality_critic_agent],
    max_iterations=3,
  )

  executor_agent = LlmAgent(
    name="reimbursement_executor_agent",
    model=router.select_model("execution"),
    instruction=EXECUTOR_COORDINATOR_CONSTITUTION,
    tools=[
      tools["submit_approved_reimbursement"],
      tools["flag_suspicious_expense_for_audit"],
    ],
    generate_content_config=retry_cfg,
    before_tool_callback=plugin.before_tool_callback,
    after_tool_callback=plugin.after_tool_callback,
    after_agent_callback=_after_executor_callback,
  )

  root_pipeline = SequentialAgent(
    name="expense_audit_pipeline",
    sub_agents=[parallel_intake, refinement_loop, executor_agent],
  )

  compaction_cfg = build_events_compaction_config(cfg)
  return App(
    name="expense_guardian",
    root_agent=root_pipeline,
    resumability_config=ResumabilityConfig(is_resumable=True),
    events_compaction_config=compaction_cfg,
  )

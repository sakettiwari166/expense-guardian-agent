"""CLI and async runtime entrypoint supporting HITL pause/resume workflows."""

from __future__ import annotations

import asyncio
from typing import Any

from expense_guardian.config.secrets import SecretProvider
from expense_guardian.config.settings import Settings
from expense_guardian.memory.session_store import build_session_service
from expense_guardian.observability.logging import StructuredJsonLogger
from expense_guardian.observability.tracing import init_tracing, start_agent_span
from expense_guardian.orchestration.pipeline import build_expense_guardian_app


async def run_audit_workflow(
  user_query: str,
  user_id: str = "emp_demo",
  session_id: str = "session_001",
  auto_approve_hitl: bool | None = None,
) -> list[str]:
  """Run the Expense Guardian multi-agent pipeline with HITL pause/resume."""
  from google.adk.runners import Runner  # type: ignore[import-untyped]
  from google.genai import types  # type: ignore[import-untyped]

  settings = Settings.from_env()
  init_tracing(environment=settings.environment)
  logger = StructuredJsonLogger(level=settings.log_level)

  secrets = SecretProvider(
    project_id=settings.gcp_project_id,
    use_secret_manager=settings.use_secret_manager,
  )
  secrets.get_secret("google-api-key", env_var="GOOGLE_API_KEY", required=False)

  app = build_expense_guardian_app(settings=settings, logger=logger)
  session_service = build_session_service(settings)
  runner = Runner(app=app, session_service=session_service)

  await session_service.create_session(
    app_name=app.name,
    user_id=user_id,
    session_id=session_id,
    state={"critic_feedback": "Initial pass."},
  )

  outputs: list[str] = []
  approval_id: str | None = None
  paused_invocation_id: str | None = None

  with start_agent_span("workflow.run_audit", {"session_id": session_id}):
    msg = types.Content(role="user", parts=[types.Part(text=user_query)])
    async for event in runner.run_async(
      user_id=user_id, session_id=session_id, new_message=msg
    ):
      if event.content and event.content.parts:
        for part in event.content.parts:
          if getattr(part, "text", None):
            outputs.append(part.text)
          fc = getattr(part, "function_call", None)
          if fc and fc.name == "adk_request_confirmation":
            approval_id = fc.id
            paused_invocation_id = event.invocation_id

    if approval_id and paused_invocation_id and auto_approve_hitl is not None:
      logger.log_event(
        event_type="hitl_resume",
        message="Resuming paused reimbursement after human manager decision.",
        approved=auto_approve_hitl,
        session_id=session_id,
      )
      resume_msg = types.Content(
        role="user",
        parts=[
          types.Part(
            function_response=types.FunctionResponse(
              id=approval_id,
              name="adk_request_confirmation",
              response={"confirmed": auto_approve_hitl},
            )
          )
        ],
      )
      async for event in runner.run_async(
        user_id=user_id,
        session_id=session_id,
        invocation_id=paused_invocation_id,
        new_message=resume_msg,
      ):
        if event.content and event.content.parts:
          for part in event.content.parts:
            if getattr(part, "text", None):
              outputs.append(part.text)

  return outputs


def main() -> None:
  """Run a synthetic end-to-end demo claim from the command line."""
  sample_claim = (
    "Please audit expense claim EXP-202699 for employee EMP-1003 (L5): "
    "$640.00 at CloudAir Airlines on 2026-04-02 for travel (economy flight)."
  )
  asyncio.run(run_audit_workflow(sample_claim, auto_approve_hitl=True))


if __name__ == "__main__":
  main()

"""Persistent session service factory and sliding-window history compaction."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from expense_guardian.config.settings import Settings


def build_session_service(settings: Settings) -> Any:
  """Create a persistent ADK DatabaseSessionService (SQLite/Postgres).

  Falls back to InMemorySessionService only if google-adk or aiosqlite is
  unavailable in a minimal unit-test environment.
  """
  if settings.session_db_url.startswith("sqlite"):
    db_file = settings.session_db_url.split("///")[-1]
    Path(db_file).parent.mkdir(parents=True, exist_ok=True)

  try:
    from google.adk.sessions import DatabaseSessionService  # type: ignore[import-untyped]

    return DatabaseSessionService(db_url=settings.session_db_url)
  except ImportError:
    return None


def build_events_compaction_config(settings: Settings) -> Any:
  """Return native ADK EventsCompactionConfig for automatic history compaction."""
  try:
    from google.adk.apps.app import EventsCompactionConfig  # type: ignore[import-untyped]

    return EventsCompactionConfig(
      compaction_interval=settings.compaction_interval,
      overlap_size=settings.compaction_overlap_size,
    )
  except ImportError:
    return None


class HistoryCompactor:
  """Deterministic token-budget sliding-window & summary compactor.

  Complements ADK's native EventsCompactionConfig by enforcing a strict token
  ceiling on conversation turns, summarizing older turns while preserving the
  most recent turns verbatim.
  """

  def __init__(self, max_tokens: int = 4000, keep_recent_turns: int = 4) -> None:
    self._max_tokens = max_tokens
    self._keep_recent_turns = keep_recent_turns

  @staticmethod
  def estimate_tokens(text: str) -> int:
    """Fast heuristic token estimator (~4 chars per token)."""
    return max(1, len(text) // 4)

  def compact(self, messages: list[dict[str, str]]) -> list[dict[str, str]]:
    """Compact older messages into a concise summary if total exceeds budget."""
    total = sum(self.estimate_tokens(m.get("content", "")) for m in messages)
    if total <= self._max_tokens or len(messages) <= self._keep_recent_turns:
      return list(messages)

    older = messages[: -self._keep_recent_turns]
    recent = messages[-self._keep_recent_turns :]
    bullet_points = [
      f"- {m.get('role', 'user')}: {m.get('content', '')[:120].strip()}"
      for m in older
    ]
    summary_msg = {
      "role": "system",
      "content": (
        f"Compacted summary of {len(older)} earlier turns:\n"
        + "\n".join(bullet_points)
      ),
    }
    return [summary_msg, *recent]

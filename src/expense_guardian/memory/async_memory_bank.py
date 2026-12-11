"""Non-blocking asynchronous memory consolidation backed by SQLite."""

from __future__ import annotations

import asyncio
import datetime as dt
import sqlite3
from pathlib import Path
from typing import Any

from expense_guardian.observability.logging import StructuredJsonLogger
from expense_guardian.observability.pii_redactor import PiiRedactor


class AsyncMemoryBank:
  """Persists distilled audit memories asynchronously without blocking UI turns.

  All memory content passes through PiiRedactor BEFORE storage so sensitive
  emails, SSNs, card numbers, or API keys are never persisted.
  """

  def __init__(
    self,
    db_path: str = "./data/memory_bank.db",
    redactor: PiiRedactor | None = None,
    logger: StructuredJsonLogger | None = None,
  ) -> None:
    self._db_path = db_path
    self._redactor = redactor or PiiRedactor()
    self._logger = logger or StructuredJsonLogger()
    self._pending_tasks: set[asyncio.Task[Any]] = set()
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    self._init_db()

  def _init_db(self) -> None:
    with sqlite3.connect(self._db_path) as conn:
      conn.execute(
        """
        CREATE TABLE IF NOT EXISTS memories (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          user_id TEXT NOT NULL,
          session_id TEXT NOT NULL,
          memory_type TEXT NOT NULL,
          content TEXT NOT NULL,
          created_at TEXT NOT NULL
        )
        """
      )

  def _write_memory_sync(
    self,
    user_id: str,
    session_id: str,
    memory_type: str,
    scrubbed_content: str,
  ) -> None:
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    with sqlite3.connect(self._db_path) as conn:
      conn.execute(
        """
        INSERT INTO memories (user_id, session_id, memory_type, content, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (user_id, session_id, memory_type, scrubbed_content, now),
      )

  async def consolidate_memory(
    self,
    user_id: str,
    session_id: str,
    raw_summary: str,
    memory_type: str = "audit_episodic",
  ) -> str:
    """Scrub PII and persist consolidated memory on a background worker thread."""
    scrubbed = self._redactor.redact_text(raw_summary)
    await asyncio.to_thread(
      self._write_memory_sync, user_id, session_id, memory_type, scrubbed
    )
    self._logger.log_event(
      event_type="async_memory_consolidated",
      message="Consolidated scrubbed memory into persistent Memory Bank.",
      user_id=user_id,
      session_id=session_id,
      memory_type=memory_type,
    )
    return scrubbed

  def schedule_consolidation(
    self,
    user_id: str,
    session_id: str,
    raw_summary: str,
    memory_type: str = "audit_episodic",
  ) -> asyncio.Task[str]:
    """Fire-and-forget async background task so memory writes never block UX."""
    task = asyncio.create_task(
      self.consolidate_memory(user_id, session_id, raw_summary, memory_type)
    )
    self._pending_tasks.add(task)
    task.add_done_callback(self._pending_tasks.discard)
    return task

  async def flush(self) -> None:
    """Await all in-flight background memory consolidation tasks."""
    if self._pending_tasks:
      await asyncio.gather(*list(self._pending_tasks))

  def retrieve_memories(self, user_id: str, limit: int = 5) -> list[dict[str, str]]:
    """Retrieve the most recent consolidated memories for a user."""
    with sqlite3.connect(self._db_path) as conn:
      rows = conn.execute(
        """
        SELECT memory_type, content, created_at
        FROM memories
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (user_id, limit),
      ).fetchall()
    return [
      {"memory_type": r[0], "content": r[1], "created_at": r[2]} for r in rows
    ]

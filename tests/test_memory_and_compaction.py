"""Unit tests for persistent vector store, history compaction, and async memory."""

from __future__ import annotations

import asyncio
from pathlib import Path

from expense_guardian.memory.async_memory_bank import AsyncMemoryBank
from expense_guardian.memory.policy_vector_store import PersistentPolicyVectorStore
from expense_guardian.memory.session_store import HistoryCompactor


def test_persistent_policy_vector_store_persists_and_retrieves(
  tmp_path: Path,
) -> None:
  db_path = str(tmp_path / "vectors.db")
  store_1 = PersistentPolicyVectorStore(db_path)
  matches = store_1.search("economy airfare flight", category="travel", top_k=2)
  assert len(matches) == 1
  assert matches[0]["rule_id"] == "POL-TRAVEL-02"

  # Re-opening verifies SQLite persistence across restarts.
  store_2 = PersistentPolicyVectorStore(db_path)
  matches_2 = store_2.search("hotel room folio", category="lodging", top_k=1)
  assert matches_2[0]["rule_id"] == "POL-LODGING-03"


def test_history_compactor_summarizes_when_budget_exceeded() -> None:
  compactor = HistoryCompactor(max_tokens=50, keep_recent_turns=2)
  messages = [
    {"role": "user", "content": f"Turn {i}: " + ("expense details " * 10)}
    for i in range(6)
  ]
  compacted = compactor.compact(messages)
  assert len(compacted) == 3
  assert compacted[0]["role"] == "system"
  assert "Compacted summary of 4 earlier turns" in compacted[0]["content"]


def test_async_memory_bank_consolidates_and_redacts_pii(tmp_path: Path) -> None:
  async def _run() -> None:
    bank = AsyncMemoryBank(db_path=str(tmp_path / "memory.db"))
    bank.schedule_consolidation(
      user_id="EMP-1001",
      session_id="sess-42",
      raw_summary="Approved claim for user@example.com with SSN 123-45-6789.",
    )
    await bank.flush()
    memories = bank.retrieve_memories("EMP-1001", limit=5)
    assert len(memories) == 1
    assert "user@example.com" not in memories[0]["content"]
    assert "123-45-6789" not in memories[0]["content"]
    assert "[REDACTED_EMAIL_ADDRESS]" in memories[0]["content"]

  asyncio.run(_run())

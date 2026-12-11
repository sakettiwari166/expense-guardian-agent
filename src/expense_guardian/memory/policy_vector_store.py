"""Persistent SQLite-backed vector store for corporate expense policy retrieval."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

_TOKEN_RE = re.compile(r"[a-z0-9]+")

SYNTHETIC_POLICY_DOCS: list[dict[str, Any]] = [
  {
    "rule_id": "POL-MEALS-01",
    "category": "meals",
    "max_amount_usd": 75.0,
    "requires_receipt": True,
    "summary": (
      "Individual business meals are capped at $75 USD per day. "
      "Itemized receipts are required for any meal over $25 USD. "
      "Alcohol is non-reimbursable."
    ),
  },
  {
    "rule_id": "POL-TRAVEL-02",
    "category": "travel",
    "max_amount_usd": 1200.0,
    "requires_receipt": True,
    "summary": (
      "Economy airfare and rail tickets up to $1,200 USD are permitted. "
      "Claims over $500 USD require explicit human manager approval."
    ),
  },
  {
    "rule_id": "POL-LODGING-03",
    "category": "lodging",
    "max_amount_usd": 350.0,
    "requires_receipt": True,
    "summary": (
      "Standard hotel rooms are reimbursed up to $350 USD per night. "
      "Folio receipt showing zero balance is mandatory."
    ),
  },
  {
    "rule_id": "POL-SOFTWARE-04",
    "category": "software",
    "max_amount_usd": 300.0,
    "requires_receipt": True,
    "summary": (
      "Approved developer SaaS subscriptions up to $300 USD per invoice. "
      "Annual enterprise licenses over $500 USD require manager sign-off."
    ),
  },
  {
    "rule_id": "POL-HARDWARE-05",
    "category": "hardware",
    "max_amount_usd": 800.0,
    "requires_receipt": True,
    "summary": (
      "Work-from-home peripherals (monitors, keyboards, headsets) up to "
      "$800 USD per year. Purchases over $500 USD require human confirmation."
    ),
  },
  {
    "rule_id": "POL-OFFICE-06",
    "category": "office_supplies",
    "max_amount_usd": 150.0,
    "requires_receipt": False,
    "summary": (
      "Stationery and minor office supplies up to $150 USD per month. "
      "Receipts required above $50 USD."
    ),
  },
]


def _tokenize(text: str) -> Counter[str]:
  return Counter(_TOKEN_RE.findall(text.lower()))


def _cosine_similarity(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
  if not vec_a or not vec_b:
    return 0.0
  dot = sum(val * vec_b.get(tok, 0.0) for tok, val in vec_a.items())
  norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
  norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
  if norm_a == 0.0 or norm_b == 0.0:
    return 0.0
  return dot / (norm_a * norm_b)


class PersistentPolicyVectorStore:
  """SQLite-persisted TF-IDF vector store for semantic policy RAG retrieval.

  Stores policy embeddings locally in SQLite so retrieval persists across
  restarts without external dependencies; mirrors Vertex AI Search / Vector
  Search semantics in production.
  """

  def __init__(self, db_path: str = "./data/policy_vectors.db") -> None:
    self._db_path = db_path
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    self._init_db()
    self._seed_if_empty()

  def _connect(self) -> sqlite3.Connection:
    return sqlite3.connect(self._db_path)

  def _init_db(self) -> None:
    with self._connect() as conn:
      conn.execute(
        """
        CREATE TABLE IF NOT EXISTS policy_vectors (
          rule_id TEXT PRIMARY KEY,
          category TEXT NOT NULL,
          max_amount_usd REAL NOT NULL,
          requires_receipt INTEGER NOT NULL,
          summary TEXT NOT NULL,
          vector_json TEXT NOT NULL
        )
        """
      )

  def _seed_if_empty(self) -> None:
    with self._connect() as conn:
      count = conn.execute("SELECT COUNT(*) FROM policy_vectors").fetchone()[0]
      if count > 0:
        return
      for doc in SYNTHETIC_POLICY_DOCS:
        text = f"{doc['category']} {doc['rule_id']} {doc['summary']}"
        counts = _tokenize(text)
        total = sum(counts.values()) or 1
        tf_vec = {tok: cnt / total for tok, cnt in counts.items()}
        conn.execute(
          """
          INSERT INTO policy_vectors
            (rule_id, category, max_amount_usd, requires_receipt, summary, vector_json)
          VALUES (?, ?, ?, ?, ?, ?)
          """,
          (
            doc["rule_id"],
            doc["category"],
            doc["max_amount_usd"],
            int(doc["requires_receipt"]),
            doc["summary"],
            json.dumps(tf_vec),
          ),
        )

  def search(
    self,
    query: str,
    category: str | None = None,
    top_k: int = 3,
  ) -> list[dict[str, Any]]:
    """Retrieve the top-K most relevant policy rules by cosine similarity."""
    q_counts = _tokenize(f"{category or ''} {query}")
    q_total = sum(q_counts.values()) or 1
    q_vec = {tok: cnt / q_total for tok, cnt in q_counts.items()}

    sql = (
      "SELECT rule_id, category, max_amount_usd, requires_receipt, "
      "summary, vector_json FROM policy_vectors"
    )
    params: tuple[Any, ...] = ()
    if category:
      sql += " WHERE category = ?"
      params = (category,)

    results: list[dict[str, Any]] = []
    with self._connect() as conn:
      for row in conn.execute(sql, params):
        doc_vec = json.loads(row[5])
        score = _cosine_similarity(q_vec, doc_vec)
        results.append(
          {
            "rule_id": row[0],
            "category": row[1],
            "max_amount_usd": float(row[2]),
            "requires_receipt": bool(row[3]),
            "summary": row[4],
            "relevance_score": round(max(score, 0.1 if category else score), 4),
          }
        )

    results.sort(key=lambda item: item["relevance_score"], reverse=True)
    return results[:top_k]

"""Typed application settings loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _as_bool(value: str | None, default: bool = False) -> bool:
  if value is None:
    return default
  return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
  """Runtime configuration for Expense Guardian Agent."""

  environment: str = "local"
  log_level: str = "INFO"
  gcp_project_id: str = ""
  gcp_location: str = "us-central1"
  use_secret_manager: bool = False
  use_cloud_dlp: bool = False
  use_model_armor: bool = False
  model_armor_template_id: str = ""
  fast_model_name: str = "gemini-2.5-flash"
  reasoning_model_name: str = "gemini-2.5-pro"
  session_db_url: str = "sqlite+aiosqlite:///./data/sessions.db"
  memory_db_path: str = "./data/memory_bank.db"
  policy_vector_db_path: str = "./data/policy_vectors.db"
  hitl_approval_threshold_usd: float = 500.0
  compaction_interval: int = 3
  compaction_overlap_size: int = 1
  max_history_tokens: int = 4000

  @classmethod
  def from_env(cls) -> Settings:
    """Build immutable settings from environment variables."""
    return cls(
      environment=os.getenv("ENVIRONMENT", "local"),
      log_level=os.getenv("LOG_LEVEL", "INFO"),
      gcp_project_id=os.getenv("GOOGLE_CLOUD_PROJECT", ""),
      gcp_location=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"),
      use_secret_manager=_as_bool(os.getenv("USE_SECRET_MANAGER"), False),
      use_cloud_dlp=_as_bool(os.getenv("USE_CLOUD_DLP"), False),
      use_model_armor=_as_bool(os.getenv("USE_MODEL_ARMOR"), False),
      model_armor_template_id=os.getenv("MODEL_ARMOR_TEMPLATE_ID", ""),
      fast_model_name=os.getenv("FAST_MODEL_NAME", "gemini-2.5-flash"),
      reasoning_model_name=os.getenv("REASONING_MODEL_NAME", "gemini-2.5-pro"),
      session_db_url=os.getenv(
        "SESSION_DB_URL", "sqlite+aiosqlite:///./data/sessions.db"
      ),
      memory_db_path=os.getenv("MEMORY_DB_PATH", "./data/memory_bank.db"),
      policy_vector_db_path=os.getenv(
        "POLICY_VECTOR_DB_PATH", "./data/policy_vectors.db"
      ),
      hitl_approval_threshold_usd=float(
        os.getenv("HITL_APPROVAL_THRESHOLD_USD", "500.0")
      ),
      compaction_interval=int(os.getenv("COMPACTION_INTERVAL", "3")),
      compaction_overlap_size=int(os.getenv("COMPACTION_OVERLAP_SIZE", "1")),
      max_history_tokens=int(os.getenv("MAX_HISTORY_TOKENS", "4000")),
    )

"""PII redaction pipeline with local regex scrubbing and optional Cloud DLP."""

from __future__ import annotations

import re
from typing import Any

_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
  (
    "EMAIL_ADDRESS",
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
  ),
  (
    "US_SSN",
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
  ),
  (
    "CREDIT_CARD",
    re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
  ),
  (
    "PHONE_NUMBER",
    re.compile(r"\b(?:\+1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b"),
  ),
  (
    "API_KEY",
    re.compile(r"\b(?:AIza[0-9A-Za-z_-]{35}|sk-[A-Za-z0-9]{20,})\b"),
  ),
)


class PiiRedactor:
  """Scrubs sensitive PII before logs or long-term memories are persisted.

  Supports deterministic local regex redaction by default and optional Google
  Cloud Sensitive Data Protection (Cloud DLP) de-identification in production.
  """

  def __init__(
    self,
    use_cloud_dlp: bool = False,
    project_id: str = "",
  ) -> None:
    self._use_cloud_dlp = use_cloud_dlp
    self._project_id = project_id

  def redact_text(self, text: str) -> str:
    """Return text with all detected PII replaced by typed redaction tokens."""
    if not text:
      return text
    if self._use_cloud_dlp and self._project_id:
      return self._redact_with_cloud_dlp(text)
    redacted = text
    for label, pattern in _PII_PATTERNS:
      redacted = pattern.sub(f"[REDACTED_{label}]", redacted)
    return redacted

  def redact_payload(self, payload: Any) -> Any:
    """Recursively scrub PII from dicts, lists, and strings."""
    if isinstance(payload, str):
      return self.redact_text(payload)
    if isinstance(payload, dict):
      return {str(k): self.redact_payload(v) for k, v in payload.items()}
    if isinstance(payload, list):
      return [self.redact_payload(item) for item in payload]
    if isinstance(payload, tuple):
      return tuple(self.redact_payload(item) for item in payload)
    return payload

  def _redact_with_cloud_dlp(self, text: str) -> str:
    """De-identify text via Google Cloud DLP API when enabled in production."""
    try:
      from google.cloud import dlp_v2  # type: ignore[import-untyped]
    except ImportError:
      return self._fallback_local_redact(text)

    client = dlp_v2.DlpServiceClient()
    parent = f"projects/{self._project_id}"
    inspect_config = {
      "info_types": [
        {"name": "EMAIL_ADDRESS"},
        {"name": "PHONE_NUMBER"},
        {"name": "CREDIT_CARD_NUMBER"},
        {"name": "US_SOCIAL_SECURITY_NUMBER"},
      ]
    }
    deidentify_config = {
      "info_type_transformations": {
        "transformations": [
          {"primitive_transformation": {"replace_with_info_type_config": {}}}
        ]
      }
    }
    response = client.deidentify_content(
      request={
        "parent": parent,
        "deidentify_config": deidentify_config,
        "inspect_config": inspect_config,
        "item": {"value": text},
      }
    )
    return str(response.item.value)

  def _fallback_local_redact(self, text: str) -> str:
    redacted = text
    for label, pattern in _PII_PATTERNS:
      redacted = pattern.sub(f"[REDACTED_{label}]", redacted)
    return redacted

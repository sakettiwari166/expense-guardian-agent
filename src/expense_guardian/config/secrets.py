"""Secure secret retrieval via Google Cloud Secret Manager with env fallback."""

from __future__ import annotations

import os


class SecretRetrievalError(RuntimeError):
  """Raised when a required secret cannot be resolved securely."""


class SecretProvider:
  """Resolves runtime secrets without hardcoded credentials.

  In production (`use_secret_manager=True`), secrets are fetched from Google
  Cloud Secret Manager using Workload Identity / ADC. Locally, secrets are
  read from environment variables.
  """

  def __init__(
    self,
    project_id: str = "",
    use_secret_manager: bool = False,
  ) -> None:
    self._project_id = project_id
    self._use_secret_manager = use_secret_manager
    self._cache: dict[tuple[str, str | None, str], str] = {}

  def get_secret(
    self,
    secret_name: str,
    env_var: str | None = None,
    version: str = "latest",
    required: bool = True,
  ) -> str | None:
    """Retrieve a secret from Secret Manager or environment variables."""
    cache_key = (secret_name, env_var, version)
    if cache_key in self._cache:
      return self._cache[cache_key]

    if self._use_secret_manager:
      secret_val = self._fetch_from_secret_manager(secret_name, version)
      self._cache[cache_key] = secret_val
      return secret_val

    env_key = env_var or secret_name.upper().replace("-", "_")
    value = os.getenv(env_key)
    if value:
      self._cache[cache_key] = value
      return value
    if required:
      raise SecretRetrievalError(
        f"Secret '{secret_name}' not found in environment variable '{env_key}'. "
        "Set the variable locally or enable USE_SECRET_MANAGER=True."
      )
    return None

  def _fetch_from_secret_manager(
    self,
    secret_name: str,
    version: str = "latest",
  ) -> str:
    """Fetch a secret payload from Google Cloud Secret Manager."""
    if not self._project_id:
      raise SecretRetrievalError(
        "GOOGLE_CLOUD_PROJECT must be set when USE_SECRET_MANAGER=True."
      )
    try:
      from google.cloud import secretmanager  # type: ignore[import-untyped]
    except ImportError as exc:
      raise SecretRetrievalError(
        "google-cloud-secret-manager is not installed. "
        "Install with `pip install '.[gcp]'`."
      ) from exc

    client = secretmanager.SecretManagerServiceClient()
    resource_name = (
      f"projects/{self._project_id}/secrets/{secret_name}/versions/{version}"
    )
    response = client.access_secret_version(request={"name": resource_name})
    return response.payload.data.decode("utf-8").strip()

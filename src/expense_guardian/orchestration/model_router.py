"""Strategic model routing selecting Flash vs. Pro by task complexity."""

from __future__ import annotations

from typing import Literal

from expense_guardian.config.settings import Settings

TaskComplexity = Literal["fast_intake", "critic", "complex_synthesis", "execution"]


class ModelRouter:
  """Routes each agent role to the optimal Gemini model for cost and quality.

  - High-volume intake checks, tool execution, and fast critic passes route to
    Gemini Flash (`fast_model_name`) for low latency and low token cost.
  - Multi-factor fraud/policy synthesis and audit decision drafting route to
    Gemini Pro (`reasoning_model_name`) for higher reasoning accuracy.
  """

  def __init__(self, settings: Settings) -> None:
    self._fast_model = settings.fast_model_name
    self._reasoning_model = settings.reasoning_model_name

  def select_model(
    self,
    task_type: TaskComplexity,
    amount_usd: float | None = None,
    requires_multi_factor_reasoning: bool = False,
  ) -> str:
    """Return the optimal Gemini model identifier for the given task."""
    if task_type == "complex_synthesis" or requires_multi_factor_reasoning:
      return self._reasoning_model
    if amount_usd is not None and amount_usd > 1000.0:
      return self._reasoning_model
    return self._fast_model

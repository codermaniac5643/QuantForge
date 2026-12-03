# src/quantforge/llm/factory.py

"""
LLM provider and budget manager factory.

Reads llm.json and creates the appropriate provider and budget manager
for each use case — research evaluation vs strategy extraction.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from quantforge.llm.budget import BudgetManager
from quantforge.llm.providers.openrouter import OpenRouterProvider
from quantforge.llm.providers.openai import OpenAIProvider

logger = logging.getLogger(__name__)


def _load_llm_config(config_path: Path) -> dict:
    if not config_path.exists():
        raise FileNotFoundError(f"llm.json not found at {config_path}")
    return json.loads(config_path.read_text(encoding="utf-8"))


def make_research_budget_manager(
    config_path: Path | None = None,
) -> BudgetManager:
    """
    Create a BudgetManager for the research pipeline (priority evaluation).
    Uses OpenRouter as configured in llm.json provider block.
    """
    path = config_path or Path("config/llm.json")
    cfg = _load_llm_config(path)

    provider_cfg = cfg["provider"]
    budget_cfg = cfg["budget"]
    limits_cfg = cfg.get("limits", {})

    provider = OpenRouterProvider(
        model=provider_cfg["model"],
        max_retries=limits_cfg.get("max_retries", 2),
    )

    return BudgetManager(
        provider=provider,
        max_spend_usd=budget_cfg["max_spend_usd"],
        warn_at_usd=budget_cfg["warn_at_usd"],
        enabled=cfg.get("enabled", True),
        max_calls_per_paper=limits_cfg.get("max_calls_per_paper", 3),
    )


def make_strategy_budget_manager(llm_config_path: Path) -> BudgetManager:
    """
    Create a BudgetManager for the strategy-extraction pipeline.

    Model identity comes from llm.json (via resolve_model_name); provider
    selection is driven by the "name" field under strategy_extraction.provider.
    """
    from quantforge.strategy.extraction.checkpoint import resolve_model_name

    data = json.loads(llm_config_path.read_text(encoding="utf-8"))
    block = data["strategy_extraction"]
    provider_cfg = block["provider"]
    budget_cfg = block.get("budget", {})
    limits_cfg = block.get("limits", {})

    # Resolve model: "openai/gpt-4o-mini" → ("openai", "gpt-4o-mini")
    model = resolve_model_name(llm_config_path, call="routing")
    if "/" in model:
        provider_name, model_name = model.split("/", 1)
    else:
        provider_name = provider_cfg.get("name", "openai")
        model_name = model

    max_retries = limits_cfg.get("max_retries", 2)

    if provider_name == "openai":
        provider = OpenAIProvider(
            model=model_name,
            max_retries=max_retries,
        )
    elif provider_name == "openrouter":
        provider = OpenRouterProvider(
            model=model_name,
            max_retries=max_retries,
        )
    else:
        raise ValueError(
            f"Unsupported strategy_extraction provider: {provider_name!r}. "
            f"Expected 'openai' or 'openrouter'."
        )

    return BudgetManager(
        provider=provider,
        max_spend_usd=budget_cfg.get("max_spend_usd", 5.0),
        warn_at_usd=budget_cfg.get("warn_at_usd", 3.0),
        enabled=block.get("enabled", True),
        max_calls_per_paper=limits_cfg.get("max_calls_per_paper", 20),
    )
# src/quantforge/config/loader.py

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator


# --- Topic Models ---

class TopicConfig(BaseModel):
    name: str
    description: str
    search_terms: list[str]
    categories: list[str] = Field(default_factory=list)


class ResearchTopicsConfig(BaseModel):
    topics: list[TopicConfig]

    @field_validator("topics")
    @classmethod
    def at_least_one_topic(cls, v: list[TopicConfig]) -> list[TopicConfig]:
        if not v:
            raise ValueError("At least one research topic must be defined")
        return v


# --- Pipeline Models ---

class DiscoveryConfig(BaseModel):
    results_per_term: int = 50
    lookback_days: int = 365
    request_delay_seconds: float = 1.0
    max_retries: int = 3
    timeout_seconds: int = 30


class FilteringConfig(BaseModel):
    min_relevance_score: float = 0.3
    min_acquisition_score: float = 0.5


class AcquisitionConfig(BaseModel):
    max_papers_per_week: int = 20
    max_papers_per_month: int = 50
    approval_mode: str = "manual"
    storage_path: str = "research_library"
    max_pdf_size_mb: int = 50

    @field_validator("approval_mode")
    @classmethod
    def valid_approval_mode(cls, v: str) -> str:
        if v not in ("auto", "manual"):
            raise ValueError("approval_mode must be 'auto' or 'manual'")
        return v


class ProcessingConfig(BaseModel):
    extract_sections: bool = True
    extract_tables: bool = False


class ResearchPipelineConfig(BaseModel):
    discovery: DiscoveryConfig = Field(default_factory=DiscoveryConfig)
    filtering: FilteringConfig = Field(default_factory=FilteringConfig)
    acquisition: AcquisitionConfig = Field(default_factory=AcquisitionConfig)
    processing: ProcessingConfig = Field(default_factory=ProcessingConfig)


# --- LLM Models ---

class ProviderConfig(BaseModel):
    name: str
    model: str
    base_url: str


class LLMBudgetConfig(BaseModel):
    max_spend_usd: float
    warn_at_usd: float
    auto_recharge: bool = False


class LLMLimitsConfig(BaseModel):
    max_input_tokens: int = 8000
    max_output_tokens: int = 1000
    max_calls_per_paper: int = 3
    max_concurrent_requests: int = 2
    max_retries: int = 2


class LLMTasksConfig(BaseModel):
    relevance_evaluation: bool = True
    credibility_evaluation: bool = False
    section_extraction: bool = False


class LLMConfig(BaseModel):
    provider: ProviderConfig
    enabled: bool = True
    limits: LLMLimitsConfig = Field(default_factory=LLMLimitsConfig)
    budget: LLMBudgetConfig
    tasks: LLMTasksConfig = Field(default_factory=LLMTasksConfig)
    strategy_extraction: "StrategyExtractionLLMConfig | None" = None


# --- Strategy Extraction LLM Config ---
# Separate from the research-phase provider so each phase can use a different
# model family and budget without touching the research settings.


class StrategyExtractionProviderConfig(BaseModel):
    """Provider settings for the strategy extraction pipeline.

    ``models`` maps each of the three pipeline calls to a specific model so
    routing (cheap, structured output), extraction (longer context), and
    validation (reasoning) can each be tuned independently.
    """

    name: str  # e.g. "openai", "openrouter"
    base_url: str  # e.g. "https://api.openai.com/v1"
    models: dict[str, str] = Field(
        default_factory=lambda: {
            "routing": "gpt-4o-mini",
            "extraction": "gpt-4o-mini",
            "validation": "gpt-4o-mini",
        }
    )

    def model_for(self, call: str) -> str:
        """Return the model name for *call* ('routing'|'extraction'|'validation').

        Falls back to the first value in the map, then to 'gpt-4o-mini'.
        """
        return self.models.get(call) or next(iter(self.models.values()), "gpt-4o-mini")


class StrategyExtractionLimitsConfig(BaseModel):
    max_calls_per_paper: int = 20
    max_retries: int = 2


class StrategyExtractionLLMConfig(BaseModel):
    """Full LLM config for the strategy extraction phase."""

    provider: StrategyExtractionProviderConfig
    budget: LLMBudgetConfig
    limits: StrategyExtractionLimitsConfig = Field(
        default_factory=StrategyExtractionLimitsConfig
    )


# --- Agents LLM Config ---
# The paper-bot agent's model and its spending limit per day. Separate from the
# research and extraction settings so a runaway agent cannot touch their budgets.


class AgentTokenPrices(BaseModel):
    input: float = Field(ge=0)
    output: float = Field(ge=0)


class AgentDailyBudget(BaseModel):
    max_spend_usd_per_day: float = Field(gt=0)
    warn_at_usd_per_day: float = Field(gt=0)
    auto_recharge: bool = False


class AgentLimits(BaseModel):
    max_input_tokens: int = 8000
    max_output_tokens: int = 800
    max_retries: int = 2


class AgentChatConfig(BaseModel):
    max_tool_rounds: int = Field(gt=0)       # model, tools, model again: how many times
    max_calls_per_round: int = Field(gt=0)   # tool calls taken from one model answer
    history_turns: int = Field(ge=0)         # earlier turns shown to the model
    transcript_dir: str                      # relative to the project root


class AgentNoteConfig(BaseModel):
    folder: str                              # relative to the project root
    model_text: bool                         # add a short plain-English paragraph written by the model
    max_words: int = Field(gt=0)


class AgentsLLMConfig(BaseModel):
    enabled: bool
    provider: ProviderConfig
    pricing_usd_per_million_tokens: AgentTokenPrices
    budget: AgentDailyBudget
    limits: AgentLimits = Field(default_factory=AgentLimits)
    timezone: str                      # the day the limit resets on
    spend_log: str                     # append-only record of every call, relative to the project root
    chars_per_token_estimate: float = Field(gt=0)   # for the check before a call; low is cautious
    chat: AgentChatConfig
    daily_note: AgentNoteConfig


# --- Loader ---

def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_research_topics(config_dir: Path) -> ResearchTopicsConfig:
    data = _load_json(config_dir / "research_topics.json")
    return ResearchTopicsConfig(**data)


def load_pipeline_config(config_dir: Path) -> ResearchPipelineConfig:
    data = _load_json(config_dir / "research_pipeline.json")
    return ResearchPipelineConfig(**data)


def load_llm_config(config_dir: Path) -> LLMConfig:
    data = _load_json(config_dir / "llm.json")
    return LLMConfig(**data)


def load_strategy_llm_config(config_dir: Path) -> StrategyExtractionLLMConfig:
    """Load the ``strategy_extraction`` block from ``llm.json``.

    Raises ``ValueError`` if the block is absent, so callers fail fast with a
    clear message rather than silently using the wrong provider.
    """
    data = _load_json(config_dir / "llm.json")
    block = data.get("strategy_extraction")
    if not block:
        raise ValueError(
            "llm.json is missing a 'strategy_extraction' block. "
            "Add provider, budget, and limits settings for the strategy phase."
        )
    return StrategyExtractionLLMConfig(**block)


def load_agents_llm_config(config_dir: Path) -> AgentsLLMConfig:
    """Load the ``agents`` block from ``llm.json``."""
    block = _load_json(config_dir / "llm.json").get("agents")
    if block is None:
        raise ValueError("llm.json is missing an 'agents' block.")
    return AgentsLLMConfig(**block)

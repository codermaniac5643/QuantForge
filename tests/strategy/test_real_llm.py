# tests/strategy/test_real_llm.py
"""
Opt-in real LLM integration tests — Milestone 18.

These tests make real LLM calls through the budget manager and require:
  1. A running LLM provider (OpenRouter or compatible) with a valid API key.
  2. A Research Document Package on disk at QUANTFORGE_LIBRARY_ROOT/<paper_id>/.
  3. The environment variable QUANTFORGE_REAL_LLM=1 to enable the tests.

Run with:
    QUANTFORGE_REAL_LLM=1 python3 -m pytest tests/strategy/test_real_llm.py -v -s

These tests are NEVER run as part of the default pytest suite. They are
explicitly excluded via the QUANTFORGE_REAL_LLM guard. Do not remove it.

Checklist for a successful opt-in run:
  - Routing call correctly identifies relevant sections.
  - Extraction call returns parseable JSON for each pillar group.
  - Validation call produces a completeness_class and assessment.
  - Token usage is within the per-paper budget (config/strategy.json).
  - The resulting spec passes the six-point review checklist.
  - No quantforge_added rules appear in the base spec.
  - Partial draft is saved correctly when budget is exhausted.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import pytest

REAL_LLM = os.environ.get("QUANTFORGE_REAL_LLM", "").strip() == "1"
SKIP_REASON = (
    "Real LLM tests are opt-in. Set QUANTFORGE_REAL_LLM=1 to enable."
)

pytestmark = pytest.mark.skipif(not REAL_LLM, reason=SKIP_REASON)


LIBRARY_ROOT = Path(os.environ.get("QUANTFORGE_LIBRARY_ROOT", "research_library"))
CONFIG_DIR = Path(os.environ.get("QUANTFORGE_CONFIG_DIR", "config"))


def _get_processed_paper_ids() -> list[str]:
    """
    Return paper IDs that have a Research Document Package on disk.
    Used to pick papers for real extraction tests.
    """
    if not LIBRARY_ROOT.exists():
        return []
    return [
        d.name
        for d in LIBRARY_ROOT.iterdir()
        if d.is_dir() and (d / "metadata.json").exists() and (d / "sections.json").exists()
    ]


@pytest.fixture(scope="module")
def budget_manager():
    from quantforge.config.loader import load_strategy_llm_config
    from quantforge.llm.budget import BudgetManager

    cfg = load_strategy_llm_config(CONFIG_DIR)
    return BudgetManager.from_config(cfg)


@pytest.fixture(scope="module")
def extraction_config():
    from quantforge.strategy.extraction.pipeline import ExtractionConfig

    return ExtractionConfig.from_json(CONFIG_DIR / "strategy.json")


class TestRealLLMExtraction:
    """
    Real extraction tests against actual Research Document Packages.

    Each test picks the first available package. All tests are skipped
    if no package is found on disk.
    """

    def _first_package(self) -> tuple[uuid.UUID, Path] | None:
        ids = _get_processed_paper_ids()
        if not ids:
            return None
        pid_str = ids[0]
        return uuid.UUID(pid_str), LIBRARY_ROOT / pid_str

    @pytest.mark.asyncio
    async def test_routing_call_returns_valid_map(self, budget_manager, extraction_config):
        """
        Call 1 (router) must return a dict with routing_map and not_found keys.
        Every key in routing_map must be a known pillar name.
        """
        pkg = self._first_package()
        if pkg is None:
            pytest.skip("No Research Document Package found on disk.")

        paper_id, pkg_dir = pkg
        from quantforge.strategy.extraction.pipeline import run_extraction_pipeline

        result = await run_extraction_pipeline(
            paper_id=paper_id,
            package_dir=pkg_dir,
            budget_manager=budget_manager,
            config=extraction_config,
        )

        assert result.routing is not None, "Routing result missing"
        routing_map = result.routing.routing_map
        known_pillars = {
            "market_regime", "market_eligibility", "asset_selection",
            "entry_signal", "position_sizing", "risk_management",
            "exit", "portfolio", "backtesting",
        }
        for pillar in routing_map:
            assert pillar in known_pillars, f"Unknown pillar in routing_map: {pillar}"

    @pytest.mark.asyncio
    async def test_extraction_produces_parseable_spec(self, budget_manager, extraction_config):
        """
        The full three-call pipeline must produce a StrategySpecification
        that can be serialised to JSON.
        """
        pkg = self._first_package()
        if pkg is None:
            pytest.skip("No Research Document Package found on disk.")

        paper_id, pkg_dir = pkg
        from quantforge.strategy.extraction.pipeline import run_extraction_pipeline

        result = await run_extraction_pipeline(
            paper_id=paper_id,
            package_dir=pkg_dir,
            budget_manager=budget_manager,
            config=extraction_config,
        )

        assert result.spec is not None, f"No spec produced. Error: {result.error}"
        # Must serialise without error
        json_str = result.spec.model_dump_json()
        data = json.loads(json_str)
        assert "pillars" in data
        assert "methodology_assessment" in data
        assert "extraction_audit" in data

    @pytest.mark.asyncio
    async def test_token_usage_within_budget(self, budget_manager, extraction_config):
        """
        Total tokens used must not exceed per_paper_total from strategy.json.
        """
        import json as _json

        cfg_data = _json.loads((CONFIG_DIR / "strategy.json").read_text(encoding="utf-8"))
        per_paper_budget = cfg_data.get("token_budgets", {}).get("per_paper_total", 20000)

        pkg = self._first_package()
        if pkg is None:
            pytest.skip("No Research Document Package found on disk.")

        paper_id, pkg_dir = pkg
        from quantforge.strategy.extraction.pipeline import run_extraction_pipeline

        result = await run_extraction_pipeline(
            paper_id=paper_id,
            package_dir=pkg_dir,
            budget_manager=budget_manager,
            config=extraction_config,
        )

        if result.spec and result.spec.extraction_audit:
            audit = result.spec.extraction_audit
            total = audit.total_input_tokens + audit.total_output_tokens
            assert total <= per_paper_budget, (
                f"Token usage {total} exceeds per-paper budget {per_paper_budget}"
            )

    @pytest.mark.asyncio
    async def test_spec_passes_six_point_checklist(self, budget_manager, extraction_config):
        """
        The extracted spec must pass the six-point review checklist.
        Any failures are reported to aid prompt improvement.
        """
        pkg = self._first_package()
        if pkg is None:
            pytest.skip("No Research Document Package found on disk.")

        paper_id, pkg_dir = pkg
        from quantforge.strategy.extraction.pipeline import run_extraction_pipeline
        from quantforge.strategy.review import run_checklist

        result = await run_extraction_pipeline(
            paper_id=paper_id,
            package_dir=pkg_dir,
            budget_manager=budget_manager,
            config=extraction_config,
        )

        if result.spec is None:
            pytest.skip(f"No spec produced (error: {result.error}).")

        checklist = run_checklist(result.spec)
        failures = [f"{i.number}. {i.description}: {i.detail}" for i in checklist.failures]
        assert checklist.passed, (
            f"Spec fails {len(failures)} checklist item(s):\n" + "\n".join(failures)
        )

    @pytest.mark.asyncio
    async def test_no_quantforge_added_in_base_spec(self, budget_manager, extraction_config):
        """
        The LLM must not produce quantforge_added rules in the base spec.
        """
        pkg = self._first_package()
        if pkg is None:
            pytest.skip("No Research Document Package found on disk.")

        paper_id, pkg_dir = pkg
        from quantforge.strategy.extraction.pipeline import run_extraction_pipeline

        result = await run_extraction_pipeline(
            paper_id=paper_id,
            package_dir=pkg_dir,
            budget_manager=budget_manager,
            config=extraction_config,
        )

        if result.spec is None:
            pytest.skip(f"No spec (error: {result.error}).")

        from quantforge.strategy.models.enums import ProvenanceLabel

        all_pillars = {
            "market_regime": result.spec.pillars.market_regime,
            "market_eligibility": result.spec.pillars.market_eligibility,
            "asset_selection": result.spec.pillars.asset_selection,
            "entry_signal": result.spec.pillars.entry_signal,
            "position_sizing": result.spec.pillars.position_sizing,
            "risk_management": result.spec.pillars.risk_management,
            "exit": result.spec.pillars.exit,
            "portfolio": result.spec.pillars.portfolio,
            "backtesting": result.spec.pillars.backtesting,
        }
        violations = []
        for pillar, data in all_pillars.items():
            for rule in data.rules:
                if rule.provenance == ProvenanceLabel.QUANTFORGE_ADDED:
                    violations.append(f"{pillar}/{rule.rule_id}")
        assert not violations, f"quantforge_added rules in base spec: {violations}"

# src/quantforge/strategy/extraction/pipeline.py

"""
Extraction pipeline orchestrator — Milestone 13.

Coordinates the three-call LLM extraction sequence:
  Call 1 — Section Router
  Call 2 — Pillar Extractor (per group)
  Call 3 — Validation and Assessment

Also handles:
  - Section quality filter (min_section_chars)
  - Formula quality detection
  - Full-text fallback when sections.json has no usable headings
  - Section size guard
  - Extraction audit assembly
  - Partial spec saving on budget exhaustion
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from quantforge.strategy.extraction.guards import (
    attach_split_evidence,
    run_deterministic_guards,
    DeterministicGuardResult,
)
from quantforge.llm.budget import BudgetManager, BudgetExhaustedError
from quantforge.strategy.extraction.chunker import (
    FormulaQuality,
    Section,
    apply_size_guard,
    chunk_full_text,
    filter_sections,
    load_sections_from_package,
)
from quantforge.strategy.extraction.extractor import (
    DEFAULT_PILLAR_GROUPS,
    ExtractionResult,
    extract_all_groups,
    extract_pillar_group,
)
from quantforge.llm.prompts.strategy.routing import MODIFICATIONS_KEY
from quantforge.strategy.extraction.formulas import (
    FormulaResult,
    apply_page_readings,
    attach_formulas,
    check_against_page_readings,
    transcribe_formulas,
)
from quantforge.strategy.extraction.layout_equations import equations_from_layout
from quantforge.strategy.extraction.pdf_checks import (
    annotate_split_numbers,
    equation_pages_without_formula,
    display_equation_pages,
    find_split_numbers,
    formulas_to_verify,
    unreliable_equation_pages,
    pictured_figures,
)
from quantforge.strategy.extraction.postprocess import (
    CORE_PILLARS,
    apply_missing_information,
    core_missing_summary,
    dedupe_pillars,
    drop_extension_copies,
    demote_prose_formulas,
    equations_not_captured,
    find_competing_definitions,
    find_missing_information,
    result_figures_not_captured,
    missed_equations_by_section,
    relocate_analysis_rules,
    relocate_risk_rules,
    fix_source_refs,
    sanitize_formulas,
    uniquify_rule_ids,
)
from quantforge.strategy.extraction.router import RoutingResult, route_sections
from quantforge.strategy.extraction.segmenter import merge_short_sections, segment_text
from quantforge.strategy.extraction import progress
from quantforge.strategy.extraction.validator import ValidationResult, validate_extraction
from quantforge.strategy.models.enums import (
    CompletenessClass,
    ComponentCoverage,
    ExtractionMethod,
    Implementability,
    MissingAction,
    MissingImpact,
)
from quantforge.strategy.models.spec import (
    ComponentCoverageMap,
    ExtractionAudit,
    MethodologyAssessment,
    MissingComponent,
    ModificationObject,
    PILLAR_NAMES,
    PillarData,
    ReportedResult,
    RuleObject,
    StrategyPillars,
    StrategySpecification,
)

logger = logging.getLogger(__name__)

ALL_PILLARS = [
    "market_regime", "market_eligibility", "asset_selection",
    "entry_signal", "position_sizing", "risk_management",
    "exit", "portfolio", "backtesting",
]


def _formula_model(llm_config_path: Path) -> str | None:
    """Model for the formula call: llm.json strategy_extraction.provider.models.formulas."""
    if not llm_config_path.exists():
        return None
    block = json.loads(llm_config_path.read_text(encoding="utf-8")).get("strategy_extraction", {})
    return block.get("provider", {}).get("models", {}).get("formulas")


# ---------------------------------------------------------------------------
# Pipeline config
# ---------------------------------------------------------------------------

@dataclass
class ExtractionConfig:
    """Runtime configuration for one extraction run."""
    min_section_chars: int = 200
    max_section_tokens: int = 1500
    fallback_to_full_text: bool = True
    resegment_from_text: bool = True
    retry_missed_equations: bool = True
    pdf_layout_checks: bool = True
    formula_from_layout: bool = False          # rebuild equations from positions
    formula_transcription: bool = False        # image backup; needs a vision model
    formula_model: str | None = None
    formula_max_pages: int = 12
    formula_pages_per_call: int = 3
    formula_dpi: int = 150
    formula_max_tokens: int = 4000
    full_text_chunk_size_chars: int = 6000
    full_text_chunk_overlap_chars: int = 200
    routing_max_tokens: int = 1000
    extraction_max_tokens_per_group: int = 6000
    validation_max_tokens: int = 3000
    pillar_groups: dict[str, list[str]] | None = None

    @classmethod
    def from_json(cls, config_path: Path) -> "ExtractionConfig":
        """Load config from strategy.json."""
        if not config_path.exists():
            logger.warning("strategy.json not found — using defaults")
            return cls()
        data = json.loads(config_path.read_text(encoding="utf-8"))
        extraction = data.get("extraction", {})
        budgets = data.get("token_budgets", {})
        groups = data.get("pillar_groups")
        return cls(
            min_section_chars=extraction.get("min_section_chars", 200),
            max_section_tokens=extraction.get("max_section_tokens", 1500),
            fallback_to_full_text=extraction.get("fallback_to_full_text", True),
            resegment_from_text=extraction.get("resegment_from_text", True),
            retry_missed_equations=extraction.get("retry_missed_equations", True),
            pdf_layout_checks=extraction.get("pdf_layout_checks", True),
            formula_from_layout=extraction.get("formula_from_layout", True),
            formula_transcription=extraction.get("formula_transcription", False),
            formula_model=_formula_model(config_path.parent / "llm.json"),
            formula_max_pages=extraction.get("formula_max_pages", 12),
            formula_pages_per_call=extraction.get("formula_pages_per_call", 3),
            formula_dpi=extraction.get("formula_dpi", 150),
            formula_max_tokens=budgets.get("formula_call", 4000),
            full_text_chunk_size_chars=extraction.get("full_text_chunk_size_chars", 6000),
            full_text_chunk_overlap_chars=extraction.get("full_text_chunk_overlap_chars", 200),
            routing_max_tokens=budgets.get("routing_call", 1000),
            extraction_max_tokens_per_group=budgets.get("extraction_per_group", 6000),
            validation_max_tokens=budgets.get("validation_call", 3000),
            pillar_groups=groups,
        )


# ---------------------------------------------------------------------------
# Pipeline result
# ---------------------------------------------------------------------------

@dataclass
class PipelineResult:
    """Full result of one extraction pipeline run."""
    paper_id: UUID
    spec: StrategySpecification | None = None
    success: bool = False
    is_partial: bool = False        # True when budget exhausted mid-paper
    extraction_failed: bool = False  # True when Call 1 or all groups failed
    error: str | None = None
    used_full_text_fallback: bool = False
    routing: RoutingResult | None = None
    extraction: ExtractionResult | None = None
    validation: ValidationResult | None = None
    guard_result: DeterministicGuardResult | None = None
    segmentation: str = "sections_json"   # or "text_headings" when re-segmented

# ---------------------------------------------------------------------------
# Package loading
# ---------------------------------------------------------------------------

def _load_package(package_dir: Path) -> tuple[str, str, list[dict]]:
    """
    Load metadata.json, text.txt, and sections.json from a package directory.

    Returns:
        (abstract, full_text, sections_data)
    """
    abstract = ""
    metadata_path = package_dir / "metadata.json"
    if metadata_path.exists():
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        abstract = metadata.get("abstract") or ""      # an uploaded PDF has none: null, not missing

    full_text = ""
    text_path = package_dir / "text.txt"
    if text_path.exists():
        full_text = text_path.read_text(encoding="utf-8")

    sections_data: list[dict] = []
    sections_path = package_dir / "sections.json"
    if sections_path.exists():
        sections_data = json.loads(sections_path.read_text(encoding="utf-8"))

    return abstract, full_text, sections_data


# ---------------------------------------------------------------------------
# Audit assembly
# ---------------------------------------------------------------------------

def _build_audit(
    routing: RoutingResult,
    all_sections: list[Section],
    filtered_indices: list[int],
    extraction: ExtractionResult,
    validation: ValidationResult,
    formula_quality_map: dict[int, str],
) -> ExtractionAudit:
    """Assemble the extraction audit from all stage results."""
    sections_used: set[int] = set()
    for indices in routing.routing_map.values():
        sections_used.update(indices)

    all_indices = {s.index for s in all_sections}
    sections_skipped = sorted(
        all_indices - sections_used - set(filtered_indices)
    )

    return ExtractionAudit(
        routing_map=routing.routing_map,
        sections_used=sorted(sections_used),
        sections_skipped=sections_skipped,
        sections_filtered_too_short=filtered_indices,
        total_input_tokens=(
            routing.input_tokens
            + extraction.total_input_tokens
            + validation.input_tokens
        ),
        total_output_tokens=(
            routing.output_tokens
            + extraction.total_output_tokens
            + validation.output_tokens
        ),
        extraction_date=datetime.now(timezone.utc).isoformat(),
    )


# ---------------------------------------------------------------------------
# Spec assembly
# ---------------------------------------------------------------------------

def _build_pillar_data(raw: dict) -> PillarData:
    """Convert raw LLM pillar dict to a PillarData model."""
    rules = []
    for r in raw.get("rules", []):
        try:
            rules.append(RuleObject(**r))
        except Exception as e:
            logger.warning("Skipping invalid rule object: %s — %s", r, e)

    present_raw = raw.get("present", False)
    if isinstance(present_raw, str) and present_raw == "partial":
        present = "partial"
    else:
        present = bool(present_raw)

    return PillarData(
        present=present,
        source_note=raw.get("source_note"),
        rules=rules,
        missing_note=raw.get("missing_note"),
    )


def _build_coverage_map(pillars: dict) -> ComponentCoverageMap:
    """Build coverage map from extracted pillar data."""
    def _cov(raw: dict) -> ComponentCoverage:
        present = raw.get("present", False)
        if present is True:
            return ComponentCoverage.PRESENT
        if present == "partial":
            return ComponentCoverage.PARTIAL
        return ComponentCoverage.ABSENT

    return ComponentCoverageMap(
        market_regime=_cov(pillars.get("market_regime", {})),
        market_eligibility=_cov(pillars.get("market_eligibility", {})),
        asset_selection=_cov(pillars.get("asset_selection", {})),
        entry_signal=_cov(pillars.get("entry_signal", {})),
        position_sizing=_cov(pillars.get("position_sizing", {})),
        risk_management=_cov(pillars.get("risk_management", {})),
        exit=_cov(pillars.get("exit", {})),
        portfolio=_cov(pillars.get("portfolio", {})),
        backtesting=_cov(pillars.get("backtesting", {})),
    )


def _build_missing_components(
    pillars: dict,
    not_found: list[str],
) -> list[MissingComponent]:
    """Build missing component list from absent/partial pillars."""
    missing = []
    for pillar in ALL_PILLARS:
        raw = pillars.get(pillar, {})
        present = raw.get("present", False)

        if present is False or pillar in not_found:
            missing.append(MissingComponent(
                pillar=pillar,
                status="absent",
                impact=MissingImpact.MODERATE,
                description=raw.get("missing_note") or f"{pillar} not found in paper.",
                implication=f"Cannot implement {pillar} component without additional research.",
                recommended_action=MissingAction.REQUIRES_HUMAN_DECISION,
            ))
        elif present == "partial":
            missing.append(MissingComponent(
                pillar=pillar,
                status="partial",
                impact=MissingImpact.MINOR,
                description=raw.get("missing_note") or f"{pillar} partially described.",
                implication=f"{pillar} requires clarification before implementation.",
                recommended_action=MissingAction.REQUIRES_HUMAN_DECISION,
            ))
    return missing


def _build_methodology_assessment(
    validation: ValidationResult,
) -> MethodologyAssessment | None:
    """Build MethodologyAssessment from validation result."""
    if not validation.methodology_assessment:
        return None
    ma = validation.methodology_assessment
    try:
        return MethodologyAssessment(
            implementability=Implementability(
                ma.get("implementability", "research_only")
            ),
            suitable_for_backtest=ma.get("suitable_for_backtest", False),
            primary_strength=ma.get("primary_strength", ""),
            primary_weakness=ma.get("primary_weakness", ""),
            key_missing_components=ma.get("key_missing_components", []),
            reason=ma.get("reason", ""),
        )
    except Exception as e:
        logger.warning("Could not build MethodologyAssessment: %s", e)
        return None


def _apply_core_gaps(
    assessment: MethodologyAssessment | None, core_gaps: list[str]
) -> MethodologyAssessment | None:
    """
    Parameters the paper does not state (n, k, TargetVol ...) mean the strategy
    cannot be implemented as published. Enforced here rather than left to the
    LLM: it cannot stay "directly_implementable", and the gaps are listed.
    """
    if assessment is None or not core_gaps:
        return assessment
    if assessment.implementability == Implementability.DIRECTLY_IMPLEMENTABLE:
        assessment.implementability = Implementability.REQUIRES_ADDITIONS
    for gap in core_gaps:
        if gap not in assessment.key_missing_components:
            assessment.key_missing_components.append(gap)
    return assessment


def _all_rules(pillars: dict, modifications: list[dict]) -> list[dict]:
    return [
        r for d in pillars.values() if isinstance(d, dict) for r in d.get("rules", []) or []
    ] + [
        r for m in modifications if isinstance(m, dict)
        for r in m.get("rules", []) or [] if isinstance(r, dict)
    ]


def _retry_hint(missed: list[str]) -> str:
    return (
        "RETRY: your previous answer for this group did not capture these numbered "
        "equations that appear in the sections above:\n"
        + "\n".join(f"- {m}" for m in missed)
        + "\nExtract each one as its own rule with its own \"formula\" field, in the "
        "pillar it belongs to, together with every other rule you would normally extract."
    )


async def retry_missed_equations(
    extraction: ExtractionResult,
    effective_map: dict[str, list[int]],
    sections_by_index: dict[int, Section],
    budget_manager: BudgetManager,
    config: ExtractionConfig,
    paper_id: str,
) -> dict:
    """
    One bounded retry of the pillar group(s) whose sections hold numbered
    equations no rule captured. The model skips equations unpredictably from
    run to run; the coverage check makes that visible and this repairs it.

    Only sections routed to core pillars (entry, exit, sizing, risk) are
    examined, and results/discussion sections are not: their equations are
    analysis, not rules. Only retried rules that cover a missed equation are
    ADDED; nothing already extracted is replaced. A group whose equations an
    earlier retry already recovered is not called. Returns an audit dict for
    extraction_metadata ({} when nothing was missed). Budget exhaustion keeps
    what is there.
    """
    routed = {i for p in CORE_PILLARS for i in effective_map.get(p, [])}
    candidates = {
        i: sections_by_index[i] for i in routed
        if i in sections_by_index and not _ANALYSIS_HEADING.search(sections_by_index[i].heading)
    }

    def _missed(pillars: dict) -> dict[int, list[str]]:
        return missed_equations_by_section(
            candidates, _all_rules(pillars, extraction.modifications))

    def _count(by_section: dict[int, list[str]]) -> int:
        return sum(len(v) for v in by_section.values())

    missed = _missed(extraction.all_pillars)
    if not missed:
        return {}

    groups = config.pillar_groups or DEFAULT_PILLAR_GROUPS
    audit: dict = {"missed_before": _count(missed), "groups": []}

    for group_name, members in groups.items():
        if not set(members) & set(CORE_PILLARS):
            continue
        eqs = list(dict.fromkeys(
            eq for idx, found in missed.items()
            if any(idx in effective_map.get(p, []) for p in members if p in CORE_PILLARS)
            for eq in found
        ))
        group_pillars = [p for p in members if effective_map.get(p)]
        if not eqs or not group_pillars:
            continue
        try:
            retried = await extract_pillar_group(
                group_name=group_name,
                group_pillars=group_pillars,
                routing_map=effective_map,
                sections_by_index=sections_by_index,
                budget_manager=budget_manager,
                max_tokens=config.extraction_max_tokens_per_group,
                paper_id=paper_id,
                retry_hint=_retry_hint(eqs),
            )
        except BudgetExhaustedError:
            audit["groups"].append({"group": group_name, "accepted": False, "reason": "budget exhausted"})
            break
        extraction.total_input_tokens += retried.input_tokens
        extraction.total_output_tokens += retried.output_tokens
        if not retried.success:
            audit["groups"].append({"group": group_name, "accepted": False, "reason": retried.error})
            continue

        added = 0
        for pillar, data in retried.extracted.items():
            for rule in data.get("rules", []) or []:
                current = extraction.all_pillars.get(pillar) or {"present": False, "rules": []}
                new_rule = {**rule, "rule_id": f"retry_{rule.get('rule_id', added)}"}
                trial = {**extraction.all_pillars, pillar: {
                    **current, "present": current.get("present") or True,
                    "rules": [*(current.get("rules") or []), new_rule],
                }}
                after = _missed(trial)
                if _count(after) < _count(missed):
                    if not current.get("rules"):
                        trial[pillar].pop("missing_note", None)
                    extraction.all_pillars, missed = trial, after
                    added += 1
        audit["groups"].append({"group": group_name, "accepted": added > 0, "rules_added": added})
    audit["missed_after"] = _count(missed)
    return audit


_ANALYSIS_HEADING = re.compile(r"result|performance|discussion|conclusion", re.IGNORECASE)
_CHAPTER = re.compile(r"^(\d+)(?:\.\d+)*\s")
_RESULTS_CHAPTER = re.compile(
    r"^\d+(?:\.\d+)*\s+(Results?|Discussion|Conclusions?|Summary)\b", re.IGNORECASE)


def modification_only_sections(
    sections: list[Section], routing_map: dict[str, list[int]]
) -> set[int]:
    """
    Indices of sections belonging to numbered chapters the router sent entirely
    to "modifications" (e.g. every 4.x). Those sections describe proposed
    changes, not the base strategy, so base pillars must not extract from them.
    A chapter with any section outside the modifications set (e.g. chapter 3,
    which holds the base strategy and a "problems with it" subsection) is kept.
    Unnumbered sections are never excluded.
    """
    mod_indices = set(routing_map.get(MODIFICATIONS_KEY, []))
    chapters: dict[str, list[int]] = {}
    for s in sections:
        m = _CHAPTER.match(s.heading)
        if m:
            chapters.setdefault(m.group(1), []).append(s.index)
    excluded = {
        idx
        for indices in chapters.values()
        if all(i in mod_indices for i in indices)
        for idx in indices
    }
    if mod_indices:
        # A paper that proposes modifications reports its results for them: a
        # Results/Discussion/Summary chapter holds outcomes, not base rules.
        excluded |= {s.index for s in sections if _RESULTS_CHAPTER.match(s.heading)}
    return excluded


def _with_source_ref(raw: dict) -> dict:
    """
    If the model omitted the modification-level source_ref, derive it from its
    rules' own source_refs. Never invents one: with no rule refs the entry is
    left as-is and fails validation.
    """
    if raw.get("source_ref") or not isinstance(raw.get("rules"), list):
        return raw
    refs = list(dict.fromkeys(
        r["source_ref"] for r in raw["rules"]
        if isinstance(r, dict) and r.get("source_ref")
    ))
    return {**raw, "source_ref": "; ".join(refs)} if refs else raw


def _build_modifications(
    raw_modifications: list[dict],
) -> tuple[list[ModificationObject], list[str]]:
    """
    Convert raw LLM modification dicts to models.

    Invalid entries are not silently lost: the second return value lists each
    dropped entry with its reason, and the pipeline records it in the spec.
    """
    built: list[ModificationObject] = []
    dropped: list[str] = []
    for raw in raw_modifications:
        mod_id = str(raw.get("modification_id", "?")) if isinstance(raw, dict) else "?"
        try:
            built.append(ModificationObject(**_with_source_ref(raw)))
        except Exception as e:
            logger.warning("Dropping invalid modification %s: %s", mod_id, e)
            dropped.append(f"{mod_id}: {e}")
    return built, dropped


def _build_reported_results(raw: list) -> tuple[list[ReportedResult], list[str]]:
    """Convert raw result dicts to models, dropping exact repeats and listing invalid ones."""
    built: list[ReportedResult] = []
    dropped: list[str] = []
    seen: dict[tuple, list[int]] = {}
    for item in raw:
        try:
            result = ReportedResult(**item)
        except Exception as e:
            logger.warning("Dropping invalid reported result %s: %s", item, e)
            dropped.append(f"{item}: {e}")
            continue
        metric = result.metric.lower().replace(" ", "_")
        subject = result.subject.lower().removesuffix(" portfolio")
        key = ({"vol": "volatility"}.get(metric, metric), result.value, subject)
        same = seen.setdefault(key, [])
        # a number repeated without a period is the same result as the dated one
        twin = next((i for i in same if built[i].period == result.period
                     or not built[i].period or not result.period), None)
        if twin is None:
            same.append(len(built))
            built.append(result)
        elif result.period and not built[twin].period:
            built[twin] = result
    return built, dropped


def _build_spec(
    paper_id: UUID,
    all_pillars: dict,
    not_found: list[str],
    validation: ValidationResult,
    audit: ExtractionAudit,
    is_partial: bool,
    raw_modifications: list[dict] | None = None,
    segmentation: str = "sections_json",
    modifications_error: str | None = None,
    modification_only: set[int] | None = None,
    postprocess_audit: dict | None = None,
    core_gaps: list[str] | None = None,
    extraction_failures: dict[str, str] | None = None,
    raw_results: list[dict] | None = None,
) -> StrategySpecification:
    """Assemble the full StrategySpecification from pipeline outputs."""
    pillars_obj = StrategyPillars(
        market_regime=_build_pillar_data(all_pillars.get("market_regime", {})),
        market_eligibility=_build_pillar_data(all_pillars.get("market_eligibility", {})),
        asset_selection=_build_pillar_data(all_pillars.get("asset_selection", {})),
        entry_signal=_build_pillar_data(all_pillars.get("entry_signal", {})),
        position_sizing=_build_pillar_data(all_pillars.get("position_sizing", {})),
        risk_management=_build_pillar_data(all_pillars.get("risk_management", {})),
        exit=_build_pillar_data(all_pillars.get("exit", {})),
        portfolio=_build_pillar_data(all_pillars.get("portfolio", {})),
        backtesting=_build_pillar_data(all_pillars.get("backtesting", {})),
    )

    try:
        completeness = CompletenessClass(validation.completeness_class)
    except ValueError:
        completeness = CompletenessClass.RESEARCH_ONLY

    notes = None
    if is_partial:
        notes = "PARTIAL EXTRACTION — budget exhausted before all groups completed."
    if validation.leakage_findings:
        leakage_note = "; ".join(
            f"{lf.rule_id} in {lf.found_in_pillar} → {lf.should_be_in_pillar}"
            for lf in validation.leakage_findings
        )
        notes = f"{notes or ''} Leakage: {leakage_note}".strip()

    modifications, dropped = _build_modifications(raw_modifications or [])
    metadata: dict = {"segmentation": segmentation}
    if dropped:
        metadata["modifications_dropped"] = dropped
    if modifications_error:
        metadata["modifications_error"] = modifications_error
    if modification_only:
        metadata["modification_only_sections"] = sorted(modification_only)
    if extraction_failures:
        metadata["extraction_failures"] = extraction_failures
    results, dropped_results = _build_reported_results(raw_results or [])
    if dropped_results:
        metadata["reported_results_dropped"] = dropped_results
    for key, value in (postprocess_audit or {}).items():
        if value:
            metadata[key] = value
    assessment = _apply_core_gaps(_build_methodology_assessment(validation), core_gaps or [])
    if assessment is not None:
        # The model sometimes lists a pillar as missing that has extracted rules.
        populated = {
            name for name in PILLAR_NAMES if getattr(pillars_obj, name).rules
        }
        assessment.key_missing_components = [
            c for c in assessment.key_missing_components if c not in populated
        ]

    return StrategySpecification(
        paper_id=paper_id,
        extracted_by=ExtractionMethod.LLM_ASSISTED,
        completeness_class=completeness,
        component_coverage=_build_coverage_map(all_pillars),
        pillars=pillars_obj,
        modifications=modifications,
        reported_results=results,
        extraction_metadata=metadata,
        missing_components=_build_missing_components(all_pillars, not_found),
        methodology_assessment=assessment,
        extraction_audit=audit,
        notes=notes,
    )


# ---------------------------------------------------------------------------
# Main pipeline entry point
# ---------------------------------------------------------------------------

async def run_extraction_pipeline(
    paper_id: UUID,
    package_dir: Path,
    budget_manager: BudgetManager,
    config: ExtractionConfig | None = None,
) -> PipelineResult:
    """
    Run the full three-call extraction pipeline for one paper.

    Args:
        paper_id: UUID of the paper being extracted.
        package_dir: Path to the Research Document Package directory.
        budget_manager: LLM budget manager — all calls go through this.
        config: Extraction configuration. Loads from strategy.json if None.

    Returns:
        PipelineResult with spec (or partial spec) and audit trail.
    """
    if config is None:
        config_path = Path("config/strategy.json")
        config = ExtractionConfig.from_json(config_path)

    result = PipelineResult(paper_id=paper_id)
    paper_id_str = str(paper_id)

    progress.report("reading")
    # --- Load package ---
    abstract, full_text, sections_data = _load_package(package_dir)

    # --- Layout facts plain text extraction loses (split digits) ---
    split_numbers: dict[int, list[str]] = {}
    pdf_path = next(iter(sorted(package_dir.glob("*.pdf"))), None)
    if config.pdf_layout_checks and pdf_path and full_text:
        try:
            split_numbers = find_split_numbers(pdf_path)
        except Exception as e:  # a layout check must never stop an extraction
            logger.warning("Paper %s: PDF layout check failed: %s", paper_id_str, e)
    equation_pages = unreliable_equation_pages(full_text) if config.pdf_layout_checks else set()

    if config.pdf_layout_checks and pdf_path and full_text:
        try:
            equation_pages |= display_equation_pages(pdf_path)
        except Exception as e:
            logger.warning("Paper %s: equation page check failed: %s", paper_id_str, e)

    pictured = (pictured_figures(pdf_path)
                if config.pdf_layout_checks and pdf_path else [])
    if pictured:
        logger.warning(
            "Paper %s: %d captioned figures/tables are pictures and are not read (pages %s)",
            paper_id_str, len(pictured), sorted({f["page"] for f in pictured}),
        )

    # --- Re-segment from text.txt by the paper's own headings ---
    if config.resegment_from_text and full_text:
        resegmented = segment_text(full_text)
        if resegmented:
            sections_data = resegmented
            result.segmentation = "text_headings"
    logger.info("Paper %s: segmentation=%s", paper_id_str, result.segmentation)

    sections_data = merge_short_sections(sections_data, config.min_section_chars)
    sections_data = annotate_split_numbers(sections_data, split_numbers)

    # --- Formulas: rebuild from character positions; images only as backup ---
    layout_formulas: list[dict] = []
    image_pages = set(equation_pages)
    if config.formula_from_layout and pdf_path and equation_pages:
        try:
            layout_formulas, image_pages = equations_from_layout(pdf_path, equation_pages)
        except Exception as e:  # fall back to images for every equation page
            logger.warning("Paper %s: equation rebuild failed: %s", paper_id_str, e)
        logger.info("Paper %s: %d equations rebuilt from layout; pages needing images: %s",
                    paper_id_str, len(layout_formulas), sorted(image_pages))
    formula_result = FormulaResult(pages_skipped=sorted(image_pages))
    if config.formula_transcription and pdf_path and image_pages:
        formula_result = await transcribe_formulas(
            pdf_path, image_pages, budget_manager,
            model=config.formula_model,
            max_pages=config.formula_max_pages,
            pages_per_call=config.formula_pages_per_call,
            dpi=config.formula_dpi,
            max_tokens=config.formula_max_tokens,
            paper_id=paper_id_str,
        )
    page_formulas = layout_formulas + formula_result.formulas
    sections_data = attach_formulas(sections_data, page_formulas)

    # --- Load and detect sections ---
    raw_sections = load_sections_from_package(sections_data)
    logger.info("Paper %s: loaded %d sections", paper_id_str, len(raw_sections))

    # Build formula quality map for audit
    formula_quality_map = {s.index: s.formula_quality for s in raw_sections}

    # --- Section quality filter ---
    filtered_sections, filtered_indices = filter_sections(
        raw_sections, min_chars=config.min_section_chars
    )

    # --- Full-text fallback ---
    used_fallback = False
    if not filtered_sections:
        if config.fallback_to_full_text and full_text:
            logger.warning(
                "Paper %s: all sections filtered or missing — "
                "falling back to text.txt chunking",
                paper_id_str,
            )
            filtered_sections = chunk_full_text(
                text=full_text,
                chunk_size_chars=config.full_text_chunk_size_chars,
                overlap_chars=config.full_text_chunk_overlap_chars,
            )
            used_fallback = True
            result.used_full_text_fallback = True
        else:
            logger.error(
                "Paper %s: no sections and fallback disabled — extraction failed",
                paper_id_str,
            )
            result.extraction_failed = True
            result.error = "No sections available and full-text fallback disabled."
            return result

    # --- Section size guard ---
    sections = apply_size_guard(
        filtered_sections,
        max_tokens=config.max_section_tokens,
    )
    # Extraction sees each section whole. The size guard's parts share one index,
    # so keying them by index would keep only the LAST part and silently drop the
    # rest of the section (equations included). Routing still sees the parts.
    sections_by_index = {s.index: s for s in filtered_sections}

    # --- Call 1: Section Router ---
    progress.report("routing")
    logger.info("Paper %s: running Call 1 — Section Router", paper_id_str)
    routing = await route_sections(
        sections=sections,
        abstract=abstract,
        budget_manager=budget_manager,
        max_tokens=config.routing_max_tokens,
        paper_id=paper_id_str,
    )
    result.routing = routing

    if not routing.success and not routing.routing_map:
        logger.error(
            "Paper %s: routing failed completely — marking extraction_failed",
            paper_id_str,
        )
        result.extraction_failed = True
        result.error = routing.error
        return result

    # --- Keep base pillars out of chapters that only describe modifications.
    # Their test protocol and results are recorded with each modification. ---
    mod_only = modification_only_sections(sections, routing.routing_map)
    effective_map = {
        pillar: (
            indices if pillar == MODIFICATIONS_KEY
            else [i for i in indices if i not in mod_only]
        )
        for pillar, indices in routing.routing_map.items()
    }
    if mod_only:
        logger.info(
            "Paper %s: base pillars exclude modification-only sections %s",
            paper_id_str, sorted(mod_only),
        )

    # --- Call 2: Pillar Extractor ---
    progress.report("extracting", 0, 1)
    logger.info("Paper %s: running Call 2 — Pillar Extractor", paper_id_str)
    try:
        extraction = await extract_all_groups(
            routing_map=effective_map,
            not_found_pillars=routing.not_found,
            sections_by_index=sections_by_index,
            budget_manager=budget_manager,
            pillar_groups=config.pillar_groups,
            max_tokens_per_group=config.extraction_max_tokens_per_group,
            paper_id=paper_id_str,
        )
    except BudgetExhaustedError as e:
        logger.warning(
            "Paper %s: budget exhausted during extraction — saving partial spec",
            paper_id_str,
        )
        result.is_partial = True
        result.error = str(e)
        # Build a minimal validation result for the partial spec
        extraction = ExtractionResult()
        validation = ValidationResult(
            success=False,
            skipped_budget=True,
            methodology_assessment={
                "implementability": "research_only",
                "suitable_for_backtest": False,
                "primary_strength": "Not assessed — budget exhausted.",
                "primary_weakness": "Not assessed — budget exhausted.",
                "key_missing_components": ALL_PILLARS,
                "reason": "Extraction stopped early due to budget exhaustion.",
            },
        )
        audit = _build_audit(
            routing, sections, filtered_indices,
            extraction, validation, formula_quality_map,
        )
        result.spec = _build_spec(
            paper_id, extraction.all_pillars,
            routing.not_found, validation, audit,
            is_partial=True,
            segmentation=result.segmentation,
        )
        result.extraction = extraction
        result.validation = validation
        return result

    result.extraction = extraction

    if extraction.budget_exhausted_mid_paper:
        result.is_partial = True
        logger.warning(
            "Paper %s: partial extraction — completed groups: %s, skipped: %s",
            paper_id_str,
            extraction.completed_groups,
            extraction.skipped_groups,
        )

    # --- One bounded retry if numbered equations were skipped ---
    equation_retry: dict = {}
    if config.retry_missed_equations and not extraction.budget_exhausted_mid_paper:
        equation_retry = await retry_missed_equations(
            extraction, effective_map, sections_by_index,
            budget_manager, config, paper_id_str,
        )
        if equation_retry:
            logger.info("Paper %s: equation retry %s", paper_id_str, equation_retry)

    # --- Verify split labels against the paper text (deterministic) ---
    source_text = "\n".join(s.content for s in sections)
    verified = attach_split_evidence(extraction.all_pillars, source_text)
    if verified:
        logger.info("Paper %s: split labels verified verbatim: %s", paper_id_str, verified)

    # --- Deterministic clean-up (no LLM cost) ---
    pillars = extraction.all_pillars
    sanitized = sanitize_formulas(pillars, extraction.modifications)
    demoted = demote_prose_formulas(pillars, extraction.modifications)
    # de-duplicate first, so a copy is dropped rather than moved next to its original
    removed = dedupe_pillars(pillars)
    analysis = relocate_analysis_rules(pillars, extraction.modifications)
    relocated = relocate_risk_rules(pillars)
    removed += dedupe_pillars(pillars)   # a relocated rule may now repeat one in its new pillar
    renamed = uniquify_rule_ids(pillars)
    ref_changes = fix_source_refs(
        [r for d in pillars.values() if isinstance(d, dict) for r in d.get("rules", []) or []]
        + [r for m in extraction.modifications if isinstance(m, dict)
           for r in m.get("rules", []) or [] if isinstance(r, dict)],
        filtered_sections,
    )
    extension_copies = drop_extension_copies(
        pillars, extraction.modifications, filtered_sections)
    from_readings = apply_page_readings(
        _all_rules(pillars, extraction.modifications), page_formulas)
    from_pages, formulas_unused = check_against_page_readings(
        _all_rules(pillars, extraction.modifications), page_formulas)
    # only a reading from character positions counts as checked; a picture
    # reading is a model's and has been seen to miscopy a symbol
    checked, _ = check_against_page_readings(
        _all_rules(pillars, extraction.modifications), layout_formulas)
    missing_info = find_missing_information(pillars, source_text)
    apply_missing_information(pillars, missing_info)
    core_gaps = core_missing_summary(missing_info)
    missed_equations = equations_not_captured(
        source_text, _all_rules(pillars, extraction.modifications))
    competing = find_competing_definitions(pillars)
    results_missing = result_figures_not_captured(source_text, extraction.reported_results)
    if competing:
        logger.warning("Paper %s: the base rules may mix versions of the strategy: %s",
                       paper_id_str, "; ".join(competing))
    postprocess_audit = {
        "competing_definitions": competing,
        "result_figures_not_captured": results_missing,
        "equation_retry": equation_retry,
        "formulas_sanitized": sanitized,
        "prose_formulas_moved_to_notes": demoted,
        "analysis_relocated": analysis,
        "split_numbers_in_pdf": {str(k): v for k, v in split_numbers.items()},
        "formulas_to_verify": formulas_to_verify(
            [r for r in _all_rules(pillars, extraction.modifications)
             if str(r.get("rule_id")) not in checked], equation_pages),
        "formulas_checked_by_layout": sorted(checked),
        "formulas_matching_page_reading": from_pages,
        "formulas_replaced_by_page_reading": from_readings,
        "page_formulas_not_in_rules": formulas_unused,
        "equations_rebuilt_from_layout": len(layout_formulas),
        "formula_pages_read_from_images": formula_result.pages_read,
        "formula_pages_not_read": formula_result.pages_skipped,
        "equation_pages_without_formula": equation_pages_without_formula(
            _all_rules(pillars, extraction.modifications), equation_pages),
        "risk_rules_relocated": relocated,
        "equations_not_captured": missed_equations,
        "duplicates_removed": removed,
        "extension_copies_removed": extension_copies,
        "pictured_figures": pictured,
        "rule_ids_renamed": renamed,
        "source_refs_corrected": ref_changes,
        "information_not_in_paper": missing_info,
    }
    verified_facts = []
    if verified:
        verified_facts.append(
            f"Split labels verified verbatim in the paper text: {', '.join(map(str, verified))}.")
    if missed_equations:
        verified_facts.append(
            "Numbered equations in the paper that no extracted rule captures "
            f"(the extraction is incomplete): {'; '.join(missed_equations)}.")
    for pillar, msgs in missing_info.items():
        verified_facts.extend(f"{pillar}: {m}" for m in msgs)

    # --- Deterministic Guards (before Call 3, no LLM cost) ---
    progress.report("checking")
    logger.info("Paper %s: running deterministic guards", paper_id_str)
    guard_result = run_deterministic_guards(extraction.all_pillars)
    result.guard_result = guard_result

    if guard_result.has_findings:
        logger.warning(
            "Paper %s: deterministic guards found %d issue(s) — %s",
            paper_id_str,
            guard_result.total_findings,
            guard_result.summary(),
        )

    # --- Call 3: Validation ---
    progress.report("validating")
    logger.info("Paper %s: running Call 3 — Validation", paper_id_str)
    missing_dicts = [
        {
            "pillar": p,
            "status": "absent",
            "note": extraction.all_pillars.get(p, {}).get("missing_note", ""),
        }
        for p in routing.not_found
    ]

    validation = await validate_extraction(
        extracted_pillars=extraction.all_pillars,
        missing_components=missing_dicts,
        not_found_pillars=routing.not_found,
        budget_manager=budget_manager,
        max_tokens=config.validation_max_tokens,
        paper_id=paper_id_str,
        modifications=extraction.modifications,
        verified_facts=verified_facts,
    )
    result.validation = validation

    # --- Assemble audit ---
    audit = _build_audit(
        routing, sections, filtered_indices,
        extraction, validation, formula_quality_map,
    )
    audit.total_input_tokens += formula_result.input_tokens
    audit.total_output_tokens += formula_result.output_tokens

    # --- Assemble spec ---
    result.spec = _build_spec(
        paper_id=paper_id,
        all_pillars=extraction.all_pillars,
        not_found=routing.not_found,
        validation=validation,
        audit=audit,
        is_partial=result.is_partial,
        raw_modifications=extraction.modifications,
        segmentation=result.segmentation,
        modifications_error=extraction.modifications_error,
        modification_only=mod_only,
        postprocess_audit=postprocess_audit,
        core_gaps=core_gaps,
        raw_results=extraction.reported_results,
        extraction_failures={
            **({"formulas": formula_result.error} if formula_result.error else {}),
            **{g.group_name: g.error for g in extraction.group_results
               if not g.success and g.error},
        },
    )
    result.success = True

    logger.info(
        "Paper %s: extraction complete — class=%r partial=%s fallback=%s "
        "tokens_in=%d tokens_out=%d",
        paper_id_str,
        result.spec.completeness_class,
        result.is_partial,
        result.used_full_text_fallback,
        audit.total_input_tokens,
        audit.total_output_tokens,
    )
    return result

# src/quantforge/strategy/models/spec.py
"""
Strategy Specification Pydantic models — Milestone 12.

These models define the in-memory structure of an extracted strategy spec.
They are serialised to JSON and stored on disk; the DB holds only metadata.
"""

from __future__ import annotations

from datetime import datetime, timezone
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

from quantforge.strategy.models.enums import (
    CompletenessClass,
    ComponentCoverage,
    ComponentStatus,
    ExtractionMethod,
    Implementability,
    MissingAction,
    MissingImpact,
    ProvenanceLabel,
    StrategyStatus,
)


# ---------------------------------------------------------------------------
# Rule-level model
# ---------------------------------------------------------------------------


class RuleObject(BaseModel):
    """A single trading rule extracted from a research paper."""

    rule_id: str
    description: str
    provenance: ProvenanceLabel
    source_ref: str  # e.g. "Section 3.2, Equation 4"

    formula: str | None = None
    timeframe: str | None = None
    data_inputs: str | None = None
    evidence: str | None = None   # required when provenance == inferred
    notes: str | None = None

    @field_validator("formula", "timeframe", "data_inputs", "evidence", "notes", mode="before")
    @classmethod
    def join_list_values(cls, value: Any) -> Any:
        """The LLM sometimes returns a list for a text field; join it."""
        if isinstance(value, list):
            return "; ".join(str(v) for v in value)
        return value

    @model_validator(mode="after")
    def evidence_required_for_inferred(self) -> RuleObject:
        if (
            self.provenance == ProvenanceLabel.INFERRED
            and not self.evidence
        ):
            raise ValueError(
                f"Rule {self.rule_id!r}: 'evidence' is required when "
                "provenance is 'inferred'."
            )
        return self


# ---------------------------------------------------------------------------
# Pillar model
# ---------------------------------------------------------------------------


class PillarData(BaseModel):
    """Data for a single strategy pillar."""

    present: bool | str = False   # True, False, or "partial" — kept for backwards compat
    component_status: str | None = None  # uses ComponentStatus values; None means not set
    source_note: str | None = None
    rules: list[RuleObject] = Field(default_factory=list)
    missing_note: str | None = None

    @model_validator(mode="after")
    def validate_present_value(self) -> PillarData:
        if not isinstance(self.present, bool) and self.present != "partial":
            raise ValueError(
                "'present' must be True, False, or the string 'partial'."
            )
        return self

    @model_validator(mode="after")
    def validate_component_status(self) -> PillarData:
        if self.component_status is not None:
            valid = {s.value for s in ComponentStatus}
            if self.component_status not in valid:
                raise ValueError(
                    f"'component_status' must be one of {sorted(valid)}, "
                    f"got {self.component_status!r}."
                )
        return self


# ---------------------------------------------------------------------------
# Paper-stated modification
# ---------------------------------------------------------------------------

PILLAR_NAMES = (
    "market_regime", "market_eligibility", "asset_selection", "entry_signal",
    "position_sizing", "risk_management", "exit", "portfolio", "backtesting",
)


class ModificationParameter(BaseModel):
    """A numeric setting, range, or count the paper states for a modification."""

    name: str
    value: str
    source_ref: str | None = None

    @field_validator("value", mode="before")
    @classmethod
    def value_to_text(cls, value: Any) -> Any:
        """Numbers, ranges, and lists all become text."""
        if isinstance(value, (list, tuple)):
            return "; ".join(str(v) for v in value)
        if value is not None and not isinstance(value, str):
            return str(value)
        return value


class ReportedResult(BaseModel):
    """
    A performance number the paper reports. Not a rule: it is what a replication
    backtest can be compared against.
    """

    metric: str
    value: str                    # exactly as printed
    subject: str                  # the strategy, portfolio or benchmark measured
    period: str | None = None     # only when the paper ties one to this number
    provenance: ProvenanceLabel = ProvenanceLabel.EXPLICIT
    source_ref: str
    evidence: str | None = None

    @field_validator("value", "metric", "subject", "period", mode="before")
    @classmethod
    def to_text(cls, value: Any) -> Any:
        if isinstance(value, (list, tuple)):
            return "; ".join(str(v) for v in value)
        if value is not None and not isinstance(value, str):
            return str(value)
        return value

    @model_validator(mode="after")
    def check_provenance(self) -> ReportedResult:
        if self.provenance == ProvenanceLabel.QUANTFORGE_ADDED:
            raise ValueError("A reported result cannot be 'quantforge_added': it is the paper's number.")
        if self.provenance == ProvenanceLabel.INFERRED and not self.evidence:
            raise ValueError("'evidence' is required when provenance is 'inferred'.")
        return self


class ModificationObject(BaseModel):
    """
    A change to the paper's base strategy that the paper itself proposes and tests.

    Distinct from a QuantForge variant: the paper wrote it, so its rules carry
    explicit/inferred provenance. It is recorded beside the base pillars rather
    than inside them because it is an alternative to, not part of, the base rules.
    """

    modification_id: str
    title: str
    description: str
    affected_pillars: list[str] = Field(default_factory=list)
    rules: list[RuleObject] = Field(default_factory=list)
    source_ref: str
    reported_outcome: str | None = None   # what the paper says happened
    rationale: str | None = None          # why the paper made the change, in its words
    parameters: list[ModificationParameter] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_modification(self) -> ModificationObject:
        unknown = [p for p in self.affected_pillars if p not in PILLAR_NAMES]
        if unknown:
            raise ValueError(
                f"Modification {self.modification_id!r}: unknown pillar(s) {unknown}."
            )
        bad = [
            r.rule_id for r in self.rules
            if r.provenance == ProvenanceLabel.QUANTFORGE_ADDED
        ]
        if bad:
            raise ValueError(
                f"Modification {self.modification_id!r}: 'quantforge_added' rules "
                f"are not allowed in paper-stated modifications. Found: {bad}"
            )
        return self


# ---------------------------------------------------------------------------
# Missing component
# ---------------------------------------------------------------------------


class MissingComponent(BaseModel):
    """A pillar that is absent or only partially covered."""

    pillar: str
    status: str    # "absent" | "partial"
    impact: MissingImpact
    description: str
    implication: str
    recommended_action: MissingAction

    @model_validator(mode="after")
    def validate_status(self) -> MissingComponent:
        if self.status not in {"absent", "partial"}:
            raise ValueError(
                f"MissingComponent.status must be 'absent' or 'partial', "
                f"got {self.status!r}"
            )
        return self


# ---------------------------------------------------------------------------
# Methodology assessment
# ---------------------------------------------------------------------------


class MethodologyAssessment(BaseModel):
    """High-level assessment of a strategy's methodology."""

    implementability: Implementability
    suitable_for_backtest: bool
    primary_strength: str
    primary_weakness: str
    key_missing_components: list[str] = Field(default_factory=list)
    reason: str


# ---------------------------------------------------------------------------
# Component coverage map
# ---------------------------------------------------------------------------


class ComponentCoverageMap(BaseModel):
    """Coverage level for each of the nine strategy pillars."""

    market_regime: ComponentCoverage = ComponentCoverage.ABSENT
    market_eligibility: ComponentCoverage = ComponentCoverage.ABSENT
    asset_selection: ComponentCoverage = ComponentCoverage.ABSENT
    entry_signal: ComponentCoverage = ComponentCoverage.ABSENT
    position_sizing: ComponentCoverage = ComponentCoverage.ABSENT
    risk_management: ComponentCoverage = ComponentCoverage.ABSENT
    exit: ComponentCoverage = ComponentCoverage.ABSENT
    portfolio: ComponentCoverage = ComponentCoverage.ABSENT
    backtesting: ComponentCoverage = ComponentCoverage.ABSENT


# ---------------------------------------------------------------------------
# Nine-pillar container
# ---------------------------------------------------------------------------


class StrategyPillars(BaseModel):
    """All nine strategy pillars."""

    market_regime: PillarData = Field(default_factory=PillarData)
    market_eligibility: PillarData = Field(default_factory=PillarData)
    asset_selection: PillarData = Field(default_factory=PillarData)
    entry_signal: PillarData = Field(default_factory=PillarData)
    position_sizing: PillarData = Field(default_factory=PillarData)
    risk_management: PillarData = Field(default_factory=PillarData)
    exit: PillarData = Field(default_factory=PillarData)
    portfolio: PillarData = Field(default_factory=PillarData)
    backtesting: PillarData = Field(default_factory=PillarData)


# ---------------------------------------------------------------------------
# Extraction audit (Section 9.1 of STRATEGY_SCHEMA.md)
# ---------------------------------------------------------------------------


class ExtractionAudit(BaseModel):
    """Traceability data written by the extraction pipeline."""

    routing_map: dict[str, list[int]] = Field(default_factory=dict)
    sections_used: list[int] = Field(default_factory=list)
    sections_skipped: list[int] = Field(default_factory=list)
    sections_filtered_too_short: list[int] = Field(default_factory=list)
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    extraction_date: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


# ---------------------------------------------------------------------------
# Top-level spec
# ---------------------------------------------------------------------------


class StrategySpecification(BaseModel):
    """
    The full extracted strategy specification for one paper.

    Rules with provenance='quantforge_added' are forbidden in a base spec
    (they may appear only in StrategyVariant.added_rules).
    """

    strategy_id: UUID = Field(default_factory=uuid4)
    paper_id: UUID
    version: int = 1
    variant: str = "base"

    status: StrategyStatus = StrategyStatus.DRAFT
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    extracted_by: ExtractionMethod
    reviewed_by: str | None = None

    completeness_class: CompletenessClass
    component_coverage: ComponentCoverageMap = Field(
        default_factory=ComponentCoverageMap
    )

    notes: str | None = None
    pillars: StrategyPillars = Field(default_factory=StrategyPillars)
    modifications: list[ModificationObject] = Field(default_factory=list)
    reported_results: list[ReportedResult] = Field(default_factory=list)
    missing_components: list[MissingComponent] = Field(default_factory=list)
    methodology_assessment: MethodologyAssessment | None = None

    extraction_metadata: dict[str, Any] = Field(default_factory=dict)
    extraction_audit: ExtractionAudit | None = None

    def iter_rules(self) -> Iterator[tuple[str, RuleObject]]:
        """Yield (location, rule) for every pillar rule and modification rule."""
        for name in PILLAR_NAMES:
            for rule in getattr(self.pillars, name).rules:
                yield name, rule
        for mod in self.modifications:
            for rule in mod.rules:
                yield f"modifications/{mod.modification_id}", rule

    @model_validator(mode="after")
    def no_quantforge_added_rules_in_base(self) -> StrategySpecification:
        """
        Base specs must not contain quantforge_added rules.
        Those belong exclusively in StrategyVariant.added_rules.
        """
        if self.variant != "base":
            return self

        pillar_map: dict[str, PillarData] = {
            "market_regime": self.pillars.market_regime,
            "market_eligibility": self.pillars.market_eligibility,
            "asset_selection": self.pillars.asset_selection,
            "entry_signal": self.pillars.entry_signal,
            "position_sizing": self.pillars.position_sizing,
            "risk_management": self.pillars.risk_management,
            "exit": self.pillars.exit,
            "portfolio": self.pillars.portfolio,
            "backtesting": self.pillars.backtesting,
        }
        bad: list[str] = []
        for pillar_name, pillar_data in pillar_map.items():
            for rule in pillar_data.rules:
                if rule.provenance == ProvenanceLabel.QUANTFORGE_ADDED:
                    bad.append(
                        f"{pillar_name}/{rule.rule_id}"
                    )
        if bad:
            raise ValueError(
                "Base specs must not contain 'quantforge_added' rules. "
                f"Found in: {bad}"
            )
        return self


# ---------------------------------------------------------------------------
# Variant model
# ---------------------------------------------------------------------------


class StrategyVariant(BaseModel):
    """
    A named variant of a base strategy spec.
    Only variants may carry quantforge_added rules.
    """

    variant_id: str
    based_on_strategy_id: UUID
    based_on_version: int
    description: str
    added_rules: list[RuleObject] = Field(default_factory=list)
    modified_rules: list[dict[str, Any]] = Field(default_factory=list)
    rationale: str

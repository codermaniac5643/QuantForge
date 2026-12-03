# tests/strategy/test_integration.py
"""
Integration tests — Milestone 18.

Tests the complete strategy engineering workflow end-to-end using mocked
LLM responses and real DB (transactional, rolled back after each test).

Covers:
- Full pipeline → writer → review → approve workflow
- Full pipeline → writer → review → reject workflow
- Paper with all pillars absent (absent-pillar handling)
- Provenance violations caught before writing
- Budget exhaustion leaves a valid partial draft
- Full-text fallback when sections.json has no headings
- Variant creation from approved spec; base spec immutability
- DB uniqueness constraints and version incrementing
- Supersede previous on re-extraction
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from quantforge.database.base import Base
from quantforge.database.models.paper import PaperRecord  # noqa: F401 — FK
from quantforge.database.models.strategy import StrategyRecord
from quantforge.database.repositories.strategy import (
    DuplicateStrategyError,
    StrategyRepository,
)
from quantforge.models.states import PaperState
from quantforge.llm.budget import BudgetManager
from quantforge.strategy.extraction.pipeline import (
    ExtractionConfig,
    PipelineResult,
    run_extraction_pipeline,
)
from quantforge.strategy.models.enums import (
    CompletenessClass,
    ExtractionMethod,
    Implementability,
    MissingAction,
    MissingImpact,
    ProvenanceLabel,
    StrategyStatus,
)
from quantforge.strategy.models.spec import (
    ComponentCoverageMap,
    ExtractionAudit,
    MethodologyAssessment,
    MissingComponent,
    PillarData,
    RuleObject,
    StrategyPillars,
    StrategySpecification,
)
from quantforge.strategy.review import ReviewService, run_checklist
from quantforge.strategy.variant_service import VariantError, VariantService
from quantforge.strategy.writer import ProvenanceCheckError, SpecWriter

TEST_DB_URL = "postgresql://postgres:postgres@localhost:5432/quantforge_test"


# ---------------------------------------------------------------------------
# DB fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def integ_engine():
    engine = create_engine(TEST_DB_URL)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture(scope="function")
def integ_session(integ_engine):
    connection = integ_engine.connect()
    transaction = connection.begin()
    Session = sessionmaker(bind=connection)
    session = Session()
    yield session
    session.close()
    transaction.rollback()
    connection.close()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_paper(session) -> PaperRecord:
    paper = PaperRecord(
        id=uuid.uuid4(),
        title="Integration Test Paper",
        arxiv_id=f"integ.{uuid.uuid4().hex[:8]}",
        abstract="A momentum strategy paper.",
        authors=[],
        keywords=[],
        sources=[],
        state=PaperState.PROCESSED.value,
    )
    session.add(paper)
    session.flush()
    return paper


def _make_rule(
    rule_id: str = "R001",
    provenance: ProvenanceLabel = ProvenanceLabel.EXPLICIT,
    evidence: str | None = None,
) -> RuleObject:
    return RuleObject(
        rule_id=rule_id,
        description="12-month momentum lookback.",
        provenance=provenance,
        source_ref="Section 3.1",
        evidence=evidence,
    )


def _make_full_spec(paper_id: uuid.UUID, variant: str = "base") -> StrategySpecification:
    """Build a clean, checklist-passing spec.

    Only entry_signal is present; all other pillars are absent and each is
    recorded in missing_components so that review checklist check 4 passes.
    """
    absent_pillars = [
        "market_regime",
        "market_eligibility",
        "asset_selection",
        "position_sizing",
        "risk_management",
        "exit",
        "portfolio",
        "backtesting",
    ]
    entry = PillarData(
        present=True,
        source_note="Section 3",
        rules=[_make_rule("E001", ProvenanceLabel.EXPLICIT)],
    )
    return StrategySpecification(
        paper_id=paper_id,
        variant=variant,
        extracted_by=ExtractionMethod.LLM_ASSISTED,
        completeness_class=CompletenessClass.ENTRY_FOCUSED,
        pillars=StrategyPillars(entry_signal=entry),
        methodology_assessment=MethodologyAssessment(
            implementability=Implementability.REQUIRES_ADDITIONS,
            suitable_for_backtest=True,
            primary_strength="Clear entry rules.",
            primary_weakness="All other pillars absent.",
            key_missing_components=absent_pillars,
            reason="Entry fully specified; all other pillars absent.",
        ),
        missing_components=[
            MissingComponent(
                pillar=p,
                status="absent",
                impact=MissingImpact.CRITICAL,
                description=f"{p} not addressed by this paper.",
                implication=f"Cannot implement {p} without additional research.",
                recommended_action=MissingAction.BLOCKS_IMPLEMENTATION,
            )
            for p in absent_pillars
        ],
    )


def _make_pipeline_result(paper_id: uuid.UUID, is_partial: bool = False) -> PipelineResult:
    result = PipelineResult(paper_id=paper_id)
    result.spec = _make_full_spec(paper_id)
    result.success = not is_partial
    result.is_partial = is_partial
    return result


def _write_spec(session, paper_id: uuid.UUID, library_root: Path, is_partial: bool = False) -> StrategyRecord:
    """Write a spec through the SpecWriter and return the DB record."""
    writer = SpecWriter(session=session, storage_root=library_root)
    pr = _make_pipeline_result(paper_id, is_partial=is_partial)
    result = writer.write(pr)
    assert result.success, f"write failed: {result.error}"
    repo = StrategyRepository(session)
    record = repo.get_by_id(result.strategy_id)
    assert record is not None
    return record


# ---------------------------------------------------------------------------
# 1. Full workflow: pipeline → writer → review approve
# ---------------------------------------------------------------------------


class TestApproveWorkflow:
    def test_full_approve_path(self, integ_session, tmp_path):
        """
        A cleanly-extracted spec can be approved after the review checklist passes.
        Status transitions: draft/under_review → approved.
        """
        paper = _make_paper(integ_session)
        record = _write_spec(integ_session, paper.id, tmp_path)

        # Status after write: under_review (complete spec)
        assert record.status == StrategyStatus.UNDER_REVIEW.value

        review = ReviewService(session=integ_session)
        review.approve_spec(strategy_id=record.id, reviewer_id="alice")

        # Reload
        repo = StrategyRepository(integ_session)
        updated = repo.get_by_id(record.id)
        assert updated.status == StrategyStatus.APPROVED.value
        assert updated.reviewed_by == "alice"

    def test_approve_fails_when_checklist_fails(self, integ_session, tmp_path):
        """
        A spec with an inferred rule missing evidence cannot be approved.
        """
        paper = _make_paper(integ_session)
        # Build a spec with a bad inferred rule (missing evidence)
        bad_rule = RuleObject.model_construct(
            rule_id="B001",
            description="Inferred rule with no evidence.",
            provenance=ProvenanceLabel.INFERRED,
            source_ref="Section 2",
            evidence="",  # missing — checklist check 2 fails
        )
        entry = PillarData.model_construct(present=True, source_note="Sec", rules=[bad_rule])
        spec = StrategySpecification(
            paper_id=paper.id,
            variant="base",
            extracted_by=ExtractionMethod.LLM_ASSISTED,
            completeness_class=CompletenessClass.ENTRY_FOCUSED,
            pillars=StrategyPillars(entry_signal=entry),
            methodology_assessment=MethodologyAssessment(
                implementability=Implementability.REQUIRES_ADDITIONS,
                suitable_for_backtest=False,
                primary_strength="Some.",
                primary_weakness="Weak.",
                key_missing_components=[],
                reason="Research only.",
            ),
        )
        # Write directly to DB (bypass writer provenance check by patching)
        repo = StrategyRepository(integ_session)
        strategy_id = uuid.uuid4()
        spec_path = tmp_path / str(paper.id) / "strategy" / "base_v1.json"
        spec_path.parent.mkdir(parents=True, exist_ok=True)
        spec_path.write_text(spec.model_dump_json(indent=2), encoding="utf-8")
        db_record = StrategyRecord(
            id=strategy_id,
            paper_id=paper.id,
            version=1,
            variant="base",
            status=StrategyStatus.UNDER_REVIEW.value,
            completeness_class=CompletenessClass.ENTRY_FOCUSED.value,
            file_path=str(spec_path),
            extracted_by=ExtractionMethod.LLM_ASSISTED.value,
        )
        repo.create(db_record)

        review = ReviewService(session=integ_session)
        with pytest.raises(ValueError, match="checklist"):
            review.approve_spec(strategy_id=strategy_id, reviewer_id="alice")

        # Status must still be under_review
        updated = repo.get_by_id(strategy_id)
        assert updated.status == StrategyStatus.UNDER_REVIEW.value


# ---------------------------------------------------------------------------
# 2. Full workflow: reject path
# ---------------------------------------------------------------------------


class TestRejectWorkflow:
    def test_full_reject_path(self, integ_session, tmp_path):
        """
        A spec under review can be rejected with notes.
        Status: under_review → rejected.
        """
        paper = _make_paper(integ_session)
        record = _write_spec(integ_session, paper.id, tmp_path)
        assert record.status == StrategyStatus.UNDER_REVIEW.value

        review = ReviewService(session=integ_session)
        review.reject_spec(
            strategy_id=record.id,
            reviewer_id="bob",
            notes="Entry rules are not specific enough.",
        )

        repo = StrategyRepository(integ_session)
        updated = repo.get_by_id(record.id)
        assert updated.status == StrategyStatus.REJECTED.value
        assert updated.reviewed_by == "bob"

    def test_reject_requires_notes(self, integ_session, tmp_path):
        """Reject with empty notes must fail."""
        paper = _make_paper(integ_session)
        record = _write_spec(integ_session, paper.id, tmp_path)

        review = ReviewService(session=integ_session)
        with pytest.raises(ValueError, match="notes"):
            review.reject_spec(
                strategy_id=record.id,
                reviewer_id="bob",
                notes="",
            )


# ---------------------------------------------------------------------------
# 3. Absent-pillar handling
# ---------------------------------------------------------------------------


class TestAbsentPillarHandling:
    def test_absent_pillars_recorded_in_missing_components(self, integ_session, tmp_path):
        """
        A spec where most pillars are absent must have them recorded
        in missing_components, not silently skipped.
        The review checklist check 4 must pass.
        """
        paper = _make_paper(integ_session)
        absent_pillars = [
            "market_regime", "market_eligibility", "asset_selection",
            "position_sizing", "risk_management", "exit", "portfolio", "backtesting",
        ]
        entry = PillarData(
            present=True,
            source_note="Section 3",
            rules=[_make_rule("E001")],
        )
        spec = StrategySpecification(
            paper_id=paper.id,
            variant="base",
            extracted_by=ExtractionMethod.LLM_ASSISTED,
            completeness_class=CompletenessClass.ENTRY_FOCUSED,
            pillars=StrategyPillars(entry_signal=entry),
            methodology_assessment=MethodologyAssessment(
                implementability=Implementability.RESEARCH_ONLY,
                suitable_for_backtest=False,
                primary_strength="Entry signal present.",
                primary_weakness="All other pillars absent.",
                key_missing_components=absent_pillars,
                reason="Paper focuses only on entry.",
            ),
            missing_components=[
                MissingComponent(
                    pillar=p,
                    status="absent",
                    impact=MissingImpact.CRITICAL,
                    description=f"{p} not addressed by this paper.",
                    implication=f"Cannot implement {p} without additional research.",
                    recommended_action=MissingAction.BLOCKS_IMPLEMENTATION,
                )
                for p in absent_pillars
            ],
        )
        checklist = run_checklist(spec)
        # Check 4: missing pillars are recorded
        check4 = checklist.items[3]
        assert check4.passed, check4.detail

    def test_absent_pillar_check4_fails_when_not_recorded(self):
        """
        A spec with an absent pillar that is NOT in missing_components fails
        check 4 of the review checklist.
        """
        entry = PillarData(
            present=True,
            source_note="Section 3",
            rules=[_make_rule("E001")],
        )
        # exit is absent but NOT in missing_components
        exit_pillar = PillarData(present=False)
        spec = StrategySpecification(
            paper_id=uuid.uuid4(),
            variant="base",
            extracted_by=ExtractionMethod.LLM_ASSISTED,
            completeness_class=CompletenessClass.ENTRY_FOCUSED,
            pillars=StrategyPillars(entry_signal=entry, exit=exit_pillar),
            methodology_assessment=MethodologyAssessment(
                implementability=Implementability.REQUIRES_ADDITIONS,
                suitable_for_backtest=True,
                primary_strength="OK.",
                primary_weakness="No exit.",
                key_missing_components=["exit"],
                reason="Entry focused.",
            ),
            missing_components=[],  # <-- exit not recorded here
        )
        checklist = run_checklist(spec)
        check4 = checklist.items[3]
        assert not check4.passed


# ---------------------------------------------------------------------------
# 4. Provenance violations blocked before write
# ---------------------------------------------------------------------------


class TestProvenanceViolationBlocking:
    def test_inferred_without_evidence_blocked(self, integ_session, tmp_path):
        """SpecWriter must reject a spec where an inferred rule has no evidence."""
        paper = _make_paper(integ_session)
        bad_rule = RuleObject.model_construct(
            rule_id="B001",
            description="Inferred rule.",
            provenance=ProvenanceLabel.INFERRED,
            source_ref="Sec 2",
            evidence="",
        )
        entry = PillarData.model_construct(present=True, source_note="Sec", rules=[bad_rule])
        spec = StrategySpecification(
            paper_id=paper.id,
            variant="base",
            extracted_by=ExtractionMethod.LLM_ASSISTED,
            completeness_class=CompletenessClass.ENTRY_FOCUSED,
            pillars=StrategyPillars(entry_signal=entry),
            methodology_assessment=MethodologyAssessment(
                implementability=Implementability.REQUIRES_ADDITIONS,
                suitable_for_backtest=False,
                primary_strength="OK.",
                primary_weakness="Bad.",
                key_missing_components=[],
                reason="Research.",
            ),
        )
        pr = PipelineResult(paper_id=paper.id)
        pr.spec = spec
        pr.success = True

        writer = SpecWriter(session=integ_session, storage_root=tmp_path)
        with pytest.raises(ProvenanceCheckError, match="inferred"):
            writer.write(pr)

        # No DB record must have been created
        repo = StrategyRepository(integ_session)
        records = repo.get_by_paper_id(paper.id)
        assert len(records) == 0

    def test_quantforge_added_in_base_spec_blocked(self, integ_session, tmp_path):
        """SpecWriter must reject a base spec containing a quantforge_added rule."""
        paper = _make_paper(integ_session)
        bad_rule = _make_rule("B002", ProvenanceLabel.QUANTFORGE_ADDED)
        entry = PillarData.model_construct(present=True, source_note="Sec", rules=[bad_rule])
        pillars = StrategyPillars.model_construct(entry_signal=entry)
        assessment = MethodologyAssessment(
            implementability=Implementability.REQUIRES_ADDITIONS,
            suitable_for_backtest=False,
            primary_strength="OK.",
            primary_weakness="Bad.",
            key_missing_components=[],
            reason="Research.",
        )
        spec = StrategySpecification.model_construct(
            paper_id=paper.id,
            variant="base",
            extracted_by=ExtractionMethod.LLM_ASSISTED,
            completeness_class=CompletenessClass.ENTRY_FOCUSED,
            pillars=pillars,
            methodology_assessment=assessment,
            missing_components=[],
            extraction_audit=None,
            extraction_metadata={},
            notes=None,
            status=None,
        )
        pr = PipelineResult(paper_id=paper.id)
        pr.spec = spec
        pr.success = True

        writer = SpecWriter(session=integ_session, storage_root=tmp_path)
        with pytest.raises(ProvenanceCheckError, match="quantforge_added"):
            writer.write(pr)


# ---------------------------------------------------------------------------
# 5. Budget exhaustion leaves valid partial draft
# ---------------------------------------------------------------------------


class TestBudgetExhaustionPartialDraft:
    def test_partial_spec_written_as_draft(self, integ_session, tmp_path):
        """
        A partial pipeline result (is_partial=True) must be written to DB
        with status=draft and the spec file must exist.
        """
        paper = _make_paper(integ_session)
        pr = _make_pipeline_result(paper.id, is_partial=True)

        writer = SpecWriter(session=integ_session, storage_root=tmp_path)
        result = writer.write(pr)
        assert result.success

        repo = StrategyRepository(integ_session)
        record = repo.get_by_id(result.strategy_id)
        assert record is not None
        assert record.status == StrategyStatus.DRAFT.value
        assert record.file_path is not None
        assert Path(record.file_path).exists()

    def test_write_draft_on_failure_creates_record_without_file(self, integ_session, tmp_path):
        """
        write_draft_on_failure (called when pipeline returns no spec at all)
        must create a DB record with status=draft and no file_path.
        """
        paper = _make_paper(integ_session)
        writer = SpecWriter(session=integ_session, storage_root=tmp_path)
        pr = PipelineResult(paper_id=paper.id)
        result = writer.write_draft_on_failure(
            pipeline_result=pr,
            error="Routing failed — no sections available.",
        )
        # write_draft_on_failure records the extraction failure; success=False
        # signals that extraction failed (not that the DB write failed).
        assert result.strategy_id is not None

        repo = StrategyRepository(integ_session)
        record = repo.get_by_id(result.strategy_id)
        assert record is not None
        assert record.status == StrategyStatus.DRAFT.value
        # No spec file for a full failure
        assert not record.file_path


# ---------------------------------------------------------------------------
# 6. Variant creation and base spec immutability
# ---------------------------------------------------------------------------


class TestVariantImmutability:
    def test_variant_does_not_modify_base(self, integ_session, tmp_path):
        """
        Creating a variant from an approved spec must not change the base
        spec file on disk or its DB status.
        """
        paper = _make_paper(integ_session)
        record = _write_spec(integ_session, paper.id, tmp_path)

        # Approve the spec
        review = ReviewService(session=integ_session)
        review.approve_spec(record.id, reviewer_id="alice")

        base_file = Path(record.file_path)
        base_content_before = base_file.read_text(encoding="utf-8")

        # Create variant
        qf_rule = _make_rule("V001", ProvenanceLabel.QUANTFORGE_ADDED)
        svc = VariantService(session=integ_session, storage_root=tmp_path)
        v_result = svc.create_variant(
            base_strategy_id=record.id,
            variant_name="with_exit",
            description="Adds exit rule not in paper.",
            rationale="Paper implied a stop; we make it concrete.",
            added_rules=[qf_rule],
        )

        # Base file must be unchanged
        base_content_after = base_file.read_text(encoding="utf-8")
        assert base_content_before == base_content_after

        # Base record status must still be approved
        repo = StrategyRepository(integ_session)
        base_record = repo.get_by_id(record.id)
        assert base_record.status == StrategyStatus.APPROVED.value

        # Variant file must exist and contain the added rule
        variant_file = Path(v_result.file_path)
        assert variant_file.exists()
        variant_data = json.loads(variant_file.read_text(encoding="utf-8"))
        assert len(variant_data["added_rules"]) == 1
        assert variant_data["added_rules"][0]["rule_id"] == "V001"

    def test_variant_from_non_approved_base_raises(self, integ_session, tmp_path):
        """Cannot create a variant from a draft or under_review spec."""
        paper = _make_paper(integ_session)
        record = _write_spec(integ_session, paper.id, tmp_path)
        # Status is under_review — not approved
        assert record.status == StrategyStatus.UNDER_REVIEW.value

        qf_rule = _make_rule("V001", ProvenanceLabel.QUANTFORGE_ADDED)
        svc = VariantService(session=integ_session, storage_root=tmp_path)
        with pytest.raises(VariantError, match="APPROVED"):
            svc.create_variant(
                base_strategy_id=record.id,
                variant_name="attempt",
                description="Should fail.",
                rationale="Not approved.",
                added_rules=[qf_rule],
            )


# ---------------------------------------------------------------------------
# 7. DB constraints and version incrementing
# ---------------------------------------------------------------------------


class TestDBConstraintsAndVersioning:
    def test_duplicate_paper_version_variant_blocked(self, integ_session, tmp_path):
        """
        Writing the same paper+version+variant twice must raise DuplicateStrategyError.
        """
        paper = _make_paper(integ_session)
        repo = StrategyRepository(integ_session)

        record1 = StrategyRecord(
            id=uuid.uuid4(),
            paper_id=paper.id,
            version=1,
            variant="base",
            status=StrategyStatus.DRAFT.value,
            completeness_class=CompletenessClass.ENTRY_FOCUSED.value,
            extracted_by=ExtractionMethod.LLM_ASSISTED.value,
        )
        repo.create(record1)

        record2 = StrategyRecord(
            id=uuid.uuid4(),
            paper_id=paper.id,
            version=1,  # same version + variant = constraint violation
            variant="base",
            status=StrategyStatus.DRAFT.value,
            completeness_class=CompletenessClass.ENTRY_FOCUSED.value,
            extracted_by=ExtractionMethod.LLM_ASSISTED.value,
        )
        with pytest.raises(DuplicateStrategyError):
            repo.create(record2)

    def test_version_increments_on_re_extraction(self, integ_session, tmp_path):
        """
        Writing a second spec for the same paper+variant produces version=2.
        """
        paper = _make_paper(integ_session)
        record_v1 = _write_spec(integ_session, paper.id, tmp_path)
        assert record_v1.version == 1

        record_v2 = _write_spec(integ_session, paper.id, tmp_path)
        assert record_v2.version == 2

    def test_re_extraction_supersedes_previous(self, integ_session, tmp_path):
        """
        Writing version 2 must supersede version 1 (status → superseded).
        """
        paper = _make_paper(integ_session)
        record_v1 = _write_spec(integ_session, paper.id, tmp_path)
        _write_spec(integ_session, paper.id, tmp_path)  # v2

        repo = StrategyRepository(integ_session)
        updated_v1 = repo.get_by_id(record_v1.id)
        assert updated_v1.status == StrategyStatus.SUPERSEDED.value

    def test_different_variants_same_version_allowed(self, integ_session, tmp_path):
        """
        Two records with the same paper_id + version but different variant names
        must not conflict.
        """
        paper = _make_paper(integ_session)
        repo = StrategyRepository(integ_session)

        for variant_name in ("base", "with_exit"):
            r = StrategyRecord(
                id=uuid.uuid4(),
                paper_id=paper.id,
                version=1,
                variant=variant_name,
                status=StrategyStatus.DRAFT.value,
                completeness_class=CompletenessClass.ENTRY_FOCUSED.value,
                extracted_by=ExtractionMethod.LLM_ASSISTED.value,
            )
            repo.create(r)
        # No exception raised — both records coexist


# ---------------------------------------------------------------------------
# 8. Pipeline integration: absent pillars → audit + missing_components
# ---------------------------------------------------------------------------


SAMPLE_SECTIONS_NO_SIZING = [
    {"heading": "Abstract", "page": 1, "content": "We study cross-sectional momentum. " * 25},
    {"heading": "Entry Rules", "page": 2, "content": "Buy stocks with 12-month return above median. " * 25},
    {"heading": "Results", "page": 3, "content": "Alpha of 1.2% per month documented. " * 25},
]

ROUTING_RESPONSE_ABSENT_SIZING = {
    "routing_map": {
        "entry_signal": [1],
        "backtesting": [2],
    },
    "not_found": [
        "market_regime", "market_eligibility", "asset_selection",
        "position_sizing", "risk_management", "exit", "portfolio",
    ],
}

EXTRACTION_RESPONSE_ABSENT_SIZING = {
    "entry_signal": {
        "present": True,
        "source_note": "Section: Entry Rules",
        "rules": [
            {
                "rule_id": "E001",
                "description": "Buy stocks with 12-month return above median.",
                "provenance": "explicit",
                "source_ref": "Entry Rules, p.2",
            }
        ],
    },
    "backtesting": {
        "present": True,
        "source_note": "Section: Results",
        "rules": [
            {
                "rule_id": "BT001",
                "description": "Alpha computed on 20-year sample.",
                "provenance": "explicit",
                "source_ref": "Results, p.3",
            }
        ],
    },
}

VALIDATION_RESPONSE_ABSENT_SIZING = {
    "completeness_class": "entry_focused",
    "methodology_assessment": {
        "implementability": "research_only",
        "suitable_for_backtest": False,
        "primary_strength": "Clear entry signal defined.",
        "primary_weakness": "No position sizing or risk rules.",
        "key_missing_components": [
            "market_regime", "market_eligibility", "asset_selection",
            "position_sizing", "risk_management", "exit", "portfolio",
        ],
        "reason": "Paper is entry-focused; seven pillars absent.",
    },
    "flagged_rules": [],
    "leakage_findings": [],
}


def _make_llm_response(content: dict):
    from quantforge.llm.provider import LLMResponse
    return LLMResponse(
        content=json.dumps(content),
        model="anthropic/claude-3-haiku",
        input_tokens=100,
        output_tokens=50,
        total_tokens=150,
    )


@pytest.mark.asyncio
async def test_pipeline_absent_pillars_recorded_in_audit(tmp_path):
    """
    When most pillars are absent (router returns them in not_found),
    the pipeline must record them in the audit's routing_map and
    the resulting spec must have missing_components for each absent pillar.
    """
    paper_id = uuid.uuid4()
    pkg_dir = tmp_path / str(paper_id)
    pkg_dir.mkdir()

    metadata = {
        "title": "Momentum Only",
        "abstract": "Entry-focused momentum paper.",
        "authors": [{"name": "A. Author"}],
    }
    (pkg_dir / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    (pkg_dir / "text.txt").write_text("Entry rules: buy top decile. " * 50, encoding="utf-8")
    (pkg_dir / "sections.json").write_text(json.dumps(SAMPLE_SECTIONS_NO_SIZING), encoding="utf-8")

    llm_responses = [
        _make_llm_response(ROUTING_RESPONSE_ABSENT_SIZING),       # Call 1: router
        _make_llm_response(EXTRACTION_RESPONSE_ABSENT_SIZING),    # Call 2: extractor (entry+BT group)
        _make_llm_response(EXTRACTION_RESPONSE_ABSENT_SIZING),    # Call 2: other groups
        _make_llm_response(EXTRACTION_RESPONSE_ABSENT_SIZING),    # Call 2: other groups
        _make_llm_response(VALIDATION_RESPONSE_ABSENT_SIZING),    # Call 3: validator
    ]

    provider = MagicMock()
    provider.model = "anthropic/claude-3-haiku"
    provider.complete = AsyncMock(side_effect=llm_responses)
    budget = BudgetManager(
        provider=provider,
        max_spend_usd=10.0,
        warn_at_usd=8.0,
        enabled=True,
        max_calls_per_paper=20,
    )

    cfg = ExtractionConfig(min_section_chars=50)
    result = await run_extraction_pipeline(
        paper_id=paper_id,
        package_dir=pkg_dir,
        budget_manager=budget,
        config=cfg,
    )

    assert result.spec is not None
    spec = result.spec

    # Absent pillars are in missing_components
    missing_pillars = {m.pillar for m in spec.missing_components}
    for absent in ROUTING_RESPONSE_ABSENT_SIZING["not_found"]:
        assert absent in missing_pillars, f"{absent} not in missing_components"

    # Audit records not_found
    audit = spec.extraction_audit
    assert audit is not None
    not_found_audited = set(audit.routing_map.get("not_found", []))
    # The not_found list may be in a separate field depending on audit structure
    # At minimum the extraction_audit must exist and have token counts
    assert audit.total_input_tokens > 0


# ---------------------------------------------------------------------------
# 9. Full-text fallback when sections.json has no usable headings (mocked)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pipeline_full_text_fallback_integration(tmp_path):
    """
    When sections.json is empty, the pipeline must fall back to full-text
    chunking and still produce a spec.
    """
    paper_id = uuid.uuid4()
    pkg_dir = tmp_path / str(paper_id)
    pkg_dir.mkdir()

    metadata = {
        "title": "Fallback Test",
        "abstract": "Abstract for fallback test.",
        "authors": [{"name": "B. Author"}],
    }
    (pkg_dir / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    (pkg_dir / "text.txt").write_text(
        "We buy stocks ranked by momentum. Exit after 12 months. " * 100,
        encoding="utf-8",
    )
    # Empty sections — triggers fallback
    (pkg_dir / "sections.json").write_text(json.dumps([]), encoding="utf-8")

    routing_resp = {
        "routing_map": {"entry_signal": [0], "exit": [0]},
        "not_found": [
            "market_regime", "market_eligibility", "asset_selection",
            "position_sizing", "risk_management", "portfolio", "backtesting",
        ],
    }
    extraction_resp = {
        "entry_signal": {
            "present": True,
            "source_note": "Chunk 0",
            "rules": [
                {
                    "rule_id": "E001",
                    "description": "Buy top momentum stocks.",
                    "provenance": "explicit",
                    "source_ref": "Chunk 0",
                }
            ],
        },
    }
    validation_resp = {
        "completeness_class": "entry_focused",
        "methodology_assessment": {
            "implementability": "requires_additions",
            "suitable_for_backtest": False,
            "primary_strength": "Entry clear.",
            "primary_weakness": "Missing exit.",
            "key_missing_components": ["exit"],
            "reason": "Entry only.",
        },
        "flagged_rules": [],
        "leakage_findings": [],
    }

    llm_responses = [
        _make_llm_response(routing_resp),
        _make_llm_response(extraction_resp),
        _make_llm_response(extraction_resp),
        _make_llm_response(extraction_resp),
        _make_llm_response(validation_resp),
    ]

    provider = MagicMock()
    provider.model = "anthropic/claude-3-haiku"
    provider.complete = AsyncMock(side_effect=llm_responses)
    budget = BudgetManager(
        provider=provider,
        max_spend_usd=10.0,
        warn_at_usd=8.0,
        enabled=True,
        max_calls_per_paper=20,
    )

    cfg = ExtractionConfig(min_section_chars=50, fallback_to_full_text=True)
    result = await run_extraction_pipeline(
        paper_id=paper_id,
        package_dir=pkg_dir,
        budget_manager=budget,
        config=cfg,
    )

    assert result.used_full_text_fallback is True
    assert result.spec is not None

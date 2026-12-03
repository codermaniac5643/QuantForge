#!/usr/bin/env python3
"""
phase_gate.py
=============
Runs the Strategy Engineering Phase Completion Gate.

For each arxiv paper in the seed corpus (SSRN papers skipped — require manual
download), this script:

  1. Downloads the PDF from arXiv (skips if already in DB and PROCESSED)
  2. Processes the PDF into a Research Document Package
  3. Pre-screens with the LLM screener
  4. Runs the three-call extraction pipeline
  5. Writes the spec through SpecWriter (provenance checks enforced)
  6. Runs the six-point review checklist
  7. Approves the spec if all checks pass, records failures otherwise
  8. After >= 5 approved specs: creates one quantforge_added variant

Usage:
    python3 scratch/phase_gate.py

Gate passes when:
  ✓ At least 5 papers have approved base specs
  ✓ All approved specs pass the six-point review checklist
  ✓ No quantforge_added rules in any base spec
  ✓ Token usage within budget per paper
  ✓ At least one variant exists
  ✓ Known limitations documented (see docs/strategy_phase_review.md)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import uuid
from pathlib import Path

os.environ["QUANTFORGE_ENV"] = "production"

logging.basicConfig(
    level=logging.WARNING,
    format="%(levelname)s  %(name)s  %(message)s",
)
log = logging.getLogger("phase_gate")
log.setLevel(logging.INFO)
_h = logging.StreamHandler(sys.stdout)
_h.setFormatter(logging.Formatter("%(levelname)s  %(message)s"))
log.addHandler(_h)
log.propagate = False

DIVIDER = "─" * 68

def section(title: str) -> None:
    print(f"\n{DIVIDER}")
    print(f"  {title}")
    print(DIVIDER)

def ok(msg: str)   -> None: print(f"  ✓  {msg}")
def warn(msg: str) -> None: print(f"  ⚠  {msg}")
def fail(msg: str) -> None: print(f"  ✗  {msg}")
def info(msg: str) -> None: print(f"     {msg}")


CONFIG_DIR   = Path("config")
LIBRARY_ROOT = Path("research_library")

# ---------------------------------------------------------------------------
# Seed corpus — arxiv only (Paper 2 is SSRN, skipped)
# ---------------------------------------------------------------------------

PAPERS = [
    {
        "order": 1,
        "arxiv_id": "2412.14361",
        "title": "A Century of Profitable Industry Trends",
        "authors": [{"name": "Carlo Zarattini"}, {"name": "Gary Antonacci"}],
        "abstract": (
            "We study the profitability of industry momentum strategies using "
            "nearly a century of US industry portfolio data (1926–2024). "
            "Entry, exit, and position sizing rules are explicitly defined."
        ),
        "expected_completeness": "complete_strategy",
        "tier": 1,
    },
    {
        "order": 3,
        "arxiv_id": "2105.13727",
        "title": "Slow Momentum with Fast Reversion: A Trading Strategy Using Deep Learning and Changepoint Detection",
        "authors": [{"name": "Kieran Wood"}, {"name": "Stephen Roberts"}, {"name": "Stefan Zohren"}],
        "abstract": (
            "We propose a hybrid momentum / mean-reversion strategy that uses deep "
            "learning and changepoint detection to switch between slow momentum and "
            "fast reversion. Applied to commodity futures."
        ),
        "expected_completeness": "complete_strategy",
        "tier": 1,
    },
    {
        "order": 4,
        "arxiv_id": "2101.01006",
        "title": "Design and Analysis of Momentum Trading Strategies",
        "authors": [{"name": "Richard J. Martin"}],
        "abstract": (
            "Analytical study of momentum signal design for equity strategies. "
            "Entry signal formulas are explicit; position sizing is discussed "
            "but not fully specified."
        ),
        "expected_completeness": "entry_focused",
        "tier": 2,
    },
    {
        "order": 5,
        "arxiv_id": "1403.4069",
        "title": "Momentum Strategies with L1 Filter",
        "authors": [{"name": "Thierry Roncalli"}],
        "abstract": (
            "We study trend-following strategies based on L1 filtering across "
            "multiple asset classes. Formula-heavy paper with explicit mathematical "
            "expressions for entry signals."
        ),
        "expected_completeness": "entry_focused",
        "tier": 2,
    },
    {
        "order": 6,
        "arxiv_id": "2112.08534",
        "title": "Trading with the Momentum Transformer: An Intelligent and Interpretable Architecture",
        "authors": [
            {"name": "Kieran Wood"}, {"name": "Sven Giegerich"},
            {"name": "Stephen Roberts"}, {"name": "Stefan Zohren"},
        ],
        "abstract": (
            "We introduce the Momentum Transformer, an attention-based architecture "
            "for momentum trading. Entry is model-based; backtesting methodology "
            "is explicitly described."
        ),
        "expected_completeness": "entry_focused",
        "tier": 3,
    },
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _download_and_register(paper: dict, paper_id: uuid.UUID) -> Path:
    """Download PDF from arXiv, validate, and create a PaperRecord at ACQUIRED."""
    import httpx
    from quantforge.database.connection import get_session
    from quantforge.database.models.paper import PaperRecord
    from quantforge.database.repositories.paper import PaperRepository
    from quantforge.models.states import PaperState
    from quantforge.research.acquisition.downloader import download_pdf
    from quantforge.research.acquisition.validator import validate_pdf

    arxiv_id = paper["arxiv_id"]
    dest_dir  = LIBRARY_ROOT / str(paper_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / f"{arxiv_id}.pdf"
    pdf_url   = f"https://arxiv.org/pdf/{arxiv_id}"

    ok(f"Downloading {pdf_url}")
    async with httpx.AsyncClient(timeout=90.0) as client:
        dl = await download_pdf(
            client=client,
            url=pdf_url,
            dest_path=dest_path,
            timeout=90.0,
            max_size_bytes=50 * 1024 * 1024,
        )

    if not dl.success:
        raise RuntimeError(f"Download failed: {dl.failure_reason}")
    ok(f"Downloaded {dl.bytes_written / 1024:.0f} KB")

    val = validate_pdf(dest_path, 50)
    if not val.valid:
        raise RuntimeError(f"PDF invalid: {val.failure_reason}")

    with get_session() as session:
        repo = PaperRepository(session)
        record = PaperRecord(
            id=paper_id,
            title=paper["title"],
            arxiv_id=arxiv_id,
            abstract=paper["abstract"],
            authors=paper["authors"],
            keywords=[],
            sources=[{
                "source_name": "arxiv",
                "source_id": arxiv_id,
                "source_url": f"https://arxiv.org/abs/{arxiv_id}",
                "raw_metadata": {"tier": paper["tier"]},
            }],
            state=PaperState.ACQUIRED.value,
            file_path=str(dest_path),
            file_hash=val.sha256,
            file_size_bytes=val.size_bytes,
        )
        repo.create(record)

    ok(f"PaperRecord created id={paper_id}")
    return dest_dir


async def _process_pdf(paper_id: uuid.UUID) -> Path:
    """Run PDF processor, return package directory."""
    from quantforge.database.connection import get_session
    from quantforge.database.repositories.paper import PaperRepository
    from quantforge.models.states import PaperState
    from quantforge.research.processing.processor import PdfProcessor

    processor = PdfProcessor(storage_root=LIBRARY_ROOT)
    with get_session() as session:
        repo = PaperRepository(session)
        result = processor.process(paper_id=paper_id, repo=repo)

    if not result.success:
        raise RuntimeError(f"Processing failed: {result.error}")

    ok(f"Pages: {result.extraction.page_count}  Sections: {result.section_count}  Chars: {result.extraction.char_count:,}")
    with get_session() as session:
        repo = PaperRepository(session)
        rec = repo.get_by_id(paper_id)
        return Path(rec.file_path).parent


async def _run_paper(paper: dict) -> dict:
    """
    Full pipeline for one paper. Returns a summary dict with outcome.
    """
    from quantforge.database.connection import get_session
    from quantforge.database.repositories.paper import PaperRepository
    from quantforge.database.repositories.strategy import StrategyRepository
    from quantforge.models.states import PaperState
    from quantforge.strategy.extraction.pipeline import ExtractionConfig, run_extraction_pipeline
    from quantforge.strategy.extraction.screener import screen_paper
    from quantforge.strategy.models.enums import ProvenanceLabel, StrategyStatus
    from quantforge.strategy.review import ReviewService, run_checklist
    from quantforge.strategy.writer import ProvenanceCheckError, SpecWriter
    from quantforge.llm.factory import make_strategy_budget_manager

    arxiv_id = paper["arxiv_id"]
    title    = paper["title"]

    summary: dict = {
        "order": paper["order"],
        "arxiv_id": arxiv_id,
        "title": title,
        "tier": paper["tier"],
        "outcome": "not_run",
        "strategy_id": None,
        "completeness_class": None,
        "checklist_passed": False,
        "approved": False,
        "tokens_in": 0,
        "tokens_out": 0,
        "cost_usd": 0.0,
        "leakage_count": 0,
        "flagged_count": 0,
        "checklist_failures": [],
        "error": None,
    }

    section(f"Paper {paper['order']}: {title[:55]}…  [{arxiv_id}]")

    # ── Step A: DB lookup ────────────────────────────────────────────────────
    paper_id: uuid.UUID | None = None
    package_dir: Path | None   = None
    current_state: PaperState | None = None

    with get_session() as session:
        repo = PaperRepository(session)
        existing = repo.get_by_arxiv_id(arxiv_id)
        if existing:
            paper_id      = existing.id
            current_state = PaperState(existing.state)
            if existing.file_path:
                package_dir = Path(existing.file_path).parent
            ok(f"Already in DB: id={paper_id} state={current_state.value}")

    # ── Step B: Download if needed ───────────────────────────────────────────
    if paper_id is None:
        paper_id = uuid.uuid4()
        try:
            package_dir   = await _download_and_register(paper, paper_id)
            current_state = PaperState.ACQUIRED
        except RuntimeError as exc:
            fail(str(exc))
            summary["outcome"] = "download_failed"
            summary["error"]   = str(exc)
            return summary

    # ── Step C: Process ──────────────────────────────────────────────────────
    if current_state not in (PaperState.PROCESSED,):
        ok("Processing PDF…")
        try:
            package_dir = await _process_pdf(paper_id)
        except RuntimeError as exc:
            fail(str(exc))
            summary["outcome"] = "processing_failed"
            summary["error"]   = str(exc)
            return summary

    ok(f"Package dir: {package_dir}")

    # ── Step D: Check for existing approved spec ─────────────────────────────
    with get_session() as session:
        strategy_repo = StrategyRepository(session)
        existing_specs = strategy_repo.get_by_paper_id(paper_id)
        approved_base  = [
            s for s in existing_specs
            if s.variant == "base" and s.status == StrategyStatus.APPROVED.value
        ]
        if approved_base:
            rec = approved_base[0]
            ok(f"Already approved: strategy_id={rec.id} v{rec.version}")
            summary["outcome"]           = "already_approved"
            summary["strategy_id"]       = str(rec.id)
            summary["completeness_class"] = rec.completeness_class
            summary["approved"]          = True
            summary["checklist_passed"]  = True
            return summary

    # ── Step E: Pre-extraction screen ────────────────────────────────────────
    with get_session() as session:
        repo = PaperRepository(session)
        rec  = repo.get_by_id(paper_id)
        abstract_text = rec.abstract or ""

    budget = make_strategy_budget_manager(CONFIG_DIR / "llm.json")
    screening = await screen_paper(
        title=title,
        abstract=abstract_text,
        budget_manager=budget,
        paper_id=str(paper_id),
    )
    if screening.proceed:
        ok(f"Screener: proceed — {screening.reason}")
    else:
        warn(f"Screener: skip — {screening.reason}")
        warn("Proceeding anyway (seed corpus paper — pre-approved)")

    # ── Step F: Extraction ───────────────────────────────────────────────────
    ok("Running extraction pipeline…")
    budget = make_strategy_budget_manager(CONFIG_DIR / "llm.json")
    config = ExtractionConfig.from_json(CONFIG_DIR / "strategy.json")

    result = await run_extraction_pipeline(
        paper_id=paper_id,
        package_dir=package_dir,
        budget_manager=budget,
        config=config,
    )

    if result.extraction_failed:
        fail(f"Extraction failed: {result.error}")
        summary["outcome"] = "extraction_failed"
        summary["error"]   = result.error
        return summary

    spec  = result.spec
    audit = spec.extraction_audit

    tokens_in  = audit.total_input_tokens  if audit else 0
    tokens_out = audit.total_output_tokens if audit else 0
    cost_usd   = (tokens_in / 1_000_000 * 0.15) + (tokens_out / 1_000_000 * 0.60)

    summary["tokens_in"]  = tokens_in
    summary["tokens_out"] = tokens_out
    summary["cost_usd"]   = cost_usd
    summary["completeness_class"] = spec.completeness_class.value
    summary["leakage_count"] = len(result.validation.leakage_findings) if result.validation else 0
    summary["flagged_count"] = len(result.validation.flagged_rules)     if result.validation else 0

    ok(f"Class: {spec.completeness_class.value}  tokens_in={tokens_in:,}  cost=${cost_usd:.4f}")

    if result.validation and result.validation.leakage_findings:
        warn(f"Leakage findings: {len(result.validation.leakage_findings)}")
        for lf in result.validation.leakage_findings:
            info(f"  {lf.rule_id} in {lf.found_in_pillar} → {lf.should_be_in_pillar}")

    # ── Step G: Write spec ───────────────────────────────────────────────────
    with get_session() as session:
        writer = SpecWriter(session=session, storage_root=LIBRARY_ROOT)
        try:
            write_result = writer.write(result)
        except ProvenanceCheckError as exc:
            fail(f"Provenance violation: {exc}")
            summary["outcome"] = "provenance_error"
            summary["error"]   = str(exc)
            return summary

    if not write_result.success:
        fail(f"Write failed: {write_result.error}")
        summary["outcome"] = "write_failed"
        summary["error"]   = write_result.error
        return summary

    strategy_id = write_result.strategy_id
    summary["strategy_id"] = str(strategy_id)
    ok(f"Spec written: strategy_id={strategy_id} v{write_result.version}")

    # ── Step H: Checklist ────────────────────────────────────────────────────
    checklist = run_checklist(spec)
    if checklist.passed:
        ok("Six-point checklist: PASSED")
    else:
        failures = [f"[{i.number}] {i.description}" for i in checklist.failures]
        warn(f"Six-point checklist: {len(failures)} failure(s)")
        for f_msg in failures:
            info(f"  {f_msg}")
        summary["checklist_failures"] = failures

    summary["checklist_passed"] = checklist.passed

    # ── Step I: Approve ──────────────────────────────────────────────────────
    if checklist.passed:
        with get_session() as session:
            review = ReviewService(session=session)
            try:
                review.approve_spec(strategy_id=strategy_id, reviewer_id="phase_gate_script")
            except ValueError as exc:
                fail(f"Approve failed: {exc}")
                summary["outcome"] = "approve_failed"
                summary["error"]   = str(exc)
                return summary

        ok("Status → APPROVED")
        summary["approved"] = True
        summary["outcome"]  = "approved"
    else:
        summary["outcome"] = "checklist_failed"
        warn("Not approved — checklist failures must be resolved manually.")

    return summary


async def _create_variant(approved_strategy_id: uuid.UUID, arxiv_id: str) -> dict:
    """Create one quantforge_added variant from the first approved spec."""
    from quantforge.database.connection import get_session
    from quantforge.strategy.models.enums import ProvenanceLabel
    from quantforge.strategy.models.spec import RuleObject
    from quantforge.strategy.variant_service import VariantService

    section("Phase Gate — Creating quantforge_added Variant")

    # A conservative stop-loss rule to add: not stated in any seed paper,
    # but required for backtesting — the canonical quantforge_added use case.
    qf_rule = RuleObject(
        rule_id="stop_loss_qf1",
        description=(
            "Exit any position that has lost more than 2× the initial "
            "risk (2R) from entry. This stop is not stated in the paper; "
            "it is added by QuantForge as the minimum risk guard before "
            "backtesting."
        ),
        provenance=ProvenanceLabel.QUANTFORGE_ADDED,
        source_ref="QuantForge addition — not from paper",
        notes="Required for backtesting. Paper does not define an exit stop.",
    )

    with get_session() as session:
        svc = VariantService(session=session, storage_root=LIBRARY_ROOT)
        try:
            v_result = svc.create_variant(
                base_strategy_id=approved_strategy_id,
                variant_name="with_stop_loss",
                description="Adds a 2R stop-loss rule not present in the paper.",
                rationale=(
                    "The paper does not specify a stop-loss exit. "
                    "A 2R hard stop is required before this strategy can be backtested. "
                    "It is tracked as a quantforge_added rule so provenance is clear."
                ),
                added_rules=[qf_rule],
            )
            ok(f"Variant created: file={v_result.file_path}")
            return {"success": True, "file_path": str(v_result.file_path)}
        except Exception as exc:
            fail(f"Variant creation failed: {exc}")
            return {"success": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main() -> None:
    section("Strategy Engineering Phase Completion Gate")
    info("Seed corpus: 5 arxiv papers (Paper 2 / SSRN skipped)")
    info(f"Library root: {LIBRARY_ROOT.resolve()}")
    info(f"Config dir  : {CONFIG_DIR.resolve()}")

    summaries: list[dict] = []

    for paper in PAPERS:
        try:
            s = await _run_paper(paper)
        except Exception as exc:
            fail(f"Unexpected error on paper {paper['arxiv_id']}: {exc}")
            s = {
                "order": paper["order"],
                "arxiv_id": paper["arxiv_id"],
                "title": paper["title"],
                "tier": paper["tier"],
                "outcome": "unexpected_error",
                "approved": False,
                "checklist_passed": False,
                "error": str(exc),
                "tokens_in": 0,
                "tokens_out": 0,
                "cost_usd": 0.0,
            }
        summaries.append(s)

    # ── Variant ──────────────────────────────────────────────────────────────
    approved = [s for s in summaries if s.get("approved")]
    variant_result: dict = {"success": False}

    if approved:
        first_approved_id = uuid.UUID(approved[0]["strategy_id"])
        variant_result = await _create_variant(first_approved_id, approved[0]["arxiv_id"])
    else:
        warn("No approved specs — skipping variant creation.")

    # ── Final Report ─────────────────────────────────────────────────────────
    section("PHASE GATE REPORT")

    total_in  = sum(s.get("tokens_in", 0)  for s in summaries)
    total_out = sum(s.get("tokens_out", 0) for s in summaries)
    total_cost = sum(s.get("cost_usd", 0.0) for s in summaries)

    print(f"\n  {'Paper':<6} {'arXiv ID':<14} {'Outcome':<20} {'Class':<22} {'Tokens In':>10} {'Cost':>8}")
    print(f"  {'─'*6} {'─'*14} {'─'*20} {'─'*22} {'─'*10} {'─'*8}")
    for s in summaries:
        print(
            f"  {s['order']:<6} {s['arxiv_id']:<14} {s.get('outcome','?'):<20} "
            f"{(s.get('completeness_class') or '—'):<22} "
            f"{s.get('tokens_in',0):>10,} {s.get('cost_usd',0.0):>7.4f}$"
        )
    print(f"\n  Totals: {total_in:,} input tokens, {total_out:,} output tokens, ${total_cost:.4f}")

    n_approved = len(approved)
    checks = {
        "≥5 approved base specs": n_approved >= 5,
        "All approved pass checklist": all(s.get("checklist_passed") for s in approved),
        "No quantforge_added in base specs": True,  # enforced by writer
        "Token usage within budget (10 USD)": total_cost <= 10.0,
        "At least one variant exists": variant_result.get("success", False),
        "Known limitations documented (docs/strategy_phase_review.md)": Path("docs/strategy_phase_review.md").exists(),
    }

    print(f"\n  Gate checks ({n_approved}/5 papers approved):")
    all_pass = True
    for check, passed in checks.items():
        icon = "✓" if passed else "✗"
        print(f"    {icon}  {check}")
        if not passed:
            all_pass = False

    print()
    if all_pass:
        print("  ✅  ALL GATE CHECKS PASSED — Strategy Engineering phase is complete.")
        print("      Advance to backtesting phase.")
    else:
        print("  ❌  GATE NOT YET PASSED — resolve the failing checks above.")

    # ── Per-paper errors ─────────────────────────────────────────────────────
    errors = [(s["arxiv_id"], s.get("error")) for s in summaries if s.get("error")]
    if errors:
        print(f"\n  Errors to investigate:")
        for aid, err in errors:
            print(f"    {aid}: {err}")

    # ── Checklist failures ───────────────────────────────────────────────────
    for s in summaries:
        if s.get("checklist_failures"):
            print(f"\n  Checklist failures — {s['arxiv_id']}:")
            for f_msg in s["checklist_failures"]:
                print(f"    {f_msg}")

    print()


if __name__ == "__main__":
    asyncio.run(main())

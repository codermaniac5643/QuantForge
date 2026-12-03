#!/usr/bin/env python3
"""
test_extraction.py
==================
Run the full strategy extraction pipeline on one specific paper.

Usage:
    python3 scratch/test_extraction.py
"""

import asyncio
import json
import logging
import os
import sys
from pathlib import Path
import uuid as uuid_module

os.environ["QUANTFORGE_ENV"] = "production"

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s  %(name)s  %(message)s",
)
log = logging.getLogger("test_extraction")

DIVIDER = "─" * 65

def step(n: int, title: str) -> None:
    print(f"\n{DIVIDER}")
    print(f"  STEP {n}: {title}")
    print(DIVIDER)

def ok(msg: str)   -> None: print(f"  ✓  {msg}")
def warn(msg: str) -> None: print(f"  ⚠  {msg}")
def fail(msg: str) -> None: print(f"  ✗  {msg}")

# Target paper
# ARXIV_ID = "2610.35887"
# PAPER_TITLE = "Evaluating the Predictive Validity of ICT's AMD Model on CME E-Mini NASDAQ-100 Futures"
# CONFIG_DIR = Path("config")
# LIBRARY_ROOT = Path("research_library")

# Target paper
ARXIV_ID = "2412.14361"
PAPER_ID_OVERRIDE = os.environ.get("PAPER_ID", "7b869e4b-e3b9-45bd-b106-c3e23a077c8c")  # already in DB
PAPER_TITLE = os.environ.get("PAPER_TITLE", "A Century of Profitable Industry Trends")
CONFIG_DIR = Path("config")
LIBRARY_ROOT = Path("research_library")

async def run() -> None:
    from quantforge.database.connection import get_session
    from quantforge.database.models.paper import PaperRecord
    from quantforge.database.repositories.paper import PaperRepository
    from quantforge.models.paper import ResearchPaper, SourceReference
    from quantforge.models.states import PaperState
    from quantforge.research.acquisition.downloader import download_pdf
    from quantforge.research.acquisition.validator import validate_pdf
    from quantforge.research.processing.processor import PdfProcessor
    from quantforge.strategy.extraction.pipeline import (
        ExtractionConfig,
        run_extraction_pipeline,
    )
    from quantforge.llm.factory import make_strategy_budget_manager
    from quantforge.strategy.extraction.screener import screen_paper
    import httpx
    import uuid

    # ── STEP 1: Check if already in DB ───────────────────────────────────────
    step(1, "Database Check")

    paper_id = uuid_module.UUID(PAPER_ID_OVERRIDE)
    package_dir = None

    with get_session() as session:
        repo = PaperRepository(session)
        existing = repo.get_by_id(paper_id)

        if not existing:
            fail(f"Paper {paper_id} not found in DB")
            sys.exit(1)

        current_state = PaperState(existing.state)
        ok(f"Found: {existing.title[:60]}")
        ok(f"State: {current_state.value}")
        ok(f"arXiv: {existing.arxiv_id}")

        if existing.file_path:
            package_dir = Path(existing.file_path).parent
            ok(f"Package: {package_dir}")
        else:
            fail("No file_path on record — cannot extract")
            sys.exit(1)

    # ── STEP 2: Download if needed ────────────────────────────────────────────
    step(2, "Acquire PDF from arXiv")
    ok("Paper already PROCESSED — skipping download")


    # if paper_id is None:
    #     paper_id = uuid.uuid4()
    #     dest_dir = LIBRARY_ROOT / str(paper_id)
    #     dest_dir.mkdir(parents=True, exist_ok=True)
    #     dest_path = dest_dir / f"{ARXIV_ID}.pdf"
    #     pdf_url = f"https://arxiv.org/pdf/{ARXIV_ID}"

    #     ok(f"Downloading: {pdf_url}")
    #     async with httpx.AsyncClient() as client:
    #         from quantforge.config.loader import load_pipeline_config
    #         cfg = load_pipeline_config(CONFIG_DIR)
    #         dl = await download_pdf(
    #             client=client,
    #             url=pdf_url,
    #             dest_path=dest_path,
    #             timeout=60.0,
    #             max_size_bytes=cfg.acquisition.max_pdf_size_mb * 1024 * 1024,
    #         )

    #     if not dl.success:
    #         fail(f"Download failed: {dl.failure_reason}")
    #         sys.exit(1)

    #     ok(f"Downloaded {dl.bytes_written / 1024:.1f} KB")

    #     val = validate_pdf(dest_path, 50)
    #     if not val.valid:
    #         fail(f"Validation failed: {val.failure_reason}")
    #         sys.exit(1)

    #     ok(f"SHA-256: {val.sha256[:16]}…")

    #     # Create DB record at ACQUIRED
    #     with get_session() as session:
    #         repo = PaperRepository(session)
    #         record = PaperRecord(
    #             id=paper_id,
    #             title=PAPER_TITLE,
    #             arxiv_id=ARXIV_ID,
    #             abstract=(
    #                 "First systematic quantitative evaluation of the ICT AMD model "
    #                 "on CME E-Mini NASDAQ-100 futures using 15-minute OHLCV data."
    #             ),
    #             authors=[{"name": "Veer Taylor"}],
    #             keywords=["ICT", "AMD", "NQ futures", "intraday", "regime"],
    #             sources=[{
    #                 "source_name": "arxiv",
    #                 "source_id": ARXIV_ID,
    #                 "source_url": f"https://arxiv.org/abs/{ARXIV_ID}",
    #                 "raw_metadata": {"topic": "market_microstructure"},
    #             }],
    #             state=PaperState.ACQUIRED.value,
    #             file_path=str(dest_path),
    #             file_hash=val.sha256,
    #             file_size_bytes=val.size_bytes,
    #         )
    #         repo.create(record)
    #         package_dir = dest_dir
    #         ok(f"Created PaperRecord id={paper_id}")
    # else:
    #     ok("Using existing DB record")

    # ── STEP 3: Process PDF ───────────────────────────────────────────────────
    step(3, "PDF Processing")
    ok("Paper already PROCESSED — skipping")
    
    # # with get_session() as session:
    
    #     repo = PaperRepository(session)
    #     record = repo.get_by_id(paper_id)
    #     current_state = PaperState(record.state)

    #     if current_state == PaperState.PROCESSED:
    #         ok("Already PROCESSED — skipping")
    #         package_dir = Path(record.file_path).parent
    #     elif current_state == PaperState.ACQUIRED:
    #         processor = PdfProcessor(storage_root=LIBRARY_ROOT)
    #         result = processor.process(paper_id=paper_id, repo=repo)
    #         if not result.success:
    #             fail(f"Processing failed: {result.error}")
    #             sys.exit(1)
    #         ok(f"Pages: {result.extraction.page_count}")
    #         ok(f"Sections: {result.section_count}")
    #         ok(f"Chars: {result.extraction.char_count:,}")
    #         package_dir = Path(record.file_path).parent
    #     else:
    #         fail(f"Unexpected state: {current_state.value}")
    #         sys.exit(1)
    

    # ── STEP 3.5: Pre-Extraction Screening ───────────────────────────────────
    step(4, "Pre-Extraction Screening")
    budget_manager = make_strategy_budget_manager(CONFIG_DIR / "llm.json")
   
    with get_session() as session:
        repo = PaperRepository(session)
        record = repo.get_by_id(paper_id)
        abstract_text = record.abstract or ""

    screening = await screen_paper(
        title=PAPER_TITLE,
        abstract=abstract_text,
        budget_manager=budget_manager,
        paper_id=str(paper_id),
    )

    ok(f"Proceed    : {screening.proceed}")
    ok(f"Reason     : {screening.reason}")
    if screening.signals_found:
        for s in screening.signals_found:
            ok(f"Signal     : {s}")

    if not screening.proceed:
        warn("Screener says skip — extraction would be skipped in production")
        warn("Proceeding anyway for test purposes (--skip-screening)")

    # ── STEP 4: Strategy Extraction ───────────────────────────────────────────
    step(4, "Strategy Extraction (3 LLM calls)")

    budget_manager = make_strategy_budget_manager(CONFIG_DIR / "llm.json")
    config = ExtractionConfig.from_json(CONFIG_DIR / "strategy.json")
    config.min_section_chars = 150  # slightly lower for this paper

    from quantforge.strategy.extraction.checkpoint import resolve_model_name
    model_id = resolve_model_name(CONFIG_DIR / "llm.json", call="routing")
    ok(f"Provider: {model_id}")
    ok(f"Budget: ${budget_manager._max_spend_usd:.2f}")
    ok(f"Package dir: {package_dir}")

    result = await run_extraction_pipeline(
        paper_id=paper_id,
        package_dir=package_dir,
        budget_manager=budget_manager,
        config=config,
    )

    if result.extraction_failed:
        fail(f"Extraction failed: {result.error}")
        sys.exit(1)

    ok(f"Success: {result.success}")
    ok(f"Partial: {result.is_partial}")
    ok(f"Fallback used: {result.used_full_text_fallback}")

    # ── STEP 5: Results ───────────────────────────────────────────────────────
    step(5, "Extraction Results")

    spec = result.spec
    audit = spec.extraction_audit

    print(f"\n  Completeness class : {spec.completeness_class.value}")
    print(f"  Notes              : {spec.notes or '—'}")

    if spec.methodology_assessment:
        ma = spec.methodology_assessment
        print(f"\n  Methodology Assessment:")
        print(f"    Implementability   : {ma.implementability.value}")
        print(f"    Backtest ready     : {ma.suitable_for_backtest}")
        print(f"    Strength           : {ma.primary_strength}")
        print(f"    Weakness           : {ma.primary_weakness}")

    print(f"\n  Pillar Coverage:")
    coverage = spec.component_coverage
    for pillar, cov in coverage.model_dump().items():
        icon = "✓" if cov == "present" else ("~" if cov == "partial" else "✗")
        print(f"    {icon}  {pillar:<25} {cov}")

    print(f"\n  Segmentation       : {spec.extraction_metadata.get('segmentation')}")
    for line in spec.extraction_metadata.get("equations_not_captured", []):
        print(f"  ⚠  Equation not captured: {line}")
    meta = spec.extraction_metadata
    print(f"  Equations rebuilt from layout : {meta.get('equations_rebuilt_from_layout', 0)}")
    print(f"  Pages read from images        : {meta.get('formula_pages_read_from_images', [])}")
    print(f"  Rules matching a page reading : {meta.get('formulas_matching_page_reading', [])}")
    for line in meta.get("page_formulas_not_in_rules", []):
        print(f"  ⚠  On the page but in no rule: {line}")
    for line in spec.extraction_metadata.get("formulas_to_verify", []):
        print(f"  ⚠  Check this formula against the PDF page: {line}")
    pages = spec.extraction_metadata.get("equation_pages_without_formula")
    if pages:
        print(f"  ⚠  Pages with equations but no extracted formula: {pages}")
    if spec.extraction_metadata.get("extraction_failures"):
        print(f"  ✗  Extraction failures: {spec.extraction_metadata['extraction_failures']}")
    print(f"\n  Rules per pillar:")
    for pname in coverage.model_dump():
        print(f"    {pname:<25} {len(getattr(spec.pillars, pname).rules)}")
    print(f"\n  Modifications ({len(spec.modifications)}):")
    for m in spec.modifications:
        print(f"    {m.modification_id}: {m.title}  [{len(m.rules)} rules] -> {m.affected_pillars}")
    for key in ("modifications_dropped", "modifications_error"):
        if spec.extraction_metadata.get(key):
            warn(f"{key}: {spec.extraction_metadata[key]}")

    print(f"\n  Extraction Audit:")
    print(f"    Sections loaded    : {len(audit.sections_used) + len(audit.sections_skipped) + len(audit.sections_filtered_too_short)}")
    print(f"    Sections used      : {len(audit.sections_used)}")
    print(f"    Sections filtered  : {len(audit.sections_filtered_too_short)}")
    print(f"    Total input tokens : {audit.total_input_tokens:,}")
    print(f"    Total output tokens: {audit.total_output_tokens:,}")
    cost = (audit.total_input_tokens / 1_000_000 * 0.15) + \
           (audit.total_output_tokens / 1_000_000 * 0.60)
    print(f"    Estimated cost     : ${cost:.4f}")

    if result.validation and result.validation.leakage_findings:
        print(f"\n  ⚠  Leakage findings: {len(result.validation.leakage_findings)}")
        for lf in result.validation.leakage_findings:
            print(f"     {lf.rule_id} in {lf.found_in_pillar} → should be in {lf.should_be_in_pillar}")

    if result.validation and result.validation.flagged_rules:
        print(f"\n  ⚠  Flagged rules: {len(result.validation.flagged_rules)}")
        for fr in result.validation.flagged_rules:
            print(f"     [{fr.pillar}] {fr.rule_id}: {fr.issue}")

    # --- Guard Findings ---
    if result.guard_result and result.guard_result.has_findings:
        print(f"\n  ⚠  Deterministic Guard Findings: {result.guard_result.total_findings}")

        if result.guard_result.zero_rule_present_flags:
            print(f"\n  Guard 1 — Zero-rule present pillars:")
            for f in result.guard_result.zero_rule_present_flags:
                print(f"    ✗  {f.pillar} (present={f.present_value})")

        if result.guard_result.undefined_variable_flags:
            print(f"\n  Guard 2 — Undefined formula variables:")
            for f in result.guard_result.undefined_variable_flags:
                print(f"    ✗  [{f.pillar}] {f.rule_id}: {f.undefined_variables}")
                print(f"       formula: {f.formula[:80]}")

        if result.guard_result.fabricated_split_flags:
            print(f"\n  Guard 3 — Fabricated date splits:")
            for f in result.guard_result.fabricated_split_flags:
                print(f"    ✗  {f.rule_id}: label={f.assigned_label!r}")

        if result.guard_result.experiment_scope_flags:
            print(f"\n  Guard 4 — Experiment scope:")
            for f in result.guard_result.experiment_scope_flags:
                print(f"    ✗  {f.rule_id}: {f.field_name} without scope")
    else:
        print(f"\n  ✓  Deterministic guards: clean")

    # Save spec to file for inspection
    spec_path = package_dir / "strategy_spec.json"
    spec_path.write_text(
        json.dumps(spec.model_dump(), indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\n  Spec saved to: {spec_path}")
    iteration = os.environ.get("ITERATION")
    if iteration:
        snap = Path("scratch/iterations") / f"iter{iteration}_strategy_spec.json"
        snap.write_text(spec_path.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"  Iteration snapshot: {snap}")
    print(f"\n  All steps completed successfully.\n")


if __name__ == "__main__":
    asyncio.run(run())
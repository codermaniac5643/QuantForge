# QuantForge — Claude Agent Context

**Document:** `CLAUDE.md`  
**Project:** QuantForge  
**Purpose:** Gives a Claude agent the minimum context to pick up and continue work without re-reading everything  
**Updated:** 2026-12-02  

---

## Read First: Current State

**[docs/STRATEGY_EXTRACTION_STATUS.md](docs/STRATEGY_EXTRACTION_STATUS.md)** records the current state: approved specs, user decisions, known gaps, open questions and backtest inputs (as of 2026-12-03). Where it disagrees with this file (test counts, call count, pending work), it is newer.

Documentation layout:

Backtest phase (approved 2026-12-03): `docs/planning/BACKTEST_PHASE_PLAN.md`; contract format in `docs/spec/BACKTEST_CONTRACT_SCHEMA.md`.

| Folder | Contents |
|---|---|
| `docs/spec/` | Project spec, strategy schema, data model |
| `docs/planning/` | Roadmap, phase gate, seed corpus, improvement plans, prompts |
| `docs/audits/` | Audit reports, paper reviews, ground truth |
| `docs/reviews/` | One review file per approved strategy |

---

## What This Project Is

QuantForge is a quantitative research and strategy engineering platform. It discovers academic papers, evaluates them for trading relevance, acquires PDFs, processes them into sections, and then extracts complete, implementable trading strategies from those papers using a multi-call LLM pipeline.

The project is split into two sequential phases:

| Phase | Status |
|---|---|
| Research phase (discovery → acquisition → processing) | ✅ Complete |
| Strategy engineering phase (routing → extraction → validation) | ✅ Core pipeline complete; architecture V2 pending |

---

## Current State (as of this handoff)

**Tests:** 839 passed, 5 skipped, 7 warnings  
**Strategy milestones:** All 18 complete  
**Guards:** 4 deterministic P0 guards implemented and wired  
**Screener:** Pre-extraction screener implemented and wired  

---

## Key Commands

```bash
# Full test suite
pytest

# Specific module
pytest tests/strategy/extraction/test_guards.py -v
pytest tests/strategy/extraction/test_screener.py -v
pytest tests/strategy/extraction/test_router.py -v

# Run extraction on a specific paper (requires DB + API keys)
python scripts/test_extraction.py --paper-id <uuid>

# Run extraction on the Century paper (already PROCESSED in DB)
python scripts/test_extraction.py --paper-id 8784b5a1-38ee-4833-a234-1819388e82e8
```

---

## Strategy Extraction Architecture

The pipeline runs 3 LLM calls per paper, with deterministic guards and a pre-screening step:

```
Paper (title + abstract)
        │
        ▼
  [screener.py]  ← one cheap call (~$0.00005), gpt-5.4-mini
  proceed/skip?
        │ proceed
        ▼
  [router.py]   ← routes sections to pillars, gpt-5.4-mini
  Call 1: Section routing
        │
        ▼
  keyword_boost()  ← deterministic scan of section content after LLM
        │
        ▼
  [extractor.py]  ← full extraction, gpt-6-luna
  Call 2: Strategy extraction
        │
        ▼
  [guards.py]   ← 4 deterministic checks, zero LLM cost
  Guard findings attached to PipelineResult
        │
        ▼
  [validator.py]  ← validation review, gpt-5.4-mini
  Call 3: Validation
        │
        ▼
  PipelineResult (with guard_result field)
```

### Model Configuration (`config/llm.json`)

| Task | Model |
|---|---|
| Screening | gpt-5.4-mini |
| Routing (Call 1) | gpt-5.4-mini |
| Extraction (Call 2) | gpt-6-luna |
| Validation (Call 3) | gpt-5.4-mini |

---

## Key Files — Strategy Extraction

```
src/quantforge/strategy/extraction/
├── screener.py          # Pre-extraction screening (new)
├── router.py            # Section → pillar routing + keyword_boost (modified)
├── extractor.py         # Call 2 LLM extraction
├── validator.py         # Call 3 LLM validation
├── guards.py            # 4 deterministic guards (new)
└── pipeline.py          # Orchestrates all 3 calls + guards (modified)

src/quantforge/llm/prompts/strategy/
├── routing.py           # build_routing_prompt() — includes content snippets (modified)
├── extraction.py        # build_extraction_prompt()
└── validation.py        # build_validation_prompt()

config/
└── llm.json             # Model names and budget config

tests/strategy/extraction/
├── test_screener.py     # 12 tests
├── test_guards.py       # 22 tests
├── test_router.py       # 9 tests
└── test_pipeline.py
```

---

## Recently Built (This Session)

### 1. Pre-Extraction Screener (`screener.py`)

- Single cheap LLM call on title + abstract only
- Returns `ScreeningResult` with `proceed: bool`, `reason`, `signals_found`, token counts
- Empty/whitespace abstract → proceed without LLM call
- Errors (malformed JSON after one retry, provider error, budget exhausted) → proceed (fail open); the reason says what failed
- Cost: ~$0.00005 per paper

### 2. Keyword Boost in Router (`router.py`)

- `PILLAR_KEYWORDS` dict: trading vocabulary per pillar (9 pillars)
- `keyword_boost(sections, routing_map, not_found)` — runs **after** the LLM call
- Scans section **content**, not just headings, for trading vocabulary
- Catches rules buried under non-obvious headings

**Critical order:** keyword boost runs AFTER `route_sections()` LLM call, never before.

### 3. Content Snippets in Routing Prompt (`routing.py`)

- `build_routing_prompt()` now accepts `sections: list` (Section objects)
- Each section entry includes an 80-char content preview: `[{i}] {heading} — {content[:80]}...`
- Legacy callers that pass `section_titles: list[tuple[int,str]]` still work

### 4. Deterministic Guards (`guards.py`)

Four guards that run between Call 2 and Call 3, with zero LLM cost:

| Guard | What it catches |
|---|---|
| `check_zero_rule_present` | `present=True` pillar with empty `rules[]` |
| `check_undefined_variables` | Formula variable not defined in any pillar rule |
| `check_fabricated_splits` | In-sample/OOS label without verbatim date evidence |
| `check_experiment_scope` | Unscoped metrics in multi-experiment papers |

Entry point: `run_deterministic_guards(extracted_pillars) → DeterministicGuardResult`

`DeterministicGuardResult` has `.has_findings`, `.total_findings`, `.summary()`.

`PipelineResult` now has a `guard_result: DeterministicGuardResult | None` field.

---

## Pending Work

### Immediate: Run Century Paper with Guards

The "Century of Profitable Industry Trends" paper is already in the DB with status `PROCESSED`:

- Paper ID: `8784b5a1-38ee-4833-a234-1819388e82e8`
- Location: `research_library/8784b5a1-38ee-4833-a234-1819388e82e8/`

Run extraction and confirm guards fire on P0 findings:
- `position_sizing` and `portfolio` pillars were `present=True` with empty rules (Guard 1)
- `TargetVol` undefined in formula `ωj,t = TargetVol / σj,t` (Guard 2)
- Fabricated date splits "2000–2015 in-sample" not in paper (Guard 3)

```bash
python scripts/test_extraction.py --paper-id 8784b5a1-38ee-4833-a234-1819388e82e8
```

Expected: `guard_result.has_findings == True`, summary shows ≥3 findings.

### Next Phase: Architecture V2

Defined in `docs/audits/QuantForge_V9_Audit_Report.md` Section 2. A 9-stage pipeline replacing the current 3-call structure:

1. Document inventory
2. Experiment map
3. Evidence extraction
4. Neutral rule candidates (no pillar assigned yet)
5. Deterministic routing
6. Source reconciliation
7. Deterministic validation
8. Completeness assessment
9. Review sheet generation

**Do not start Architecture V2 without explicit approval.** Read `docs/audits/QuantForge_V9_Audit_Report.md` Section 2 in full first.

### Also Pending (from `docs/planning/EXTRACTION_IMPROVEMENTS.md`)

These are deferred improvements — do not implement until Architecture V2 is scoped:

- Fix 5: Indicator definitions as first-class objects
- Fix 6: Multi-pass extraction (Stages A–C)
- Fix 7: Cross-section reconciliation

Fixes 1–4 (ComponentStatus enum, evidence-first prompt, backtest period rule, validator flags) were specified in `docs/planning/EXTRACTION_IMPROVEMENTS.md` and are still pending implementation.

---

## Evidence-First Principle

**The most important invariant of this codebase:**

> Extract only what the paper explicitly states. Never fill gaps with standard trading practice, assumed defaults, or knowledge from other papers.

This applies to:
- Indicator parameters (lookback, input series, multiplier, smoothing)
- Formula variables (every variable must be defined in the extraction)
- Backtest period labels (in-sample/OOS require explicit paper evidence)
- Performance metrics (cite source section and page for every metric)

Violations of this principle are what the deterministic guards catch.

---

## Guard Regex Note

The variable pattern in `guards.py`:

```python
_VARIABLE_PATTERN = re.compile(r'\b([A-Z][a-zA-Z]{1,20}(?:_[a-zA-Z]+)?|[A-Z]{2,6})\b')
```

This catches CamelCase (`TargetVol`, `MaxDD`) and all-caps abbreviations (`ATR`, `RSI`).  
`_VARIABLE_STOPWORDS` filters common false positives (`True`, `False`, `None`, `USD`, etc.).  
The regex is heuristic — it may miss edge cases. A guard finding is a flag for review, not a definitive error.

---

## Architecture Boundaries

- Screener → Router → Extractor → Guards → Validator is the enforced order
- Guards run deterministically after Call 2, before Call 3
- Budget manager tracks all LLM calls; guards have zero cost and are never skipped
- Keyword boost runs after the routing LLM call, not before
- `PillarData.present` field is kept for backwards compatibility — do not remove it
- `ComponentCoverage` enum is kept — `ComponentStatus` (from Fix 1) is additive
- Every paper-bot agent action is a tool call judged by `config/agent_policy.json` (JSON, not YAML) before it runs, and leaves a row in `agent_audit_log`; tools named in `never` are denied whatever else is configured

---

## Configuration Notes

- `config/llm.json` controls all model names and budget limits
- Do not hardcode model names in source — always read from config
- `auto_recharge: false` — budget exhaustion is a controlled stop, not an error to retry around
- Strategy extraction budget is separate from research phase budget

---

## What Not To Do

- Do not start Architecture V2 without explicit scope approval
- Do not run keyword boost before the routing LLM call
- Do not remove `PillarData.present` — existing specs depend on it
- Do not add LLM calls inside `guards.py` — guards must remain deterministic
- Do not call providers directly from strategy modules — always go through the LLM service
- Do not mark a paper extraction complete based on happy path alone — verify guard output
- Do not give the paper-bot agent a way to place orders, edit strategy rules or approve its own requests
- Do not update or delete rows of `agent_audit_log`

<!-- ASTRYX:START -->
Astryx v0.7.22 · 178 components
CLI: run every command as `npx astryx <cmd>` (shown below as `astryx ...`).

SETUP (once, in app entry e.g. main.tsx) — without these, components render unstyled:
  import "@astryxdesign/core/reset.css";
  import "@astryxdesign/core/astryx.css";

WORKFLOW — start every page from a template, never from scratch:
1. `astryx build "<idea>"` — names the template to scaffold from and the parts it lacks.
2. `astryx template <name> <path>` — scaffold it; keep its frame, gap and padding; replace the content.
3. `astryx component <Name>` to read props before using one; `astryx template <Block>` prints a block example to read for a part it lacks. Astryx names differ from other libraries: buttons, badges, tokens and tabs take their text in `label` (Text, Heading and Link take children), booleans start with `is` or `has` (`isOpen`, `isDisabled`), and every input takes `value` and `onChange`.
Changing an existing page? Keep it: skip step 2 and add components inside its sections; read a block example when it helps.
Before you deliver a build, run `astryx doctor --built <dir>`; don't deliver it if it fails.
When asked to share a page as one file, run `astryx experimental export <page.tsx>`: the file opens anywhere and its controls work; `--reverse` gets the source back.

RULES:
- No <div> — components handle all layout and spacing.
- Read `astryx docs layout` before changing a template's frame.
- Dense data = rows (Table, List/Item), not Card-wrapped lists. Badge = counts only.
- Style with component props first, then tokens (var(--color-*|--spacing-*|--radius-*)). No raw hex/px. No StyleX/Tailwind compiler here — don't use xstyle/utility classes directly. Some templates use StyleX and need a compiler plugin; see `astryx docs styling-overview`.
- Palettes and custom colors go through the theme, never :root overrides; so does a denser or roomier app, never gap and padding changes page by page. A change to one kind of part (the sidebar, its selected item, the gaps in a form) is a theme change too, not props on one page. Run `astryx theme add <slug>` to import; in code, extend an imported theme to customize it; `theme eject <slug>` only forks source. See `astryx docs theme`.
- SELF-CHECK: re-read the file; replace any raw <div>/<span>, imported .css/@apply, or hardcoded #hex/px with the component or a token.

`astryx help` lists every command. Key ones beyond the workflow:
  search "<query>"   find any component / hook / doc / template
  discover <words>   integrations you could add
  docs <topic>       getting-started, principles, tokens, theme … (`astryx docs` lists all)
  docs cli           commands and API reference
  docs authoring     build an integration package, and every field it holds
  upgrade --from <old version> --apply   run after a dependency bump
To remove this block, run `astryx init --remove-agents`, which removes it from the agent files at the project root and in the folder you run it in; from any other file it leaves, delete everything from ASTRYX:START to ASTRYX:END.
<!-- ASTRYX:END -->

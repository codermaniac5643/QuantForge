# QuantForge — Agent Instructions

**Document:** `AGENTS.md`  
**Project:** QuantForge  
**Applies to:** All coding agents working in this repository  
**Current implementation scope:** Research phase complete; Strategy engineering phase active  

---

## 1. Read the Project Documents First

Before planning or modifying code, read:

1. `CLAUDE.md` — current state, architecture, pending work, key commands. Read this first.
2. `docs/spec/PROJECT_SPEC.md` — project intent, principles, research requirements, and scope.
3. `docs/planning/ROADMAP_STRATEGY_ENGINEERING.md` — current milestones, tasks, and acceptance criteria.
4. `docs/audits/QuantForge_V9_Audit_Report.md` — the audit that identified P0 failure classes; defines Architecture V2.
5. `docs/planning/EXTRACTION_IMPROVEMENTS.md` — 7 fixes from paper review; Fixes 1–4 still pending.
6. Any relevant architecture, data-model, schema, or decision documents that exist.
7. The relevant source code and tests before editing an existing component.

Do not assume that a task mentioned in a future phase is currently authorized for implementation.

---

## 2. Current Scope: Strategy Engineering Phase

QuantForge has completed its research phase. **The current scope is strategy extraction — routing, extraction, validation, deterministic guards, and pre-screening.**

### In scope

- Pre-extraction screener (`screener.py`) — improvements and tuning
- Section routing (`router.py`) — keyword boost, prompt improvements
- LLM extraction prompts — evidence-first rules, indicator parameter requirements
- Deterministic guards (`guards.py`) — improvements to existing 4 guards, new guards if justified
- Validation prompts — formula completeness checks, split label checks
- Pipeline orchestration (`pipeline.py`) — integrating new components
- Architecture V2 — **only after explicit scope approval** (read `docs/audits/QuantForge_V9_Audit_Report.md` Section 2)
- ComponentStatus enum (Fix 1 from `docs/planning/EXTRACTION_IMPROVEMENTS.md`) — additive, not replacing
- Evidence-first prompt instructions (Fix 2) — prompt changes with mock tests
- Backtest period extraction rule (Fix 3) — prompt change, mock tests
- Validator formula/split flags (Fix 4) — dataclass + prompt + parse

### Approved on 2026-12-03: backtest phase

The backtest phase in `docs/planning/BACKTEST_PHASE_PLAN.md` is authorised, milestone by milestone. It makes no LLM calls and holds no strategy-specific engine code. The list below still applies to everything that plan does not cover.

### Approved on 2026-12-08: the paper-trading agent

The paper bot and its policy-gated agent (`docs/planning/PAPER_BOT_PLAN.md`, `docs/spec/AGENT_RUNTIME.md`) are authorised. The agent never places or changes a trade, never edits a strategy's rules, and acts only through tools that the policy engine allows. Its model spend is limited by the per-day guard, and it makes no call that skips the guard.

### Out of scope unless explicitly approved

- Strategy execution or signal-generation engines
- Market-data ingestion for backtesting
- Backtesting engines
- Position sizing, portfolio simulation, or trade execution engines
- Strategy optimization or robustness testing engines
- Paper trading, broker integrations, live trading
- Dashboard development
- MCP server/tool exposure
- Unrequested machine-learning components
- Architecture V2 without explicit scope approval

If a task appears to require a future-phase component, explain the dependency and propose a compatible interface or defer it. Do not silently expand scope.

---

## 3. Preserve the Architecture

### Research phase boundaries (unchanged)

- Research discovery is separate from paper acquisition
- Acquisition is separate from document processing
- Document processing is separate from strategy extraction
- Source connectors must not own pipeline orchestration
- Database repositories must not contain source-specific scraping logic
- LLM provider code is isolated behind a service interface
- Research metadata belongs in PostgreSQL; paper artifacts in configured filesystem storage

### Strategy extraction boundaries (new)

- **Screener → Router → Extractor → Guards → Validator** is the enforced call order
- Guards are deterministic — no LLM calls inside `guards.py`, ever
- Guards run after Call 2 (extraction), before Call 3 (validation)
- Keyword boost runs **after** the routing LLM call, never before
- Budget manager tracks all LLM calls; guards have zero cost and are never skipped
- `PillarData.present` field must be kept — do not remove it; existing specs depend on it
- `ComponentCoverage` enum must be kept — `ComponentStatus` (Fix 1) is additive, not a replacement
- Model names come from `config/llm.json` — never hardcoded in source

Keep components modular, testable, and independently replaceable.

---

## 4. Evidence-First Principle

**This is the most important invariant of the extraction system.**

> Extract only what the paper explicitly states. Never fill gaps with standard trading practice, assumed indicator defaults, or knowledge from other papers.

This applies everywhere:

- **Indicator parameters** — lookback period, input series, multiplier, smoothing must all be sourced from the paper or marked `not_found`
- **Formula variables** — every variable in a formula must be defined in the same pillar's rules; undefined variables are a P0 failure
- **Backtest period labels** — in-sample/OOS/validation labels require verbatim date evidence from the paper; a label without evidence is a fabrication
- **Performance metrics** — every metric needs a source section and page citation

The 4 deterministic guards (`guards.py`) exist specifically to catch violations of this principle before validation.

---

## 5. Research Integrity and Provenance

Research records and assessments must be traceable.

- Preserve source identifiers, source URLs, retrieval timestamps, and relevant metadata
- Do not fabricate missing metadata, paper content, authors, publication status, or results
- Distinguish metadata facts from generated evaluations
- Store evaluation rationale or supporting evidence when available
- Keep original paper files unchanged
- Record hashes and processing versions for acquired artifacts
- Preserve multiple source references when one paper is discovered in multiple sources
- Record failures, unavailable documents, and processing errors rather than silently dropping records
- Respect access restrictions and use only permitted acquisition methods

For strategy extraction specifically:

- **Paper-explicit** rules are what the paper clearly states
- **Inferred** rules are reasonable interpretations with evidence cited
- **QuantForge-added** rules are enhancements not in the paper

Do not attribute QuantForge assumptions or enhancements to an original paper. Do not mark a rule `explicit` without a direct quote or section reference.

---

## 6. LLM Usage and Cost Controls

All LLM calls must go through the centralized LLM service and budget manager. The paper-bot agent's calls go through `AgentLLM` and its per-day spending guard (`config/llm.json`, block `agents`).

Agents must not:

- Call a provider directly from strategy modules
- Hardcode API keys or secrets
- Add automatic credit recharge
- Bypass budget reservations or usage logging
- Retry indefinitely
- Send entire papers when a smaller relevant excerpt is sufficient
- Use an LLM for deterministic calculations or operations better handled by Python
- Add LLM calls inside `guards.py` — guards must remain deterministic and free

Agents should:

- Use LLMs only when language understanding or reasoning adds value
- Prefer deterministic filtering, normalization, and scoring where practical
- Respect configured model, token, call, concurrency, and budget limits
- Handle budget exhaustion as a controlled stop condition
- Use mocked LLM responses in routine tests
- Make real provider tests opt-in and clearly documented

**Current model config (`config/llm.json`):**

| Task | Model |
|---|---|
| Screening | gpt-5.4-mini |
| Routing (Call 1) | gpt-5.4-mini |
| Extraction (Call 2) | gpt-6-luna |
| Validation (Call 3) | gpt-5.4-mini |

---

## 7. Python and Code Quality Standards

- Use the project's configured Python version and dependency manager
- Prefer clear, typed, modular Python code
- Use type hints for public functions and important data structures
- Use Pydantic for validated external/configuration data where appropriate
- Keep functions focused and avoid unnecessary abstraction
- Avoid global mutable state
- Use explicit exceptions and useful error messages
- Do not suppress exceptions without recording or handling them
- Use context managers for resources
- Avoid unnecessary dependencies
- Do not introduce a framework or library without explaining why it is needed
- Follow the existing style and naming conventions
- Do not create placeholder implementations that appear complete
- Do not leave dead code, unexplained TODOs, or unused dependencies

---

## 8. Configuration and Secrets

- Put adjustable settings in configuration files (`config/llm.json`, etc.)
- Keep credentials and secrets in environment variables or an approved secret mechanism
- Never commit `.env`, API keys, tokens, passwords, or private credentials
- Maintain `.env.example` with placeholder values only
- Validate configuration at startup
- Provide safe defaults and clear validation errors
- Do not hardcode model names, paths, or token limits where they are intended to be configurable

---

## 9. Database and Filesystem Rules

- Use the database repository layer for persistence
- Use migrations for schema changes
- Do not modify database schema without updating migrations and relevant documentation
- The agent audit log (`agent_audit_log`) is append-only, enforced by a trigger; never write code that updates or deletes its rows
- Use transactions for operations that must remain consistent
- Define uniqueness constraints where needed to protect against duplicate records
- Avoid storing large PDF or text artifacts directly in PostgreSQL unless explicitly approved
- Store artifact paths and metadata in the database
- Use safe temporary files and atomic placement for downloads
- Do not delete research artifacts or database records without an explicit requirement
- Ensure rerunning a pipeline stage does not unnecessarily duplicate records or files

---

## 10. Testing Requirements

Every meaningful change should include appropriate tests.

- **Unit tests:** models, normalization, filters, scoring, state transitions, utilities, guard logic
- **Integration tests:** database repositories, connectors, acquisition, processing, and pipeline behavior
- **Fixtures:** use stable sample responses and test documents; use the `make_rule()`, `make_pillar()`, `make_pillars()` helpers in `test_guards.py` as a pattern
- **External services:** mock by default
- **Real API tests:** opt-in, limited, and clearly separated from normal test runs
- **LLM tests:** mock responses for routine tests; real calls only when explicitly enabled
- **Failure tests:** cover rate limits, timeouts, malformed responses, missing files, invalid PDFs, and budget exhaustion where relevant
- **Guard tests:** cover both the `has_findings=True` and `has_findings=False` paths for every guard function

Do not mark a task complete merely because its happy path works. Run `pytest` and report the count.

---

## 11. Documentation and Roadmap Discipline

When implementing a milestone:

1. Identify the relevant milestone and acceptance criteria in `ROADMAP.md`
2. Confirm dependencies and current repository state
3. Implement only the necessary scope
4. Add or update tests
5. Update documentation and configuration examples
6. Report what changed and how it was verified
7. Update roadmap checkboxes only when the work and tests satisfy the stated criteria

Keep documentation accurate:

- Update `docs/spec/PROJECT_SPEC.md` when agreed project scope or principles change
- Update `ROADMAP.md` when milestones, tasks, dependencies, or acceptance criteria change
- Add detailed technical documents when needed rather than overloading the main specification
- Record significant architectural decisions and their rationale in `DECISIONS.md` when that file is introduced

Do not mark work complete based solely on code generation or file creation.

---

## 12. Git and Change Safety

- Inspect the working tree before making changes
- Do not overwrite unrelated user changes
- Do not delete files or data without explicit justification
- Keep changes focused on the requested task or milestone
- Avoid committing generated PDFs, research-library artifacts, logs, caches, or secrets
- Do not create a commit unless requested
- Explain migrations or potentially destructive operations before running them
- Do not claim commands or tests passed unless they were actually executed

---

## 13. Agent Workflow for Each Task

For each coding task, follow this workflow:

1. **Understand:** Read `CLAUDE.md` first, then relevant project documents and inspect existing code
2. **Scope:** Identify the milestone, requirements, dependencies, and out-of-scope items
3. **Plan:** Propose a short implementation plan for non-trivial changes
4. **Implement:** Make the smallest coherent change that satisfies the task
5. **Test:** Run `pytest` and report the full count (passed/failed/skipped)
6. **Review:** Check correctness, security, configuration, and scope
7. **Document:** Update relevant documentation and roadmap progress
8. **Report:** Summarize files changed, behavior added, test results, and remaining issues

Ask for clarification before making a consequential architectural choice that is not covered by the project documents. For minor implementation choices, follow existing conventions and document the decision when useful.

---

## 14. Definition of Done

A task is complete only when:

- Its requested behavior is implemented
- Relevant tests pass, or unrun tests are explicitly reported
- Error paths and configuration are handled appropriately
- No secrets or unrelated files were introduced
- Documentation is updated where needed
- The implementation remains within the current approved scope
- The agent reports the **actual** changes and **actual** test results (count + pass/fail)

---

## 15. Deterministic Guards Reference

The 4 guards in `src/quantforge/strategy/extraction/guards.py`:

### Guard 1 — Zero-Rule Present (`check_zero_rule_present`)

**Catches:** A pillar marked `present=True` with an empty `rules` list.  
**Example failure:** `position_sizing` has `present=True` but `rules=[]`.  
**Flag type:** `ZeroRulePresentFlag(pillar_name)`

### Guard 2 — Undefined Variable (`check_undefined_variables`)

**Catches:** A variable appears in a formula (`formula` field of a rule) but is not defined anywhere in the same pillar's rules.  
**Example failure:** `ωj,t = TargetVol / σj,t` where `TargetVol` has no definition rule.  
**Flag type:** `UndefinedVariableFlag(pillar_name, rule_id, variable, formula)`  
**Regex:** `r'\b([A-Z][a-zA-Z]{1,20}(?:_[a-zA-Z]+)?|[A-Z]{2,6})\b'`  
**Note:** Heuristic — `_VARIABLE_STOPWORDS` filters common false positives.

### Guard 3 — Fabricated Split (`check_fabricated_splits`)

**Catches:** A backtesting pillar rule assigns an in-sample/OOS/validation/walk-forward label but has no verbatim date evidence.  
**Example failure:** Rule says "in-sample: 2000–2015" but `evidence` field is empty or generic.  
**Flag type:** `FabricatedSplitFlag(rule_id, label_found, evidence_snippet)`  
**Scope:** Only runs on backtesting pillar.

### Guard 4 — Experiment Scope Mix (`check_experiment_scope`)

**Catches:** A paper with 4+ backtest rules has metrics that are not scoped to a specific experiment variant.  
**Example failure:** A paper testing 3 industry momentum variants reports a single Sharpe ratio with no experiment label.  
**Flag type:** `ExperimentScopeMixFlag(rule_id, metric_field)`  
**Scope:** Only runs when backtesting pillar has 4+ rules.

### Entry Point

```python
from quantforge.strategy.extraction.guards import run_deterministic_guards, DeterministicGuardResult

guard_result: DeterministicGuardResult = run_deterministic_guards(extracted_pillars)
guard_result.has_findings   # bool
guard_result.total_findings # int
guard_result.summary()      # human-readable string
```

---

## 16. Screener Reference

`src/quantforge/strategy/extraction/screener.py`

```python
result = await screen_paper(
    title="...",
    abstract="...",
    budget_manager=bm,
    paper_id="uuid",
    max_tokens=400,
)
result.proceed       # bool — whether to run full extraction
result.reason        # str — why the screener decided this
result.signals_found # list[str] — trading signals detected
result.success       # bool — stays True when a failed screen lets the paper through; read result.reason
```

**Defaults:** Empty or whitespace abstract → `proceed=True` without an LLM call.  
**On error:** Malformed JSON after one retry, provider error, or budget exhaustion → `proceed=True` (fail open); `reason` says what failed.  
**Cost:** ~$0.00005 per paper (300 input tokens, temperature=0.0).

---

## 17. Current Agent Instruction

**Read `CLAUDE.md` first.** It has the current state, test count, key commands, and pending work.

**Immediate task:** Run extraction on the Century paper (`8784b5a1-38ee-4833-a234-1819388e82e8`) with guards active. Confirm guard findings match the P0 failures identified in `docs/audits/QuantForge_V9_Audit_Report.md`.

**Next task:** Implement Fixes 1–4 from `docs/planning/EXTRACTION_IMPROVEMENTS.md` (ComponentStatus enum, evidence-first prompt, backtest period rule, validator flags). Run `pytest` after each fix.

**After that:** Read `docs/audits/QuantForge_V9_Audit_Report.md` Section 2 and propose an Architecture V2 implementation plan. Do not begin implementation without explicit approval.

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

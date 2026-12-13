# Brief for the UI agent: what the paper gave and what it did not

**Date:** 2026-12-13. Backend only is done; the screen is yours.

## The problem

After an extraction, a person must know at a glance which of the nine strategy parts the paper actually gave, which it
gave only in part, which it said nothing about, and what that means for backtesting. Until now this was buried in the
review sheet (Markdown) under the checklist; the Spec page showed only "completeness".

## What changed in the API

`GET /api/specs/{id}` (and the admin copy `GET /api/admin/specs/{id}`) now has a `coverage` field. It is `null` when the
spec file cannot be read (`load_error` is set then). Nothing else in the response changed. No LLM is involved; it is
computed from the saved spec, so it is instant and free.

```json
"coverage": {
  "completeness_class": "entry_focused",
  "headline": "The paper gives 1 of 9 parts in full and nothing for 8.",
  "found": 1, "partial": 0, "not_found": 8,
  "blocks_backtest": ["exit"],          // parts the paper's own analysis says stop a backtest
  "needs_your_decision": ["position_sizing", "portfolio"],   // parts the person must choose a value for
  "parts": [ {
    "pillar": "exit",                    // one of nine, always in this order:
                                         // market_regime, market_eligibility, asset_selection, entry_signal,
                                         // position_sizing, risk_management, exit, portfolio, backtesting
    "label": "Exit",
    "meaning": "The rule that says when to close a position.",        // what this part is, in plain words
    "state": "not_found",               // "found" | "partial" | "not_found"
    "component_status": null,           // finer label when set: explicit, distributed, partial, ambiguous,
                                        // not_found_after_review, not_applicable, not_reviewed
    "rules": 0,                          // how many rules were extracted for it
    "rules_by_source": {"explicit": 0, "inferred": 0, "quantforge_added": 0},
    "where_found": "Section 3.1",       // the paper section it came from, or null
    "what_is_missing": "No exit rule is stated.",   // the paper-specific gap, or null
    "impact": "critical",               // "critical" | "moderate" | "minor" | null
    "action": "blocks_implementation",  // "ignore" | "requires_human_decision" | "blocks_implementation" | null
    "implication": "Positions never close.",
    "for_a_backtest": "There is no exit rule to run. ...",   // fixed sentence for not_found/partial; null when found
    "blocks_backtest": true,
    "needs_your_decision": false
  } ]
}
```

## What to design

1. **A panel near the top of the Spec page**, above the checklist: "What was found in the paper". Lead with `headline`.
2. **Nine rows, one per part**, in the order given. Each shows the part's `label` and `meaning`, a clear state
   (found / partial / not found; do not rely on colour alone), the rule count, and for anything not found or partial the
   `what_is_missing` and `for_a_backtest` text.
3. **Call out the two lists**: `blocks_backtest` (these stop a backtest) and `needs_your_decision` (you must choose a value).
   Show them before the rows or pinned to them; they are what a person acts on.
4. **Show `where_found`** so the person can open the PDF page; keep `rules_by_source` available on expand (explicit means
   the paper said it; inferred means the extraction concluded it; quantforge_added means QuantForge supplied it).
5. Keep the full review sheet below as the detail; this panel is the summary, not a replacement.
6. A null `coverage` shows nothing special beyond the existing "spec could not be read" banner.

## Rules that must hold

- The words about the paper (`what_is_missing`, `implication`, `where_found`) are the paper's story; `meaning` and
  `for_a_backtest` are fixed text. Do not rewrite or soften either.
- Do not add a button that fills a missing part with a default. Choosing a value for a missing part is the person's
  decision and has no route yet. Show the gap and stop there; offer "open the paper" instead.
- "Found" means the paper gave it, not that it is correct. Approval still needs the person to compare formulas with the PDF.
- Admins see the same panel on `/api/admin/specs/{id}` read-only.

## Open question for the owner

What should a person be able to do about a missing part (supply a value, pick a variant, skip it)? Not decided; the UI
should not suggest an action until it is.

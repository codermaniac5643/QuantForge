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
- Never fill a missing part for the person. Every fill is their own choice, from the three ways below, and is always
  labelled as theirs (`quantforge_added`), never as the paper's.
- "Found" means the paper gave it, not that it is correct. Approval still needs the person to compare formulas with the PDF.
- Admins see the same panel on `/api/admin/specs/{id}` read-only.

## Update (same day): doing something about a gap, and copying the spec to your own AI

Each part in `coverage.parts[]` now also has `can_fill` (true when not found or partial), `choice` (null, or what the
person decided) and `variants` (existing variants that already add a rule for that part). `coverage` has `open` (parts still
undecided), `decided`, and `blocks_backtest` / `needs_your_decision` now list only parts with no choice yet.

`choice` is `{choice: "supply"|"variant"|"skip", note, chosen_by, chosen_at, variant_id, variant_name}`.

### Three ways to handle a missing part (one decision per part, changeable)

`POST /api/specs/{id}/gaps/{pillar}` returns the whole updated `coverage`.

| Way | Body | Notes |
|---|---|---|
| Supply a value | `{"choice":"supply","rules":[{"description","formula?","timeframe?","data_inputs?","notes?"}],"note?"}` | 1 to 20 rules. Saved as a new variant of the spec marked as QuantForge-added. **409** unless the spec is approved: approve first, show that message. |
| Use a variant | `{"choice":"variant","variant_id":"<id from parts[].variants>","note?"}` | Only variants that add a rule for this part of this paper. |
| Skip it | `{"choice":"skip","note?"}` | The backtest runs without that part. Works on any spec status. |

`DELETE /api/specs/{id}/gaps/{pillar}` takes the decision back (returns `coverage`). A variant made by "supply" stays and
shows up under `variants`. Errors are `400` with a plain message (part already given by the paper, text too long, empty
rule, variant not for this part).

### Copy the spec to your own AI (Claude, ChatGPT and so on)

- `GET /api/specs/{id}/export?format=prompt|markdown|json` returns `{format, filename, text, characters}`.
  - `prompt` (default): ready to paste. It names the paper, lists only the missing parts with what the paper leaves out,
    asks for rules for those parts only in one JSON shape, then includes the extracted spec.
  - `markdown`: the review sheet. `json`: the raw spec.
  Design: a "Copy to your AI" button with the three formats (copy to clipboard, and a download using `filename`). QuantForge
  sends nothing to any AI; the person pastes it themselves. Say that on screen.
- `POST /api/specs/{id}/import` with `{"text": "<the AI's whole answer>"}` reads the answer and returns
  `{supplied:[{pillar, rules[]}], skipped:[pillars], problems:[strings]}`. **It writes nothing.** Show the proposed rules per
  part for the person to read, with `problems` beside them, and let them confirm each: confirming a `supplied` part calls
  `POST .../gaps/{pillar}` with `choice: "supply"` and those rules; confirming a `skipped` part calls it with `choice: "skip"`.
  The person can edit the text of a rule before confirming. A `400` means no JSON was found: tell them to ask the AI to
  answer in the requested shape.

### Added rules for the screen

- Per row, three actions when `can_fill` and no `choice`: "Write my own", "Use an existing variant" (only if `variants` is
  not empty), "Leave it out". When there is a `choice`, show it (who, when, note) with "Change".
- Show a clear count of `open` parts: this is what is left to decide before a backtest.
- A supplied rule must read as the person's, not the paper's: label it "Added by you" everywhere.
- These routes work on the person's own specs only; an admin sees `choice` read-only on `/api/admin/specs/{id}`.
- Not built yet and not for the UI to fake: the backtest does not read these choices yet. Say "chosen" not "applied".

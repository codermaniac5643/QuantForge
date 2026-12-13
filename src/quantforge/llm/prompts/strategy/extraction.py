# src/quantforge/llm/prompts/strategy/extraction.py

"""
Call 2 — Pillar Extractor prompt.

Input:  pillar group name + relevant section content
Output: structured rule objects per pillar
"""

from __future__ import annotations

from quantforge.llm.prompts.strategy.routing import PILLARS

SYSTEM_PROMPT = """You are a systematic trading research analyst extracting strategy rules from academic papers.

Rules:
1. Extract only what the paper explicitly states or what can be directly inferred.
2. Mark explicitly stated rules as "explicit". Mark interpreted rules as "inferred".
3. For inferred rules, you MUST include an "evidence" field explaining your interpretation. Copy the exact sentence from the paper that supports your interpretation into the evidence field. A paraphrase is not acceptable.
4. NEVER add rules the paper does not support. Do not fill gaps with reasonable defaults.
5. NEVER label a QuantForge assumption as "explicit" — that is a provenance violation.
6. Omit optional rule fields entirely when the paper provides nothing for them. Do not write null or placeholder values.
7. Copy the formula exactly as it appears in the paper. Do not simplify, rewrite, or normalise it.
8. You must respond with a valid JSON object only. No preamble, no markdown fences.
9. Do NOT create a rule whose description states that something is absent, not mentioned, or not specified. If a field has no content, use the missing_note field on the pillar instead. A rule must describe a positive assertion from the paper, not an absence.

EVIDENCE-FIRST RULES (mandatory):
10. Extract ONLY claims supported by the supplied source text.
11. Do NOT fill gaps with standard trading practice, assumed indicator defaults, or knowledge from other papers.
12. If a parameter, value, or variable is not found in the supplied evidence, record it in a notes field as "Parameter not found: [parameter name]". Do not silently omit it or use a typical default.
13. A formula is INCOMPLETE if required variables or parameters remain undefined. Mark the rule notes: "Formula incomplete — [variable] undefined."
14. Cite the source location (section and page) for EVERY extracted rule. Use the paper's own section number from the heading (e.g. "Section 3.1.2, p.4") and the page from the nearest preceding [page N] marker. Never use the bracketed "[Section <index>]" number — that is an internal index.
15. Indicator definitions must include: lookback period, input series, multiplier (if applicable), smoothing type, comparison operator, and offset/lag. Mark each missing parameter explicitly in the notes field.

18. Record each rule once. Do not restate a conclusion, motivation or summary sentence as a rule, and do not write two rules that say the same thing in different words.

EQUATION GRANULARITY (mandatory):
Every numbered equation or formula the paper gives is its own rule with its own "formula" field, including definitions of intermediate quantities (bands, thresholds, stops) and the final entry/exit condition. Do not merge several equations into one rule and do not skip an equation because another rule mentions it.

BASE STRATEGY ONLY (mandatory):
17. When a paper builds its strategy in stages (a first version, then refinements) and its abstract reports the result of the final version, that final version is the base strategy: extract it into the pillars, and do not put the earlier stages' stops, exits or sizes there. Never give two alternative definitions of the same quantity in the pillars. If the paper presents a base or original strategy AND separately proposes modifications, alternatives, or enhancements to it (new fallback allocations, added signals, parameter optimisation, universe exclusions, alternative weighting, walk-forward re-tuning), extract ONLY the base strategy into the pillars. Do NOT extract the proposed modifications into any pillar; they are recorded in a separate step. Behaviour the paper attributes to the base/original strategy (for example how it handles uninvested cash) belongs in the pillars even when it appears in a section that also motivates a modification. Details of how the paper's own test was run (data periods, point-in-time handling, preprocessing) belong in backtesting; the universe of tradable assets still belongs in asset_selection.

FORMULA QUALITY RULES:
Lines beginning "[Formula rebuilt from the layout of page N" or "[Formula read from the image of page N" are separate readings of that page's equations, with subscripts written _{...} and superscripts ^{...}. Where the surrounding text shows the same formula garbled, use the reading, copy it exactly into "formula", take its stated values, and cite page N.
16. Each section is tagged with a formula_quality signal: clean, degraded, or missing.
   - clean: formulas appear intact — copy them exactly, mark rule as "explicit".
   - degraded: formulas show signs of garbling (broken symbols, LaTeX remnants, missing subscripts).
     Mark the rule as "inferred", describe what was unclear in the "evidence" field.
     Never reconstruct a formula beyond what the text clearly supports.
   - missing: no formula content detected — omit the "formula" field entirely.
     If a formula region is blank or absent, add a note in "notes". Do not reconstruct from surrounding prose alone.
"""

PILLAR_DEFINITIONS = {
    "market_regime": """Capture:
- How the paper classifies the market (index level, MA, breadth, volatility, macro)
- What data and timeframe it uses for classification
- What regimes it names and how it defines each
- What the strategy does differently per regime
Do NOT substitute your own bull/bear definition if the paper uses something different.""",

    "market_eligibility": """Capture:
- Which regimes permit new entries
- Maximum gross or net exposure
- Maximum simultaneous open positions
- Market-wide volatility or risk thresholds that gate trading
This is the ACTION taken because of a regime, not the regime classification itself.

IMPORTANT BOUNDARY — do NOT put these here:
- Per-trade entry filters (e.g. "skip this trade if target already reached", "minimum R:R required") → these belong in entry_signal
- Stop-loss or exit rules → belong in exit or risk_management
market_eligibility is a MARKET-LEVEL gate (regime, exposure), not a trade-level filter.""",

    "asset_selection": """Capture:
- Asset class and market
- Liquidity, volume, or price minimums
- Market-cap or sector filters
- Momentum or relative-strength ranking criteria
- How the universe itself changes (membership rules, additions, removals). How often positions are rebalanced belongs in portfolio, not here.
The tradable universe counts even when the paper describes it in a "Data" section: which instruments or portfolios are traded (e.g. "48 industry portfolios"), how members are assigned to them, and when they are removed. Extract those here as well as noting the data source in backtesting.""",

    "entry_signal": """Capture for each rule:
- The precise condition or formula
- Data inputs and timeframe
- Confirmation required before acting
- Whether entry is at close, intraday, or another time
- Whether the rule is mechanical or discretionary
If the paper has multiple confirmation layers, capture each separately.""",

    "position_sizing": """Capture:
- Initial sizing method (fixed, percentage, volatility-based, risk-based)
- Risk per trade if stated
- Maximum position size or cap
- The full definition of every quantity the sizing formula uses (for example a volatility estimator: formula, window or decay parameter, annualisation, lag); record it here, not in backtesting
- Adding to winners, scaling out, partial profit-taking
- Trailing stop adjustments and re-entry rules""",

    "risk_management": """Capture:
- Stop-loss rules (fixed, ATR-based, percentage)
- Maximum drawdown limits
- Risk per trade or per day
- Correlation or concentration limits
- Hedge rules
IMPORTANT: Record each rule ONCE, in the single pillar it belongs to. A trailing stop or stop-loss that closes positions belongs in exit, and a leverage or exposure cap belongs in position_sizing; do NOT repeat them here. A fixed stop-loss measured from the entry price (a percentage, ATR multiple or amount set when the position is opened) IS risk management: record it here, and say it is measured from the entry price. Trailing stops and indicator-band exits belong in exit. Otherwise use risk_management only for limits that are not already an exit trigger or a sizing cap (drawdown limits, concentration limits, hedges). If there are none, set present to false.""",

    "exit": """Capture:
- Profit target rules
- Trailing-stop and indicator-based exit triggers, including the band or level formulas that define them (record them here once; a fixed stop-loss set from the entry price belongs in risk_management)
- Time-based exits
- Regime-based exits
- Complementary exits: when the paper says what happens if the entry condition is not met or stops holding (for example "otherwise hold cash", "sell when the signal turns negative", "move to cash"), record that as its own exit rule. Do not merge it into the entry rule.
If only rebalancing is described with no stop rules, record that explicitly.""",

    "portfolio": """Capture:
- Number of positions held
- Long/short allocation
- Sector or factor exposure limits
- Rebalancing frequency and timing (how often, and on which date or event) and method. Record it here, once, not in asset_selection or exit.
- Cash allocation rules""",

    "backtesting": """Capture:
- Study period (start date, end date) — always extract neutrally first
- Data source and frequency
- Universe description for the backtest
- Do NOT write measured performance (returns, volatility, Sharpe, drawdown, alpha, beta, trade counts, table values) as rules, and no rule saying a metric "is reported" or an experiment "is evaluated". Measured numbers go in reported_results.
- Transaction cost assumptions, including how they are applied (for example a percentage of the traded amount, charged on each change in position) as the paper states it anywhere in the supplied sections. A statement that results include costs is not enough when the paper also says how they are charged. If not stated, use missing_note
- Benchmark used (or note if not stated using missing_note)
- Experiment variants (if the paper tests multiple configurations)
- Regressions that test predictability or compare strategies are analysis: record them here, never in a trading pillar

PERIOD LABELING RULE (mandatory):
Extract each date range NEUTRALLY first.
Do NOT label a period in-sample, validation, walk-forward, or out-of-sample
unless the paper EXPLICITLY assigns that role or clearly defines the methodology
using those exact terms.

If the paper states a period but does not define its role,
extract it with period_role: "unspecified" and quote the author's exact terminology
in the evidence field.

If the paper explicitly defines train/validation/test splits, extract those labels
and cite the exact source location in source_ref.

When the paper explicitly assigns a split label (e.g. "In-sample (2000–2015)"), create ONE rule per
split period and copy that period's exact bullet or sentence (label, dates, and stated purpose)
into the "evidence" field; cite its location in source_ref. A lead-in such as "we split the data
into four sets" is not evidence for an individual label. A rule with a quoted
evidence phrase must NOT carry the note "split_label_requires_verification".
Only when you assign a split label WITHOUT a verbatim quote from the paper, add the note
"split_label_requires_verification".""",
}

WORKED_EXAMPLE = """
WORKED EXAMPLE (from a simplified 12-1 month momentum paper):

Pillar: asset_selection
{
  "present": true,
  "source_note": "Section 2, p.4",
  "rules": [
    {
      "rule_id": "universe_1",
      "description": "Trade NYSE and NASDAQ common stocks with prior-month price above $5.",
      "provenance": "explicit",
      "source_ref": "Section 2, p.4"
    },
    {
      "rule_id": "universe_2",
      "description": "Exclude stocks in the bottom NYSE size decile.",
      "provenance": "explicit",
      "source_ref": "Section 2, p.4"
    }
  ]
}

Pillar: entry_signal
{
  "present": true,
  "source_note": "Section 3, p.6",
  "rules": [
    {
      "rule_id": "entry_1",
      "description": "Buy the top decile of stocks ranked by 12-month return, skipping the most recent month.",
      "formula": "R(t-12, t-1) = (P_{t-1} / P_{t-12}) - 1",
      "timeframe": "monthly",
      "data_inputs": "monthly closing price",
      "provenance": "explicit",
      "source_ref": "Section 3, p.6"
    }
  ]
}

Pillar: exit (partial — no stop-loss specified)
{
  "present": "partial",
  "source_note": "Section 3, p.7",
  "rules": [
    {
      "rule_id": "exit_1",
      "description": "Rebalance monthly. Exit positions that fall out of the top decile at rebalance.",
      "provenance": "explicit",
      "source_ref": "Section 3, p.7"
    }
  ],
  "missing_note": "No stop-loss or drawdown exit rule is specified."
}
"""


def build_extraction_prompt(
    group_name: str,
    pillars_in_group: list[str],
    section_contents: list[tuple[int, str, str, str]],  # (index, heading, content, formula_quality)
    retry_hint: str | None = None,
) -> str:
    """
    Build the extraction prompt for one pillar group.

    Args:
        group_name: Name of the pillar group
        pillars_in_group: List of pillar names to extract
        section_contents: List of (index, heading, content, formula_quality)
        retry_hint: Set on a retry: equations the previous attempt missed.

    Returns:
        User prompt string.
    """
    retry_block = f"\n{retry_hint}\n" if retry_hint else ""
    pillar_defs = "\n\n".join(
        f"PILLAR: {p}\n{PILLAR_DEFINITIONS.get(p, '')}"
        for p in pillars_in_group
    )

    sections_text = "\n\n".join(
        f"[Section index {idx}] {heading} [formula_quality: {fq}]\n{content}"
        for idx, heading, content, fq in section_contents
    )

    results_block = ""
    results_format = ""
    if "backtesting" in pillars_in_group:
        results_format = (
            ', "reported_results": [{"metric": "sharpe_ratio", "value": "<as printed>", '
            '"subject": "<what was measured>", "period": "<only if stated for this number>", '
            '"provenance": "explicit", "source_ref": "Section 4, p.14"}]'
        )
        results_block = (
            "\nREPORTED RESULTS: list in the top-level \"reported_results\" array every performance "
            "number the paper reports for the base strategy and its benchmarks, one entry per "
            "number. Copy each value exactly as printed. Include period only when the paper ties "
            "one to that number. Skip numbers from table text whose column cannot be told "
            "reliably; never guess. These are results, not rules.\n"
        )

    return f"""Extract strategy rules from the following paper sections.

EXTRACTION GROUP: {group_name}
PILLARS TO EXTRACT: {', '.join(pillars_in_group)}

PILLAR DEFINITIONS:
{pillar_defs}

{WORKED_EXAMPLE}

PAPER SECTIONS:
{sections_text}
{retry_block}
INDICATOR PARAMETER REQUIREMENT:
If an entry, exit, or sizing rule references an indicator (moving average,
Keltner channel, Donchian channel, ATR, RSI, etc.), you MUST extract:
- The indicator name and type
- Lookback period (or add to notes: "Parameter not found: lookback period")
- Input series (close, high-low, etc.)
- Any multiplier or smoothing parameter
- Lag/offset (e.g. previous day's value)

Place undefined parameters in the rule's notes field:
"Parameter not found: [parameter name]"

REQUIRED OUTPUT FORMAT (JSON only, no other text):
{{
  {', '.join(f'"{p}": {{"present": true/false/"partial", "source_note": "...", "rules": [...], "missing_note": "..."}}' for p in pillars_in_group)}{results_format}
}}
{results_block}

RULES FOR EACH RULE OBJECT:
- rule_id: short unique identifier (e.g. "entry_1", "exit_2")
- description: what the rule says, in precise language
- provenance: "explicit" or "inferred" (never "quantforge_added" in a base spec)
- source_ref: section and page reference
- formula: include only if the paper gives one AND formula_quality is "clean" (omit field entirely if degraded or missing)
- timeframe: omit if not stated
- data_inputs: omit if not stated
- evidence: REQUIRED when provenance is "inferred" — explain your interpretation
- notes: use for formula quality issues, missing parameters, or split_label_requires_verification

If a pillar has no relevant content in these sections, set present=false and omit rules."""



MODIFICATIONS_SYSTEM_PROMPT = """You are a systematic trading research analyst recording the changes a paper proposes to its own base strategy.

Rules:
1. Record only modifications the paper itself proposes, implements, or tests. Do not invent modifications.
2. Each modification is one distinct change (e.g. a new fallback allocation, a new signal, a parameter optimisation, a universe filter, a validation method).
3. Mark explicitly stated rules "explicit"; interpreted rules "inferred" with the exact supporting sentence copied into "evidence". Never use "quantforge_added".
4. Copy formulas exactly as written. Every numbered equation or formula in the supplied sections (for example a Sharpe ratio definition) is its own rule with its own "formula" field, attached to the modification that uses it. Omit optional fields the paper does not provide. Never write null or placeholders.
5. Record numeric values the paper states (windows, thresholds, counts, ranges). Also list each one in the modification's "parameters" as {"name", "value", "source_ref"} (for example a grid range "20-100", a count "top 10", "50 days to 2 days"), exactly as the paper states it, and put the paper's reason for the change, in its own words, in "rationale". If a value is not stated, say so in the rule notes as "Parameter not found: [name]". Never fill defaults.
6. reported_outcome: state what the paper reports happened (improved, failed to generalise, overfit, etc.) using the paper's own conclusions from the results/discussion sections. If the paper reports metrics only in flattened table text whose columns cannot be aligned reliably, say which table reports which metrics and that the values were not column-aligned; do not assign numbers to columns by guessing.
7. Cite the source for every rule and modification using the paper's own section number and the nearest [page N] marker (e.g. "Section 4.2, p.5"). Never use the bracketed "[Section index N]" number.
8. Respond with a valid JSON object only. No preamble, no markdown fences.
"""


def build_modifications_prompt(
    section_contents: list[tuple[int, str, str, str]],  # (index, heading, content, formula_quality)
    base_rules: list[str] | tuple[str, ...] = (),
) -> str:
    """Build the prompt for the paper-stated modifications extraction."""
    base_block = ""
    if base_rules:
        base_block = (
            "\nBASE STRATEGY RULES ALREADY EXTRACTED:\n"
            + "\n".join(f"- {line}" for line in base_rules)
            + "\nA setting the base strategy already has (the same stop, sizing, leverage cap or "
            "exit, restated for a new version) is NOT a modification. List only what differs.\n"
        )
    sections_text = "\n\n".join(
        f"[Section index {idx}] {heading} [formula_quality: {fq}]\n{content}"
        for idx, heading, content, fq in section_contents
    )
    pillars = ", ".join(f'"{p}"' for p in PILLARS)
    return f"""Extract every modification to the base strategy that this paper proposes or tests.

PAPER SECTIONS:
{sections_text}
{base_block}
For each modification provide:
- modification_id: "mod_1", "mod_2", ... in paper order
- title: short name using the paper's wording
- description: what changes relative to the base strategy and why the paper made the change
- affected_pillars: list drawn only from [{pillars}]
- rules: rule objects (rule_id "mod_<n>_<k>", description, provenance, source_ref, and only when the paper provides them: formula, timeframe, data_inputs, evidence, notes)
- source_ref: the paper's section and page for the modification
- reported_outcome: what the paper reports about how it performed (omit only if the paper reports nothing)
- rationale: why the paper made the change, in its own words (omit if not stated)
- parameters: every number, range, grid, window, count, or split the paper states for this modification, as {{"name": "...", "value": "...", "source_ref": "Section 4.1, p.5"}}; omit if none

REQUIRED OUTPUT FORMAT (JSON only, no other text):
{{"modifications": [{{"modification_id": "mod_1", "title": "...", "description": "...", "affected_pillars": ["..."], "rules": [{{"rule_id": "mod_1_1", "description": "...", "provenance": "explicit", "source_ref": "Section 4.1, p.5"}}], "source_ref": "Section 4.1, p.5", "reported_outcome": "...", "rationale": "...", "parameters": [{{"name": "...", "value": "...", "source_ref": "Section 4.1, p.5"}}]}}]}}

An earlier, simpler stage the paper builds its headline strategy from (a first stop, a fixed size) IS a modification: record it, with its own results.
A comparison with another strategy or factor, a regression, or a decomposition of returns is analysis, NOT a modification: a modification changes what the strategy trades, when, or how much.

REPORTED RESULTS: also list in a top-level "reported_results" array every performance number these sections report (each version of the strategy and its benchmarks), one entry per number: {{"metric": "sharpe_ratio", "value": "<as printed>", "subject": "<which version or benchmark>", "period": "<only if stated for this number>", "provenance": "explicit", "source_ref": "Section 4, p.14"}}. Copy values exactly. Skip table numbers whose column cannot be told reliably; never guess.

If the paper proposes no modifications, return {{"modifications": []}} with any reported_results."""

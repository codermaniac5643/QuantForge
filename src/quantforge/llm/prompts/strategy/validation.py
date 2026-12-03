# src/quantforge/llm/prompts/strategy/validation.py

"""
Call 3 — Validation and Assessment prompt.

Input:  all extracted rule objects + missing component list
Output: completeness classification, methodology assessment, flagged rules,
        cross-pillar leakage findings
"""

from __future__ import annotations

SYSTEM_PROMPT = """You are a systematic trading research analyst validating an extracted strategy specification.

Your task is to:
1. Classify the strategy's completeness.
2. Assess its methodology.
3. Flag any rules that violate extraction standards.
4. Identify cross-pillar leakage — rules placed in the wrong pillar.

You must respond with a valid JSON object only. No preamble, no markdown fences.

FORMULA COMPLETENESS CHECK (mandatory):
For every rule containing a formula field:
- Verify that all variables in the formula are defined within the same rule or the same pillar's rules.
- If a variable appears in a formula but is not defined anywhere in the extracted rules, flag it as: "formula_undefined_variable"
- A formula with undefined variables must be flagged even if provenance is "explicit".

SPLIT LABEL CHECK (mandatory):
For every backtesting rule that assigns a split role (in-sample, out-of-sample, validation, walk-forward):
- Verify that the evidence field contains a direct quote or section reference supporting that exact label.
- If no evidence supports the split label, flag it as: "split_label_without_evidence"
"""

COMPLETENESS_CLASSES = """
COMPLETENESS CLASSIFICATIONS:
- complete_strategy: Has all four core components present with extracted rules: entry_signal, exit, position_sizing, and risk_management (or exit rules that double as risk). The absence of market_regime, market_eligibility, or asset_selection does NOT prevent this classification — those are contextual pillars, not core. Use this if entry + exit + sizing + risk are all present, even if regime/eligibility/asset_selection are absent.
- entry_focused: Entry is present but exit OR sizing is absent or not extracted. Do NOT use this if exit and sizing are both present.
- exit_focused: Primarily addresses stops, profit targets, or trade management. Entry absent or vague.
- sizing_focused: Primarily addresses position sizing or capital allocation. Entry or exit absent.
- risk_focused: Primarily addresses risk management, drawdown control, or exposure limits. Entry absent or vague.
- regime_focused: Primarily addresses market regime classification.
- portfolio_focused: Primarily addresses portfolio construction or allocation.
- research_only: Describes findings but specifies no implementable rules for entry, exit, or sizing.
"""

LEAKAGE_PAIRS = """
DUPLICATES: duplicate rules are removed deterministically before this step, so each rule should appear once. Report any remaining copy of a rule in a second pillar as leakage. Canonical homes: trailing stops, stop bands and exit triggers belong in exit; leverage and exposure caps belong in position_sizing. Do not suggest moving them to risk_management.

COMMON CROSS-PILLAR LEAKAGE PATTERNS TO CHECK:
- Exit rules (stops, profit targets, time exits) placed inside entry_signal
- Sizing rules (position size, risk per trade) placed inside risk_management
- Risk rules (drawdown limits, concentration limits) placed inside position_sizing
- Market regime classification placed inside market_eligibility (regime is what it IS, eligibility is what you DO because of it)
- Asset selection filters placed inside entry_signal
- Portfolio-level rules (total exposure, number of positions) placed inside position_sizing
- Per-trade entry filters (e.g. "skip if target already reached", "minimum R:R required before entry") placed inside market_eligibility → these are trade-level conditions and belong in entry_signal
"""


def build_validation_prompt(
    extracted_pillars: dict,
    missing_components: list[dict],
    not_found_pillars: list[str],
    modifications: list[dict] | None = None,
    verified_facts: list[str] | None = None,
) -> str:
    """
    Build the validation prompt.

    Args:
        extracted_pillars: Dict of pillar_name -> pillar data from Call 2.
        missing_components: List of missing component records.
        not_found_pillars: Pillars the router couldn't find sections for.
        modifications: Paper-stated modifications with their reported outcomes.
        verified_facts: Facts established deterministically against the paper
            text (verified split labels, parameters the paper does not state).

    Returns:
        User prompt string.
    """
    import json

    pillars_json = json.dumps(extracted_pillars, indent=2)
    missing_json = json.dumps(missing_components, indent=2)
    modifications_block = ""
    if modifications:
        modifications_block = (
            "\nPAPER-STATED MODIFICATIONS (changes the paper itself proposed, with "
            "its reported outcomes — these are not base-strategy rules):\n"
            + json.dumps(modifications, indent=2)
            + "\n"
        )

    facts_block = ""
    if verified_facts:
        facts_block = (
            "\nVERIFIED FACTS (checked deterministically against the paper text; "
            "treat as true, and do not contradict them):\n"
            + "\n".join(f"- {f}" for f in verified_facts)
            + "\n"
        )

    return f"""Validate this extracted strategy specification.

EXTRACTED PILLARS:
{pillars_json}

MISSING COMPONENTS:
{missing_json}

PILLARS NOT FOUND BY ROUTER: {not_found_pillars}
{modifications_block}{facts_block}
{COMPLETENESS_CLASSES}

{LEAKAGE_PAIRS}

VALIDATION TASKS:
1. Before classifying completeness, ask: does the paper provide implementable parameters for entry, exit, and sizing? If any of these three are absent or described only in general terms without specific values or formulas, do not classify as complete_strategy. If entry and exit are both absent or model-dependent with no mechanical rule, classify as research_only.
2. Assign a completeness_class from the list above.
3. Write a methodology_assessment covering implementability and backtest suitability.
4. Flag any explicit rules that lack a clear source reference (source_ref missing or vague).
5. Check for cross-pillar leakage — rules that belong in a different pillar than where they were placed.
6. Flag any inferred rules that are missing their evidence field.
7. Do not flag a split label as unsupported when VERIFIED FACTS says it was verified. If VERIFIED FACTS lists parameters the paper does not state, mention them in primary_weakness and key_missing_components, and do not describe the strategy as directly implementable.
8. If paper-stated modifications are listed, the assessment must reflect the paper's own reported outcomes: if the paper reports that its changes failed to generalise, overfit, or underperformed, say so in primary_weakness or reason. Do not describe the strategy as robust or broadly testable when the paper's own results contradict that.

REQUIRED OUTPUT FORMAT (JSON only, no other text):
{{
  "completeness_class": "<one of the classifications above>",
  "methodology_assessment": {{
    "implementability": "directly_implementable | requires_additions | research_only",
    "suitable_for_backtest": true | false,  // Check the EXTRACTED PILLARS above. Set true if entry_signal AND exit both have at least one rule in the extraction output — do not infer from missing_components.
    "primary_strength": "<one sentence — based only on pillars that ARE present with extracted rules>",
    "primary_weakness": "<one sentence — based ONLY on pillars that are genuinely absent or partial; do NOT mention a pillar as missing if it has at least one extracted rule>",
    "key_missing_components": ["pillar_name", ...],
    "reason": "<two to three sentences>"
  }},
  "flagged_rules": [
    {{
      "pillar": "<pillar_name>",
      "rule_id": "<rule_id>",
      "issue": "<description of the problem>"
    }}
  ],
  "leakage_findings": [
    {{
      "found_in_pillar": "<where it was placed>",
      "rule_id": "<rule_id>",
      "should_be_in_pillar": "<correct pillar>",
      "reason": "<why it belongs there>"
    }}
  ],
  "formula_completeness_flags": [
    {{
      "pillar": "<pillar_name>",
      "rule_id": "<rule_id>",
      "undefined_variables": ["<var1>", "<var2>"],
      "issue": "formula_undefined_variable"
    }}
  ],
  "split_label_flags": [
    {{
      "rule_id": "<rule_id>",
      "assigned_label": "<label>",
      "issue": "split_label_without_evidence"
    }}
  ]
}}"""
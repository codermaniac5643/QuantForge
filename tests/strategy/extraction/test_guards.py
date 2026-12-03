# tests/strategy/extraction/test_guards.py

"""
Tests for deterministic extraction guards.
No LLM calls — pure Python checks on extracted pillar data.
"""

from quantforge.strategy.extraction.guards import (
    check_zero_rule_present,
    check_undefined_variables,
    check_fabricated_splits,
    check_experiment_scope,
    run_deterministic_guards,
    DeterministicGuardResult,
    ZeroRulePresentFlag,
    UndefinedVariableFlag,
    FabricatedSplitFlag,
    ExperimentScopeMixFlag,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_rule(
    rule_id: str = "entry_1",
    description: str = "Buy when price crosses upper band.",
    provenance: str = "explicit",
    source_ref: str = "Section 3, p.6",
    formula: str | None = None,
    evidence: str | None = None,
    notes: str | None = None,
) -> dict:
    r = {
        "rule_id": rule_id,
        "description": description,
        "provenance": provenance,
        "source_ref": source_ref,
    }
    if formula is not None:
        r["formula"] = formula
    if evidence is not None:
        r["evidence"] = evidence
    if notes is not None:
        r["notes"] = notes
    return r


def make_pillar(
    present: bool | str = True,
    rules: list | None = None,
    missing_note: str | None = None,
) -> dict:
    return {
        "present": present,
        "source_note": "Section 3",
        "rules": rules or [],
        "missing_note": missing_note,
    }


def make_pillars(**kwargs) -> dict:
    """Build a full pillar dict with defaults for all 9 pillars."""
    defaults = {
        "market_regime": make_pillar(present=False),
        "market_eligibility": make_pillar(present=False),
        "asset_selection": make_pillar(present=False),
        "entry_signal": make_pillar(present=False),
        "position_sizing": make_pillar(present=False),
        "risk_management": make_pillar(present=False),
        "exit": make_pillar(present=False),
        "portfolio": make_pillar(present=False),
        "backtesting": make_pillar(present=False),
    }
    defaults.update(kwargs)
    return defaults


# ---------------------------------------------------------------------------
# Guard 1 — Zero-rule present pillar
# ---------------------------------------------------------------------------

def test_zero_rule_present_flags_true_with_no_rules():
    pillars = make_pillars(
        entry_signal=make_pillar(present=True, rules=[]),
    )
    flags = check_zero_rule_present(pillars)
    assert len(flags) == 1
    assert flags[0].pillar == "entry_signal"
    assert flags[0].present_value == "True"


def test_zero_rule_present_flags_partial_with_no_rules():
    pillars = make_pillars(
        position_sizing=make_pillar(present="partial", rules=[]),
    )
    flags = check_zero_rule_present(pillars)
    assert len(flags) == 1
    assert flags[0].pillar == "position_sizing"


def test_zero_rule_present_clean_when_rules_exist():
    pillars = make_pillars(
        entry_signal=make_pillar(
            present=True,
            rules=[make_rule()],
        ),
    )
    flags = check_zero_rule_present(pillars)
    assert len(flags) == 0


def test_zero_rule_present_absent_with_no_rules_not_flagged():
    """absent + no rules is correct — not a flag."""
    pillars = make_pillars(
        exit=make_pillar(present=False, rules=[]),
    )
    flags = check_zero_rule_present(pillars)
    assert len(flags) == 0


def test_zero_rule_present_multiple_pillars():
    pillars = make_pillars(
        entry_signal=make_pillar(present=True, rules=[]),
        position_sizing=make_pillar(present=True, rules=[]),
        exit=make_pillar(present=True, rules=[make_rule()]),
    )
    flags = check_zero_rule_present(pillars)
    assert len(flags) == 2
    pillar_names = {f.pillar for f in flags}
    assert "entry_signal" in pillar_names
    assert "position_sizing" in pillar_names
    assert "exit" not in pillar_names


# ---------------------------------------------------------------------------
# Guard 2 — Formula undefined variable
# ---------------------------------------------------------------------------

def test_undefined_variable_flags_targetvol():
    """TargetVol appearing in formula without definition is flagged."""
    pillars = make_pillars(
        position_sizing=make_pillar(
            present=True,
            rules=[make_rule(
                rule_id="sizing_1",
                formula="ωj,t = TargetVol / σj,t",
                description="Weight is volatility-adjusted.",
            )],
        ),
    )
    flags = check_undefined_variables(pillars)
    assert len(flags) >= 1
    assert any("TargetVol" in f.undefined_variables for f in flags)


def test_undefined_variable_clean_when_formula_self_contained():
    """Formula with no uppercase variables is clean."""
    pillars = make_pillars(
        entry_signal=make_pillar(
            present=True,
            rules=[make_rule(
                formula="price >= upper_band",
                description="Buy when price crosses upper band.",
            )],
        ),
    )
    flags = check_undefined_variables(pillars)
    assert len(flags) == 0


def test_undefined_variable_no_formula_no_flag():
    """Rules without formulas are not flagged."""
    pillars = make_pillars(
        entry_signal=make_pillar(
            present=True,
            rules=[make_rule(formula=None)],
        ),
    )
    flags = check_undefined_variables(pillars)
    assert len(flags) == 0


def test_undefined_variable_known_terms_not_flagged():
    """EMA, SMA, ATR and other well-known terms are not flagged."""
    pillars = make_pillars(
        market_regime=make_pillar(
            present=True,
            rules=[make_rule(
                formula="close > EMA(20)",
                description="Uptrend when close above EMA.",
            )],
        ),
    )
    flags = check_undefined_variables(pillars)
    assert len(flags) == 0


def test_undefined_variable_absent_pillar_not_checked():
    """Absent pillars with no rules are skipped."""
    pillars = make_pillars(
        exit=make_pillar(present=False, rules=[]),
    )
    flags = check_undefined_variables(pillars)
    assert len(flags) == 0


# ---------------------------------------------------------------------------
# Guard 3 — Fabricated date split
# ---------------------------------------------------------------------------

def test_fabricated_split_flags_in_sample_without_evidence():
    pillars = make_pillars(
        backtesting=make_pillar(
            present=True,
            rules=[make_rule(
                rule_id="backtest_1",
                description="In-sample period from 2000 to 2015.",
                evidence="",   # no evidence
                source_ref=None,
            )],
        ),
    )
    flags = check_fabricated_splits(pillars)
    assert len(flags) == 1
    assert flags[0].rule_id == "backtest_1"
    assert "in-sample" in flags[0].assigned_label.lower() or \
           "in_sample" in flags[0].assigned_label.lower()


def test_fabricated_split_clean_when_evidence_has_date():
    pillars = make_pillars(
        backtesting=make_pillar(
            present=True,
            rules=[make_rule(
                rule_id="backtest_1",
                description="In-sample period from 2000 to 2015.",
                evidence="The paper states: 'We use the period 2000–2015 as in-sample.'",
            )],
        ),
    )
    flags = check_fabricated_splits(pillars)
    assert len(flags) == 0


def test_fabricated_split_oos_without_evidence_flagged():
    pillars = make_pillars(
        backtesting=make_pillar(
            present=True,
            rules=[make_rule(
                rule_id="backtest_2",
                description="Out-of-sample validation period: 2021 to 2022.",
                evidence=None,
                source_ref=None,
            )],
        ),
    )
    flags = check_fabricated_splits(pillars)
    assert len(flags) == 1


def test_fabricated_split_no_split_label_not_flagged():
    """Backtest rules without split labels are clean."""
    pillars = make_pillars(
        backtesting=make_pillar(
            present=True,
            rules=[make_rule(
                rule_id="backtest_1",
                description="Data covers July 1926 to March 2024.",
            )],
        ),
    )
    flags = check_fabricated_splits(pillars)
    assert len(flags) == 0


def test_fabricated_split_only_checks_backtesting_pillar():
    """Split label check only applies to backtesting, not other pillars."""
    pillars = make_pillars(
        entry_signal=make_pillar(
            present=True,
            rules=[make_rule(
                description="In-sample validation confirms entry rule.",
            )],
        ),
    )
    flags = check_fabricated_splits(pillars)
    assert len(flags) == 0


# ---------------------------------------------------------------------------
# Guard 4 — Experiment scope mixing
# ---------------------------------------------------------------------------

def test_experiment_scope_flags_unscoped_metric():
    """A Sharpe ratio mention without experiment scope is flagged."""
    rules = [
        make_rule(rule_id=f"bt_{i}", description=f"Backtest rule {i}.")
        for i in range(3)
    ]
    rules.append(make_rule(
        rule_id="bt_metrics",
        description="The Sharpe ratio is 1.39.",
        notes=None,
    ))
    pillars = make_pillars(
        backtesting=make_pillar(present=True, rules=rules),
    )
    flags = check_experiment_scope(pillars)
    assert len(flags) >= 1
    assert any(f.rule_id == "bt_metrics" for f in flags)


def test_experiment_scope_clean_when_dataset_named():
    """Metric with dataset name in description is not flagged."""
    rules = [
        make_rule(rule_id=f"bt_{i}", description=f"Backtest rule {i}.")
        for i in range(3)
    ]
    rules.append(make_rule(
        rule_id="bt_metrics",
        description="For the industry dataset, the Sharpe ratio is 1.39.",
    ))
    pillars = make_pillars(
        backtesting=make_pillar(present=True, rules=rules),
    )
    flags = check_experiment_scope(pillars)
    assert len(flags) == 0


def test_experiment_scope_skipped_for_few_rules():
    """Guard only fires when there are 4+ backtest rules (multiple experiments)."""
    pillars = make_pillars(
        backtesting=make_pillar(
            present=True,
            rules=[make_rule(
                description="The Sharpe ratio is 1.39.",
            )],
        ),
    )
    flags = check_experiment_scope(pillars)
    assert len(flags) == 0


# ---------------------------------------------------------------------------
# Combined — run_deterministic_guards
# ---------------------------------------------------------------------------

def test_run_guards_clean_extraction():
    """Clean extraction produces no findings."""
    pillars = make_pillars(
        entry_signal=make_pillar(
            present=True,
            rules=[make_rule(formula="price >= EMA(20)")],
        ),
        backtesting=make_pillar(
            present=True,
            rules=[make_rule(
                rule_id="bt_1",
                description="Data from July 1926 to March 2024.",
            )],
        ),
    )
    result = run_deterministic_guards(pillars)
    assert not result.has_findings
    assert result.total_findings == 0
    assert result.summary() == "clean"


def test_run_guards_catches_multiple_issues():
    """Combined run catches findings from multiple guards."""
    pillars = make_pillars(
        # Guard 1: present with no rules
        position_sizing=make_pillar(present=True, rules=[]),
        # Guard 3: in-sample without evidence
        backtesting=make_pillar(
            present=True,
            rules=[make_rule(
                rule_id="bt_1",
                description="In-sample period: 2000-2015.",
                evidence=None,
                source_ref=None,
            )],
        ),
    )
    result = run_deterministic_guards(pillars)
    assert result.has_findings
    assert len(result.zero_rule_present_flags) == 1
    assert len(result.fabricated_split_flags) == 1


def test_guard_result_summary_format():
    result = DeterministicGuardResult(
        zero_rule_present_flags=[
            ZeroRulePresentFlag(pillar="exit", present_value="True")
        ],
        fabricated_split_flags=[
            FabricatedSplitFlag(
                rule_id="bt_1",
                assigned_label="in-sample",
                evidence=None,
            )
        ],
    )
    summary = result.summary()
    assert "zero-rule-present" in summary
    assert "fabricated-split" in summary


def test_run_guards_empty_pillars_is_clean():
    """Empty extraction produces no findings."""
    result = run_deterministic_guards({})
    assert not result.has_findings
    assert result.summary() == "clean"

# --- Guard 2: formulas that define a name count as its definition ---

def _rule(rule_id: str, formula: str) -> dict:
    return {"rule_id": rule_id, "description": "d", "provenance": "explicit",
            "source_ref": "s", "formula": formula}


def test_guard2_lhs_of_formula_defines_the_variable():
    from quantforge.strategy.extraction.guards import check_undefined_variables
    pillars = {"entry_signal": {"present": True, "rules": [
        _rule("entry_1", "UpperBandt,j = min(DonchianUpt,j, KeltnerUpt,j)"),
        _rule("entry_2", "KeltnerUpt,j = EMA(P, n) + 1.4 * k"),
        _rule("entry_3", "DonchianUpt,j = max(Pt,j, Pt-1,j)"),
        _rule("entry_4", "Pt,j ≥UpperBandt-1,j"),
    ]}}
    assert check_undefined_variables(pillars) == []


def test_guard2_still_flags_genuinely_undefined_parameter():
    from quantforge.strategy.extraction.guards import check_undefined_variables
    pillars = {"position_sizing": {"present": True, "rules": [
        _rule("sizing_1", "w = TargetVol / sigma"),
    ]}}
    flags = check_undefined_variables(pillars)
    assert [f.undefined_variables for f in flags] == [["TargetVol"]]


# --- attach_split_evidence ---

PAPER_TEXT = """• In-sample (2000–2015): Used to train and optimize the strategy,
• Out-of-sample (2023–2024): The most recent data, used to evaluate
We split the data into four distinct sets:
"""


def _split_rule(rule_id, timeframe, description, evidence=None):
    rule = {"rule_id": rule_id, "description": description, "timeframe": timeframe,
            "provenance": "explicit", "source_ref": "Section 2.2, p.2",
            "notes": "split_label_requires_verification"}
    if evidence:
        rule["evidence"] = evidence
    return rule


def test_split_label_verified_against_source_line_removes_note():
    from quantforge.strategy.extraction.guards import attach_split_evidence
    pillars = {"backtesting": {"rules": [
        _split_rule("period_1", "2000–2015", "In-sample (2000–2015): train the strategy"),
    ]}}
    assert attach_split_evidence(pillars, PAPER_TEXT) == ["period_1"]
    rule = pillars["backtesting"]["rules"][0]
    assert rule["evidence"].startswith("In-sample (2000–2015): Used to train")
    assert "notes" not in rule


def test_split_label_not_in_source_stays_flagged():
    from quantforge.strategy.extraction.guards import attach_split_evidence
    pillars = {"backtesting": {"rules": [
        _split_rule("period_9", "1990–2000", "In-sample (1990–2000): invented"),
    ]}}
    assert attach_split_evidence(pillars, PAPER_TEXT) == []
    rule = pillars["backtesting"]["rules"][0]
    assert "evidence" not in rule and "split_label_requires_verification" in rule["notes"]


def test_split_label_needs_label_and_dates_on_same_line():
    from quantforge.strategy.extraction.guards import attach_split_evidence
    pillars = {"backtesting": {"rules": [
        _split_rule("period_1", "2000–2015", "Validation (2000–2015)"),
    ]}}
    # Line has the dates and a label ("in-sample"), so it verifies the dates;
    # a rule whose dates never share a line with a label would not.
    text = "Data from 2000–2015 is used.\nIn-sample is a term.\n"
    assert attach_split_evidence(pillars, text) == []


def test_split_label_verified_even_without_the_note():
    from quantforge.strategy.extraction.guards import attach_split_evidence
    rule = _split_rule("period_1", "2000–2015", "In-sample (2000–2015): train the strategy")
    rule.pop("notes")
    pillars = {"backtesting": {"rules": [rule]}}
    assert attach_split_evidence(pillars, PAPER_TEXT) == ["period_1"]
    assert pillars["backtesting"]["rules"][0]["evidence"].startswith("In-sample (2000")

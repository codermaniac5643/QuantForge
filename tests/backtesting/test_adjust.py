"""Price adjustment: notices, renames, factors and what is left for a person. No network."""

import io
import zipfile
from datetime import date

import pandas as pd
import pytest

from quantforge.backtesting.data.adjust import (
    AdjustSettings, adjust, build_adjusted, compare_returns, current_symbols,
    parse_purpose, parse_symbol_changes,
)
from quantforge.backtesting.data.nse import parse_day

SETTINGS = AdjustSettings(series=["EQ", "BE"], symbol_change_url="https://x", confirm_tolerance=0.25,
                          confirm_below=0.8, large_move=0.2, dividend_revision_days=45, large_dividend=0.25)


@pytest.mark.parametrize("purpose, factors", [
    ("BONUS 1:1", {"bonus": 0.5}), ("BONUS 1:2", {"bonus": 2 / 3}), ("BONUS 1 : 1", {"bonus": 0.5}),
    ("BON 2:3/DIV-RS.6 PR SHR", {"bonus": 0.6}), ("AGM/DIV-RS11PR SH/BON 1:1", {"bonus": 0.5}),
    ("FV SPLIT RS 10 TO RE 1", {"split": 0.1}), ("FV SPLIT RS.5/- TO RE.1/-", {"split": 0.2}),
    ("FVSPLT FRM RS 10 TO RS 2", {"split": 0.2}), ("FV SPLT FRM RS10 TO RE 1", {"split": 0.1}),
    ("BON 1:1/SPLIT RS.10TORS.5", {"bonus": 0.5, "split": 0.5}),
    ("BONUS1:1/FV SPL-RS10TORS5", {"bonus": 0.5, "split": 0.5}),
    ("BON 1:1/FV SPL RS.2TORE.1", {"bonus": 0.5, "split": 0.5}),
])
def test_splits_and_bonuses_are_read(purpose, factors):
    notice = parse_purpose(purpose)
    assert notice.factors == pytest.approx(factors) and not notice.unread and notice.break_reason is None


@pytest.mark.parametrize("purpose", ["DIV-RS 5 PER SHARE", "SPL INT DIV-RS.32/- PR SH", "AGM/DIV FIN-RS.8 SPL-RS.8",
                                     "INTEREST PAYMENT", "AGM/DIV-FIN 2.50/SPL-2.50"])
def test_dividends_change_nothing(purpose):
    notice = parse_purpose(purpose)
    assert not (notice.factors or notice.rights or notice.unread or notice.break_reason)


def test_rights_breaks_and_unreadable_actions():
    assert parse_purpose("RIGHTS 6:109 @PREM RS 448").rights == (6, 109, 448.0)
    assert parse_purpose("RIGHTS 7:50 @ PREM RS.59").rights == (7, 50, 59.0)
    for text in ("DEMERGER", "SCHEME OF ARRANGEMENT", "SCH OF AGMT-BONUS DEB 6:1", "SCHM OF AMLGMTN/ARRNGMNT"):
        assert parse_purpose(text).break_reason and not parse_purpose(text).factors
    assert parse_purpose("AGM/DIV-RS 29.50/BONUS").unread


CHANGES = parse_symbol_changes(
    b"NAME OF THE COMPANY,OLD SYMBOL,NEW SYMBOL,EFFECTIVE DATE\n"
    b"Vedanta, Limited,SSLT,VEDL,07-MAY-2015\nVedanta Limited,SESAGOA,SSLT,04-OCT-2013\n"
    b"Tata,TATAMOTORS,TMPV,24-OCT-2025\n")


def test_renames_are_followed_only_forward_in_time():
    symbols = pd.Series(["SESAGOA", "SSLT", "VEDL", "TATAMOTORS", "TATAMOTORS", "ITC"])
    dates = pd.Series(pd.to_datetime(["2012-01-02", "2014-01-02", "2016-01-04", "2020-01-02",
                                      "2025-11-03", "2012-01-02"]))
    assert list(current_symbols(symbols, dates, CHANGES)) == ["VEDL", "VEDL", "VEDL", "TMPV", "TATAMOTORS", "ITC"]


def prices(symbol, closes, series="EQ"):
    days = pd.bdate_range("2020-01-01", periods=len(closes))
    return pd.DataFrame({"date": days, "symbol": symbol, "series": series, "open": closes, "high": closes,
                         "low": closes, "close": closes, "volume": 100.0})


def notices(*rows):
    return pd.DataFrame([(s, pd.Timestamp(d), p) for s, d, p in rows], columns=["symbol", "ex_date", "purpose"])


def test_a_confirmed_split_adjusts_the_past_and_leaves_returns_true():
    table, report = adjust(prices("A", [100, 102, 20.6, 21]), notices(("A", "2020-01-03", "FV SPLIT RS 10 TO RS 2"),
                           ("A", "2020-01-03", "FV SPLIT RS 10 TO RS 2")), SETTINGS)
    assert list(table.close) == pytest.approx([20, 20.4, 20.6, 21])
    assert list(table.raw_close) == [100, 102, 20.6, 21] and list(table.volume) == [500, 500, 100, 100]
    assert len(report["applied"]) == 1 and report["unexplained_moves"] == []


def test_a_notice_the_price_does_not_confirm_is_not_applied():
    table, report = adjust(prices("A", [100, 101, 102]), notices(("A", "2020-01-02", "BONUS 1:1")), SETTINGS)
    assert list(table.close) == [100, 101, 102] and len(report["not_confirmed"]) == 1


def test_conflicting_and_unread_notices_are_listed_and_large_moves_remain_visible():
    table, report = adjust(prices("A", [100, 50, 50]), notices(
        ("A", "2020-01-02", "BONUS 1:1"), ("A", "2020-01-02", "BONUS 1:2")), SETTINGS)
    assert len(report["conflicting_notices"]) == 1 and len(report["unexplained_moves"]) == 1
    _, report = adjust(prices("A", [100, 50]), notices(("A", "2020-01-02", "AGM/BONUS")), SETTINGS)
    assert len(report["unread"]) == 1


def test_a_demerger_marks_the_last_day_before_it_and_changes_no_price():
    table, report = adjust(prices("A", [100, 101, 50]), notices(("A", "2020-01-03", "DEMERGER")), SETTINGS)
    assert list(table.break_after) == [False, True, False] and list(table.close) == [100, 101, 50]
    assert report["unexplained_moves"] == [] and len(report["breaks"]) == 1


def test_rights_use_the_theoretical_price():
    table, report = adjust(prices("A", [100, 96]), notices(("A", "2020-01-02", "RIGHTS 1:4 @PREM RS 80")), SETTINGS)
    assert table.close.iloc[0] == pytest.approx((4 * 100 + 80) / 5)
    assert len(report["applied_unconfirmable"]) == 1


def test_an_override_is_applied_and_recorded_with_its_source():
    settings = SETTINGS.model_copy(update={"overrides": [
        {"symbol": "A", "ex_date": "2020-01-02", "factor": 0.5, "source": "checked"}]})
    table, report = adjust(prices("A", [100, 50]), notices(("A", "2020-01-02", "AGM/BONUS")), settings)
    assert list(table.close) == [50, 50] and report["overrides"][0]["source"] == "checked"


def test_the_first_listed_series_wins_a_duplicate_day():
    both = pd.concat([prices("A", [90, 91], "BE"), prices("A", [100, 101])])
    table, _ = adjust(both, notices(), SETTINGS)
    assert list(table.close) == [100, 101]


def test_comparison_lists_days_that_move_differently():
    days = pd.bdate_range("2020-01-01", periods=3)
    found = compare_returns(pd.Series([10, 5, 5.5], days), pd.Series([20, 20, 22], days), 0.03)
    assert [d["date"] for d in found] == ["2020-01-02"]


def test_build_needs_built_tables(tmp_path):
    with pytest.raises(ValueError, match="build"):
        build_adjusted(tmp_path, SETTINGS, b"x")


def test_a_comma_in_a_name_and_the_third_date_style_are_read():
    header = "MKT,SERIES,SYMBOL,SECURITY,PREV_CL_PR,OPEN_PRICE,HIGH_PRICE,LOW_PRICE,CLOSE_PRICE,NET_TRDVAL,NET_TRDQTY,IND_SEC,CORP_IND,TRADES\n"
    actions = ("SERIES,SYMBOL,SECURITY,RECORD_DT,BC_STRT_DT,BC_END_DT,EX_DT,ND_STRT_DT,ND_END_DT,PURPOSE\n"
               "N1,BOND,Regular Income Bond, Opti,27-09-2010, , ,24-09-2010, , ,INTEREST PAYMENT \n"
               "EQ,ABC,ABC LTD, , , ,24/09/2010, , ,BONUS 1:1\n")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("Pd010910.csv", header + "N,EQ,ABC,ABC LTD,1,1,1,1,1,1,1,Y, ,1\n")
        archive.writestr("Bc010910.csv", actions)
    _, found = parse_day(buffer.getvalue(), date(2010, 9, 1), 1_000_000)
    assert list(found.purpose) == ["INTEREST PAYMENT", "BONUS 1:1"]
    assert found.ex_date.iloc[0] == pd.Timestamp("2010-09-24")


@pytest.mark.parametrize("text, expected", [
    ("RIGHTS 87:38@PRM RS 2.50", (87, 38, 2.5)), ("RIGHTS 3:19@PERM RS 1090", (3, 19, 1090.0)),
    ("RGHTS 6:179 PRM RS 1810", (6, 179, 1810.0))])
def test_other_spellings_of_rights(text, expected):
    assert parse_purpose(text).rights == expected


def test_a_bonus_debenture_scheme_is_a_break():
    assert parse_purpose("SCH AGMT-BONUS DEBT1:1").break_reason


def test_rights_add_the_face_value_of_that_day_to_the_premium():
    table, report = adjust(prices("A", [100, 96, 19.3, 19.4]), notices(
        ("A", "2020-01-02", "RIGHTS 1:4 @PRM RS 70"), ("A", "2020-01-03", "FV SPLIT RS 10 TO RS 2")),
        SETTINGS, face_values={"A": 2.0})
    entry = report["applied_unconfirmable"][0]
    assert entry["face_value"] == 10.0 and entry["factor"] == pytest.approx((4 * 100 + 80) / 500, abs=1e-6)


def test_face_values_are_read_from_the_securities_list():
    from quantforge.backtesting.data.adjust import parse_face_values
    raw = b"SYMBOL,NAME OF COMPANY, SERIES, FACE VALUE\nIDEA,Vodafone Idea,EQ,10\n"
    assert parse_face_values(raw) == {"IDEA": 10.0}
    with pytest.raises(ValueError, match="columns"):
        parse_face_values(b"A,B\n1,2\n")

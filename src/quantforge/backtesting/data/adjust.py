# src/quantforge/backtesting/data/adjust.py
"""
Adjusted prices for the shares that were ever index members, rebuilt from the
raw daily prices every time.

Rights notices give a premium; the issue price is that plus the face value at the
time, worked back from today's face value (NSE's securities list) through later
splits.

Splits, bonuses and rights issues are read from NSE's corporate action notices
and applied only when the price confirms them (rights and very small ratios
cannot be confirmed and are applied as stated). Demergers and schemes are not
estimated: the last day before them is marked, so a position is sold there.
Anything unreadable, unconfirmed or unexplained is listed, never repaired.
Dividends are not adjusted: these are price series.
"""

from __future__ import annotations

import io
import json
import re
from datetime import date
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from quantforge.backtesting.data.nse import _write_atomic, root
from quantforge.backtesting.data.store import DatasetError

_SPLIT = re.compile(r"SPL[A-Z]*[^0-9]{0,12}?R[SE]\.?\s*(\d+(?:\.\d+)?)\s*(?:/-)?\s*TO\s*(?:R[SE]\.?)?\s*(\d+(?:\.\d+)?)")
_BONUS = re.compile(r"\bBON(?:US)?\s*-?\s*(\d+)\s*:\s*(\d+)")
_RIGHTS = re.compile(r"\bR(?:IGHTS?|GHTS?|HTS?)\s*:?\s*(\d+)\s*:\s*(\d+)(?:.*?(?:PREM[A-Z]*|PRM|PERM)\s*@?\s*R[SE]\.?\s*(\d+(?:\.\d+)?))?")
_BREAK = re.compile(r"DE-?MERGER|SCHEME|SCHM|SCH OF|SCH ?AGMT|AMALG|AMLGM|ARRANGEMENT|CAPITAL RED")
_AMOUNT = re.compile(r"R[SE]\.?\s*(\d+(?:\.\d+)?)")
_AFTER_DIV = re.compile(r"DIV[A-Z\s\-.]*?(\d+(?:\.\d+)?)")
_FOLLOWS = re.compile(r"(?:SPL|SPECIAL|FIN|FINAL|INT|INTERIM)\b")
_NUMBER = re.compile(r"(\d+(?:\.\d+)?)")
_NOT_A_DIVIDEND = re.compile(r"REDEMPTION|STP\b|DE-?MERGER|SCHEME|CAPITAL RED|BUY ?BACK|\bPREF")
_HINT = re.compile(r"\bBON(?!D)|BONUS|SPLIT|SPLT|FVSPL|FV SPL|\bRIGHTS?\b|\bRGHTS\b|CONSOL")


class AdjustSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    series: list[str] = Field(min_length=1)          # first listed wins on a duplicate day
    symbol_change_url: str
    securities_url: str = ""                          # NSE's list with today's face values
    confirm_tolerance: float = Field(gt=0, lt=1)     # how far the price may be from the notice
    confirm_below: float = Field(gt=0, le=1)         # factors under this must be confirmed
    large_move: float = Field(gt=0)                  # unexplained moves beyond this are listed
    dividend_revision_days: int = Field(ge=0)       # the same amount this close is one dividend
    large_dividend: float = Field(gt=0)             # a dividend this share of the price is listed
    # {symbol, ex_date, factor, source[, is_split]}
    overrides: list[dict] = Field(default_factory=list)


@dataclass
class Notice:
    factors: dict[str, float] = field(default_factory=dict)     # "split" / "bonus" -> price factor
    rights: tuple[int, int, float] | None = None                # new, held, premium
    break_reason: str | None = None
    unread: bool = False                                        # looks like an action we cannot read


def parse_purpose(purpose: str) -> Notice:
    text = " ".join(str(purpose).upper().split())
    notice = Notice()
    if _BREAK.search(text):
        notice.break_reason = text
        return notice
    split = _SPLIT.search(text)
    if split:
        old, new = float(split[1]), float(split[2])
        if old > 0 and new > 0 and old != new:
            notice.factors["split"] = new / old
    bonus = _BONUS.search(text)
    if bonus and int(bonus[1]) > 0 and int(bonus[2]) > 0:
        notice.factors["bonus"] = int(bonus[2]) / (int(bonus[1]) + int(bonus[2]))
    rights = _RIGHTS.search(text)
    if rights and rights[3] is not None and int(rights[1]) > 0 and int(rights[2]) > 0:
        notice.rights = (int(rights[1]), int(rights[2]), float(rights[3]))
    if _HINT.search(text) and not notice.factors and notice.rights is None:
        notice.unread = True
    return notice


def parse_dividend(purpose: str) -> float | None:
    """
    Rupees per share paid by a cash dividend notice. None: not a dividend.
    NaN: a dividend whose amount is not in the wording.
    """
    text = " ".join(str(purpose).upper().split())
    if "DIV" not in text or _NOT_A_DIVIDEND.search(text):
        return None
    amounts, in_dividend = [], False
    for part in re.split(r"[/&+,]|\bAND\b", text):
        part = part.strip()
        if "DIV" in part:
            in_dividend = True
            found = _AMOUNT.search(part) or _AFTER_DIV.search(part)
        elif in_dividend and _FOLLOWS.match(part):
            found = _NUMBER.search(part)               # "+SPL 0.75" after a dividend
        else:
            in_dividend, found = False, None
        if found:
            amounts.append(float(found[1]))
    return float(sum(amounts)) if amounts else float("nan")


def dividend_table(notices: pd.DataFrame, settings: AdjustSettings) -> tuple[pd.DataFrame, dict]:
    """(symbol, ex_date, amount) of every dividend counted, and what was left out."""
    rows = notices[notices.symbol != ""].copy()
    rows["amount"] = rows.purpose.map(parse_dividend)
    dividends = rows[rows.amount.notna() | rows.purpose.str.upper().str.contains("DIV", na=False)
                     & ~rows.purpose.str.upper().str.contains(_NOT_A_DIVIDEND, na=False)]
    report: dict = {"no_amount": [], "no_ex_date": 0, "merged_revisions": 0, "large": []}
    unknown = dividends[~(dividends.amount > 0)]
    dated = dividends[dividends.amount > 0]
    report["no_ex_date"] = int(dated.ex_date.isna().sum())
    dated = dated.dropna(subset=["ex_date"])
    counted_days = set(zip(dated.symbol, dated.ex_date))
    for r in unknown.drop_duplicates(["symbol", "ex_date", "purpose"]).itertuples():
        if (r.symbol, r.ex_date) not in counted_days:
            report["no_amount"].append({"symbol": r.symbol, "ex_date": str(r.ex_date)[:10], "purpose": r.purpose})
    use = dated.sort_values(["symbol", "amount", "ex_date", "file_date"])
    use = use.drop_duplicates(["symbol", "ex_date", "amount"], keep="last")
    gap = use.groupby(["symbol", "amount"]).ex_date.diff().dt.days
    group = (gap.isna() | (gap > settings.dividend_revision_days)).cumsum()
    kept = use.sort_values("file_date").groupby(group.reindex(use.sort_values("file_date").index)).tail(1)
    report["merged_revisions"] = int(len(use) - len(kept))
    table = kept[["symbol", "ex_date", "amount"]].sort_values(["ex_date", "symbol"], ignore_index=True)
    return table, report


def flag_large_dividends(table: pd.DataFrame, prices: pd.DataFrame, limit: float) -> list[dict]:
    """Dividends worth more than `limit` of the price the day before: kept, but listed."""
    if table.empty:
        return []
    closes = prices[["symbol", "date", "raw_close"]].astype({"date": "datetime64[ns]"}).sort_values("date")
    joined = pd.merge_asof(table.astype({"ex_date": "datetime64[ns]"}).sort_values("ex_date"), closes,
                           left_on="ex_date", right_on="date",
                           by="symbol", allow_exact_matches=False)
    big = joined[joined.amount / joined.raw_close > limit]
    return [{"symbol": r.symbol, "ex_date": str(r.ex_date)[:10], "amount": r.amount,
             "close_before": r.raw_close} for r in big.itertuples()]


def parse_symbol_changes(raw: bytes) -> list[tuple[str, str, pd.Timestamp]]:
    """(old, new, effective date) from NSE's symbolchange.csv: name, old, new, date."""
    out = []
    for number, line in enumerate(raw.decode("latin-1").splitlines()):
        cells = [c.strip() for c in line.split(",")]
        if len(cells) < 4:
            continue
        day = pd.to_datetime(cells[-1], format="%d-%b-%Y", errors="coerce")
        if pd.isna(day):
            if number:
                raise DatasetError(f"symbol changes: unreadable line {number + 1}: {line[:80]!r}")
            continue
        out.append((cells[-3], cells[-2], day))
    if not out:
        raise DatasetError("symbol changes: no rows")
    return sorted(out, key=lambda c: c[2])


def parse_face_values(raw: bytes) -> dict[str, float]:
    """Today's face value per symbol from NSE's EQUITY_L.csv."""
    table = pd.read_csv(io.BytesIO(raw), dtype=str, skipinitialspace=True)
    table.columns = [c.strip().upper() for c in table.columns]
    if not {"SYMBOL", "FACE VALUE"} <= set(table.columns):
        raise DatasetError(f"securities list: unexpected columns {list(table.columns)}")
    values = pd.to_numeric(table["FACE VALUE"], errors="coerce")
    return {s.strip(): float(v) for s, v in zip(table["SYMBOL"], values) if v > 0}


def current_symbols(symbols: pd.Series, dates: pd.Series,
                    changes: list[tuple[str, str, pd.Timestamp]]) -> pd.Series:
    """Today's symbol for each (symbol, date): follow the renames made after that date."""
    by_old: dict[str, list[tuple[pd.Timestamp, str]]] = {}
    for old, new, day in changes:
        by_old.setdefault(old, []).append((day, new))

    def follow(symbol: str, when: pd.Timestamp) -> str:
        seen = 0
        while symbol in by_old and seen < 20:
            later = [(d, n) for d, n in by_old[symbol] if d > when]
            if not later:
                break
            when, symbol = min(later)
            seen += 1
        return symbol

    out = symbols.copy()
    renamed = symbols.isin(by_old)
    cache: dict[tuple[str, pd.Timestamp], str] = {}
    out[renamed] = [cache.setdefault((s, d), follow(s, d))
                    for s, d in zip(symbols[renamed], dates[renamed])]
    return out


def adjust(
    prices: pd.DataFrame, notices: pd.DataFrame, settings: AdjustSettings,
    face_values: dict[str, float] | None = None,
) -> tuple[pd.DataFrame, dict]:
    """
    `prices` and `notices` already carry today's symbols. Returns the adjusted
    table and a report of everything applied, refused or left for a person.
    """
    order = {s: i for i, s in enumerate(settings.series)}
    prices = prices[prices.series.isin(order)].copy()
    prices["_rank"] = prices.series.map(order)
    prices = (prices.sort_values(["symbol", "date", "_rank"], kind="stable")
              .drop_duplicates(["symbol", "date"]).drop(columns="_rank").reset_index(drop=True))
    report: dict = {k: [] for k in ("applied", "applied_unconfirmable", "not_confirmed", "unread",
                                    "breaks", "conflicting_notices", "overrides", "unexplained_moves")}
    events: dict[tuple[str, pd.Timestamp], list[tuple[Notice, str]]] = {}
    for row in notices.dropna(subset=["ex_date"]).drop_duplicates(["symbol", "ex_date", "purpose"]).itertuples():
        notice = parse_purpose(row.purpose)
        if notice.factors or notice.rights or notice.break_reason or notice.unread:
            events.setdefault((row.symbol, row.ex_date), []).append((notice, " ".join(row.purpose.split())))
    overrides = {(o["symbol"], pd.Timestamp(o["ex_date"])): o for o in settings.overrides}

    splits: dict[str, dict[pd.Timestamp, float]] = {}
    for (symbol, ex_date), found in events.items():
        for notice, _ in found:
            if "split" in notice.factors:
                splits.setdefault(symbol, {})[ex_date] = notice.factors["split"]
    for (symbol, ex_date), override in overrides.items():
        if override.get("is_split"):
            splits.setdefault(symbol, {})[ex_date] = float(override["factor"])

    def face_value_at(symbol: str, when: pd.Timestamp) -> float | None:
        today = (face_values or {}).get(symbol)
        if today is None:
            return None
        later = [f for day, f in splits.get(symbol, {}).items() if day > when]
        return today / float(np.prod(later)) if later else today

    factor = np.ones(len(prices))
    break_after = np.zeros(len(prices), bool)
    positions = {s: g.index for s, g in prices.groupby("symbol", sort=False)}
    dates, close = prices.date.to_numpy(), prices.close.to_numpy(float)
    for key in sorted(set(events) | set(overrides)):
        symbol, ex_date = key
        if symbol not in positions:
            continue
        index = positions[symbol]
        first_after = int(np.searchsorted(dates[index], np.datetime64(ex_date), side="left"))
        if first_after == 0 or first_after == len(index):
            continue                                        # nothing before, or not yet reached
        before, after = index[first_after - 1], index[first_after]
        observed = close[after] / close[before]
        found = events.get(key, [])
        entry = {"symbol": symbol, "ex_date": str(ex_date.date()),
                 "notice": " | ".join(t for _, t in found), "price_ratio": round(float(observed), 4)}
        if key in overrides:
            value = float(overrides[key]["factor"])
            factor[index[:first_after]] *= value
            report["overrides"].append({**entry, "factor": value, "source": overrides[key]["source"]})
            continue
        if any(n.break_reason for n, _ in found):
            break_after[before] = True
            report["breaks"].append(entry)
            continue
        kinds: dict[str, set[float]] = {}
        rights = {n.rights for n, _ in found if n.rights}
        for notice, _ in found:
            for kind, value in notice.factors.items():
                kinds.setdefault(kind, set()).add(round(value, 10))
        if any(len(v) > 1 for v in kinds.values()) or len(rights) > 1:
            report["conflicting_notices"].append(entry)
            continue
        value = float(np.prod([next(iter(v)) for v in kinds.values()])) if kinds else 1.0
        if rights:
            new, held, premium = next(iter(rights))
            face = face_value_at(symbol, ex_date)
            entry["face_value"] = "unknown: premium used as the issue price" if face is None else face
            issue = premium + (face or 0.0)
            theoretical = (held * close[before] + new * issue) / ((held + new) * close[before])
            value *= min(1.0, theoretical)
        if value == 1.0:
            if any(n.unread for n, _ in found):
                report["unread"].append(entry)
            continue
        entry["factor"] = round(value, 6)
        if value < settings.confirm_below or value > 1 / settings.confirm_below:
            if abs(observed / value - 1) > settings.confirm_tolerance:
                report["not_confirmed"].append(entry)
                continue
            report["applied"].append(entry)
        else:
            report["applied_unconfirmable"].append(entry)
        factor[index[:first_after]] *= value

    for column in ("open", "high", "low", "close"):
        prices["raw_" + column] = prices[column]
        prices[column] = prices[column] * factor
    prices["volume"] = prices.volume / factor
    prices["factor"] = factor
    prices["break_after"] = break_after
    for symbol, index in positions.items():
        values = prices.close.to_numpy(float)[index]
        move = values[1:] / values[:-1] - 1
        for i in np.flatnonzero(np.abs(move) > settings.large_move):
            if not break_after[index[i]]:
                report["unexplained_moves"].append({
                    "symbol": symbol, "date": str(pd.Timestamp(dates[index[i + 1]]).date()),
                    "previous_date": str(pd.Timestamp(dates[index[i]]).date()),
                    "move": round(float(move[i]), 4)})
    return prices, report


def compare_returns(ours: pd.Series, reference: pd.Series, limit: float) -> list[dict]:
    """Days on which two close series of one share move differently by more than `limit`."""
    both = pd.concat([ours, reference], axis=1, join="inner", keys=["ours", "reference"]).dropna()
    gap = both.ours.pct_change() - both.reference.pct_change()
    return [{"date": str(d.date()), "ours": round(float(both.ours.pct_change()[d]), 4),
             "reference": round(float(both.reference.pct_change()[d]), 4)}
            for d in gap.index[gap.abs() > limit]]


def refresh_reference(data_dir: Path, settings: AdjustSettings, get, today: date | None = None) -> list[str]:
    """
    Download NSE's symbol-change list and securities list again, check that they
    read, and replace the saved copies. Returns the names whose content changed.
    """
    today, changed = today or date.today(), []
    for name, url, parse in (("symbolchange.csv", settings.symbol_change_url, parse_symbol_changes),
                             ("securities.csv", settings.securities_url, parse_face_values)):
        status, body = get(url)
        if status != 200:
            raise DatasetError(f"{name}: HTTP {status}")
        parse(body)
        path = root(data_dir) / name
        if not path.is_file() or path.read_bytes() != body:
            if path.is_file():      # keep what a past run was built from
                _write_atomic(root(data_dir) / "reference_history" / f"{name}.{today:%Y%m%d}", path.read_bytes())
            _write_atomic(path, body)
            changed.append(name)
    return changed


def build_adjusted(
    data_dir: Path, settings: AdjustSettings, symbol_changes: bytes, securities: bytes | None = None,
    chosen: set[str] | None = None, name: str = "members",
) -> tuple[Path, dict]:
    """
    The `chosen` shares (today's symbols), or every share that was ever flagged as
    an index member, saved as adjusted/<name>.parquet.
    """
    daily = sorted((root(data_dir) / "daily").glob("*.parquet"))
    if not daily:
        raise DatasetError("no daily price tables: run `data nse build` first")
    changes = parse_symbol_changes(symbol_changes)
    members: set[str] = set(chosen or ())
    for path in daily if chosen is None else []:
        prices = pd.read_parquet(path)
        if "index_flag" not in prices.columns:
            raise DatasetError("the price tables hold no index flag: run `data nse build` again")
        flagged = prices[(prices.index_flag == "Y") & (prices.symbol != "") & prices.series.isin(settings.series)]
        members |= set(current_symbols(flagged.symbol, flagged.date, changes))
    prices_parts, notice_parts = [], []
    for path in daily:
        prices = pd.read_parquet(path)
        prices = prices[(prices.symbol != "") & prices.series.isin(settings.series)].copy()
        prices["symbol_then"] = prices.symbol
        prices["symbol"] = current_symbols(prices.symbol, prices.date, changes)
        prices_parts.append(prices[prices.symbol.isin(members)])
        actions = root(data_dir) / "actions" / path.name
        if actions.is_file():
            notices = pd.read_parquet(actions)
            notices = notices[(notices.symbol != "") & notices.series.isin(settings.series)].copy()
            notices["symbol"] = current_symbols(notices.symbol, notices.file_date, changes)
            notice_parts.append(notices[notices.symbol.isin(members)])
    if not notice_parts:
        raise DatasetError("no corporate action tables: run `data nse build` first")
    table, report = adjust(pd.concat(prices_parts, ignore_index=True),
                           pd.concat(notice_parts, ignore_index=True), settings,
                           parse_face_values(securities) if securities else None)
    report["members"] = sorted(members)
    dividends, dividend_report = dividend_table(pd.concat(notice_parts, ignore_index=True), settings)
    dividends = dividends[dividends.symbol.isin(members)].reset_index(drop=True)
    dividend_report["large"] = flag_large_dividends(dividends, table, settings.large_dividend)
    dividend_report["counted"] = int(len(dividends))
    dividend_report["no_amount"] = [d for d in dividend_report["no_amount"] if d["symbol"] in members]
    report["dividends"] = dividend_report
    target = root(data_dir) / "adjusted" / f"{name}.parquet"
    dividend_buffer = io.BytesIO()
    dividends.to_parquet(dividend_buffer, index=False)
    _write_atomic(target.with_name(f"{name}_dividends.parquet"), dividend_buffer.getvalue())
    buffer = io.BytesIO()
    table.to_parquet(buffer, index=False)
    _write_atomic(target, buffer.getvalue())
    notes = "report.json" if name == "members" else f"{name}_report.json"
    _write_atomic(target.with_name(notes), json.dumps(report, indent=1).encode("utf-8"))
    return target, report

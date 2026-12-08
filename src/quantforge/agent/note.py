# src/quantforge/agent/note.py
"""
The daily note: facts written by code, plus an optional paragraph from the model.

The facts section costs nothing and cannot invent a number. The model's paragraph
is checked afterwards: if it contains any number that is not in the facts, it is
dropped and the note says so.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from quantforge.agent.facts import ExamConfig, account_facts
from quantforge.llm.budget import BudgetExhaustedError, LLMDisabledError
from quantforge.llm.daily_budget import AgentLLM, SpendLogError
from quantforge.llm.prompts.agent.note import SYSTEM, build_note_prompt
from quantforge.llm.provider import LLMProviderError, LLMRequest

_NUMBER = re.compile(r"\d[\d,]*\.?\d*")


def numbers_in(text: str) -> list[float]:
    out = []
    for found in _NUMBER.findall(text):
        try:
            out.append(float(found.replace(",", "").rstrip(".")))
        except ValueError:
            continue
    return out


def foreign_numbers(model_text: str, facts: list[dict]) -> list[float]:
    """Numbers in the model's text that match nothing in the facts (within rounding)."""
    known = numbers_in(json.dumps(facts, default=str))
    bad = []
    for number in numbers_in(model_text):
        if not any(abs(number - k) <= max(0.011, 0.005 * abs(k)) for k in known):
            bad.append(number)
    return bad


def _money(x: float | None) -> str:
    return "-" if x is None else f"₹{x:,.0f}"


def render_account(f: dict) -> str:
    head = f"### {f['account']} (SIMULATED){' - FROZEN' if f.get('frozen') else ''}"
    if "return_since_start_pct" not in f:
        return f"{head}\n\n{f.get('status', 'no data')}.\n"
    lines = [head, "",
             f"- Recorded through {f['as_of']}; {f['holdings']} holdings; {f['cash_share_pct']}% in cash.",
             f"- Value {_money(f['value'])} from {_money(f['starting_capital'])}: "
             f"{f['return_since_start_pct']:+}% since {f['start']}. Worst fall from a peak so far "
             f"{f['worst_drawdown_pct']}%; now {f['drawdown_from_peak_pct']}% below the peak."]
    if "benchmark_return_since_start_pct" in f:
        lines.append(f"- {f['benchmark_label']}: {f['benchmark_return_since_start_pct']:+}% over the same days "
                     f"(gap {f['gap_to_benchmark_pct']:+} points).")
    lines.append(f"- Trades so far {f['fills_total']}, costs paid {_money(f['costs_paid'])}; "
                 f"{f['orders_waiting']} orders wait for the next open.")
    if f["largest"]:
        lines.append("- Largest holdings: " + ", ".join(f"{h['asset']} {h['weight_pct']}%" for h in f["largest"]) + ".")
    for fill in f["fills_on_last_day"]:
        lines.append(f"- Last day: {'bought' if fill['units'] > 0 else 'sold'} {abs(fill['units']):g} "
                     f"{fill['asset']} at {fill['price']} ({fill['reason']}).")
    if f.get("next_review"):
        lines.append(f"- Next review: {f['next_review']}.")
    lines.append(f"- Exam: day {f['exam_day']}; progress reports at 6 and 12 months, the verdict at "
                 f"{f['exam_verdict_checkpoint']}.")
    if f["alerts_breached"]:
        lines.append("- **Needs attention:** " + "; ".join(
            f"{b['alert']} is {b['value']} (limit {b['limit']})" for b in f["alerts_breached"]) + ".")
    else:
        lines.append("- No alert is breached.")
    return "\n".join(lines) + "\n"


def render_note(day: date, facts: list[dict], spend: dict | None, model_text: str | None,
                model_status: str) -> str:
    parts = [f"# Daily note, {day}", "",
             "All money here is simulated. These are experiments, not proven strategies.", ""]
    if model_text:
        parts += ["## In plain words", "", model_text.strip(), ""]
    elif model_status:
        parts += [f"_{model_status}_", ""]
    parts += ["## Accounts", ""] + [render_account(f) for f in facts]
    if spend:
        parts += ["## Model spending today", "",
                  f"${spend['spent_usd']:.4f} of ${spend['limit_usd']:.4f} in {spend['calls']} calls.", ""]
    parts += ["_Numbers above come from the saved ledgers. The paragraph, if present, was written by a model "
              "and checked against them._"]
    return "\n".join(parts) + "\n"


@dataclass
class NoteResult:
    path: Path
    model_text_used: bool
    status: str
    spent_usd: float


def write_note(
    *, accounts_dir: Path, project_root: Path, folder: str, alert_defaults: dict[str, float], today: date,
    data_dir: Path, exam: ExamConfig, calendar, llm: AgentLLM | None, model_text: bool, max_words: int,
    account_ids: list[str] | None = None,
) -> NoteResult:
    ids = account_ids or sorted(p.name for p in accounts_dir.iterdir() if (p / "account.json").is_file())
    facts = [account_facts(accounts_dir, a, alert_defaults, today=today, data_dir=data_dir, exam=exam,
                           calendar=calendar, root=project_root) for a in ids]
    text, status, spent_before = None, "", None
    spend = None
    if llm is not None:
        spent_before = llm.guard.today().spent_usd
    if model_text and llm is not None:
        request = LLMRequest(prompt=build_note_prompt(facts, max_words), system_prompt=SYSTEM,
                             max_tokens=min(600, int(max_words * 3)), temperature=0.1)
        try:
            response = asyncio.run(llm.call(request, "daily_note"))
            bad = foreign_numbers(response.content, facts)
            if bad:
                status = ("The model's paragraph was dropped: it contained numbers that are not in the facts "
                          f"({', '.join(f'{b:g}' for b in bad[:5])}).")
            else:
                text = response.content
        except (BudgetExhaustedError, LLMDisabledError, SpendLogError, LLMProviderError) as error:
            status = f"No model paragraph today: {error}"
    elif model_text:
        status = "No model paragraph: the agent's model is not available."
    if llm is not None:
        today_spend = llm.guard.today()
        spend = {"spent_usd": today_spend.spent_usd, "limit_usd": today_spend.limit_usd, "calls": today_spend.calls}
    target = project_root / folder / f"{today}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_note(today, facts, spend, text, status), encoding="utf-8")
    spent = (llm.guard.today().spent_usd - (spent_before or 0.0)) if llm is not None else 0.0
    return NoteResult(target, text is not None, status or ("model paragraph added" if text else "facts only"), spent)

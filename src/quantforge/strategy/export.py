"""A spec as text a person can paste into their own AI, and a reader for the answer that comes back.

The text says what the paper gave, what it did not, and asks only for rules for the missing parts, in one JSON shape that
`parse_reply` reads. Nothing is sent anywhere by QuantForge: the person copies it themselves.
"""

from __future__ import annotations

import json
import re

from quantforge.strategy.coverage import FOUND, LABELS
from quantforge.strategy.gaps import GapError, clean_rules
from quantforge.strategy.models.spec import PILLAR_NAMES

ANSWER_SHAPE = {
    "supplied": [{"pillar": "exit", "rules": [
        {"description": "what the rule does, in one sentence", "formula": "optional formula with every variable defined",
         "timeframe": "optional, e.g. daily", "data_inputs": "optional, e.g. close prices", "notes": "why you chose this"}]}],
    "skipped": ["pillar names you chose to leave out"],
}


def build_prompt(title: str, sheet: str, coverage: dict) -> str:
    """Instructions, the missing parts, the answer format, then the paper's extracted spec."""
    gaps = [p for p in coverage["parts"] if p["state"] != FOUND]
    lines = [
        "You are helping complete a trading strategy that was extracted from a research paper.",
        "",
        f"Paper: {title}",
        f"{coverage['headline']}",
        "",
        "How to work:",
        "- The extracted spec below is exactly what the paper says. Do not change it and do not restate it.",
        "- Propose rules ONLY for the missing parts listed next. These are your own suggestions, not the paper's.",
        "- Mark nothing as coming from the paper. Define every variable you use in a formula.",
        "- If a part is better left out, put its name in \"skipped\" instead of inventing a rule.",
        "",
        "Parts to fill:",
    ]
    for p in gaps:
        lines.append(f"- {p['pillar']} ({LABELS[p['pillar']]}, {p['state'].replace('_', ' ')}): {p['meaning']}")
        if p["what_is_missing"]:
            lines.append(f"    What the paper leaves out: {p['what_is_missing']}")
        if p["implication"]:
            lines.append(f"    Why it matters: {p['implication']}")
    if not gaps:
        lines.append("- None. The paper gives all nine parts; there is nothing to add.")
    lines += ["", "Answer with one JSON object in a ```json block and nothing else, in this shape:",
              "```json", json.dumps(ANSWER_SHAPE, indent=2), "```",
              "Allowed pillar names: " + ", ".join(PILLAR_NAMES) + ".", "",
              "----- The extracted spec (from the paper) -----", "", sheet]
    return "\n".join(lines)


_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)


def parse_reply(text: str, coverage: dict, by: str) -> dict:
    """Read an AI's answer into per-part rules the person can review. Writes nothing; problems are listed, not raised."""
    if not isinstance(text, str) or not text.strip():
        raise GapError("paste the AI's answer first")
    if len(text) > 100_000:
        raise GapError("that answer is too long to read")
    match = _FENCE.search(text)
    candidate = match.group(1) if match else text[text.find("{"): text.rfind("}") + 1]
    try:
        data = json.loads(candidate)
    except ValueError:
        raise GapError("could not find the JSON object in that answer; ask the AI to answer in the requested shape") from None
    if not isinstance(data, dict):
        raise GapError("the answer must be a JSON object")
    states = {p["pillar"]: p["state"] for p in coverage["parts"]}
    supplied, skipped, problems = [], [], []
    for item in data.get("supplied") or []:
        pillar = item.get("pillar") if isinstance(item, dict) else None
        if pillar not in states:
            problems.append(f"{pillar!r} is not one of the nine parts; left out")
        elif states[pillar] == FOUND:
            problems.append(f"{pillar}: the paper already gives this part; left out")
        else:
            try:
                clean_rules(pillar, item.get("rules"), by)
                supplied.append({"pillar": pillar, "rules": item["rules"]})
            except GapError as error:
                problems.append(f"{pillar}: {error}")
    for pillar in data.get("skipped") or []:
        if pillar in states and states[pillar] != FOUND:
            skipped.append(pillar)
        else:
            problems.append(f"{pillar!r} cannot be skipped; left out")
    return {"supplied": supplied, "skipped": skipped, "problems": problems}

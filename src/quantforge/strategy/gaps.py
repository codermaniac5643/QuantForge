"""What a person does about a part the paper did not give.

Three ways, all kept apart from the paper's own spec (which is never changed):
  supply   the person's own rule, written as a new variant with provenance 'quantforge_added'
  variant  use a variant that already adds a rule for the part
  skip     leave it out on purpose; the backtest runs without it
The paper's words and the person's words never mix: the base spec stays exactly as extracted.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from quantforge.database.models.strategy import SpecGapChoiceRecord, StrategyRecord
from quantforge.strategy.models.enums import ProvenanceLabel
from quantforge.strategy.models.spec import PILLAR_NAMES, RuleObject, StrategySpecification
from quantforge.strategy.variant_service import VariantError, VariantService

CHOICES = ("supply", "variant", "skip")
MAX_RULES = 20
LIMITS = {"description": 2000, "formula": 1000, "timeframe": 200, "data_inputs": 500, "notes": 1000}


class GapError(ValueError):
    """The request cannot be done; the message says why, in words a person can act on."""


def clean_rules(pillar: str, raw: object, by: str) -> list[RuleObject]:
    """Turn what a person (or their AI) wrote into rules that say they are QuantForge's, not the paper's."""
    if pillar not in PILLAR_NAMES:
        raise GapError(f"{pillar!r} is not one of the nine parts")
    if not isinstance(raw, list) or not raw:
        raise GapError("give at least one rule")
    if len(raw) > MAX_RULES:
        raise GapError(f"at most {MAX_RULES} rules at a time")
    rules = []
    for n, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise GapError(f"rule {n} must be an object with a description")
        fields = {}
        for key, limit in LIMITS.items():
            value = item.get(key)
            if value is None or value == "":
                continue
            if not isinstance(value, str):
                raise GapError(f"rule {n}: {key} must be text")
            if len(value) > limit:
                raise GapError(f"rule {n}: {key} is longer than {limit} characters")
            fields[key] = value.strip()
        if not fields.get("description"):
            raise GapError(f"rule {n} needs a description")
        rules.append(RuleObject(rule_id=f"{pillar}.{n}", provenance=ProvenanceLabel.QUANTFORGE_ADDED,
                                source_ref=f"Supplied by {by}, not stated in the paper", **fields))
    return rules


def variant_pillars(rules: list[RuleObject], variant_name: str) -> set[str]:
    """Which parts a variant adds rules for: by the rule id prefix, and the default risk variant is risk management."""
    found = {r.rule_id.split(".", 1)[0] for r in rules if "." in r.rule_id}
    if variant_name == "default_risk":
        found.add("risk_management")
    return {p for p in found if p in PILLAR_NAMES}


class GapService:
    def __init__(self, session: Session, storage_root: Path) -> None:
        self.session = session
        self.variants = VariantService(session, storage_root)

    # reads ───────────────────────────────────────────────────────────────

    def choices(self, strategy_id: uuid.UUID) -> dict[str, dict]:
        out: dict[str, dict] = {}
        rows = self.session.scalars(select(SpecGapChoiceRecord).where(SpecGapChoiceRecord.strategy_id == strategy_id)).all()
        for row in rows:
            variant = self.session.get(StrategyRecord, row.variant_strategy_id) if row.variant_strategy_id else None
            out[row.pillar] = {
                "choice": row.choice, "note": row.note, "chosen_by": row.chosen_by,
                "chosen_at": row.chosen_at.isoformat() if row.chosen_at else None,
                "variant_id": str(row.variant_strategy_id) if row.variant_strategy_id else None,
                "variant_name": f"{variant.variant} v{variant.version}" if variant else None}
        return out

    def options(self, strategy_id: uuid.UUID) -> dict[str, list[dict]]:
        """For each part, the variants of this paper that already add a rule for it."""
        base = self.session.get(StrategyRecord, strategy_id)
        out: dict[str, list[dict]] = {}
        if base is None:
            return out
        for record in self.variants.list_variants(base.paper_id):
            try:
                spec = self.variants.get_variant_spec(record.id)
            except VariantError:
                continue
            for pillar in variant_pillars(spec.added_rules, record.variant):
                rules = [r for r in spec.added_rules if r.rule_id.startswith(f"{pillar}.")
                         or (record.variant == "default_risk" and pillar == "risk_management")]
                out.setdefault(pillar, []).append({
                    "id": str(record.id), "name": f"{record.variant} v{record.version}", "status": getattr(record.status, "value", record.status),
                    "rules": [{"rule_id": r.rule_id, "description": r.description, "formula": r.formula} for r in rules]})
        return out

    # writes ──────────────────────────────────────────────────────────────

    def _record(self, strategy_id, pillar, choice, variant_id, note, by) -> None:
        row = self.session.scalar(select(SpecGapChoiceRecord).where(
            SpecGapChoiceRecord.strategy_id == strategy_id, SpecGapChoiceRecord.pillar == pillar))
        if row is None:
            row = SpecGapChoiceRecord(strategy_id=strategy_id, pillar=pillar, chosen_by=by)
            self.session.add(row)
        row.choice, row.variant_strategy_id, row.note = choice, variant_id, (note or None)
        row.chosen_by, row.chosen_at = by, datetime.now(timezone.utc)
        self.session.flush()

    def decide(self, spec: StrategySpecification, strategy_id: uuid.UUID, pillar: str, body: dict, by: str) -> None:
        from quantforge.strategy.coverage import FOUND, state_of

        if pillar not in PILLAR_NAMES:
            raise GapError(f"{pillar!r} is not one of the nine parts")
        choice = body.get("choice")
        if choice not in CHOICES:
            raise GapError("choice must be supply, variant or skip")
        if state_of(spec, pillar) == FOUND:
            raise GapError("the paper already gives this part; there is nothing to fill")
        note = body.get("note")
        if note is not None and (not isinstance(note, str) or len(note) > 1000):
            raise GapError("the note must be text of at most 1000 characters")
        if choice == "skip":
            self._record(strategy_id, pillar, "skip", None, note, by)
        elif choice == "variant":
            try:
                wanted = uuid.UUID(str(body.get("variant_id")))
            except ValueError:
                raise GapError("say which variant to use") from None
            if wanted not in {uuid.UUID(o["id"]) for o in self.options(strategy_id).get(pillar, [])}:
                raise GapError("that variant does not add a rule for this part of this paper")
            self._record(strategy_id, pillar, "variant", wanted, note, by)
        else:
            base = self.session.get(StrategyRecord, strategy_id)
            if base is None or base.status != "approved":
                raise GapError("approve the spec first: your own rules are added as a variant of an approved spec")
            rules = clean_rules(pillar, body.get("rules"), by)
            try:
                made = self.variants.create_variant(
                    strategy_id, f"my_{pillar}", f"{by}'s own rule for {pillar}, not from the paper",
                    note or "Supplied by the person because the paper does not give this part.", rules)
            except VariantError as error:
                raise GapError(str(error)) from None
            self._record(strategy_id, pillar, "supply", made.strategy_id, note, by)

    def undo(self, strategy_id: uuid.UUID, pillar: str) -> None:
        row = self.session.scalar(select(SpecGapChoiceRecord).where(
            SpecGapChoiceRecord.strategy_id == strategy_id, SpecGapChoiceRecord.pillar == pillar))
        if row is not None:
            self.session.delete(row)
            self.session.flush()

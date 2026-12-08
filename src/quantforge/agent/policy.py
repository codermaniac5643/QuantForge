# src/quantforge/agent/policy.py
"""
The policy engine. Every tool call is judged here before anything runs.

The policy is one JSON file. Anything it does not list is denied. Tools named in
`never` are denied whatever else the file says, and approval cannot unlock them.
The engine is pure: it is given the call and today's usage counts and returns a
decision with the reason, so the same call always gets the same answer.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Outcome = Literal["allow", "deny", "require_approval"]
_EFFECTS = ("allow", "deny", "require_approval")


class ArgRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min: float | None = None
    max: float | None = None
    enum: list[str] | None = None
    max_length: int | None = Field(default=None, gt=0)


class ToolRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effect: str | dict[str, str]              # one outcome, or one per role
    roles: list[str] = Field(min_length=1)
    accounts: list[str] = Field(default_factory=lambda: ["*"])   # glob patterns
    args: dict[str, ArgRule] = Field(default_factory=dict)
    max_per_day: int | None = Field(default=None, gt=0)
    approval_expires_hours: int = Field(default=24, gt=0)
    reason: str = ""

    @model_validator(mode="after")
    def effects_are_known(self) -> "ToolRule":
        found = [self.effect] if isinstance(self.effect, str) else list(self.effect.values())
        if any(e not in _EFFECTS for e in found):
            raise ValueError(f"effect must be one of {_EFFECTS}")
        if isinstance(self.effect, dict) and not set(self.effect) <= set(self.roles):
            raise ValueError("an effect is given for a role the tool does not allow")
        return self


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_calls_per_day: dict[str, int] = Field(default_factory=dict)   # role -> calls


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    enabled: bool
    timezone: str
    roles: list[str] = Field(min_length=1)
    never: dict[str, str]
    limits: Limits = Field(default_factory=Limits)
    alert_defaults: dict[str, float] = Field(default_factory=dict)
    tools: dict[str, ToolRule]

    @model_validator(mode="after")
    def consistent(self) -> "Policy":
        clash = set(self.never) & set(self.tools)
        if clash:
            raise ValueError(f"tools cannot be both in `never` and allowed: {sorted(clash)}")
        for name, rule in self.tools.items():
            if not set(rule.roles) <= set(self.roles):
                raise ValueError(f"tool {name!r} names a role the policy does not define")
        return self


def load_policy(path: Path) -> tuple[Policy, str]:
    """The policy and a hash of its content, so each decision names the rules in force."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    digest = hashlib.sha256(json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return Policy.model_validate(raw), digest


@dataclass(frozen=True)
class ToolCall:
    tool: str
    role: str
    actor: str
    account: str | None
    arguments: dict


@dataclass(frozen=True)
class Usage:
    """What has already been called today."""
    calls_by_role: int = 0
    calls_of_tool: int = 0


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    reason: str
    rule: str | None = None            # which part of the policy decided
    expires_hours: int | None = None   # for approvals


class PolicyEngine:
    def __init__(self, policy: Policy, policy_hash: str) -> None:
        self.policy, self.policy_hash = policy, policy_hash

    def evaluate(self, call: ToolCall, usage: Usage, approved: bool = False) -> Decision:
        """
        `approved`: the owner has already approved this call. It lifts only the
        approval requirement; every other check is made again.
        """
        p = self.policy
        if not p.enabled:
            return Decision("deny", "the policy is switched off (enabled: false)", "enabled")
        if call.tool in p.never:
            return Decision("deny", p.never[call.tool], f"never.{call.tool}")
        rule = p.tools.get(call.tool)
        if rule is None:
            return Decision("deny", f"{call.tool!r} is not a tool the policy lists", "default")
        if call.role not in p.roles or call.role not in rule.roles:
            return Decision("deny", f"role {call.role!r} may not call {call.tool}", f"tools.{call.tool}.roles")
        effect = rule.effect if isinstance(rule.effect, str) else rule.effect.get(call.role, "deny")
        if effect == "deny":
            return Decision("deny", rule.reason or f"{call.tool} is denied", f"tools.{call.tool}.effect")
        if call.account is not None and not any(fnmatch.fnmatch(call.account, g) for g in rule.accounts):
            return Decision("deny", f"{call.tool} may not touch account {call.account!r}",
                            f"tools.{call.tool}.accounts")
        for name, value in call.arguments.items():
            if name not in rule.args:
                continue
            problem = _argument_problem(name, value, rule.args[name])
            if problem:
                return Decision("deny", problem, f"tools.{call.tool}.args.{name}")
        limit = p.limits.max_calls_per_day.get(call.role)
        if limit is not None and usage.calls_by_role >= limit:
            return Decision("deny", f"role {call.role!r} has made its {limit} calls for today", "limits")
        if rule.max_per_day is not None and usage.calls_of_tool >= rule.max_per_day:
            return Decision("deny", f"{call.tool} has been called {rule.max_per_day} times today",
                            f"tools.{call.tool}.max_per_day")
        if effect == "require_approval" and not approved:
            return Decision("require_approval", f"{call.tool} by {call.role} needs the owner's approval",
                            f"tools.{call.tool}.effect", rule.approval_expires_hours)
        return Decision("allow", rule.reason or "allowed", f"tools.{call.tool}.effect")


def _argument_problem(name: str, value: object, rule: ArgRule) -> str | None:
    if rule.enum is not None and str(value) not in rule.enum:
        return f"{name} must be one of {rule.enum}, not {value!r}"
    if rule.min is not None or rule.max is not None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"{name} must be a number"
        if rule.min is not None and value < rule.min:
            return f"{name} {value} is below the minimum {rule.min}"
        if rule.max is not None and value > rule.max:
            return f"{name} {value} is above the maximum {rule.max}"
    if rule.max_length is not None and len(str(value)) > rule.max_length:
        return f"{name} is longer than {rule.max_length} characters"
    return None

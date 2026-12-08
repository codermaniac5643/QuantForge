# Agent runtime: policy, tools, audit and approvals

**Audience:** the project owner and agents continuing the work.
**Built:** 2026-12-08. The agent itself (the language-model loop and chat) is not built yet; this is the layer it will act through.

## The idea

Every action the paper-bot agent takes is a **tool call**. Before anything runs, a **policy engine** reads a JSON file and answers allow, deny or require approval. Every call, whatever the answer, becomes a row in an append-only audit log. A request that needs approval waits until the owner decides.

```
request -> policy decision -> run | wait for the owner | refuse -> audit row
```

## Files

| Part | File |
|---|---|
| Policy (JSON, not YAML) | `config/agent_policy.json` |
| Policy engine | `src/quantforge/agent/policy.py` |
| Tools (typed arguments and handlers) | `src/quantforge/agent/tools.py` |
| Runtime: call, approve, reject | `src/quantforge/agent/runtime.py` |
| Audit and approval interface, in-memory sink | `src/quantforge/agent/audit.py` |
| Postgres sink | `src/quantforge/agent/sinks.py` |
| Operating settings and their history | `src/quantforge/agent/settings.py` |
| Database models, repositories, migration | `database/models/agent.py`, `database/repositories/agent.py`, `migrations/versions/004_agent_audit.py` |
| Commands | `quantforge agent …` |
| Model spending limit (separate) | `src/quantforge/llm/daily_budget.py` |

## The policy file

| Field | Meaning |
|---|---|
| `enabled` | `false` denies everything |
| `timezone` | Where the day resets, for per-day limits |
| `roles` | `agent` (the model) and `owner` (the human) |
| `never` | Tools denied by name, with the reason. No rule or approval unlocks them. A tool cannot be in both `never` and `tools` |
| `limits.max_calls_per_day` | Calls per role per day, counting refused ones |
| `alert_defaults` | Starting values of the alert thresholds |
| `tools.<name>.effect` | `allow`, `deny` or `require_approval`, or one outcome per role |
| `tools.<name>.roles` | Who may call it |
| `tools.<name>.accounts` | Glob patterns of the accounts it may touch |
| `tools.<name>.args` | Per-argument limits: `min`, `max`, `enum`, `max_length` |
| `tools.<name>.max_per_day` | Calls of this tool that passed the policy, per day |
| `tools.<name>.approval_expires_hours` | How long a request waits (default 24) |

**Default deny:** a tool the file does not list is refused. A tool listed but not implemented is refused too.

Order of checks: policy on or off, `never`, listed, role, effect, account scope, argument limits, role call limit, tool call limit, then approval. The first failure decides, and its rule is recorded.

## Tools built so far

| Tool | Does | Agent | Owner |
|---|---|---|---|
| `list_accounts` | Accounts and whether each is frozen | allow | allow |
| `read_account_status` | Value, cash, holdings, settings of one account | allow | allow |
| `read_spend` | The model's cost today against its limit | allow | allow |
| `set_alert_threshold` | One alert threshold, within limits | allow | allow |
| `freeze_account` | Stop advancing an account (`paper update` skips it) | allow | allow |
| `unfreeze_account` | Resume it | **needs approval** | allow |
| `propose_change` | Record a proposal for the owner. Applies nothing | allow | allow |
| `raise_risk_cap`, `lower_risk_cap` | Not built: risk overlays need the backtest engine first | deny | deny |

No tool places an order or edits a strategy. Freezing changes only whether the account is advanced that day; it does not change what a strategy would trade.

## Approvals

- A call that needs approval is not run. It becomes a pending request in `agent_approvals`.
- Only the `owner` role can approve or reject, and not the same name that asked.
- At approval the policy is checked again; if it now denies the call, the request is rejected.
- A request that is not decided in time becomes `EXPIRED`.
- Approving runs the call once. A decided approval never changes.

## The audit log

Table `agent_audit_log`, append-only: a trigger refuses UPDATE and DELETE (checked on 2026-12-08 against the real database). Each row records who, which tool and account, the arguments, the decision, the part of the policy that decided, the hash of the policy file in force, the outcome and the result. A call and its later approval share a `call_id`. Columns are in `docs/spec/DATA_MODEL.md`.

## Limits of this design

- **Roles are labels, not logins.** The code enforces them, but nothing proves who typed `--role owner`. That is enough for one owner on one Mac. A frontend with several users needs real sign-in first.
- A damaged `settings.json` stops changes to that account instead of being replaced.
- Tool results can contain text from files. The agent must treat them as data, never as instructions.

## Commands

```bash
quantforge agent policy                                   # validate and show the policy
quantforge agent call list_accounts --role agent
quantforge agent call freeze_account --role agent --args '{"account":"paper_mix","reason":"stale data"}'
quantforge agent approvals                                # the owner's queue
quantforge agent approve <id> --by <your name> --note "checked"
quantforge agent reject  <id> --by <your name> --note "not yet"
quantforge agent audit --limit 20
```

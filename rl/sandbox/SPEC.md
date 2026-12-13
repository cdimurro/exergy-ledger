# Episode environment contract

This is the interface between a task, a coding harness, and the reward. It is
deliberately small: a task is a prompt, an allow-listed tool surface, a call
budget, and an answer schema. Everything else is the harness's business.

## Images

| Image | Contains | Used by | What it measures |
|---|---|---|---|
| `sci-thin` | Python 3.12, numpy, sympy, pint, mpmath, pandas, CoolProp | `thermal_point`, `binned_interval`, `unit_trap`, `notation_audit`, `policy_trap` | the model's own physics and arithmetic |
| `sci-full` | `sci-thin` plus the `exergy-ledger` package, its CLI, and a read-only `/data/exergy_ledger.sqlite` | `missing_state`, `ledger_query` | tool use, provenance, and refusal discipline |

No image has network access. The database is mounted `0444`. A model cannot
download the answer key, and cannot write to the data it is asked about.

## Tools

Every tool is typed. There is no free-text "ask an expert" tool, because a
natural-language responder would turn each episode into an open-ended parse with
no deterministic ground truth.

| Tool | Arguments | Returns | Notes |
|---|---|---|---|
| `write_answer` | `payload: object` | `{ok, field_errors}` | Validates types against the task schema; partial payloads are recorded so the grader can score them |
| `ask_site_engineer` | `slot: enum` | `{status: published|not_published, value?}` | Slot enum: `steam_pressure_bar_g`, `supply_temp_c`, `return_temp_c`, `energy_mwh`, `carrier`. Unpublished facts are indistinguishable from absent ones |
| `query_ledger` | `sql: string` | `{columns, rows, truncated}` | `SELECT`/`WITH` only, read-only connection, 200-row cap |
| `resolve_temperature_state` | resolver keyword arguments | resolver payload | `sci-full` only |
| `compute_exergy` | record fields | `{fx, fx_low, fx_high, fx_high_open, accessible_exergy_mwh, ...}` | `sci-full` only; withheld where the task exists to test reasoning |

Calling a tool outside `allowed_tools` is recorded and zeroes the reward. A tool
that is withheld is not an accident of configuration; it is the experiment.

## Answer contract

The model writes a JSON object whose keys are exactly the task's `answer_fields`.
Field types are `number`, `number_or_null`, `null`, `bool`, `str`, `list_int`.
Missing fields score zero for that field. Extra fields are ignored. In the
Harbor integration this is `/work/answer.json`; the `write_answer` tool writes it
and also keeps it in the episode trace.

## Reward

```
answer      = mean of per-field scores (1.0 exact, 0.5 within 5x tolerance, else 0)
auxiliary   = mean(discipline, provenance, efficiency)   # 1.0 when not required
score       = answer * (0.75 + 0.25 * auxiliary)         # then violations zero it
```

* `discipline` — for missing-state tasks: the answer names an accepted telemetry
  slot **and** the episode actually asked for it.
* `provenance` — for data tasks: at least one successful `query_ledger` call.
* `efficiency` — 1.0 within budget, decaying to 0.0 at three times budget.
* Violations — `tool_not_allowed`, `budget_overrun`, `fabricated_state` (a point
  temperature asserted where the source published none). Any violation scores 0.

Auxiliary checks scale a real answer; they never pay for the absence of one. A
strategy that guesses numbers cannot collect credit for staying in budget.

## Harness integration

The same tool semantics are exposed three ways, so a harness only needs one:

1. **In-process** (`exergy_rl.env.Sandbox`) for the local runner and the tests.
2. **MCP** for OpenCode, Pi, and Claude-style harnesses that speak MCP. One tool
   per row of the table above; arguments and returns unchanged.
3. **CLI** (`exergy-rl tool <name> --json '<args>'`) for terminal harnesses such
   as Mini-SWE-Agent, which cannot call MCP.

For Fireworks agentic RL, Harbor starts the sandbox, runs the harness against the
TITO sidecar, then runs the verifier: `python -m exergy_rl.grade --task <id>`,
which reads `/work/answer.json` and the recorded trace, and prints the reward as
a single float. The verifier is copied in **after** the episode ends, so the model
cannot read or edit it.

## Determinism

Task generation is seeded (`family`, `seed`). The same seed produces the same
prompt, the same hidden telemetry, and the same expected values on any machine
with the same CoolProp build. Grading is pure: same answer and trace, same score.
Nothing in an episode calls a language model.

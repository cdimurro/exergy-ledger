# Verifiable-RL program: Exergy Ledger on GLM-5.3-Flash

This directory holds a runnable training program, not a proposal. Everything
below can be executed today against the published ledger, and every claim that
"the reward works" is backed by a test that fails if it stops being true.

The program exists because Exergy Ledger already has something most fine-tuning
projects lack: a deterministic physics kernel that can score an answer without a
human or a judge model. That makes the domain a good fit for verifiable-reward RL
inside a real scientific work environment, rather than preference tuning on
vibes.

```bash
python -m pytest tests/test_exergy_rl_oracle.py tests/test_exergy_rl_env.py \
                 tests/test_benchmark_v3.py -q
python -m exergy_rl.cli eval --count 7 --seed 3
python rl/scripts/build_benchmark_v3.py
```

## 1. Why this model, and what the free window actually allows

Fireworks makes Inkling 2 Small and GLM-5.3-Flash free to train through
**January 7** (announced 2026-12-07). Per their docs, the free tier has **no
token cap**; the limits are one active free run per model per account and
lower scheduling priority behind paid work. Checkpoints are retained about
30 days, and only *sampler* checkpoints can be promoted to a servable model.

GLM-5.3-Flash is the practical base: 320B total / 18B active MoE, MIT weights,
~195K serverless context, and `reasoning_effort` control. Inkling 2 Small is
roughly 33x larger in total parameters, which makes every downstream experiment
slower and every off-platform merge heavier, for no clear gain on arithmetic
thermodynamics.

Two constraints shape the whole plan:

* **Serverless is LoRA-only.** Full-parameter training needs Dedicated. Plan for
  rank 16-32 adapters, not a re-pretrain.
* **Free runs are serialized.** One GLM run at a time, in spare capacity. Wall
  clock, not tokens, is the scarce resource, so each phase must be worth a queue
  slot.

Documented entry points (verify versions before each phase; the surface moved
from 1.2.43 to 1.2.44 inside one week):

```bash
pip install --upgrade "fireworks-ai[training]>=1.2.44"
export FIREWORKS_API_KEY="fw_..." FIREWORKS_TRAINING_TIER=free

# SFT
python -m examples.sft.train_sft_serverless \
  --base-model accounts/fireworks/models/glm-5p3-flash --training-tier free

# GRPO, single-turn
python -m examples.rl.deepmath.train_deepmath_serverless \
  --base-model accounts/fireworks/models/glm-5p3-flash \
  --tokenizer-model zai-org/GLM-5.3-Flash --renderer-name glm53_flash_low

# Agentic multi-turn: training/recipes/experiment/async_rl_loop_serverless.py
# with a Harbor sandbox and a TITO sidecar
```

## 2. What was wrong with the old benchmark

`benchmarks/exergy_qa_benchmark_v1.json` was honest about being a draft, and the
draft had seven defects. Each is now either fixed or recorded:

| Defect | Evidence | Status |
|---|---|---|
| Circular answer key | Expected values came from `run_reference_solver()`, the same functions being graded | **Fixed**: key from an independent `Decimal` oracle; package cross-checked to 3e-14 |
| Answers inside prompts | `BIN-03` stated `fx_low >= 0.77, fx_high = null`; `NOT-03/04` said "tampered" | **Fixed** in v1 and absent in v3; enforced by a test |
| No held-out split | One 25-case set used for everything | **Fixed**: 21 dev / 9 test, SHA-256 manifest, disjoint |
| Two drifting copies | `benchmarks/` and `src/exergy_ledger/data/` | **Fixed**: byte-identity test |
| A wrong stored value | `PETELA-04` said `0.932372`; exact is `0.932355` (1.7e-5 high) | **Fixed**; tolerance was hiding it |
| Guessable answers | Empty list was a correct notation audit; null fields guessable | **Fixed**: notation batches always contain a defect; traps carry a numeric field and the rule id |
| Unverifiable behaviour | No case tested refusal, units, or second-law intervals | **Added**: abstention, gauge-vs-absolute, chain interval |

`benchmarks/REVIEW_PROTOCOL.md` states exactly what machine checking does *not*
establish. `expert_reviewed` stays `false` until a named person signs it; claiming
otherwise would make the artifact worse, not better.

## 3. The environment

Full contract in [`sandbox/SPEC.md`](sandbox/SPEC.md). The design choices that
matter:

**Two images, two capabilities.** `sci-thin` has Python and the scientific stack
but *no* Exergy Ledger package, so physics tasks measure reasoning rather than a
function call. `sci-full` adds the package and a read-only 18,708-record database,
so analyst tasks measure tool use and provenance. Withholding a tool is the
experiment, not an accident.

**Typed tools, never free text.** `ask_site_engineer` takes an enum slot, not a
question. A natural-language responder would make every episode an open-ended
parse with no deterministic ground truth, and cannot be graded. Absent facts and
unpublished facts are deliberately indistinguishable.

**An answer contract, not prose.** The model writes a typed JSON object. Prose
cannot be scored without a judge model, and a judge model reintroduces the
circularity the benchmark just removed.

**Reward that cannot be bought cheaply.**

```
answer    = mean field score (1.0 exact, 0.5 within 5x tolerance, else 0)
auxiliary = mean(discipline, provenance, efficiency)
score     = answer * (0.75 + 0.25 * auxiliary)
violation => 0        # disallowed tool, 3x budget, fabricated temperature
```

Auxiliary checks *scale* a real answer; they never pay for the absence of one.
This was a real bug during development: the first version gave a pure guesser
0.30 for behaving nicely. The test `test_guesser_earns_nothing_for_budget_alone`
now pins that shut.

Measured separation, reproducible with
`python -m exergy_rl.cli eval --count 28 --seed 11` (4 episodes per family):

| Strategy | Reward |
|---|---|
| exact answer, asked the right slot, queried the ledger | **1.000 on all 28** |
| right method, numbers 2x outside tolerance | 0.50-0.71 by family, depending on how many fields are numeric |
| plausible constants, no computation | 0.116 mean; worst family 0.36, where two of five fields are legitimately null |
| invented a temperature where the source published none | **0.000 on that episode** (violation) |
| used a withheld tool | **0.000 on all 28** (violation) |
| 3x tool budget | **0.000** on the two families that expose a non-answer tool; elsewhere the fixture degrades to a correct answer, so read the per-family column, not the mean |

The last two rows are why the table is per family. A fixture that has no purchase
on a family scores like a perfect strategy there, and an aggregate mean hides
that. `tests/test_exergy_rl_env.py` asserts that 280 gold episodes (40 seeds x 7
families) score exactly 1.0, and that no cheap strategy ever reaches gold.

## 4. The three phases

Free-tier time is the constraint, so the plan front-loads everything that does
not need a GPU: the environment, the dataset, and the baseline.

### Phase 0 — instrument first (Dec 8-12)

Build the env and dataset, then measure the **base model** so every later claim
has a floor.

```bash
python -m exergy_rl.cli dataset --count 2000 --seed 1 --out build/rl/tasks_train.jsonl
python -m exergy_rl.cli eval --count 30 --seed 99      # fixture sanity, not a model
```

Gate **G0**: fixtures separate as in the table above; generation deterministic;
the dev split is scored by the untuned model under three prompt conditions
(bare, house rules in the prompt, house rules + MCP tools). Record all three.
If the bare model already scores near 100%, the program has nothing to teach and
Phase 2 should be dropped in favour of cost reduction.

### Phase 1 — skill-to-weights SFT (Dec 12-20)

Gold traces already exist: the fixtures generate them, and the oracle computes
the answer. Randomize parameters, keep only trajectories that pass the verifier,
and train the model to produce the behaviour *without* the house rules in the
prompt. Fireworks' own write-up is exactly this experiment at a smaller scale
(57-76 examples, 40 minutes a run, ~$2), and their result held on 16 held-out
questions.

Target dataset: 1,500-2,000 accepted traces across all seven families, plus
20% rehearsal (general chat, code, arithmetic) so the adapter does not collapse
into a notation machine.

Gate **G1**, measured on the locked 9-case test split and the 21-case dev split:
test accuracy gains at least 10 points over the bare baseline, the dev split does
not regress, and the same score is reached with the house rules removed from the
prompt. The last condition is the actual product: fewer system tokens per call.

### Phase 2 — GRPO against the verifier (Dec 20 - Jan 4)

Now the reward does real work. Start from G1's adapter, sample k=4 or 8
completions per prompt, and let the deterministic grader score them.

Starting configuration (to be tuned by the pilot, not asserted as optimal):

| Parameter | Start | Reason |
|---|---|---|
| LoRA rank / alpha | 16 / 32 | Fireworks' serverless example; rank 32 if G1 underfits |
| Group size | 4 | Variance in a 6-8 field answer is high; 8 only if sampling is free and fast |
| Prompts per step | 32-64 | Enough groups to normalize advantages |
| Tokens per episode | 8K, 16K for `ledger_query` | Most answers are short; SQL exploration is the long tail |
| Curriculum | difficulty 1 -> 3 | Family mix by rejection rate, not by hand |
| KL | none (as in the reference recipes) | The reward is exact; a KL term fights the objective |

Gate **G2**, and the reason this is a program rather than a demo:
on the locked test split, **+8 points over G1 with a 95% bootstrap interval
excluding zero, reproduced on at least 3 seeds**. One seed beating one baseline
is noise. Per the anti-superstitious rule, a single-shot gain never promotes a
config.

Optional ablation worth the queue time: train with `missing_state` held out
entirely. If the model still refuses to invent temperatures on unseen
missing-state prompts, the behaviour generalized; if not, it memorized the
template.

### Phase 3 — freeze (Jan 5-7)

Promote the sampler checkpoint to a model, export the adapter with
`firectl model download`, and record the exact base revision. Free training ends
January 7; inference afterwards bills at normal rates, so the deliverable is a
measurable adapter plus a cost comparison, not a hosted service.

## 5. How the pieces map to Fireworks

```
              task JSONL (this repo)                reward (this repo)
                     |                                    |
   Harbor trial -> sandbox image -> harness -> TITO -> inference
                        |              (OpenCode / Pi / Mini-SWE)
                        +-> verifier after the episode -> scalar reward
```

* `exergy_rl.tasks` emits the task files; `expected` and `hidden` never leave the
  verifier.
* `exergy_rl.env` is the tool server. In a container it is reached over MCP, or
  through `exergy-rl tool ...` for terminal harnesses. Semantics are identical.
* `exergy_rl.verifier.grade` is the reward function. Copy it in *after* the
  episode; the model must not be able to read or edit its own grader.
* TITO sidecar per sandbox, `full_history` mode to start. `incremental` only after
  the renderer junction is qualified for GLM-5.3-Flash.

## 6. Risks, and what would falsify the plan

| Risk | Mitigation | Falsifier |
|---|---|---|
| Reward hacking the null fields | Traps carry a numeric field and the rule id; notation batches always contain a defect | A model scoring high while failing the numeric field |
| Memorizing templates | Parameters randomized per episode; a static dev/test split for evaluation only | Test accuracy collapses at a new seed |
| CoolProp version drift | Saturation cases carry 0.01-0.2 C tolerance; cross-checked in tests | Oracle and package disagree above 1e-9 |
| Benchmark leakage through the repo | Prompts audited for expected values and verdict words | A prompt change that names its answer |
| Free-tier queue eats the window | All non-GPU work done first; each phase has a stop rule | A run waiting past its phase window |
| Claiming success on one seed | G2 needs 3 seeds and a CI | Any single-run promotion |

## 7. What is not claimed

* The benchmark is **not expert reviewed** and has **zero recorded LLM runs**.
* The reward is verified to separate fixtures, **not** to make a model better. That
  is what G1 and G2 measure.
* `sci-thin` removes the ledger package, but a model may still know the formulas
  from pretraining. High bare-model scores are a finding about the base model,
  not a defect in the environment.
* Nothing here trains on, or ships, non-redistributable publisher data. Tasks use
  public records and synthetic parameters.

## Layout

```
rl/
  README.md                  this program
  pyproject.toml             installable exergy-rl package
  src/exergy_rl/
    oracle.py                independent physics (no exergy_ledger import)
    tasks.py                 seeded task families
    verifier.py              deterministic reward
    env.py                   tool surface and episode runner
    policies.py              reward fixtures (gold, fuzzy, guesser, fabricator, ...)
    cli.py                   dataset / episode / eval
  scripts/build_benchmark_v3.py
  sandbox/{Dockerfile,SPEC.md,requirements.txt}
benchmarks/
  exergy_qa_benchmark_v3.json   30 cases, 21 dev / 9 test
  BENCHMARK_MANIFEST.json       per-split SHA-256
  REVIEW_PROTOCOL.md            what review means
```

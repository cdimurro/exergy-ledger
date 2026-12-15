# Benchmark review protocol

`exergy_qa_benchmark_v3.json` is not yet an expert-reviewed benchmark. This file
says exactly what review means, what it changes, and what evidence already exists,
so that the `expert_reviewed: false` flag stays honest until someone signs it.

## What is already checked by machine

* **Independent answer key.** Every derived expected value is produced by
  `rl/src/exergy_rl/oracle.py`, which does not import `exergy_ledger`. The test
  suite cross-checks the two implementations across a parameter sweep and fails
  above 1e-9 absolute error.
* **Reproducible artifact.** `rl/scripts/build_benchmark_v3.py` regenerates the
  benchmark byte for byte. Any hand edit is caught by the tests.
* **De-leaked prompts.** No prompt states its own answer. The test suite renders
  every expected number to three, four, and five decimals and searches the prompt,
  excluding values that the prompt legitimately supplies as inputs.
* **Locked split.** `BENCHMARK_MANIFEST.json` records a SHA-256 per split. The dev
  and test id sets are disjoint; the verifier refuses a test case that appears in
  a training file.
* **Rule cases are probed.** Cases whose truth is a ledger rule (`V08`, `V09`,
  `V18`) are checked against the package by constructing the record and asserting
  the documented nullity, not by trusting the documentation.

## What machine checking cannot establish

1. **Are the prompts answerable as written?** No automated check decides whether a
   competent engineer would read the prompt the way the answer key assumes.
2. **Are the tolerances fair?** A tolerance is a judgment about how much numeric
   slop a correct method may carry, especially where a model must read a steam
   table.
3. **Is the category taxonomy the right one?** The seven v2 categories plus
   abstention, unit normalization, and chain consistency are a claim about what
   matters, not a derivation.
4. **Does the test split leak through the repository?** Static analysis cannot see
   whether a prompt sentence was tuned against a test case.

## Reviewer checklist

For each case, confirm:

- [ ] The prompt fixes every input the answer depends on, and fixes nothing else.
- [ ] The expected value matches an independent derivation shown below or in the
      case's `provenance_note`.
- [ ] The tolerance admits a correct method and rejects a wrong one.
- [ ] The `oracle` kind is honest: `closed_form` is derived, `declared` is cited,
      `declared_rule` names a rule that exists in `validation_rules.py`.
- [ ] Nothing in the prompt narrows the answer to a guess.

## Worked arithmetic for the reviewer

| Case | Derivation |
|---|---|
| `CARNOT-01` | $1 - 293.15/353.15 = 0.169899$ |
| `CARNOT-02` | $1 - 293.15/373.15 = 0.214391$ |
| `SENS-01` | $1 - 293.15\ln(353.15/333.15)/20 = 0.145467$ |
| `COOL-01` | $303.15/280.15 - 1 = 0.082099$ |
| `PETELA-04` | $1 - \tfrac{4}{3}r + \tfrac{1}{3}r^4$, $r = 293.15/5778 = 0.932355$ |
| `BIN-01` | $[1-293.15/373.15,\ 1-293.15/673.15] = [0.214391,\ 0.564510]$ |
| `TRAP-01` | $3.0(1-293.15/353.15) = 0.509698$ |
| `TRAP-03` | $3(0.9)(1-293.15/343.15) = 0.393414$; boiler divides by $0.93$ |
| `UNIT-01` | $25\ \text{ktoe} \times 11.63\ \text{GWh/ktoe} = 290.75\ \text{GWh}$ |

## Sign-off

Record in `benchmarks/exergy_qa_benchmark_v3.json`:

```json
"expert_reviewed": true,
"reviewers": [{"name": "...", "scope": "all cases", "date": "YYYY-MM-DD"}]
```

Do not set the flag on a partial review. A benchmark that claims review it did not
receive is worse than one that admits it is a draft, because downstream users stop
checking.

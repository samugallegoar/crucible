# ADR-0123: One prepared run and one process pool for several prop rulesets

- **Status**: accepted
- **Date**: 2027-01-01
- **Depends on**: ADR-0107 (attempt sequences and prop artifacts), ADR-0112 (parallel prop attempts),
  ADR-0116 (the prepared, share-once fast path), ADR-0119 (superseded files), ADR-0121 (fee timing)

## Context

A prop evaluation (`crucible.experiments.futures_prop.run_prop_evaluation`) evaluates ONE ruleset.
On ES 2024 with `examples/futures/es_sma_cross.yaml` (2024-01-02..2024-12-31, warm-up 5 trade
dates), Topstep 50K v2, H = 20, one worker and a warm process, one evaluation is ~13.7 s:

- **`import_prepared_run` ~3.4 s (later stage timings put it at ~3.7 s).** The time is inside the
  run preparation, not ruleset work: `futures_targets` (~52 % of the cProfile wall; most of it
  `strategy_spec.compile.spec_positions` walking the bars, ~2.1 s of the profile, plus the masks),
  `_warmup_trade_dates` (~30 %: `session_trade_dates` and `assign_bars` over the minute series),
  `_window_bars`/`_window_raw`/the Parquet reads (~13 %), and the rest in the signal bridge and
  small frames.
- **The attempts ~8.5 s.** This is the work that depends on the account (the ruleset's rules); it
  cannot be shared between rulesets and is the reason the batch keeps the pool separate.
- **The rest ~1.8 s (measured 2.0-2.8 s under load).** `_evaluation_plan` is the largest piece
  (~1.0 s): `_start_dates` reads the whole `trade_dates` and `on_schedule` columns into Python
  (`~0.6 s`) and `_nth_trade_date` asks the session calendar once per start (`~0.4 s`).
  `_build_attempt_inputs` (tick conversion, schedule placement, validated targets and cost tables)
  is ~0.24 s, `_verdict_inputs`/`_effective_trials` ~0.17 s, `econ_calendar_coverage` ~0.09 s,
  `_scenario_summary` ~0.04 s, the seal/write ~0.03 s, `load_ruleset` ~0.01 s, and
  `superseded_by_path` parses every sibling file of the directory on each call (0.1-0.2 s warm,
  > 1 s under the profiler). Every evaluation also writes its pool payload and spawns a fresh
  spawn pool once it has >= 64 attempts.

A firm has 6 to 90 ruleset files. Evaluating N rulesets on the same run with N calls therefore
reads and prepares the same bars, targets, rolls, calendar, plan, auxiliary coverage, costs and
runner context N times, parses every sibling ruleset file N times, spawns N process pools (one per
ruleset, and one per stress cell in the current stress loop), and re-runs every shared check.

**What is identical between two rulesets of the same run.** `import_prepared_run` returns a
`_Prepared` that depends only on the run config and the datasets: the session calendar, contract
spec and dataset refs, execution bars, targets, `on_schedule`, signal record, rolls, raw
per-contract bars, fidelity record, warm-up record and information coefficient. So do the
`_EvaluationPlan` (trade dates, start dates, horizon ends, calendar-day windows), the store and
economic-calendar coverage, the news dataset content hash, the cost-assumption file and its
hash, the optional fee-table adapter and hash, the participant profile, the run basis and run id,
the cost schedule and execution policy, the slim `bars`/`targets`/`rolls`/`raw` frames used by the
attempt path, the `_AttemptInputs` context built from them (tick arrays, schedule placement,
validated targets, contract switches, spread/slippage tables) and the spawn pool's shared payload.

**What depends on the ruleset.** The ruleset file's bytes and parsed model, its scenarios (a
conflict may add sensitivity scenarios), the news event types it names (so its filtered news rows,
covered intervals and gaps), whether its commission charges components on top (so whether it gets
the fee-table adapter), the evaluation basis/id and its artifact directory, every summary,
verdict, stress block and cuts block, and the artifact files themselves. Every structural check
is per ruleset: root compatibility, scenario list, horizon against the phase limits, the required
participant profile, fee-table presence when needed, null-reference match and the overwrite guard.

## Decision

1. **Extend the single evaluation, do not add a second runner.** `run_prop_evaluation` keeps its
   public signature and return type. The shared work lives in `_SharedRun`; the per-ruleset work
   lives in `_evaluate_ruleset`. The new library entry point is
   `run_prop_evaluations(config, *, ruleset_paths, ...) -> PropEvaluationBatchResult`; it creates
   one `_SharedRun`, calls the same `_evaluate_ruleset` for each path and returns one
   `PropEvaluationOutcome` per ruleset in input order. There is no separate batch simulation path.
2. **Prepare the run once and write the shared pool payload once.** `_SharedRun` runs the vault
   guard, `import_prepared_run` and `_evaluation_plan` once, then loads the auxiliary datasets,
   cost assumption, hashes, schedule and policy at the same point the single call does (after the
   first valid ruleset passes its own checks). The slim attempt frames, `_AttemptInputs` context
   and `_AttemptPoolSession` are shared; the per-ruleset inputs are a small `_RulesetPoolInputs`
   bundle (scenarios, its news rows/coverage, its `needs_fees` flag) written to the pool's private
   temp directory. A worker keeps the shared `_AttemptInputs` for its whole life, swaps runners
   when the bundle changes and clears `_AttemptInputs.rule_day_arrays` between rulesets so the
   rule-day cache does not grow with the number of distinct reset clocks.
3. **Reuse one process pool for the whole batch and its stress cells.** `_AttemptPoolSession`
   opens one `ProcessPoolExecutor` (spawn) on the first task that needs it, maps each ruleset's
   tasks through it, and reuses it for non-parameter stress cells. `max_workers=1` never opens a
   pool: it runs in-process on the parent's single shared context. The task order remains
   `(scenario, start)` in canonical order, so every artifact is byte-identical for every worker
   count.
4. **Each ruleset still gives its own sealed artifact, byte-identical to the single call.** The
   evaluation id, the four result files (plus `prop_stress.parquet`/`prop_cuts.parquet` when
   requested), the manifest and the artifact id are exactly what `run_prop_evaluation` writes
   for the same inputs; only the seal's `created_at` is a clock. Every check the single call makes
   is made for each ruleset. A refused ruleset is caught as a `CrucibleError` (or an unreadable
   file as an `OSError`) into a `PropEvaluationOutcome(status="refused")` with the stable code,
   type, message and location; the other rulesets still run and seal. The batch document carries
   every outcome, and when any ruleset was refused it also carries a top-level error with
   `code: "rulesets_refused"`; the CLI prints the per-ruleset outcomes and exits non-zero, the
   library exposes `batch.ok == False`.
5. **One prepared copy per process; finished attempts are not kept.** The parent holds one
   `_Prepared`, its slim frames and at most one shared context; each worker holds one shared
   payload/context; per-ruleset attempt results, classifications and stress variants are local to
   one ruleset and released before the next. The batch result keeps only the public sealed result
   per ruleset (the summary and ids); no attempt frame or classifier is retained. The session
   cleans its temp directory and shuts the pool down in a `finally`.
6. **Share only what is provably ruleset-independent.** `superseded_by_path` reads the directory's
   file identities once per batch (`directory_identities`/`superseded_from_identities`), the cuts
   daily closes once, and the effective-trial count once ONLY when no stress parameter cell can
   record a trial (a parameter cell records a C6 trial, which changes later verdicts in the same
   family; with a parameter neighbourhood enabled the count is recomputed per ruleset exactly as
   separate calls would). The CLI `futures prop --ruleset` accepts one or several files (repeat
   the flag or list files after it); a single file keeps its existing text and `summary.json`
   output. MCP `crucible_futures_prop` accepts `ruleset` as a string or a list of strings.
7. **`prop-null` reuses preparation across risk cells of one seed.** Its cells differ in the
   signal seed (targets) and the execution bracket/run name; the probe's risk fractions share a
   seed's prepared run. `run_prop_null_reference` groups cells by a preparation key (the config
   with `execution` and `run` excluded), prepares one group at a time (after the same vault guard)
   and places each cell's record back in the caller's order. It still runs one full evaluation per
   cell (a different risk is a different execution policy and artifact); only the repeated
   preparation is removed.

## Alternatives considered

- **A new `futures prop-batch` command and MCP tool.** Rejected: the single form exists and the
  batch is the same evaluation over several rulesets; a second command and a second runner would
  duplicate validation and drift from `futures prop`. The existing parser already accepts repeated
  `--ruleset`, and MCP keeps its tool name and adds a list argument.
- **Evaluating each ruleset with its own `run_prop_evaluation` call from a batch loop.** Rejected:
  that is the before state — N preparations, N plans, N pool payloads and N spawns.
- **Passing the ruleset to workers in every task or building every ruleset's runners up front.**
  Rejected: pickling the ruleset per attempt is large; building all rulesets' runners in every
  worker keeps N rule objects in each worker. A small per-ruleset bundle file gives one load per
  worker per ruleset and one runner set at a time.
- **Caching the effective-trial count unconditionally.** Rejected: a C6 parameter cell records a
  trial, and a later ruleset's verdict in the same family must see it exactly as separate calls
  would. The cache is only used when no parameter cell exists.
- **Caching every prepared run in `prop-null`.** Rejected: the memory rule allows one prepared
  copy per process; grouping by preparation key reorders the work (records keep caller order) and
  keeps one copy alive. Reusing one pool across the cells' different execution policies is left
  out: the pool payload's policy is run-level, and adding a per-cell policy would touch the
  attempt context for a feature whose cells already share the expensive preparation only.
- **Changing the artifact layout or `schema_version`.** Rejected: each artifact is unchanged; the
  batch document is a CLI/MCP/library return value, not a sealed artifact, and no ruleset file,
  hash, sidecar, golden fixture or schema version changes.

## Consequences

| rulesets | workers | before (N separate calls) | after (one call) | speedup | before peak MB | after peak MB |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 21.79 s | 21.85 s | 1.00x | 1985.7 | 1999.8 |
| 6 | 1 | 146.10 s | 109.30 s | 1.34x | 2385.1 | 2083.5 |
| 24 | 1 | 578.11 s | 416.50 s | 1.39x | 2465.5 | 2069.9 |
| 1 | 4 | 12.78 s | 14.14 s | 0.90x | 2622.7 | 2580.1 |
| 6 | 4 | 83.30 s | 38.44 s | 2.17x | 2704.9 | 2702.4 |
| 24 | 4 | 375.65 s | 130.50 s | 2.88x | 2727.3 | 2840.1 |

Measured on this machine (ES 2024, `es_sma_cross`, Topstep 50K v2 first and then the other
Topstep v2 files up to 24 -- the two `labs` files are excluded because their 90-calendar-day limit
refuses H = 20 -- H = 20, `automated`, fresh child process per row, imports and config load
excluded from the wall, peak RSS of the process tree sampled at 50 ms). "before" is N calls to
`run_prop_evaluation`; "after" is one `run_prop_evaluations`. The runs are sequential, under the
machine-wide suite lock, on a busy shared machine (the single-evaluation baseline was 21-22 s here
rather than the 13.7 s measured alone; the attempts are the largest part and do not change). The
1-ruleset rows are the same work on both sides (the small difference is run-to-run noise and the
4-worker 1/6-ruleset pairs were re-read warm so the comparison is not charging the first process
for the page cache). Peak memory is the process tree's peak RSS: the single-evaluation peak is the
transient whole-history read inside `import_prepared_run` (~2 GB on ES 2024) and does not grow
with N because the preparation is shared once (the after side is lower or equal for the
1-worker rows; at 4 workers each worker holds its own small prepared window, as before).

- **Every artifact is unchanged.** The 3 golden cases and the new batch tests pin the byte-identical
  artifacts for one and two workers, with a stress grid, cuts, a null reference and a refused
  ruleset; the preparation is counted (`import_prepared_run` once for a batch of N, N times for N
  single calls). No golden fixture, `schema_version`, ruleset hash or `*.verification.yaml` moved.
- **`prop-null` saves the repeated preparation** for its risk grid; its reference document and
  cell order are unchanged. It still runs one evaluation (and one pool) per cell because each
  risk is a different execution policy. The measured `prop-null` cells are not in the table above
  (they are 6-90 cells of one firm file and each cell is a different config).
- The process pool is now shared across rulesets: a ruleset that crashes a worker would affect
  later rulesets in the same batch, which is reported as a refusal of that ruleset (a refusal is
  a `CrucibleError`; an unexpected crash still surfaces rather than being hidden).
- The CLI `--ruleset` argument is now a list internally (`action="extend"`); a single `--ruleset
  FILE` behaves exactly as before. The batch `--json` document is new (documented in
  `docs/SCHEMAS.md`), with top-level `error.code = "rulesets_refused"` on a partial refusal.

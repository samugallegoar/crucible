# ADR-0116: A share-once-initialised, bar-skipping fast path for prop evaluations

- **Status**: accepted
- **Date**: 2026-12-16
- **Depends on**: ADR-0106 (the prop overlay), ADR-0107 (attempt statistics), ADR-0112
  (parallel prop attempts and the rule-day cache), ADR-0115 (segment-aware timed exit)

## Context

One `run_prop_evaluation` of the null probe on ES 2024 (Topstep 50K, risk 0.005, seed 1,
H = 20, 253 overlapping attempts) took 472 s in one process with `cProfile` and 189 s unprofiled
with `max_workers=1`, and 78 s unprofiled with `max_workers=4`. `es_sma_cross` on the same
window (243 starts) took 270 s profiled, 104 s unprofiled in-process and 45 s at four workers.

**Profiles (cProfile, `max_workers=1`, ES 2024, H = 20, manual, `upper_bound_v1`).**

Null probe, Topstep 50K, risk 0.005, seed 1 (wall 472.0 s; `_simulate_attempts` 467.1 s,
`import_prepared_run` 2.2 s, merge/report ~3 s; 6,836,938 bars): cumulative top 30 —
`bar` 371.7 s, `account_bar` 368.0 s, `close_bar` 180.9 s, `marks` 117.9 s (13.0 M calls),
`end_bar` 91.0 s, `_window` 74.1 s (253 calls; `trade_date_of` 18.5 s, two full-series
`assign_bars` scans per attempt), `_track_buffer` 61.0 s, `walk` 41.0 s, `forced_flat` 39.4 s,
`breach_prices` 34.0 s, `failure_rules` 33.9 s, `begin_bar` 29.6 s, `_gap_breach` 15.4 s,
`flat_and_reopen` 15.6 s, `live_breaches` 16.7 s. Internal (tottime) top 30 — `marks` 51.4 s,
`_window` 37.9 s, `sum` 19.4 s, `failure_rules` 18.7 s, `breach_prices` 15.9 s, `isinstance`
15.6 s, `account_bar` 15.1 s, `close_bar` 14.4 s, `position` 14.1 s, `forced_flat` 13.8 s,
`flat_and_reopen` 13.7 s, `trade_date_of` 13.0 s, `end_bar` 12.0 s.

`es_sma_cross`, Topstep 50K (wall 269.9 s; `_simulate_attempts` 263.1 s, data load 3.8 s;
243 starts, 6,563,457 bars): cumulative top 30 — `simulate_futures` 177.5 s (`bar` 154.4 s,
`account_bar` 151.2 s, `close_bar` 117.1 s, `marks` 76.6 s, `end_bar` 12.8 s, `walk` 11.2 s),
`_window` 83.8 s (`trade_date_of` 20.7 s, `assign_bars` 12.3 s, `sessions` 5.8 s),
`_cost_tables` 7.5 s (486 calls, 15,077 Polars `collect`s), `_prepare` bar tick/contract
conversion inside `simulate_futures` 7.1 s of self time. Internal (tottime) top 30 —
`_window` 43.3 s, `marks` 33.7 s, `close_bar` 15.4 s, `trade_date_of` 14.7 s, `sum` 13.9 s,
`close_ns` 13.2 s, `position` 8.9 s, `simulate_futures` 7.1 s, `end_bar` 6.1 s,
`account_bar` 5.3 s, `_cost_tables.per_bar` 4.8 s.

The profile says the cost is (1) per-attempt full-series data preparation inside `_window`
(assigning all 354,831 bars twice per attempt, Python loops over the eligible list) and per-phase
`simulate_futures` preparation (`_validate` join, tick conversion, contract `to_list`, cost table
Python loop over every bar), (2) the per-bar Python overhead applied to every bar even when the
account is flat with nothing pending (the null probe is flat about 22 hours of each day and its
bars after a terminal failure were still visited one by one), and (3) the fixed spawn-pool cost,
of which 8.7 s was shipping the 73 MB `_Prepared` payload through `initargs` to four workers.
None of the outputs were allowed to move: the task is speed with byte-identical artifacts.

## Decision

1. **Prepare the run once per process and share it read-only.** `_AttemptInputs` in
   `crucible/prop/attempt.py` precomputes, once per worker (or once per direct `simulate_attempt`
   call): the validated targets, tick-converted OHLC arrays, schedule placement with each bar's
   session close and segment-boundary flag, trade-date ordinals for O(log n) window lookup,
   contract switch indices, and the whole-series spread/slippage tables from the run's cost
   schedule. `_CellRunner` carries the context; each phase slices arrays instead of filtering the
   Polars frames. `_cost_tables` looks up the unique minutes once (at most 1,440) instead of
   looping over every bar.
2. **A lightweight simulation loop for the prop overlay.** `_simulate_futures_fast` (in
   `crucible/execution/futures_sim.py`, called only from `simulate_attempt`) reuses the same
   `_Run` hooks and arithmetic in a `lightweight` mode that allocates no per-bar money arrays and
   builds no bars/fills/rolls output frames (the attempt consumes only fill kinds and clipped
   slippage), and stops as soon as the overlay closes.
3. **Skip only bars where nothing can happen.** `PropAccountOverlay.nothing_can_happen` is the
   predicate: overlay open, flat with no order working, a decision that creates no pending order
   (a locked account whose decided target still equals the lock is a no-op), no roll, not a
   segment boundary (including an early close or a holiday halt, ADR-0115), not a rule-day change,
   not the bar where the session close ends the rule-day, and no forced-flat clock firing on the
   bar. The fast loop precomputes one candidate mask per phase (decision changes, rule-day
   changes, session-close bars, segment boundaries, roll bars and forced-flat clocks) and jumps
   over bars where the predicate holds. Between candidates none of the state the rules read
   (balance, closed days, locked state, flat-done flags, min buffer) changes: a fill, a rule-day
   transition, an EOD bar or a timed rule is always a candidate and runs the exact hook sequence.
4. **Slim the pool payload and hand it to workers once through a private temp file.** The pool
   now carries only the columns the attempt path reads (bars, targets, rolls, raw) and the
   canonical run inputs. `_simulate_attempts` writes the pickled `_AttemptPoolInputs` once to a
   temporary directory (cleaned in `finally`), and each worker's initializer reads and unpickles
   it, instead of serialising 73 MB per worker through spawn's initargs. The unpicklable
   `ComponentFeeSource` is still re-derived from `store_root` in the worker as ADR-0112 required.
5. **An internal reference path.** `crucible.prop.attempt._reference_path()` sets a module-private
   switch that forces the original bar-by-bar `_window`/`_slice`/`simulate_futures` path; the flag
   is carried into each spawn worker through the pool initializer's arguments, so a reference run
   with `max_workers >= 2` really runs the reference path in the workers too. It is not a user
   config field and changes no artifact; it exists for the property test and debugging.
6. **Pure-Python hot-loop triviality fixed while in the profile path.** `failure_rules` is cached
   at overlay construction instead of rebuilding a filtered list on every buffer observation; the
   overlay keeps all other semantics unchanged. `_populate_rolls` and `_frame_from_slices` share
   the roll logic between the reference and the fast paths, so there is one implementation of roll
   execution to keep correct.

## Alternatives considered

- **Vectorising the per-bar overlay loop.** Ruled out: rule-day transitions, fills, stops and
  breach prices are sequential and state-dependent; a vectorised rewrite would risk the pinned
  bytes for a smaller win than the predicate plus candidate jumps.
- **Numba or another dependency.** Forbidden by AGENTS.md §9 and this task.
- **Memoising overlapping attempts.** Rejected by ADR-0112: account state is path-dependent on
  the start.
- **Re-loading/preparing from the Parquet store in every worker.** Could avoid the pickle payload,
  but re-runs `import_prepared_run` (vault checks, signal bridge, resampling) per worker and
  repeats the very preparation the profile showed; the slim temp-file payload is smaller and
  exact.
- **Skipping bars without a predicate (by only checking the position).** Rejected: would miss
  rule-day boundaries, session closes, timed flat clocks, segment boundaries and pending orders;
  the predicate is the contract and its edge cases are pinned by unit tests.
- **Changing the artifact schema, config defaults, or using NumPy vectorised execution for
  results.** Out of scope and forbidden: results and public inputs stay byte-identical.

## Consequences

- Unprofiled ES 2024 timings on this machine (same inputs, `manual`, `upper_bound_v1`):

  | evaluation | workers | before | after | speedup |
  |---|---|---:|---:|---:|
  | null probe, Topstep 50K, risk 0.005, seed 1, H = 20 | 1 | 189.09 s | 29.00 s | 6.5x |
  | null probe, Topstep 50K, risk 0.005, seed 1, H = 20 | 4 | 78.15 s | 17.78 s | 4.4x |
  | `es_sma_cross`, Topstep 50K, H = 20 (2024-01-16..12-31) | 1 | 104.02 s | 13.86 s | 7.5x |
  | `es_sma_cross`, Topstep 50K, H = 20 (2024-01-16..12-31) | 4 | 44.51 s | 12.49 s | 3.6x |

- **Identity is proven, not assumed.** Before any edit, 28 baseline evaluations (24 null-probe
  cells over Topstep 50K, Topstep 150K, Apex intraday at H = 23 because its 30-calendar-day time
  limit refuses H = 20, and a Topstep consistency ruleset, risks 0.0025/0.005/0.01, seeds 1/2;
  `es_sma_cross` under Topstep 50K and Apex; a `--cuts` evaluation; a C7e verdict evaluation with
  a null reference and its `prop-report`) were generated under `D:/tmp/prop_speed2/baseline` with
  `CRUCIBLE_HOME` redirected: 116 files. The after set was regenerated into copies of those
  directories so the seal preserves `created_at`, and every one of the 116 files hashes equal; the
  golden `tests/golden/test_prop_evaluation_golden.py` passes unchanged; `max_workers=1` and
  `max_workers=4` produce identical files; `tests/property/test_prop_fast_path_identity.py`
  compares fast (with and without the shared context) and reference `AttemptResult`s over random
  synthetic bars, sparse targets and random built-in rulesets; `tests/unit/test_prop_skip_bar.py`
  pins the predicate's rule-day, early-close/halt segment, working-order, locked-target and
  timed-exit cases.
- The fast path is an internal implementation detail; the reference switch is private and not a
  config field. `_SkippableOverlay` in `futures_sim.py` is an internal structural protocol, not a
  new extension point; any overlay without `nothing_can_happen` simply never skips.
- The pool now writes one temporary pickle file per pool run under the system temp directory and
  removes it in `finally`. The fixed spawn cost drops by ~4.4 s on this machine; a process killed
  mid-run can leave that file behind only if it never reaches the `finally`.
- A skipped bar is still subject to the same rules the next processed bar evaluates; the
  predicate's precondition is that the strategy decision, rule-day, session close, segment end,
  roll and forced-flat clocks are unchanged, which the candidate mask and the property test
  enforce. New rule kinds that can change state on a flat bar must add themselves to the
  candidate mask or the predicate.

## Amended by ADR-0125 and ADR-0126 (2027-01-01)

The skip predicate's rule-day is the CME trade date, and the candidate mask uses the trade-date
key. A fixed `flat_by` whose instant lies inside a scheduled halt treats the halt edge as its
effective flat instant, so the last pre-halt bar (a segment boundary) is never skipped; the
`nothing_can_happen` test covers that edge. Fill-time high-water updates and the close-time
post-payout threshold tests happen only on bars that are already candidates (fills and the
session's closing bar), so the skip predicate is unchanged otherwise.

# ADR-0112: Parallel prop attempts and a rule-day cache, without moving a byte

- **Status**: accepted
- **Date**: 2026-11-30
- **Depends on**: ADR-0075 (the spawn pool), ADR-0107 (attempt statistics), ADR-0110 (the stress
  grid), ADR-0111 (the null probe)

## Context

One `run_prop_evaluation` of the null probe on Topstep 50K (ES 2024, 253 starts, H=20) takes about
540 s. The null-probe cross-firm matrix needs ~660 of those, and the C7c stress grid multiplies each
by ~25 cells, so the matrix is impractical as-is. A cProfile of one cell shows where the time goes:
the per-bar overlay loop inside `simulate_futures` (93 % of the run), dominated by the rule-day
boundary arithmetic — `crucible.prop.rules.local_day` (21 M calls) and `day_instant_ns` (10 M calls)
recompute the same calendar conversions on every bar — plus the per-attempt machinery (`_window`),
and nothing per run. The 253 attempts are independent: each is a pure function of its start date and
the shared prepared run, ruleset, news calendar and cost table.

## Decision

1. **Run the independent attempts in a spawn pool, merged in start-date order.** The baseline
   attempt sequence and every non-parameter stress cell are computed with
   `concurrent.futures.ProcessPoolExecutor` (spawn context, as ADR-0075/ADR-0055 established).
   `pool.map` returns results in input order, so the list is byte-for-byte the sequential loop
   regardless of the worker count; the summary, the parquet and the manifest are assembled in the
   parent, in the canonical order, so no wall-clock scheduling can reorder anything. The worker
   re-derives the one unpicklable input — `StoreComponentFees` wraps the store's DuckDB connection —
   from `store_root`; everything else (the prepared run's frames, the ruleset, the news events, the
   plan) is pickled once per worker through the pool initializer.
2. **`max_workers` is an explicit, output-neutral knob.** `None` (the default) uses every core once
   there are at least 64 attempts and runs in-process otherwise; `1` is the in-process reference;
   `N >= 2` always spawns `N` workers. The artifact is identical for every value (a test pins
   `max_workers=1` against `max_workers=2`).
3. **Cache the two rule-day functions.** `local_day` and `day_instant_ns` are pure functions of
   `(instant_ns, clock, tz)`, so they gain a bounded `functools.lru_cache` (1 M entries each). The
   overlapping attempts of one evaluation revisit the same bar instants many times, so the cache
   collapses those repeated `datetime`/`ZoneInfo` conversions; the bound keeps the process from
   growing with the data. `clear_rule_day_cache()` exists for anything that wants to drop them.
4. **Never `prop confirm` and never touch a ruleset**: this is an execution-layer change only, and
   the step-1 golden (byte-identical `attempts.parquet`, `summary.json`, `prop_stress.parquet` and
   the manifest minus `created_at`) must pass unchanged before and after.

## Alternatives considered

- **A faster language for the hot loop.** Ruled out by AGENTS.md §9 (no Rust/C++ in the core); the
  time is Python-object churn in the per-bar overlay, not arithmetic.
- **Sharing overlapping attempts (memoizing bars across starts).** The account state (high-water
  mark, daily-loss reference, position) is path-dependent on the start, so overlapping windows
  cannot share the simulation; rejected.
- **Vectorizing the per-bar loop.** The overlay's rule-day semantics are inherently sequential
  (each bar's consequence feeds the next), and a rewrite would risk the pinned bytes for a smaller
  win than the pool; rejected for now, noted as a future lever.
- **An unbounded cache.** Rejected: the bound keeps a long-lived process (the MCP server) from
  growing with every dataset it sees.

## Consequences

- The null-probe cell drops from ~540 s to the per-attempt cost over N cores (measured in the
  changelog entry); the matrix ETA follows the same factor.
- The spawn pool is a new architectural seam: `docs/modules/prop.md` documents `max_workers` and the
  determinism guarantee, and `docs/modules/experiments.md` documents the same for the prop
  evaluation. The golden test and a new worker-count test pin the byte identity.
- A parameter stress cell still re-prepares the signal and replays sequentially (it is a different
  candidate, recorded as a C6 trial); the common cost/execution cells share the pool.
- `_RuleDayCache` (`local_day`, `day_instant_ns`) is now module-level mutable state, but it is
  keyed by its inputs and therefore never changes a result; `clear_rule_day_cache()` is the escape
  hatch.

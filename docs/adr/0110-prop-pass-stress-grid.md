# ADR-0110: A stress grid for a prop pass probability — costs, adverse slippage, execution delay and a parameter neighbourhood

- **Status**: accepted
- **Date**: 2026-11-30

## Context

`run_prop_evaluation` (C7b, ADR-0107) answers one question for one configuration: the pass
probability of an attempt sequence under one ruleset, one cost level, one execution assumption and
one parameter set. A researcher cannot see whether that number survives a modestly worse world, and
C7e has no robustness input for its verdict methodology. The sensitivity scenarios of ADR-0107 come
from ruleset CONFLICTS (a rule-reading axis), not from cost, execution or parameters, so they cannot
answer this. Nothing in `docs/INVENTORY.md` was a cost-multiplier or slippage-stress component, and
no parameter-neighbourhood helper existed on the futures path (`experiments/sensitivity.py` is the
equity engine's, and `experiments/perturbation.py` re-runs `run_experiment`): the only existing
piece that applied here was `liquidation_extra_slippage_ticks` (C7b), which is money-only and
liquidations-only. The design note is
`c7c-perturbation-cost-stress.md`; its three open questions were decided as recommended (the default
grid values hold; the parameter neighbourhood is included, off by default, counted as C6 trials; the
fixed-fee multiplier is an axis, off by default).

## Decision

1. **Where.** A new `crucible/prop/stress.py` holds the grid (a Pydantic model and its YAML
   loader), the cells it implies, one cell's tally and the monotonicity check. It imports
   `crucible.prop.attempt`, `crucible.prop._yaml` and `crucible.core.invariants`; it never imports
   the experiment layer. `crucible/experiments/futures_prop.py` owns the runner: it supplies the
   closure that simulates one cell over the baseline's start dates and turns the tallies into the
   artifact's documents. Imports point down only.
2. **The axes, and what each multiplies.** The values live in the grid file, never in the engine;
   the defaults are the note's.
   - **Cost multiplier** on the PER-SIDE money the attempt actually pays: the ruleset's commission
     and the components charged on top of it (`CostSchedule.fees_per_side`), `{1, 1.25, 1.5, 2}`.
     It does not touch `spread_ticks`/`slippage_ticks` (the execution model's own assumption; the
     slippage axis stresses those) and it does not touch the fixed fees.
   - **Adverse slippage**: whole ticks per side added AGAINST every market fill (signal entries and
     exits, stops, liquidations, phase flattens), `{0, 1, 2}`. It is applied AFTER the fill model,
     so it moves the fill price, the realized P&L and every bracket measured from that fill. A moved
     price that would leave the bar's `[low, high]` is CLIPPED to the extreme and counted
     (`extra_slippage_clipped`): a fill never leaves its bar (AGENTS.md §9), and the clip is
     reported rather than absorbed. Roll legs are excluded: their price comes from the raw contract,
     not from the simulated bar.
   - **Execution delay**: extra bars a decided target waits before it may fill, `{0, 1}`, at the
     LATER bar's open. It needs `fill: next_eligible_bar_open` and is refused with
     `signal_bar_close`, which has no order that could wait. A waiting order is NOT re-armed on every
     bar it waits (that would starve it while the signal holds); it is re-armed only when the
     decision changes.
   - **Fixed-fee multiplier**, `{1}` by default: the evaluation, activation, monthly and reset fees.
     It moves the CASH statistic, never the pass path, because fixed fees are not charged inside the
     simulated account's equity. A published subscription is not a sourced market cost, so it is
     opt-in.
   - **Parameter neighbourhood**, off by default: each numeric `strategy.params` entry moved by
     `{-10%, 0, +10%}`, one at a time. A move re-prepares the signal (a new `FuturesRunConfig`, so a
     new config hash and candidate id). An integer parameter that rounds back to its current value
     is refused: a cell that moves nothing would report the baseline under another name. The start
     dates of the moved configuration are asserted equal to the baseline's, or the cell is refused.
3. **The cells.** Baseline first, then each non-baseline value of the cost, slippage, delay and
   fixed-fee axes one at a time, then (when `joint_worst_corner`, the default) the cell that
   combines the worst cost, the worst slippage and the worst delay, then the parameter cells in name
   order. Not the full product: the note asks for one-at-a-time plus the joint corner.
4. **Common random numbers.** Every cell replays the SAME start dates and uses the SAME bootstrap
   seed and block length as the baseline (`bootstrap_seed(evaluation_id, statistic)`), and each
   cell's bootstrap record is recorded beside its interval. Two cells differ because of the stress,
   never because a different sample was drawn.
5. **The artifact is additive.** `prop_stress.parquet` (one row per scenario, cell and start) and a
   `stress` block in `summary.json` exist only when a grid is given; the manifest gains a `stress`
   key and lists the extra file. Without `--stress` the summary, the manifest, the file set and the
   evaluation id are exactly what C7b wrote: the `evaluation_basis` appends `stress=<grid sha256>`
   ONLY when a grid is present. `schema_version: 1` for the block; no golden fixture changes.
6. **Labels are inherited, and nothing is a verdict.** A cell's probability is reported under
   `conditional_pass_probability` with `definitive: false`, carrying the baseline's reasons plus the
   fact that it is a stress cell; its cash label is the baseline's (an `upper_bound` cost file stays
   `cost_bound: upper`), and a cell's `estimate_status` is the baseline's. The derived values are
   descriptive: the change from the baseline, the per-axis change, the worst-corner probability and
   the per-attempt flip counts (`to_fail`, the ones that make a number an artefact; `to_pass`). There
   is no threshold and no verdict (C7e).
7. **Monotonicity is an invariant (I15), enforced in code.** For a ruleset whose pass and fail
   depend only on equity-threshold rules, a higher cost multiplier or more adverse slippage on the
   same path cannot turn an attempt-level `fail` into a `pass`. The check compares every
   cost-at-least-baseline cell against the baseline and raises `InvariantViolation` with the cell,
   the start and how to fix it. A ruleset that declares a share-shaped or cap-shaped condition
   (`consistency`, `payout`, `daily_profit_cap`, `scaling_plan`, `inactivity`,
   `activity_requirement`) can legitimately invert, so it is EXCLUDED from the check and its rule ids
   are listed in the artifact (`stress.monotonicity.excluded_rules`) instead of the check being
   weakened. A static `max_contracts` cap is monotone and is not excluded.
8. **A parameter cell counts as a C6 trial.** It is a different candidate, so the runner records it
   in the shared `DuckDBTrialRegistry` with `mode = PROP_STRESS_MODE` and the variant's
   `candidate_id`: it counts toward `unique_candidate_count`/`total_trials` (the parameter search a
   pass probability must be deflated against) and NOT toward `submission_count` (nothing submitted
   it), the same shape as a walk-forward's PBO panel row. `sharpe`/`n_obs` are null: an attempt
   sequence is not a daily-returns run. A cost, slippage, delay or fixed-fee cell records no trial:
   it is the same candidate.

## Alternatives considered

- **Crossing every axis (the full product).** Rejected: the note asks for one-at-a-time plus the
  joint corner, and a full cross multiplies a run's cost by the product of the axis lengths for
  information a reader can read off the one-at-a-time table.
- **A threshold and a verdict ("robust if p stays within X").** Rejected: the note reserves both for
  C7e, and a threshold chosen here would become a de facto verdict nobody validated.
- **A new slippage or latency COMPONENT in the execution registry.** Rejected: the futures path has
  no slippage-model slot (its cost schedule is ticks per side), and a second mechanism beside
  `liquidation_extra_slippage_ticks` would be a second way to say the same thing. The two knobs are
  arguments of `simulate_futures`, 0 by default, so the existing path is byte-identical.
- **Multiplying the fixed fees by default.** Rejected: they are a published subscription, not a
  sourced cost, and multiplying them changes no attempt's outcome (only the cash statistic), so a
  default that silently inflates every cell's fees would mislead.
- **Turning a parameter move into a "robustness" cell that records no trial.** Rejected: ADR-0103
  counts a parameter evaluation as a trial, and a pass probability that hides the parameter search
  that produced it is exactly the deflation problem DSR exists to fix.

## Consequences

- A researcher can read, per cell, how far a pass probability moves when costs, slippage, delay or
  one parameter move, and which attempts flip. C7e has a robustness input that is not a verdict.
- The engine gains two arguments on the hot simulation path (`extra_slippage_ticks`,
  `signal_delay_bars`), both inert at 0; no simulator version bump, because the default path is
  unchanged.
- `docs/INVARIANTS.md` gains I15; a ruleset with a share-shaped rule reports what the identity could
  not check rather than pretending it did.
- A parameter-neighbourhood grid writes to the shared trial registry: the family's `total_trials`
  grows, deliberately. Re-running the same grid is idempotent (the registry keys on the run id).
- Revisit when C7e defines its verdict methodology: it may ask for a different set of axes, and the
  grid file is the place to change them, not the engine.

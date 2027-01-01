# ADR-0113: Cut a prop pass probability by year, regime, session and roll

- **Status**: accepted
- **Date**: 2026-12-05

## Context

`run_prop_evaluation` (C7b, ADR-0107) reports ONE conditional pass probability pooled over every
start of the window. Nobody can see whether that number is carried by a single good quarter, by
one volatility regime, by breaches that cluster overnight, or by attempts that straddle a contract
roll. A pooled number that only one sub-period carries is fragile, and C7e needs that heterogeneity
as an input. Nothing in `docs/INVENTORY.md` cut an attempt sequence; the only time-bucketed cut was
the monthly P&L in `futures_compare.window_stability`, which gives counts and no probability. The
design note is `c7d-prop-cuts.md`.

## Decision

1. **Where.** A new `crucible/prop/cuts.py` holds the cut definitions (a Pydantic model and its YAML
   loader), the labelers and the per-cut tally. It imports `crucible.prop.attempt`,
   `crucible.prop._yaml`, `crucible.data.cme_sessions` and `crucible.core.invariants`; it never
   imports the experiment layer and never reads the store. `crucible/experiments/futures_prop.py`
   owns the runner: it reads the daily closes, builds one labelled observation per baseline attempt,
   bootstraps each cut's interval with the SAME seeded circular block bootstrap as the pooled
   estimate and writes the artifact. Imports point down only.
2. **The unit and the dimensions.** The unit is the attempt, one per start date of the PRIMARY
   scenario at the baseline. Every attempt gets one label per dimension:
   - **calendar**: the start date's year and quarter (`2024`, `2024Q1`).
   - **volatility regime, causal**: the realized volatility (root mean square) of the
     settlement-to-settlement log returns over the `vol_lookback` trade dates (default 20) ENDING
     the day BEFORE the start, labelled a tercile (`low`/`mid`/`high`) against an EXPANDING history
     of the same statistic on dates before the start. A full-sample percentile is forbidden: it
     would look ahead, and a lookahead test proves the label at a date does not change when closes
     after it are altered.
   - **trend regime, causal**: the sign of the log return over `trend_lookback` trade dates (default
     20) ending the day before the start — `up`/`down`, or `flat` when the absolute return is below
     `trend_flat_bps` (default 10). Both regimes share the `regime_warmup` floor (default 60): fewer
     expanding-history values than that labels the start `warmup`, never a silent fill.
   - **session (fails only)**: the breach instant is `rth` when its wall time falls in the
     local-time window plus timezone from the file (default 08:30-15:00 America/Chicago), else
     `eth`; a pass, timeout, horizon or censored attempt is `n/a`. This cut is descriptive and has
     NO pass probability: it reports the count and share of fails by rule and session.
   - **roll exposure**: `spans_roll` when an executed roll (an effective trade date of the run's
     rolls frame) falls in `[start, terminal]`, else `no_roll`, and the `days_to_next_roll` at the
     start bucketed by `roll_buckets` (default 0-5, 6-20, >20 trade dates).
3. **Terminal date.** `terminal_trade_date` is derived from the outcome (the breach date, the pass
   date, the horizon end or the timeout date) and is written to `attempts.parquet` ONLY when
   `--cuts` is given, so a run without the option keeps the PR #42 golden byte-identical. A censored
   attempt has no terminal event and gets `None`.
4. **Per-cut fields and the floor.** Each cut reports the same fields as the pooled result: the
   starts, the complete attempts, the five outcome counts, `conditional_pass_probability` with its
   interval (the same seeded circular block bootstrap, restricted to the cut's attempts), the
   dominant failure rule, the median days to the terminal event and the mean net cash with its
   inherited label. A cut with fewer than `min_attempts` complete attempts (default 20) reports its
   counts and `insufficient` in place of a probability and an interval. There are NO thresholds and
   NO verdict: the cuts are descriptive, they are multiple comparisons, and overlapping attempts
   make neighbouring cuts dependent — the artifact states all three. Judging them belongs to C7e.
5. **The artifact is additive.** `prop_cuts.parquet` (one row per cut over the probability
   dimensions) and a `cuts` block in `summary.json` exist only when a definition is given; without
   `--cuts` the summary, the manifest, the file set and the evaluation id are exactly what
   C7b/C7c wrote. The cuts' content hash joins the evaluation id only when given, exactly as the
   stress grid's does (ADR-0110). Cuts run on the baseline only, never crossed with a stress grid.
6. **Labels inherited.** A cut inherits every label of the baseline — unverified, counterfactual,
   cost bound, estimate status and eligibility — so a conditional number can never be read as a
   definitive one.
7. **The partition identity (I16).** Every attempt carries exactly one label per dimension, so the
   cuts are a partition of the baseline's attempts: for every dimension the per-cut outcome counts
   must sum to the pooled counts. The identity is registered as `I16.prop_cut_partition` and raised
   from `crucible/prop/cuts.py::check_partition` at the end of a cuts run.

## Alternatives considered

- **Full-sample percentile regime labels.** Rejected: they look ahead, and the note's decision is
  causal expanding terciles; the cost is warmup starts at the beginning of the data, which the
  `warmup` label makes explicit instead of hiding.
- **A threshold and a verdict on the cuts.** Rejected: the note reserves both for C7e, and a
  threshold chosen here would become a de facto verdict nobody validated.
- **Crossing cuts with the stress grid.** Rejected: the note runs cuts on the baseline only; the
  cross product can come later if C7e needs it, and the cut definitions live in the file, not the
  engine.
- **Always writing `terminal_trade_date`.** Rejected: it would re-pin the PR #42 golden for a column
  only the cuts read; writing it only with `--cuts` keeps the default artifact untouched.
- **Daily closes from the execution (unadjusted) series.** Rejected: the run's signal series is the
  ratio-adjusted continuous series, so a contract roll never reads as a price jump in the
  settlement-to-settlement returns; the vol regime measures market volatility, and roll exposure is
  a separate dimension.

## Consequences

- A researcher can read, per cut, how far a pass probability moves across years, quarters, regimes,
  sessions and rolls, and C7e has a heterogeneity input that is not a verdict.
- The evaluation gains an optional `cuts` argument and one extra artifact file; both are inert
  without the option, so existing evaluation ids and golden artifacts are unchanged.
- `docs/INVARIANTS.md` gains I16; a cuts run refuses a tally that lost or duplicated an attempt.
- The daily-close read for the regime reads the signal dataset for the warmup window, so a cuts run
  costs one extra bounded read; the labelers are O(n) per dimension over the window's trade dates.
- Revisit when C7e defines its verdict methodology: it may ask for a different set of dimensions,
  and the cuts file is the place to change them, not the engine.

## Amendment (2027-01-01): `vol_lookback` counts closes, not returns

Decision 2's phrase "the settlement-to-settlement log returns over the `vol_lookback` trade dates"
did not say whether `vol_lookback` names returns or closes. The labeler has always read it as
`vol_lookback` daily settlement CLOSES ending the day before the start — the `vol_lookback - 1`
settlement-to-settlement log returns spanning those closes: the window is
`returns[k - vol_lookback : k - 1]` and the first volatility value exists at `k = vol_lookback`.
This note clarifies the wording only; the code is unchanged, so no label, cut or artifact moves.
The schema description, `docs/modules/prop.md` and `examples/futures/prop_cuts.yaml` now state the
close count.

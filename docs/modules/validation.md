# Module: validation

## What exists

Gate 4 statistics. Detail sections follow.

- `splits.py` — `WalkForwardSplitter`, `PurgedKFoldSplitter`, `CombinatorialPurgedCVSplitter`;
  `config.py` / `registry.py` — their configs and `build_splitter`.
- `trial_registry.py` — `DuckDBTrialRegistry`, `TrialRecord`, `SubmissionRecord`, `CandidateTrial`,
  `EarlierOverlaps` and the C6a/C7f counts (`submission_count`, `unique_candidate_count`,
  `total_trials`, `candidate_sharpes`, `candidate_trials`, `home_futures_candidates`,
  `trial_seq_cutoff`, `earlier_overlaps`).
  `dsr.py` — `deflated_sharpe_ratio`, `deflated_sharpe_ratio_over_effective_trials`,
  `probabilistic_sharpe_ratio`, `skewness`, `per_period_sharpe`. `pbo.py` —
  `probability_of_backtest_overfitting`.
- `effective_trials.py` — `estimate_effective_trials`, `average_linkage_clusters`,
  `correlation_distance`, `threshold_distance`, `unavailable_effective_trials`,
  `EffectiveTrialsResult` and the constants `SENSITIVITY_THRESHOLDS`, `DISTANCE_FORMULA`,
  `ESTIMATOR_NOTE` (C6b, ADR-0104).
- `sensitivity.py` — `sensitivity_surface_1d`, `sensitivity_surface_2d`.
- `monte_carlo.py` — `ReturnOrderShuffleTest`, `StartDateShiftTest`, `BlockBootstrapTest`.
- `resampling.py` — `stationary_bootstrap_indices`, `optimal_block_length` (ADR-0083).
  `paths.py` — `simulate_return_paths`, `simulate_trade_paths`, `PathSummary`: **return-sequence
  risk**. `reality_check.py` — `reality_check`, `RealityCheckResult`: **edge evidence after the
  search** (White's Reality Check, Hansen's SPA).
- `null_tests.py` — `compare_to_null` (Monte Carlo), `compare_to_single_null`; `factor_regression.py` — `factor_regression`;
  `contamination.py` — `check_contamination`.
- `interfaces.py` — `Split` and the Protocols `Splitter`, `TrialRegistry`, `ResamplingTest`.

## Responsibility
Gate 4: walk-forward, purged/embargoed CV, CPCV, trial registry,
DSR/PBO, sensitivity surfaces, Monte Carlo, null tests, factor regression,
bootstrap CIs, contamination flagging.

## Interfaces (`crucible/validation/interfaces.py`)
- `Split(train, test, validate=())` — half-open `[start, end)` index range
  tuples; `train`/`test` may each hold more than one disjoint range (purged
  K-fold/CPCV place the test fold mid-timeline); `validate` is populated
  only by `WalkForwardSplitter` (three-way windows).
- `Splitter.splits(n_samples)` — deterministic generation; no RNG.
- `TrialRegistry.record_trial/trial_count` — per-family counting, ADR-0008.
  Implemented by `DuckDBTrialRegistry` (`trial_registry.py`).
- `ResamplingTest.run(returns, rng, n_iterations)` — named distribution
  statistics. Implemented by three classes in `monte_carlo.py`.

## Implementations (`crucible/validation/splits.py`)
- `WalkForwardSplitter(train_size, test_size, anchored, validate_size=0, purge=0)` —
  anchored (expanding) or rolling (fixed-width) train window; advance
  between folds is fixed at `test_size` (non-overlapping OOS coverage).
  `purge` drops that many samples from the end of the train (and validate)
  window: set it to the label horizon, or a forward-looking label leaks the
  next window into training (ADR-0070; `test_unpurged_forward_labels_manufacture_an_edge_on_pure_noise`
  shows an unpurged 20-bar label giving a correlation above 0.6 on pure noise).
- `PurgedKFoldSplitter(n_splits, purge=0, embargo=0)` and
  `CombinatorialPurgedCVSplitter(n_groups, n_test_groups, purge=0,
  embargo=0)` share group-partition and purge/embargo arithmetic — plain
  K-fold is CPCV with one test group per split. `purge` trims train at
  both edges of a test boundary (label-overlap leakage); `embargo` trims
  an additional, one-directional amount only at the start of a train
  group immediately following a test group (serial-correlation leakage,
  `docs/GLOSSARY.md`). Convention pinned in ADR-0013.
- All three raise `ConfigurationError` for invalid parameters or for any
  configuration that would yield zero splits or an empty-train fold
  (pessimism rule — a silent 0-fold validation run is worse than a loud
  refusal).
- `_assert_disjoint` runs before every yielded `Split` (I11,
  `docs/INVARIANTS.md`): train/validate/test are pairwise disjoint,
  enforced at runtime, not only by property test.

## Implementations (`crucible/validation/trial_registry.py`)
- `DuckDBTrialRegistry(path)` — one DuckDB file per artifact store
  (`<artifacts_root>/trial_registry.duckdb`), table
  `trials(family, experiment_id, sharpe, mode, start_ns, end_ns)` with
  `PRIMARY KEY (family, experiment_id)`. `record_trial` upserts with
  `ON CONFLICT DO NOTHING`: recording the same `experiment_id` twice
  under the same family does not double-count (it's a re-run of the same
  evaluation, not a new one). Storage choice, idempotency, and
  scenario-fan-out scoping (only the base run of `run_with_scenarios`
  counts — the variants are a robustness check, not a parameter search)
  pinned in ADR-0014.
- Wired into `experiments/runner.py::run_experiment`: `manifest.json`'s
  `trial_count` and the report header's `trial_count` cell carry the
  registry's real, persistent count. `record_trial`'s optional `sharpe`
  (per-period, ADR-0015) is also persisted for DSR; `mode`/`start_ns`/
  `end_ns` (also optional) are persisted for contamination flagging
  (ADR-0021). A run executed with `record_trial=False` never inserts a
  row, so it never contributes to any of these.
- `overlapping_optimization_trials(family, start_ns, end_ns) ->
  Sequence[str]` — `experiment_id`s of every `mode="optimization"` trial
  in `family` whose recorded window overlaps the query window (half-open
  interval overlap, raw date range, no purge/embargo adjustment — the
  conservative default, ADR-0021). Feeds `contamination.py` below.
- `all_trials(family) -> list[TrialRecord]` (ADR-0038)
  — every recorded trial, ordered by `experiment_id` (DuckDB gives no
  ordering guarantee without an explicit `ORDER BY`). The result-registry
  query surface; `crucible compare FAMILY` is its
  only caller today, sorting by Sharpe and joining in each trial's DSR
  from its own `manifest.json` when still on disk.
- **Multiprocessing note (ADR-0038)**: DuckDB allows only one process to
  hold `trial_registry.duckdb` at a time (fails fast otherwise). This
  registry is therefore only ever touched from `experiments/
  runner.py::_finalize_experiment`, which `run_experiment_parallel` calls
  serially in the parent process — worker processes never construct a
  `DuckDBTrialRegistry` at all.
- **Submissions (C5a, ADR-0100)**: the additive table
  `submissions(batch_id, position, family, experiment_id, structure_id, parameterization_id,
  candidate_name, status)` with `PRIMARY KEY (batch_id, position)`, written by
  `crucible futures batch` (ADR-0100). `record_submission(...)` inserts with
  `ON CONFLICT (batch_id, position) DO NOTHING`, so re-running a batch neither duplicates a
  submission nor rewrites the status first recorded; `submissions(batch_id=None, family=None)`
  returns `SubmissionRecord`s in `(batch_id, position)` order (submission order, never a metric's);
  `submission_count(family)` counts a family's submission EVENTS (below). The `trials` table is
  UNCHANGED in what it keys on (one row per distinct `experiment_id`), so a batch's three
  candidates with one duplicate are 3 submissions and 2 trials.
- **Candidates and trial counts (C6a, ADR-0103 decision 4)**: three additive columns —
  `trials.candidate_id` (the `CND-` identity of the candidate the run evaluated), `trials.n_obs`
  (how many observations the recorded Sharpe was measured over) and `trials.seq` (insertion
  order); `submissions.candidate_id` too. All are `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, so
  a database written before C6a keeps working and its rows keep counting exactly as they did.
  `record_trial(..., candidate_id=None, n_obs=None)` and `record_submission(..., candidate_id=None)`
  take them. Per family the registry reports:
  - `submission_count(family)`: the rows of `submissions` plus every STANDALONE futures run, i.e.
    a `trials` row that carries a `candidate_id` and whose `experiment_id` no submission row of
    the family names. A walk-forward's test run is such a standalone run (nothing submitted it as
    a candidate: its training candidates were), so every run the family recorded is one of the two
    kinds and nothing is counted twice. The ONE exception is a walk-forward's PBO panel run (C6b,
    ADR-0104 decision 6): it is recorded with `mode = PBO_PANEL_MODE` (`"pbo_panel"`), because it
    is an extra evaluation of a candidate the family already holds, made only to build a
    comparable panel — nothing submitted it and no fold selected it, so it is not an event of the
    search. The row stays in `trials` (fully auditable, and contamination reads only
    `mode = 'optimization'`, so the new value is inert for it) and counts toward neither
    `submission_count` nor `unique_candidate_count`/`total_trials`; a run keeps its `mode` in the
    registry, so `record_trial(mode=...)` is the only thing C6b adds there.
  - `unique_candidate_count(family)`: `COUNT(DISTINCT COALESCE(candidate_id, 'EXP:' ||
    experiment_id))`, i.e. one per distinct candidate and (for a pre-C6a row) one per experiment —
    so the same candidate evaluated on several windows, or across several walk-forward folds,
    counts once.
  - `total_trials(family)`: what a deflation is computed against; in C6a it equals
    `unique_candidate_count` and is kept as its own method because C6b (effective trials) and C6c
    (the holdout vault) may add to it.
  - `candidate_trials(family)`: one `CandidateTrial` per distinct candidate — the representative
    run id, its `n_obs`, its Sharpe and its return period `period_ns` — where "the representative
    run" is the one with the most `n_obs`, a tie going to the earliest `seq`, so the choice never
    depends on the order DuckDB returns rows in. It is the ONE place that rule lives;
    `candidate_sharpes(family)` reads it (and omits candidates with no recorded Sharpe, which still
    count toward `total_trials`), and so does the C6b effective-trials report, which needs the run
    id to read the series.
  - `home_futures_candidates()` (C7f, ADR-0124): one `CandidateTrial` per distinct FUTURES
    candidate across ALL families — trials whose `mode` is `futures` or `pbo_panel` (prop stress
    parameter rows are excluded) keyed by `COALESCE(candidate_id, 'EXP:' || experiment_id)` — with
    the same representative rule and deterministic order. It is the home-wide DSR's trial set and
    counts registry trials only (other families' declared counts are not stored).
  - `carrier_cutoff(carrier_id)` persists a carrier's first cutoff in the additive
    `carrier_cutoffs(carrier_id, cutoff_seq)` table before its first run; the same carrier reuses
    it across a reproduction or crash/resume, and a different carrier takes a fresh cutoff
    (current maximum `seq` if no row exists, conservative).
  - `trial_seq_cutoff()` and `earlier_overlaps(family, candidate_ids, start_ns, end_ns,
    cutoff_seq) -> EarlierOverlaps` (C7f, ADR-0124): capture the cutoff before a carrier starts;
    the query considers only rows with `COALESCE(seq, 0) <= cutoff_seq` (so the carrier's own
    training, test and PBO panel rows are excluded, while cached or `--overwrite` rows created by
    an earlier carrier keep their earlier `seq` and count as earlier). It returns sorted
    `same_candidate` experiment ids (blocker `contaminated`), `family_candidates` of other
    candidates of the family (flag `family_seen_oos_dates`) and `not_checkable` rows lacking dates
    or a candidate id (flag `prior_runs_not_checkable`); windows are half-open.
  `candidate_id(config)` itself lives in `experiments/futures_config.py` (it needs the config, and
  `validation` sits below `experiments`).

## Effective trials (`crucible/validation/effective_trials.py`)

An ESTIMATE of how many effectively independent trials a family holds, from its candidates'
pairwise return correlations (C6b, ADR-0104 decision 3). It is supplementary: the primary deflation
is still `deflated_sharpe_ratio` over `total_trials`.

- **`estimate_effective_trials(ids, corr, *, rho_threshold=0.5) -> EffectiveTrialsResult`** —
  agglomerative clustering of a COMPLETE `n x n` correlation matrix. The distance is
  `d = sqrt((1 - rho) / 2)` (identical series 0, perfectly opposed 1); clusters merge by **average
  linkage** (the mean over every cross-cluster member pair) while the smallest mean inter-cluster
  distance is `<= d* = sqrt((1 - rho*) / 2)`, and stop when it exceeds it. `effective_trials` is the
  number of clusters left, with `1 <= effective_trials <= n` asserted. A tie for the smallest
  distance goes to the LEXICOGRAPHICALLY smallest pair of sorted member tuples, so the same matrix
  always gives the same clusters. The result carries the clusters, the threshold, the method record
  (linkage, distance formula, threshold rule, tie rule, `candidate_ids`) and the sensitivity table
  for `rho*` in `SENSITIVITY_THRESHOLDS` = {0.3, 0.5, 0.7, 0.9}, each row being the cluster count and
  the cluster membership at that threshold.
- **`average_linkage_clusters(ids, corr, *, rho_threshold)`** — the clustering alone, so a caller can
  show a threshold's partition without re-deriving it.
- **Why average linkage**: it is the linkage whose merge decision uses ALL the members of two
  clusters, so a chain of candidates that each correlate with their neighbour (`a-b = b-c = 0.9`,
  `a-c = 0`) does not collapse into one cluster at a threshold single linkage would take
  (`tests/unit/test_effective_trials.py` pins the case where the two disagree). Complete linkage
  would take the opposite extreme and merge almost nothing; the mean is the reading that matches
  "how much of one hypothesis is this set".
- **It is labelled an estimator**, never a count: `assessment: "estimator"` and the note
  "threshold-dependent; not a count of independent hypotheses" travel with every result. As `rho*`
  decreases, `d*` grows, more pairs may merge, and `effective_trials` is non-increasing (tested as a
  property).
- **Refusals** (a matrix that is not a correlation matrix is never clustered): non-square or the
  wrong size, repeated ids, an empty family, a non-finite entry, an entry outside `[-1, 1]`, a
  non-symmetric matrix and a diagonal that is not 1. A pair with no valid correlation is not
  passed in at all: `unavailable_effective_trials(ids, reasons, ...)` builds a result with
  `status: "unavailable"`, no number, no sensitivity table and the reasons — a missing coefficient
  is never replaced by 0 or 1.
- **`deflated_sharpe_ratio_over_effective_trials(returns, trial_sharpes, effective_trials)`**
  (in `dsr.py`) is the SUPPLEMENTARY DSR reading: the same per-period Sharpe and the same
  cross-trial dispersion as `deflated_sharpe_ratio`, with `N` replaced by the effective count. That
  is the one place the Sharpe array may be LONGER than `N`, which the primary function refuses by
  design. It never feeds a verdict.

## Implementations (`crucible/validation/dsr.py`, `pbo.py`)
- `deflated_sharpe_ratio(returns, trial_sharpes) -> DsrResult` — PSR
  (Bailey & López de Prado 2012) evaluated against the expected-max-Sharpe
  benchmark a family's trial count would produce by chance (2014 paper);
  operates entirely on per-period figures, never annualized. `trial_sharpes`
  comes from `TrialRegistry.trial_sharpes(family)`. `N<=1` -> benchmark
  0.0 (no deflation without a search to deflate against); a non-positive
  PSR denominator raises `CrucibleError` rather than returning a bad
  number, and so do non-finite returns and a zero-variance series (its
  Sharpe ratio is undefined; ADR-0070 replaced the earlier "Sharpe 0,
  DSR = PSR(0)" convention). `N` is the raw count of recorded trials in
  the family, not an effective number of independent trials, and the PSR
  variance assumes i.i.d. returns; DSR is not the probability that the
  strategy is profitable. `n_trials` is passed separately from the recorded
  Sharpes (ADR-0071): unrecorded Sharpes still count toward `N`, fewer than
  two recorded Sharpes for `N > 1` is refused, and so are non-finite ones. A
  family whose trials were measured at different return frequencies
  (registry `period_ns`, ratio >= 1.5) gets no DSR. Measured behaviour of the
  best-of-N rule DSR >= 0.95 (`tools/dsr_calibration.py`, ADR-0071): about 5 %
  false positives with one trial, 0-0.5 % with N = 10-100 under independent,
  autocorrelated, fat-tailed or unequal-window nulls, 4 % with highly
  correlated trials; power for a true per-period Sharpe of 0.08 over five
  years was 7-11 %. Conservative, with low power; not calibrated in general. Wired into `run_experiment`: `manifest.json`'s `dsr`/
  `dsr_benchmark_sharpe`/`dsr_error` and the report's statistical-validity
  block carry the real value (or an explicit "not computable" reason).
  Convention and formula choices pinned in ADR-0015.
- `probability_of_backtest_overfitting(returns, splitter) -> PboResult` —
  CSCV (Bailey, Borwein, López de Prado & Zhu 2015), implemented by
  reusing `CombinatorialPurgedCVSplitter` configured symmetrically
  (`n_test_groups == n_groups // 2`, purge=embargo=0) rather than a
  separate splitter class. Rank convention (ADR-0070): out-of-sample rank
  1 = worst, a split is overfit when `2 * rank <= N + 1` (logit <= 0,
  computed on the integer rank, so no logarithm and no infinite logit).
  Ties are resolved by expectation under uniform random tie-breaking, both
  among in-sample co-winners and in the out-of-sample ranking, so a panel
  of identical trials scores `(N + 1) / (2N)` — 0.5 for an even trial count, 0.6 at
  N = 5, 0.556 at N = 9 — not 1.0; `n_tied_splits` counts the
  splits that depended on a tie. Read a PBO above 0.5 together with the trial
  count: an odd, small, fully tied panel can cross the rule without any selection
  (2026-10 audit). Refuses NaN/infinite returns, a partition
  shorter than two observations, and a constant non-zero row (undefined
  Sharpe); a flat all-zero row scores Sharpe 0. Selection uses only each
  split's in-sample columns. Tested against an exhaustive
  tie-break-enumeration reference (`tests/unit/test_pbo.py`).
  **Not wired into `run_experiment`**: PBO needs
  a trials × periods returns panel, which a single run doesn't have — see
  Known gaps and ADR-0015.

## Implementations (`crucible/validation/sensitivity.py`)
- `sensitivity_surface_1d(param_values, metric_values, chosen_index) ->
  SensitivitySurface1D` / `sensitivity_surface_2d(...)` — the "plateau vs
  spike" diagnostic: the relative drop from the chosen
  point's metric to the average of its immediate neighbors (2 in 1D, 4
  grid-adjacent in 2D). `> spike_threshold` (default `0.25`, a pragmatic,
  not literature-derived default) classifies `"spike"`, else `"plateau"`.
  Requires evenly-spaced, bracketing sweep points. Orchestration —
  `experiments/sensitivity.py::sweep_1d` — drives real `run_experiment`
  calls across a strategy parameter's values and **does** record every
  swept point as a trial, unlike scenario fan-out (contrast with
  ADR-0014's opposite call; both pinned in ADR-0016).

## Implementations (`crucible/validation/monte_carlo.py`)
- `ReturnOrderShuffleTest` / `StartDateShiftTest` / `BlockBootstrapTest` —
  `ResamplingTest`s for the trade-reshuffle/start-shift/block-bootstrap
  trio, interpreted at the return-series level (no access to
  trades/dates from the Protocol's signature — ADR-0017). Shuffle and
  shift are both permutations of the same returns, so per-period Sharpe
  is mathematically identical across their iterations
  (`sharpe_invariant_to_permutation`, a single value, not a distribution)
  while drawdown genuinely varies (`p_drawdown_worse_than_threshold`,
  `median_max_drawdown`, `worst_max_drawdown`). Block bootstrap resamples
  with replacement, so both drawdown and Sharpe (`median_sharpe`,
  `p_sharpe_lt_0`) are real distributions. Wired into `run_experiment`
  (1,000 iterations each, `analytics.metrics.N_BOOTSTRAP`'s convention):
  `manifest.json["monte_carlo"]` and a new report section. Execution/
  parameter perturbation Monte Carlo needed re-simulation, so it lives in
  `experiments/perturbation.py` instead (ADR-0018) — not auto-wired into
  every report the way this trio is, since it needs the caller to choose
  which field to perturb.

## Sequence risk versus edge evidence (ADR-0083)

Two different questions share the word "Monte Carlo"; the code keeps them apart and tags each
result (`kind`).

- **Return-sequence risk** (`paths.py`, `kind = "return_sequence_risk"`): resample the *realized*
  returns (or trades) and look at the spread of the outcomes: terminal equity percentiles, the
  max-drawdown distribution, the probability of finishing below the start, of touching a ruin level
  (checked at every step, default: down 50%) and of a drawdown beyond a threshold, and a fan of
  percentile bands. The resampled history is centred on the realized result, so a low probability
  of loss only says the realized mean was positive relative to its sampling noise, which a lucky or
  overfit backtest also shows. It is **not** evidence of an edge.
  - `simulate_return_paths(returns, rng, n_paths, horizon, mean_block, ruin_loss, ...)`: the
    stationary bootstrap (`resampling.py`); `mean_block` defaults to the Politis-White estimate
    (about 1 for white noise, tens for a persistent series), 1 is the i.i.d. bootstrap. Its effective
    sample is the number of blocks.
  - `simulate_trade_paths(trade_returns, rng, ...)`: an i.i.d. bootstrap of per-trade returns on
    equity, compounded trade after trade; the honest unit when positions last many bars. Sees closed
    trades only and assumes constant sizing and independent trades.
  - Paths are generated and summarized in chunks; `keep_paths=True` returns them and is refused
    above 25 million values. Drawdown is `core.drawdown`'s definition (a test checks it path by path).
- **Edge evidence after the search** (`reality_check.py`, `kind = "edge_evidence_after_search"`):
  `reality_check(panel, rng, benchmark=None, n_bootstrap=1000, mean_block=None)` on a candidates x
  periods return panel. Null: no candidate has a positive expected return over the benchmark.
  `p_value_rc` is White's (2000) Reality Check, `p_value_spa` Hansen's (2005) SPA with the
  consistent recentering (more powerful when many hopeless candidates dilute the search); both use
  `(k + 1) / (B + 1)`. The stationary bootstrap resamples the same time indices for every candidate,
  so near-identical parameterizations are not counted as independent chances. A candidate that never
  varies (never traded) is left out of the maximum (`n_active`). `N` is the candidates in the panel,
  not every variant ever tried (the deflated Sharpe's lower bound too). Wired into
  `crucible optimize` (`OptimizeResult.reality_check`).
  - Calibration (tests): with 20 zero-edge candidates the naive best-candidate t-test rejects 5%
    nominal at 65%, White at 4.8%, SPA at 5.8%; with one modest edge among 60 poor candidates SPA
    detects it 69% of the time, White 24%.
- The *other* edge evidence stays where it is: the shuffled-returns test (`null_tests.py`), the
  Sharpe interval, the deflated Sharpe, PBO.

## Implementations (`crucible/validation/null_tests.py`)
- `compare_to_null(real_value, null_values) -> NullTestResult` — pure
  statistics, no engine access: a one-sided Monte Carlo test with
  `p_value = (k + 1) / (B + 1)`, `k` the valid null values `>=` the real
  one (ties count against the strategy), `B` the valid (non-NaN) null
  values; it is never 0, and `n_exceedances`, `n_valid`, `n_invalid` and
  `monte_carlo_se = sqrt(p (1 - p) / B)` are reported with it (ADR-0070;
  the earlier `mean(null >= real)` reported 0 on zero exceedances).
  Calibrated: under exchangeability `P(p <= 0.05) = 0.05` exactly for
  `B = 19` (checked over 4,000 replications in `tests/unit/test_null_tests.py`).
  `compare_to_single_null(real_value, null_value)` is the sign-flip's
  single deterministic comparison: `p_value` is `None` (one value is not a
  distribution), `null_matched_or_beat_real` says which side it fell.
  Refuses an empty or all-NaN `null_values` and a non-finite real value
  (`ConfigurationError`). Neither corrects for multiple testing. The re-simulation
  that produces `null_values` — reading real bars, transforming them,
  re-running `run_experiment` against the transformed data — lives in
  `experiments/null_tests.py`, one layer up (this module never runs the
  engine, matching the `experiments` → `validation` dependency direction).

## Implementations (`crucible/validation/factor_regression.py`)
- `factor_regression(returns, factors) -> FactorRegressionResult` — OLS of
  per-period returns on an explicit `factors: Mapping[str, Sequence[float]]`
  of already-aligned factor return series. Returns
  `alpha`/`alpha_t_stat` (per-period, no p-value — no t-distribution CDF
  without a new dependency), `loadings` (per-factor beta), `r_squared`,
  `n_obs`. Refuses (`ConfigurationError`) an empty factor mapping,
  mismatched-length factor series, too few observations, or a singular
  design matrix; refuses (`CrucibleError`) a numerically perfect/degenerate
  fit via a relative residual-variance tolerance (an exact-zero check is
  unreachable in float64 — ADR-0020). Factor files are supplied on the command line (`crucible validate --factors`, ADR-0020/0022); the
  module itself is pure statistics and reads no files.

## Implementations (`crucible/validation/contamination.py`)
- `check_contamination(family, mode, start_ns, end_ns, registry) ->
  ContaminationResult` (`contaminated`, `overlapping_trials`, `reason`) —
  Only an `evaluation`-mode run can be flagged; an
  `optimization` run is never contaminated regardless of overlap.
  `reason` is always a populated string, contaminated or not (explicit "why", never a bare flag).
  Wired into `run_experiment`: `manifest.json`'s `contamination` / `contamination_reason` /
  `contamination_overlapping_trials` and the report header's `contamination_flags` cell carry the
  result (ADR-0021).

## Config (`crucible/validation/config.py`, `registry.py`)
- `WalkForwardConfig` / `PurgedKFoldConfig` / `CombinatorialPurgedCVConfig`
  — discriminated union `SplitterConfig`; `build_splitter(config)` in
  `registry.py` dispatches to the matching class.
- **Known gap**: unlike `execution/`, these config models live inside `validation/` itself rather
  than in `experiments/config.py`'s discriminated union, because nothing in the `experiments` layer
  consumes them (the `validate` command takes a factor file, not a splitter).

## Extension points
New resampling/null tests implement `ResamplingTest`; new split schemes
implement `Splitter`. All stochastic components take an explicit
`numpy.random.Generator` (none of the three splitters are stochastic).

## Known gaps
- Not built, deliberately (ADR-0083): a default store of every simulated path (recomputable from
  the seed; export on request), a regime-conditioned bootstrap (regime labels leak the future or add
  a tunable degree of freedom), a bootstrap test of "mean return = 0" (the Sharpe interval is it),
  a random-entry null (same question as the shuffled-returns test), HMM nulls.
- The bootstrap keeps short-range dependence, not long memory or regime shifts; a reality check over
  a multi-parameter or multi-strategy sweep is not wired (only the 1-D `optimize` panel feeds it).
- Factor regression is available through `crucible validate --factors`; it is not part of the default
  run report.
- `overlapping_optimization_trials` is a raw date-range overlap check; it
  doesn't know about a splitter's purge/embargo windows, so it can flag
  (or fail to distinguish the severity of) an overlap a purge convention
  would have already partially mitigated — deliberately the stricter,
  conservative default (ADR-0021), not an oversight.
- Null tests cover shuffled/sign-flipped/synthetic-GBM data
  only (ADR-0019; the intraday-only and overnight-only shuffles of
  ADR-0070 exist as transforms in `data.transforms` but are not wired into
  an orchestration function or the CLI); "time-shifted signals" (a fourth variant) needs
  strategy-level signal-delay machinery, not a data transform, and is
  not implemented.
- `experiments.null_tests`'s temp data stores
  (`<artifacts_root>/_null_test_stores/`) aren't cleaned up after the
  test — one directory per null-test iteration, alongside `sweep_1d`'s and
  perturbation's "full artifacts per run" disk cost.
- `experiments.perturbation.perturb_execution` only perturbs scalar
  shorthand execution fields (`slippage_bps`-style); model-slot fields
  (spread/latency/participation) aren't supported (ADR-0018).
- `sweep_1d` writes full artifacts for every swept run (like scenario
  fan-out); a wide sweep is proportionally disk/time-heavy.
- No command exposes sensitivity sweeps directly; `crucible optimize` is the 1-D sweep.
- PBO needs a multi-trial returns panel, so it is reported by `crucible optimize` (ADR-0015, ADR-0022)
  and not for a single run.
- Splitters are calendar-agnostic (`n_samples` is an abstract index count,
  not calendar time) by design; mapping years to bar counts is the caller's job.
- `CombinatorialPurgedCVSplitter` doesn't expose which groups were chosen
  as test per split beyond the raw index ranges. Group membership is cheaply re-derivable (group
  boundaries are a deterministic function of `n_samples`/`n_groups`) but is not first-class metadata.
- Acceptance: a known-overfit strategy shows PBO > 0.5 and DSR ≈ 0, while a genuine synthetic edge
  survives (`tests/integration/test_phase3_acceptance.py`).
- PBO's tie rule makes a degenerate panel (every split tied) report the probability of a random
  pick (about 0.5), which describes the selection procedure, not the strategies; read it with
  `n_tied_splits`. The CLI JSON carries it.
- DSR's `N` is the number of trials recorded in the family; the registry cannot know about trials
  run elsewhere, so the correction is a lower bound on the true search (the one-step result says
  so in `validation.trial_count_scope`, ADR-0070).
 - The home-wide futures DSR (`home_futures_candidates`, ADR-0124) counts registry trials only:
  other families' declared trial counts are not stored in the registry, so the home-wide count is
  a lower bound on the home's true search.
- `total_trials` counts distinct candidates, not effective independent trials: correlated variants
  of one idea overstate `N`. C6b ANSWERS that with an estimate (ADR-0104), and the limits of that
  answer are real: it is threshold-dependent (read it with its sensitivity table), it needs a
  COMPLETE correlation matrix — one pair with too little overlap, incompatible keys, a constant
  series or an unverifiable artifact makes the whole estimate unavailable — it clusters on one
  distance (Pearson, no lags, no rolling window) and its count is not an integer decomposition of
  independent hypotheses. A submission is recorded and counted as an EVENT, never as a trial.

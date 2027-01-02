# ADR-0124: A general futures verdict on out-of-sample evidence, deflated by the whole family

- **Status**: accepted
- **Accepted by the owner on 2027-01-01**
- **Date**: 2027-01-01
- **Depends on**: ADR-0068 (product verdict vocabulary and thresholds), ADR-0097 (futures-run
  document), ADR-0101 (walk-forward), ADR-0103 (futures statistics), ADR-0104 (effective trials
  and PBO), ADR-0105 (holdout vault), ADR-0111 (the null probe), ADR-0114 (prop verdict)

## Context

Fathom's work order C7f, approved by the owner on 2027-01-01 together with ADR-0020, asks
Crucible for a general verdict on a futures run: whether there is evidence of an edge at all,
not whether a strategy passes one prop firm's rules. Today every futures artifact carries a null
verdict (`robustness_not_assessed`,
`crucible/experiments/futures_document.py:41,45,228-233,393-443`). The only futures verdict is
`crucible/prop/verdict.py`, which answers the prop question
against a measured zero-edge null probe (ADR-0111, ADR-0114) and must stay separate:
`futures prop` is a check before deployment asked for by a person, never a lineage ranker (ADR-0020
decision 5).

The owner's work order requires:

1. a `verdict_level` in the existing vocabulary (`some_evidence`, `not_conclusive`,
   `no_edge_detected`), or null with a reason, on a futures document;
2. what the strategy was compared with, and the number of trials that deflates it: the primary
   `total_trials`, never the effective count (ADR-0104), and never silently one; the caller may
   declare its own family count, Crucible uses the larger of the two and reports both (ADR-0020
   decision 3);
3. evidence from either the walk-forward's concatenated out-of-sample block or an authorized vault
   evaluation; an in-sample run alone never gets a positive level;
4. the blockers and flags that capped the level, as in the prop verdict;
5. a new document `schema_version`, so Fathom refuses it until it supports it.

Three existing rules pull in different directions and are quoted here rather than chosen
silently.

- **The product's single-instrument guard.** `crucible/product/summary.py:7-9` says: "With a
  single instrument ``some_evidence`` is unreachable by construction, because one instrument is
  one history", and `single_instrument` is a blocker at `crucible/product/summary.py:183-190,297`.
  But a futures run is one root by construction: ADR-0099 decision 1 says "Futures runs. They
  trade one root, so they refuse an expression that uses ``cs_rank``", and ADR-0095 defines a
  futures run as one continuous CME series. Importing the guard unchanged would make a futures
  `some_evidence` unreachable for every futures run.
- **The product's realism guard.** `crucible/product/summary.py:309-318` and the ADR-0068
  amendment require a separate `realism_check` before `some_evidence`. Futures have no
  `realism_check` call; they have the `fidelity` block (ADR-0100,
  `crucible/experiments/futures_config.py:459-489`) and the fill mode
  (`crucible/experiments/futures_config.py:343-351`),
  whose optimistic settings are explicitly labelled: `signal_bar_close` is "OPTIMISTIC"
  (`343-351`) and `commission_only` "zeroes both tick costs, which is OPTIMISTIC" (`465-467`).
- **Different sample thresholds in the two verdicts.** The product asks for
  `MIN_YEARS = 5.0` / `VERY_SHORT_YEARS = 2.0` (`crucible/product/summary.py:23-25`) and
  `MIN_TRADES = 100` / `VERY_FEW_TRADES = 30` (`20-22`); the prop verdict asks for
  `MIN_START_YEARS = 2.0` / `VERY_SHORT_START_YEARS = 1.0` and `MIN_INDEPENDENT_ATTEMPTS = 30.0`
  (`crucible/prop/verdict.py:73-80`). They measure different things: the prop numbers bound a
  pass-probability attempt window, while the product numbers bound a return sample. A futures
  verdict is about a return series, so the product's return-sample thresholds are the precedent;
  the prop ones are not imported.

ADR-0105 decision 7 says: "Its verdict stays `robustness_not_assessed`, because C7 decides the
verdict." This ADR is C7f and supersedes that sentence for an authorized vault evaluation only;
the vault protocol, single evaluation, human authorization and lock remain unchanged.

The shared vocabulary and `Flag` already live in `crucible/core/types.py` (`VERDICT_LEVELS` at
line 158, `verdict_rank` at 175, `Flag` at 184-193; ADR-0114 decision 1). The product thresholds
do not: they live in `product`, which is above `experiments` in the layering contract
(`pyproject.toml:141-163`), so `experiments` may not import them. Like ADR-0114's vocabulary,
the shared numbers move down, never sideways.

The owner decided the six review points on 2027-01-01: the vault keeps the five-year threshold
and confirms or vetoes; the home-wide deflation becomes a blocker with a `home_wide_not_assessed`
flag when it cannot be computed; the permutation null is a `null_not_assessed` flag; the
contamination blocker applies to the same candidate only, with a flag for another candidate of
the family and a flag when prior rows cannot be checked; activity is completed round trips; and
no `single_instrument` blocker is imported. Rejected options are under Alternatives considered.

## Decision

The verdict is one pure function in a new module in the experiments layer; it takes sealed
values only, reads no market data, runs no simulation and uses no wall-clock value. It returns
the level, fixed wording, sorted
blockers, flags and every number it compared. The product thresholds it reuses
(`MIN_TRADES`, `VERY_FEW_TRADES`, `MIN_YEARS`, `VERY_SHORT_YEARS`, `WIDE_SHARPE_INTERVAL`,
`DSR_CONFIDENT`) move into `crucible/core/types.py` beside the verdict vocabulary (or a new
module at the same bottom layer; never a second copy), and `crucible/product/summary.py` re-exports
the same names so existing callers and docs keep working. The 252-per-year constant is the
existing `ANNUALIZATION_PERIODS_PER_YEAR` (`crucible/experiments/futures_config.py:93`).

1. **Which documents carry the verdict.**
   - **`walkforward.json`** carries a verdict computed from the concatenated OOS chain alone:
     `oos` descriptive metrics, `oos.statistics` and the OOS `trials` counts. The
     `in_sample_audit` training folds, training statistics and PBO panel are never inputs; a
     strong training run with a weak OOS chain cannot raise the level.
   - **An authorized vault evaluation** carries a verdict on its sealed futures run under
     `VAULT/<VR-...>/`: `vault.evaluate` runs the registered config inside the data-layer session
     and records the evaluation provenance (`vr_id`, `vault_id`, window) with the verdict in the
     sealed manifest. `futures_document(run_dir)` returns that block; `artifact show --json` and
     the `vault evaluate` output agree by construction. A run outside an authorized vault, and a
     run evaluated from a registration that is not authorized, cannot carry a level.
   - **The vault's horizon limit.** The protected period covers Globex trade dates from
     2025-01-01 (`docs/adr/0105-futures-holdout-vault.md:38-42`; the first protected session is
     computed from the declaration at `crucible/data/vault.py:322-347`). On 2027-01-01 a vault
     evaluation therefore holds about two years of trade dates, and it cannot reach
     `MIN_YEARS = 5.0` before 2030. `MIN_YEARS = 5.0` applies to both carriers: a vault
     evaluation can confirm a non-positive walk-forward result or veto a positive one, but it
     cannot produce `some_evidence` or replace the walk-forward as the positive-evidence carrier
     until 2030.
   - **Every other futures document keeps a null level with a reason.** A plain `futures run`
     (`futures run --json`, `artifact show --json`), `batch.json`, `trials.json` and the remaining
     in-sample or descriptive documents keep `verdict_level: null` with the closed reason code
     `robustness_not_assessed`. Its message says that this artifact is not a walk-forward OOS
     chain or an authorized vault evaluation, that an in-sample run is not assessed, and that
     this is an absence of a verdict, not evidence of no edge. `assessed_by` becomes an empty
     list (no future milestone will assess a single in-sample run in place; a plain run stays
     null even when its in-sample numbers are negative). A consumer must never map that null onto
     `no_edge_detected`.
   - The existing `verdict.vocabulary` list remains the same `VERDICT_LEVELS` tuple from
     `crucible/core/types.py`; no second list exists.

2. **What the strategy is compared with.**
   - **Zero edge, analytically.** The comparison is the no-skill return distribution of the
     same series: PSR is computed against a Sharpe benchmark of 0
     (`crucible/experiments/futures_stats.py:129-133,825-843`), and DSR is PSR against the
     expected maximum Sharpe of `total_trials` zero-edge trials, whose cross-trial dispersion is
     estimated from the family's distinct candidate Sharpes
     (`crucible/experiments/futures_stats.py:136-141,846-874`;
     `crucible/validation/dsr.py:87-98,127-200`). The primary `dsr` is the one that enters the
     rule. The supplementary `dsr_effective_trials` and the effective count
     (`dsr_effective_trials`, ADR-0104 decision 4) are never read by the verdict and can never
     raise it; the `total_trials` used is the registry/declaration count described in 3.
   - **Buy-and-hold of the root is not required for the level.** The question is whether the
     strategy has an edge over zero, not whether it beats a passive long position. A
     short-capable futures strategy can have a genuine edge and still earn less than a rising
     root; buy-and-hold also needs its own margin, capital and roll/cost definition, which the
     futures run does not currently define. The product already treats
     `no_better_than_buy_and_hold` as a flag, never a blocker
     (`crucible/product/summary.py:270-277,291-305`). A benchmark comparison can be added later as
     a flag or report, not as a level guard in C7f.
   - **The null probe is not required for the level.** The prop verdict needs the probe because
     a pass probability under a firm's rules has no closed-form zero-edge distribution (ADR-0111,
     ADR-0114 decision 3). A futures return series does: zero Sharpe and the deflated expected
     maximum over the family's trials are the null, and the DSR already uses the series' skew and
     kurtosis (`crucible/experiments/futures_stats.py:129-141`). The probe is one example strategy
     at one entry clock and bracket; using it as a futures return benchmark would measure a
     different strategy, not zero skill in general.
   - The document records the comparison and every input in `verdict.compared`: the per-period
     Sharpe and its bootstrap interval and configured confidence, the marked mean daily return,
     net P&L, completed round trips and fills, the number of daily observations and sample years,
     PSR, the primary DSR, `trials_with_sharpe`, the three trial counts
     (`registry_total_trials`, `declared_total_trials`, `total_trials`), the home-wide trial
     count and DSR (or its reason), the contamination check outcome, the zero-edge benchmark
     definition, and the fidelity/execution assumptions.

3. **Trials, the declared family count and its identity.** The primary deflation always uses
   `total_trials`, never `unique_candidate_count` as a replacement and never
   `effective_trials` (ADR-0104 decision 4). The registry still counts distinct candidates as in
   ADR-0103 decision 4 (`crucible/validation/trial_registry.py:381-407`); the declaration is the
   caller's own count for the family.
   - **Where declared.** Not in `FuturesRunConfig`: the declaration is family-wide search
     metadata, not a simulation input of one candidate, and putting it in the config model would
     rename every futures config hash (`docs/COMPATIBILITY.md` §2) and invalidate existing
     vault registrations. It is declared:
     - as an optional `declared_total_trials` field (positive integer, default absent) in the
       **walk-forward file** (`FuturesWalkForwardFile`), used by the OOS verdict; and
     - as an optional argument to **`crucible vault register`** (CLI/MCP/library), stored in the
       `registrations` row and used by `vault evaluate`; a config file stays the registered
       strategy input it is today.
     A value below 1 is refused (the same floor as `total_trials` at
     `crucible/experiments/futures_stats.py:702-707`); absence means "not declared", not 0 and not
     1.
   - **The larger of the two is used; both are reported.** `total_trials` in the statistics'
     `trials` block and in `walkforward.json`'s `trials` block is
     `max(registry_total_trials, declared_total_trials)` when the declaration is present, and
     `registry_total_trials` otherwise; `registry_total_trials` and `declared_total_trials`
     (nullable) are reported beside it, together with the existing `submission_count` and
     `unique_candidate_count`. A declaration below the registry's count does not change
     `total_trials`, the DSR or the level; both counts are reported and the flag
     `declared_trials_below_registry` records that the registry's larger count was used. A
     declaration above the registry's count is used in the primary DSR computation; since the expected maximum is non-decreasing in the
     trial count, the DSR cannot increase and the level cannot rise. If both counts are absent/0
     the statistics cannot be computed (`total_trials < 1` is refused), never silently treated as
     one.
   - **Identity.** The declaration does **not** enter `futures_config_hash`, the `FUT-` run id or
     `candidate_id`: the same strategy on the same data is the same candidate whatever count the
     caller declares (`crucible/experiments/futures_config.py:879-899`). It **does** enter the
     `WFA-` id when present (the walk-forward file model is the identity basis,
     `crucible/experiments/futures_walkforward.py:417-429`; omitted when null so files without a
     declaration keep their existing id) and the `VR-` id when present
     (`crucible/experiments/vault.py:1129-1137`; omitted when null so existing registrations keep
     their identity). It
     **does** enter the sealed artifact id of a vault evaluation: the sealed manifest and result
     bytes record the declaration and the counts/DSR computed from it, so a different declaration
     is a different artifact. The `WFA-` document's bytes and the vault run's manifest bytes are
     therefore different when a declaration is used; a plain `futures run` manifest and its
     `FUT-` id are unchanged.
   - **DSR null.** When the primary DSR is null — fewer than 2 distinct candidate Sharpes
     (`crucible/experiments/futures_stats.py:858-867`), fewer than the minimum observations, or a
     degenerate/refused return series — the `dsr_unavailable` blocker fires. The level can then
     never be `some_evidence`: a non-positive result is `no_edge_detected`, everything else is
     `not_conclusive`. The declared count cannot make a null DSR non-null and cannot raise the
     level.

4. **Trials registered by a walk-forward's own training runs and folds.** They count, once per
   distinct candidate, exactly as ADR-0103 decision 4 says: every training run and OOS test run is
   a sealed futures run registered in the same family
   (`crucible/experiments/futures_walkforward.py:1141-1171,1237-1268`), and `candidate_id`
   excludes window, warm-up, run name, family and the
   statistics section (`crucible/experiments/futures_config.py:879-899`). A candidate trained on
   several folds therefore contributes one `unique_candidate_count` trial, not one per fold; a
   fold's selected OOS run is the same candidate already counted by its training runs; cached
   repeats add nothing. They still count as distinct candidates when they are new to the family,
   so a walk-forward whose candidates the registry has never seen does increase
   `registry_total_trials` by those distinct candidates. The PBO panel runs are the same
   candidates and do not grow the count (ADR-0104 decision 6). The declared count is a separate
   floor: if it is larger it replaces the registry count for the deflation, and if it is smaller
   the registry count wins. What changes in C7f is only that the OOS `trials` block reports the
   registry count, the declared count and the larger count used; how the registry counts is
   unchanged.

5. **The mechanical rule, level by level.** Inputs come only from the carrier in 1; a document
   without a verdict carrier stays null with its reason and never runs this rule. Let
   `sharpe` be `sharpe_per_period.value`, `ci_low`/`ci_high` its bootstrap interval,
   `marked_return` = `mean_daily_return.value`, `net_pnl` = `net_pnl_usd.value` (reported, not
   used for the negative rule), `round_trips` = completed round trips computed by FIFO matching
   over the fills with roll legs excluded (a position carried through a roll is one round trip,
   not two; an open position at the end is not completed), `fills` = `fills.value` (reported,
   not used), `dsr` = the primary `dsr.value`, `home_dsr` = the home-wide DSR over the home's
   distinct futures candidates, `home_trials` = that candidate count, `years = observations /
   252` (the number of daily OOS return observations over
   `ANNUALIZATION_PERIODS_PER_YEAR`, `crucible/experiments/futures_config.py:93`; for a
   walk-forward this counts actual OOS observations, not the untested training gaps, so it is
   conservative), and the contamination outcome described below. Every numeric input is checked
   for finiteness before any comparison: NaN or infinity raises `ConfigurationError` naming the
   field, because a NaN makes every comparison false and must never reach a level. All thresholds
   are existing named constants, moved to `crucible/core/types.py` beside the verdict vocabulary
   (`crucible/product/summary.py` re-exports the same names, no behavior change):
   - `MIN_TRADES = 100`, `VERY_FEW_TRADES = 30` (completed round trips);
   - `MIN_YEARS = 5.0`, `VERY_SHORT_YEARS = 2.0`;
   - `WIDE_SHARPE_INTERVAL = 1.0`;
   - `DSR_CONFIDENT = 0.95`, also the default confidence of the bootstrap interval
     (`crucible/experiments/futures_config.py:420-424`).
   - **`no_edge_detected`.** Base result (the floor) when `marked_return <= 0` or (`sharpe` is not
     null and `sharpe <= 0`). This is the product's own non-positive rule
     (`crucible/product/summary.py:284-290`), applied to the carrier's marked OOS return: the
     daily returns are changes in closing equity over fixed capital
     (`crucible/experiments/futures_stats.py:80-87`), so `mean_daily_return <= 0` is the sign of
     the marked total return. A sealed run's `net_pnl_usd` is `final_balance - capital`
     (`crucible/experiments/futures_artifacts.py:602-608`), which does not mark an open position;
     it is reported in `compared` but is not the negative rule. A flat or unscoreable series
     with a non-positive marked return is a negative result; a series with positive marked return
     but a null Sharpe is not negative and is handled below. `non_positive_result` is recorded in
     `blockers` and the fired guards below are listed too; a blocker never raises this floor.
   - **Blockers** (any one caps a positive result at `not_conclusive`; they are sorted codes and
     each has a fixed human sentence):
     - `dsr_unavailable` — primary `dsr` is null (the reason is the metric's own reason; see 3,
       including fewer than 2 candidate Sharpes);
     - `dsr_low` — `dsr < DSR_CONFIDENT` (0.95);
     - `dsr_low_home_wide` — `home_dsr < DSR_CONFIDENT` (0.95) when `home_trials >
       total_trials` (the carrier's `total_trials`, registry or declared, whichever is larger).
       The home-wide DSR counts the home's distinct futures candidates from registry trials
       only: other families' declarations are not stored in the registry, a known limit. When
       `home_trials > total_trials` and the home-wide DSR cannot be computed (fewer than 2
       candidate Sharpes, frequency mismatch, refused series), report the reason and add the
       flag `home_wide_not_assessed`; never skip it in silence;
     - `no_interval` — `sharpe` or `ci_low` is null (product `summary.py:307-308`);
     - `ci_includes_zero` — `ci_low <= 0.0` (`crucible/product/summary.py:149-157,294`);
     - `very_few_round_trips` — `round_trips < VERY_FEW_TRADES` (30) and `few_round_trips` —
       `VERY_FEW_TRADES <= round_trips < MIN_TRADES` (100). A completed round trip is a
       FIFO-matched entry and exit; roll legs are excluded and a position still open at the end
       is not completed. A position carried through a roll is one round trip, not two;
       `round_trips_unavailable` — the count is null because a sealed run's fills cannot be read
       or counted; a null count is a blocker, never zero in silence;
     - `very_short_sample` — `years < VERY_SHORT_YEARS` (2.0;
       `crucible/product/summary.py:25,191-198`) and `short_sample` —
       `VERY_SHORT_YEARS <= years < MIN_YEARS` (5.0;
       `crucible/product/summary.py:23,199-206`);
     - `commission_only_costs` — `fidelity.cost_detail == "commission_only"` (zeroed spread and
       slippage, OPTIMISTIC;
       `crucible/experiments/futures_config.py:465-467,478-483`; ADR-0100 decision 2);
     - `signal_bar_close_fills` — `execution.fill == "signal_bar_close"` (OPTIMISTIC;
       `crucible/experiments/futures_config.py:343-351`);
     - `interval_confidence_too_low` — the recorded bootstrap confidence
       (`statistics.bootstrap.confidence`) is below 0.95
       (`crucible/experiments/futures_config.py:420-424`; the default is 0.95, so a narrower
       configured interval cannot buy `some_evidence`);
     - `contaminated` — an earlier run of the same `candidate_id` overlaps the carrier's OOS
       dates. "Earlier" is a trial recorded before the carrier started: a registry `seq` cutoff
       captured before it starts. For a walk-forward the cutoff is persisted the first time its
       `WFA-` id starts (additive `carrier_cutoffs` table) and reused on reproduction, an
       `--overwrite` re-run and a crash/resume, so its own training, test and PBO panel runs
       (higher `seq`) are excluded; a different `WFA-` id takes a fresh cutoff, so an earlier
       different walk-forward over the same dates still contaminates. If no persisted cutoff
       exists while runs do, the new cutoff is the current maximum `seq` (conservative). A cached
       or `--overwrite` run created by an earlier carrier keeps its earlier `seq` and counts as
       earlier. A vault evaluation is single-use and cannot be reproduced or resumed, so it
       takes a fresh cutoff before its run and does not persist one. A walk-forward checks the
       candidates its folds selected. A changed parameter is another `candidate_id`, so it avoids
       this blocker (known limit: it is still counted and flagged). An earlier overlapping run
       of another candidate of the same family is the flag `family_seen_oos_dates`, not a
       blocker: a family is a whole mechanism in Fathom ADR-0020, so a family blocker would let
       the first walk-forward lock the period for every later candidate, and the DSR already
       deflates by the family's trials. Rows with no dates or no candidate id cannot be checked
       and add the flag `prior_runs_not_checkable`, never silence.

     There is no `single_instrument` blocker for futures: a futures run is one root (ADR-0099
     decision 1), this ADR's evidence carriers are time folds or a vault evaluation, and the
     product's single-instrument guard is explicitly a product-history rule
     (`crucible/product/summary.py:7-9,183-190`). There is no `null_not_beaten` blocker: a
     permutation null cannot be computed from a daily futures series (reordering returns leaves
     the per-period Sharpe unchanged, and a sealed futures OOS chain has no single signal to
     re-simulate), so the verdict reports the flag `null_not_assessed` (see 6).
   - **`some_evidence`.** Reached only when the base is not `no_edge_detected` and no blocker
     fired (including `dsr_low_home_wide` and `contaminated`): positive marked return and
     positive per-period Sharpe, `ci_low > 0` at confidence >= 0.95, primary `dsr >= 0.95` with
     a non-null DSR, `round_trips >= 100`, `years >= 5.0`, full cost detail and
     next-eligible-bar-open fills. `some_evidence` therefore requires a computable DSR with at
     least 2 distinct candidate Sharpes, an interval that clears zero, and at least five years
     of OOS observations. It is reached by no in-sample run.
   - **`not_conclusive`.** Everything else that is not `no_edge_detected`: either the numbers are
     not negative but at least one blocker fired, or the point result is positive but the
     required evidence is missing (null DSR/interval, short sample, few fills, optimistic
     execution/costs, or a low DSR). The fixed text lists the blockers and never says a strategy
     works, passes or is recommended.
   - **Blockers never raise a level.** `futures_verdict` composes the base level and the blocker
     cap through `VerdictMonotonicity` (`crucible/core/invariants.py:233-274`, invariant I17)
     exactly as `prop_verdict` does (`crucible/prop/verdict.py:444-459`): `no_edge_detected` is
     the floor and stays; `not_conclusive` stays; `some_evidence` can only be lowered to
     `not_conclusive`. The same invariant covers both verdicts; no second monotonicity rule is
     introduced.

6. **Flags.** Flags are reported, never change the level (the same rule as `Flag` in
   `crucible/core/types.py:184-193`). In fixed order:
   - `wide_interval` — `ci_high - ci_low > WIDE_SHARPE_INTERVAL` (1.0) when both bounds exist;
   - `multiple_trials` — `total_trials > 1`;
   - `declared_trials_below_registry` — a declaration was present and the registry's larger
     count was used (the declaration changed nothing);
   - `home_wide_not_assessed` — `home_trials > total_trials` and the home-wide DSR cannot be
     computed; the fixed text includes the reported reason;
   - `null_not_assessed` — the permutation null is not assessed (no futures shuffled-bar
     harness; daily return reordering leaves the per-period Sharpe unchanged);
   - `family_seen_oos_dates` — an earlier overlapping run of another candidate of the same
     family exists;
   - `prior_runs_not_checkable` — prior rows of the family (or of the same candidate) lack
     dates or a candidate id;
   - `resampled_bars` — `fidelity.resampled` is true
     (`crucible/experiments/futures_config.py:529-532`; ADR-0100);
   - `reference_roll_approximation` — `execution.roll_execution == "reference_approximation"`
     (`crucible/experiments/futures_config.py:372-377`); and
   - `unverified_sessions` — `session.allow_unverified_sessions` is true
     (`crucible/experiments/futures_config.py:452-456`).
   The verdict's `compared` block records the fidelity and execution/session values the flags
   and blockers read (`cost_detail`, `fill`, `resampled`, `resolution`, `roll_execution`,
   `allow_unverified_sessions`), plus `home_trials`, `home_dsr` (or its reason), the `seq`
   cutoff and the contamination check outcome (`same_candidate`, `family_candidates`,
   `not_checkable`), so the carrier is self-describing without re-reading the config or the
   registry; the sealed run document also exposes `fidelity` as today.

7. **Schema versions and compatibility.**
   - **`FUTURES_DOCUMENT_SCHEMA_VERSION` moves 1 -> 2**
     (`crucible/experiments/futures_document.py:41`). `verdict_level` is no longer typed as
     `None`: it is a member of `VERDICT_VOCABULARY` or null. A non-null verdict carries
     `verdict_level` (a vocabulary member), `verdict_reason: null`, `vocabulary`, fixed `text`,
     sorted `blockers`, `flags` and `compared`; a null verdict keeps the existing three keys
     (`verdict_level: null`, `verdict_reason`, `vocabulary`) and adds none of the non-null keys.
     The json schema (`futures_document_json_schema`) moves with it. Reason code
     `robustness_not_assessed` stays the one reason; its message and `assessed_by` change
     (see 1), which is recorded as a meaning change in the bump.
   - **`WALKFORWARD_SCHEMA_VERSION` moves 1 -> 2**
     (`crucible/experiments/futures_walkforward.py:105`): the top-level `verdict` can now be a
     level with blockers/flags/compared; `trials` gains `registry_total_trials` and
     `declared_total_trials` (with `total_trials` remaining the number used for deflation),
     `oos` and each fold's `oos` gain `round_trips`, and the schema records the
     execution/fidelity fields the flags need. Adding `declared_total_trials` to the
     walk-forward file model changes the file schema; a file without it behaves as today.
   - **A sealed vault evaluation** keeps the run manifest's `schema_version` at 1: its additions
     (an `evaluation` block with provenance, trial counts, contamination cutoff and verdict, and
     the statistics trial counts) are new keys under `docs/COMPATIBILITY.md` §3. Its run's
     `document` is the futures-run document at version 2 and exposes the same `evaluation` block
     and verdict. `vault.duckdb` gains a nullable `declared_total_trials` column by additive
     migration (`ALTER TABLE ... ADD COLUMN`; no update/delete added); `VaultRegistrationDocument`
     gains the nullable field. `VR-` identity includes the declaration only when present (3), so
     existing registrations without one keep their id.
   - **Plain futures artifacts keep their ids and seals.** No field is added to
     `FuturesRunConfig`, no metric is added to `metrics.json`, so `futures_config_hash`, `FUT-`
     ids, `futures_run.SCHEMA_VERSION` (1), manifests and `ART-` ids stay unchanged. The document
     emitted for a plain run moves to `schema_version: 2` with the null verdict, the new plain-run
     reason message (`assessed_by: []`) and the descriptive `round_trips` metric derived when the
     document is written from the sealed `fills.parquet`: existing sealed runs report it too, and
     a run whose fills cannot be read reports a null metric with its reason (never zero). Its
     verdict is still null with a reason.
   - **`BATCH_SCHEMA_VERSION`, `COMPARE_SCHEMA_VERSION` and `TRIALS_SCHEMA_VERSION` stay 1.** Their
     null verdict serialization is the existing three-key block and remains byte-identical; they
     are not verdict carriers. `docs/SCHEMAS.md` and `docs/COMPATIBILITY.md` are updated in the
     implementing commit.
   - **Golden fixtures.** No existing golden fixture moves: `momentum_example_hashes.json` and
     `sma_cross_spec_golden.json` are equity/product runs and `prop_evaluation_golden.json` is a
     prop evaluation; none is a futures run, walk-forward, batch, trials report or vault
     evaluation, and none of those formats is pinned in `tests/golden/fixtures/`. If a futures
     verdict golden fixture is added for this change, it is a new fixture with its production
     command in the fixtures README, not a re-pin of an existing one. Existing futures
     integration tests that assert the old null verdict or `schema_version: 1` on a carrier
     (`tests/integration/test_futures_fathom_contract.py:48-55,230` for a plain run's version
     and message; `tests/unit/test_futures_document.py` for the document keys and metric units;
     `tests/integration/test_futures_run_artifact.py` for the sealed files;
     `tests/integration/test_futures_walkforward.py:302,641-647,848`) are updated in the
     same commit where their behavior changes.

8. **Tests to write with the implementation.** The pure verdict gets unit tests; the carriers get
   integration tests. The acceptance list from the work order is included explicitly.
   - **Each level.** `some_evidence` with every guard passing and no blocker; `not_conclusive`
     for each blocker alone and for missing interval/DSR; `no_edge_detected` for non-positive
     per-period Sharpe and for a non-positive marked mean daily return
     (`mean_daily_return <= 0`, the same negative rule as decision 5), including a non-positive
     result that also has blockers (the floor stays `no_edge_detected`). A test asserts the text
     of every level avoids claiming a strategy works, passes or is recommended.
   - **Round trips.** Hand-worked fills for long, short, partial exit, reversal through zero, a
     roll while holding (one round trip, not two) and a position still open at the end (not
     completed); `very_few_round_trips` below 30, `few_round_trips` at 30..99 and 100 passing.
     Roll legs alone never count.
   - **The null case.** A null primary DSR (fewer than 2 distinct candidate Sharpes) with all
     other numbers positive gives `not_conclusive` with `dsr_unavailable`, never `some_evidence`;
     with non-positive numbers it gives `no_edge_detected`; a declared count cannot change
     either into a positive level. Null/absent statistics also never yield a positive level.
   - **Blocker monotonicity.** For every blocker code (including `dsr_low_home_wide`,
     `contaminated`, `few_round_trips`, `very_few_round_trips`), adding it to every level never
     raises the rank (`verdict_rank`); a property or subset test drives the blocker set, and a
     fabricated inversion passes through `VerdictMonotonicity` and raises `InvariantViolation`
     (I17).
   - **Home-wide deflation.** `dsr_low_home_wide` fires when `home_trials > total_trials` and
     the home-wide DSR is below 0.95; it does not fire when `home_trials <= total_trials` or
     when the home-wide DSR is >= 0.95; when a required home-wide DSR is null, the reason is
     reported and the flag `home_wide_not_assessed` is present, never silent. Other families'
     declarations are not counted (known limit).
   - **Selection on the OOS dates.** An earlier same-`candidate_id` overlapping trial gives
     blocker `contaminated`; an earlier overlapping trial of another candidate of the same
     family gives flag `family_seen_oos_dates` (not a blocker); no overlap or touching half-open
     windows gives neither; rows with no dates or no candidate id give flag
     `prior_runs_not_checkable`; the carrier's own training, test and PBO panel rows (after the
     `seq` cutoff) are excluded; cached or `--overwrite` rows of an earlier carrier (seq at or
     before the cutoff) count as earlier; a walk-forward checks only the candidates its folds
     selected; a changed parameter is another candidate (no blocker, still flagged and counted).
     Pure-verdict tests cover each outcome; registry tests cover the queries below.
   - **Declared count.** A declared count above the registry's uses the declaration in
     `total_trials`, reports both, and never raises the level (including an end-to-end test where
     the larger count lowers the DSR); a declared count below the registry's changes nothing:
     same `total_trials`, same DSR, same level, both counts reported; a declared count equal to
     the registry's changes nothing. Absence is reported as null, never as 0 or 1, and a
     declaration below 1 is refused.
   - **Identity.** The declaration does not change `futures_config_hash`, the `FUT-` id or
     `candidate_id`; it changes `WFA-` and `VR-` ids only when present; a vault evaluation with
     a declaration produces a different artifact id because its sealed bytes record the count and
     verdict.
   - **Which documents carry it.** A plain `futures run` and `artifact show` on it stay null with
     `robustness_not_assessed` and never positive; `batch.json` and `trials.json` stay null;
     a walk-forward's verdict is computed from `oos` alone (a test changes the training audit or
     checks independence and leaves the verdict unchanged); a vault evaluation gets a level only
     through an authorized, evaluated registration (an unattached/plain run of the same config
     stays null).
   - **Walk-forward trial counting.** A multi-fold walk-forward with K distinct candidates has
     `registry_total_trials` reflecting those K once, not K times per fold; cached replays and
     PBO panel runs do not grow it; the declared count chooses the larger for the OOS deflation.
   - **Schema and compatibility.** `futures_document_json_schema` accepts a level or null and the
     new verdict keys; plain null documents have the three-key verdict and `schema_version: 2`;
     `walkforward.json` has `schema_version: 2` and the new trial counts; batch/trials/compare
     documents keep their version and bytes; an old vault database migrates additively and an
     old registration without a declaration keeps its `VR-` id.
   - **Flags.** Each flag is reported but never changes the level; tests flip each flag-only
     input (including `home_wide_not_assessed`, `null_not_assessed`,
     `family_seen_oos_dates`, `prior_runs_not_checkable`, `resampled_bars`) and assert the level
     is unchanged.
   - **Registry queries.** Home-wide futures candidates return one representative Sharpe per
     distinct futures candidate across families; the earlier-overlap query respects the cutoff,
     half-open overlap, family/other-candidate distinction and uncheckable rows; an old registry
     file opens after the additive schema.
   - **Non-finite inputs.** NaN and both infinities are refused with `ConfigurationError` naming
     every numeric field.
   - **Reproduction and cutoff.** A persisted `WFA-` cutoff reproduces identical verdict bytes on
     a rerun, a crash/resume gives the same verdict as an uninterrupted run, and a second,
     different walk-forward over the same dates is contaminated. A vault evaluation takes a fresh
     cutoff and persists none.
   - **Round trips from sealed fills.** The document derives `round_trips` from the sealed
     `fills.parquet`, reports null with a reason when the fills are unreadable, and `metrics.json`
     is unchanged; the verdict treats null as `round_trips_unavailable`.
   - **Vault declared count.** `declared_total_trials` is an optional positive registration
     argument that enters the `VR-` id only when present, migrates additively, and drives the
     evaluation's sealed verdict and document.
   - The lookahead harness needs no new strategy or accessor: the verdict reads sealed artifacts
     and config fields, not market data; the existing lookahead suite stays green.

## Alternatives considered

- **Use the prop verdict for futures runs.** Rejected: it compares a pass probability against a
  null probe for one firm's rules and would select for that firm (ADR-0020, ADR-0114).
- **Carry the verdict on every futures run.** Rejected: an in-sample run is one path chosen with
  its own training data; the work order and ADR-0020 allow only the walk-forward's concatenated
  OOS chain or an authorized vault evaluation. A plain run stays null with a reason.
- **Use the DSR(effective_trials) reading.** Rejected: ADR-0104 makes `total_trials` the primary,
  conservative reading and explicitly never lets the effective estimate feed a verdict.
- **Treat a null DSR as "no deflation" or as 1 trial.** Rejected: a null DSR means the variance
  needed to deflate is unknown; the verdict must not pretend a count of 1 or a positive level.
  The declaration never supplies a missing Sharpe dispersion; the `dsr_unavailable` blocker
  remains.
- **Let the caller's declared count be the only count.** Rejected: the registry's count is at
  least as large when the caller under-declares; taking the larger keeps the exercise honest
  (ADR-0020 decision 3).
- **Put the declaration in `FuturesRunConfig`.** Rejected: it is family search metadata, not a
  simulation input; a config model change renames every futures config and invalidates existing
  vault registration hashes (`docs/COMPATIBILITY.md` §2). The walk-forward file and vault
  registration already hold caller-side identity for the carriers.
- **Use a shorter sample threshold for the vault only, or make the vault only a veto gate.**
  Rejected: `MIN_YEARS = 5.0` applies to both carriers; a two-year protected sample can sit
  inside one market regime, and the vault's role is to confirm or veto a walk-forward, not to
  replace it as the positive-evidence carrier.
- **Skip the home-wide DSR silently, make it a flag only, or omit it.** Rejected: trying one
  mechanism family after another is also a search, so `dsr_low_home_wide` is a blocker; when
  the home-wide DSR cannot be computed, the reason is reported and `home_wide_not_assessed` is
  added, never skipped in silence. The known limit is that other families' declared counts are
  not stored in the registry, so the home-wide count is registry trials only.
- **Make the permutation null a blocker (`null_not_beaten`), or omit it.** Rejected: a
  permutation null cannot be computed from a daily futures series (reordering daily returns
  leaves per-period Sharpe unchanged, and a sealed futures OOS chain has no single signal to
  re-simulate); `null_not_assessed` is a flag so the gap is visible and `some_evidence` remains
  reachable on the analytic zero-edge tests.
- **Block on the whole family for overlapping earlier runs, or only flag the same candidate, or
  omit the check.** Rejected: Fathom's family is now a whole mechanism (Fathom ADR-0020), so a
  family blocker would let the first walk-forward lock the period for every later candidate,
  while the DSR already deflates by the family's trials; the owner chose blocker `contaminated`
  for an earlier same-`candidate_id` overlapping run and flag `family_seen_oos_dates` for another
  candidate of the same family, with `prior_runs_not_checkable` when rows cannot be checked. A
  changed parameter is another candidate: a known limit, still counted and flagged.
- **Keep `fills` as the activity count (100/30) or use the `200/60` fills fallback.** Rejected:
  `fills` counts roll legs; the owner chose completed round trips (FIFO over fills, roll legs
  excluded, position carried through a roll is one round trip), with thresholds 100 and 30.
- **Add a `single_instrument` blocker for futures.** Rejected: a futures run is one root by
  construction (ADR-0099 decision 1) and the carriers are OOS time folds or a vault evaluation;
  the owner chose no `single_instrument` blocker.
- **Require a buy-and-hold benchmark and/or the null probe for `some_evidence`.** Rejected: both
  answer different questions (relative return to a passive long; pass probability under a firm's
  rules) and neither is a zero-edge distribution for an arbitrary futures strategy. A benchmark
  can become a flag later; a flag never changes the level.
- **Block on every recorded approximation or on coarse resolution.** Rejected: every run records
  marking approximations, so it would block all verdicts; the explicit optimism labels are
  `commission_only` and `signal_bar_close`, and the remaining assumptions are reported in
  `approximations` and as flags.
- **Import the product's thresholds directly.** Rejected by the layering contract: `product` is
  above `experiments` (`pyproject.toml:141-163`). The constants move down beside the verdict
  vocabulary and product re-exports them, as ADR-0114 did for the vocabulary.

## Consequences

- Fathom can read one verdict block on a walk-forward or an authorized vault evaluation, with the
  level, the blockers and flags, the zero-edge comparison and the trial counts; it still never
  derives a verdict itself.
- A futures `some_evidence` is reachable only with a non-null DSR built from at least two distinct
  candidate Sharpes, an interval above zero at 95 % confidence, DSR at least 0.95, at least 100
  completed round trips (roll legs excluded), at least 5 OOS years, full costs,
  next-eligible-bar-open fills, a home-wide DSR that is not below 0.95 when the home has more
  futures candidates, and no earlier same-`candidate_id` overlapping run. Single in-sample runs
  and the prop path's firm-rule question remain separate.
- `MIN_YEARS = 5.0` applies to both carriers: a vault evaluation cannot reach `some_evidence`
  before 2030 because its protected period starts on 2025-01-01 (ADR-0105 decision 1). It can
  confirm or veto a walk-forward, not replace it as the positive-evidence carrier.
- Known limits: the home-wide deflation counts registry trials only (other families' declared
  counts are not stored); a changed parameter is another candidate (it avoids `contaminated` but
  is still counted and flagged); prior rows with no dates or candidate id cannot be checked
  (`prior_runs_not_checkable`); and the permutation null is not assessed
  (`null_not_assessed`).
- `walkforward.json` and the futures-run document move to `schema_version` 2; Fathom must accept
  version 2 before relying on the level (PRD R5.6.3). A plain run stays null with a reason and is
  not negative evidence.
- The declaration is caller-side metadata: `WFA-` and `VR-` identities include it when present,
  `FUT-`/config/candidate ids do not, and a vault evaluation's sealed artifact bytes change with
  it. Existing futures config hashes and plain run ids stay stable.
- `round_trips` is derived from the sealed `fills.parquet` when the futures document (version 2)
  and the carriers are written, never stored in `metrics.json`: plain run manifests, seals,
  `ART-` ids and config hashes stay unchanged, and existing sealed runs report the metric too. A
  null count is reported with a reason and blocks a positive level (`round_trips_unavailable`).
- No existing golden fixture moves. The cost of a future verdict is a new pure module, the
  additive schema/registration fields, the round-trip counting and registry queries, and the
  tests in 8; no market data, backtest or vault is touched by this design.
- Non-finite numeric inputs are refused naming the field, and a walk-forward's contamination
  cutoff is persisted per `WFA-` id so reproduction and crash/resume keep the same verdict; a
  different walk-forward over the same dates still contaminates. A vault evaluation does not
  persist a cutoff (one evaluation, no reproduction with the same `VR-`).

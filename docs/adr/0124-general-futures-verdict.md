# ADR-0124: A general futures verdict on out-of-sample evidence, deflated by the whole family

- **Status**: proposed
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

Three points from the review remain open rather than being decided here: the vault's protected
period starts on 2025-01-01 (ADR-0105 decision 1), so a vault evaluation holds about two years
today and cannot reach the five-year threshold before 2030; the product's `dsr_low_home_wide`
and `null_not_beaten` guards are not in the rule yet; and out-of-sample membership is not
structural when the caller chose the candidate by running `futures run` over dates the test
folds later cover. They are listed under For the owner with options, proposals and effects.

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
   - **The vault's horizon limit (a fact of the current rule).** The protected period covers
     Globex trade dates from 2025-01-01
     (`docs/adr/0105-futures-holdout-vault.md:38-42`; the first protected session is computed
     from the declaration at `crucible/data/vault.py:322-347`). On 2027-01-01 a vault evaluation
     therefore holds about two years of trade dates, and it cannot reach `MIN_YEARS = 5.0`
     before 2030. Under the rule as written, a vault evaluation can confirm a non-positive
     walk-forward result or veto a positive one, but it cannot produce `some_evidence` or
     replace the walk-forward as the positive-evidence carrier; the owner's options are in For
     the owner.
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
     net P&L, fills, the number of daily observations and sample years, PSR, the primary DSR,
     `trials_with_sharpe`, the three
     trial counts (`registry_total_trials`, `declared_total_trials`, `total_trials`), the
     zero-edge benchmark definition, and the fidelity/execution assumptions.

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
   used for the negative rule), `fills` = `fills.value`, `dsr` = the primary `dsr.value`,
   `years = observations / 252` (the number of daily OOS return observations over
   `ANNUALIZATION_PERIODS_PER_YEAR`, `crucible/experiments/futures_config.py:93`; for a
   walk-forward this counts actual OOS observations, not the untested training gaps, so it is
   conservative). All thresholds are existing named constants and are cited with their current
   location:
   - `MIN_TRADES = 100`, `VERY_FEW_TRADES = 30` (`crucible/product/summary.py:20-22`);
   - `MIN_YEARS = 5.0`, `VERY_SHORT_YEARS = 2.0` (`crucible/product/summary.py:23-25`);
   - `WIDE_SHARPE_INTERVAL = 1.0` (`crucible/product/summary.py:26`);
   - `DSR_CONFIDENT = 0.95` (`crucible/product/summary.py:28`), also the default confidence of
     the bootstrap interval (`crucible/experiments/futures_config.py:420-424`).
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
     - `dsr_low` — `dsr < DSR_CONFIDENT` (0.95; `crucible/product/summary.py:28,216-224,300`);
     - `no_interval` — `sharpe` or `ci_low` is null (product `summary.py:307-308`);
     - `ci_includes_zero` — `ci_low <= 0.0` (`crucible/product/summary.py:149-157,294`);
     - `very_few_fills` — `fills < VERY_FEW_TRADES` (30;
       `crucible/product/summary.py:22,167-174`) and `few_fills` —
       `VERY_FEW_TRADES <= fills < MIN_TRADES` (100;
       `crucible/product/summary.py:20,175-182`). The futures document has
       `fills` (`crucible/experiments/futures_artifacts.py:580-615`), not completed trades; the
       fills unit is declared in `compared` and its question is in "For the owner";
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
       configured interval cannot buy `some_evidence`).

     There is no `single_instrument` blocker for futures: a futures run is one root (ADR-0099
     decision 1), this ADR's evidence carriers are time folds or a vault evaluation, and the
     product's single-instrument guard is explicitly a product-history rule
     (`crucible/product/summary.py:7-9,183-190`). There is no `contaminated` blocker in the rule
     as written: the futures registry records futures runs with `mode = "futures"` (not
     `optimization`, `crucible/experiments/futures_run.py:131,885-895`) and no futures
     contamination check exists. The fold geometry is causal, but out-of-sample membership is
     **not** structural when the caller chose the candidate by running `futures run` over dates
     the test folds later cover; the registry check is proposed under For the owner, not settled
     here. The product's `dsr_low_home_wide` (`crucible/product/summary.py:225-239,301`) and
     `null_not_beaten` (`crucible/product/summary.py:240-250,302`) are not in the rule as
     written; options, proposals and effects are under For the owner.
   - **`some_evidence`.** Reached only when the base is not `no_edge_detected` and no blocker
     fired: positive marked return and positive per-period Sharpe, `ci_low > 0` at confidence >= 0.95,
     primary `dsr >= 0.95` with a non-null DSR, `fills >= 100`, `years >= 5.0`, full cost detail
     and next-eligible-bar-open fills. `some_evidence` therefore requires a computable DSR with
     at least 2 distinct candidate Sharpes, an interval that clears zero, and at least five years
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
   - `wide_interval` — `ci_high - ci_low > WIDE_SHARPE_INTERVAL` (1.0;
     `crucible/product/summary.py:26,158-166`) when both bounds exist;
   - `multiple_trials` — `total_trials > 1` (`crucible/product/summary.py:207-215`);
   - `declared_trials_below_registry` — a declaration was present and the registry's larger count
     was used (the declaration changed nothing);
   - `resampled_bars` — `fidelity.resampled` is true
     (`crucible/experiments/futures_config.py:529-532`; ADR-0100);
   - `reference_roll_approximation` — `execution.roll_execution == "reference_approximation"`
     (`crucible/experiments/futures_config.py:372-377`); and
   - `unverified_sessions` — `session.allow_unverified_sessions` is true
     (`crucible/experiments/futures_config.py:452-456`).
   The verdict's `compared` block records the fidelity and execution/session values the flags
   and blockers read (`cost_detail`, `fill`, `resampled`, `resolution`, `roll_execution`,
   `allow_unverified_sessions`), so the carrier is self-describing without re-reading the config;
   the sealed run document also exposes `fidelity` as today.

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
     `declared_total_trials` (with `total_trials` remaining the number used for deflation), and
     the schema records the execution/fidelity fields the flags need. Adding `declared_total_trials`
     to the walk-forward file model changes the file schema; a file without it behaves as today.
   - **A sealed vault evaluation** keeps the run manifest's `schema_version` at 1: its additions
     (evaluation provenance, trial counts, verdict block) are new keys under
     `docs/COMPATIBILITY.md` §3. Its run's `document` is the futures-run document at version 2.
     `vault.duckdb` gains a nullable `declared_total_trials` column by additive migration
     (`ALTER TABLE ... ADD COLUMN`; no update/delete added); `VaultRegistrationDocument` gains
     the nullable field. `VR-` identity includes the declaration only when present (3), so
     existing registrations without one keep their id.
   - **Plain futures artifacts keep their ids and manifests.** No field is added to
     `FuturesRunConfig`, so `futures_config_hash`, `FUT-` ids, `futures_run.SCHEMA_VERSION` and
     plain run manifests stay unchanged; only the document emitted for them moves to
     `schema_version: 2` with the same null verdict and updated reason message. A plain
     `futures run` therefore still reproduces its numbers and artifact id, and its verdict is
     still null with a reason.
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
     and message, `tests/integration/test_futures_walkforward.py:302,641-647,848`) are updated in
     the same commit where their behavior changes.

8. **Tests to write with the implementation.** The pure verdict gets unit tests; the carriers get
   integration tests. The acceptance list from the work order is included explicitly.
   - **Each level.** `some_evidence` with every guard passing and no blocker; `not_conclusive`
     for each blocker alone and for missing interval/DSR; `no_edge_detected` for non-positive
     per-period Sharpe and for a non-positive marked mean daily return
     (`mean_daily_return <= 0`, the same negative rule as decision 5), including a non-positive
     result that also has
     blockers (the floor stays `no_edge_detected`). A test asserts the text of every level
     avoids claiming a strategy works, passes or is recommended.
   - **The null case.** A null primary DSR (fewer than 2 distinct candidate Sharpes) with all
     other numbers positive gives `not_conclusive` with `dsr_unavailable`, never `some_evidence`;
     with non-positive numbers it gives `no_edge_detected`; a declared count cannot change
     either into a positive level. Null/absent statistics also never yield a positive level.
   - **Blocker monotonicity.** For every blocker code, adding it to every level never raises the
     rank (`verdict_rank`); a property or subset test drives the blocker set, and a fabricated
     inversion passes through `VerdictMonotonicity` and raises `InvariantViolation` (I17).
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
   - **Flags.** Each flag is reported but never changes the level; a test flips a flag-only input
     (for example `resampled_bars`) and asserts the level is unchanged.
   - The lookahead harness needs no new strategy or accessor: the verdict reads sealed artifacts
     and config fields, not market data; the existing lookahead suite stays green.

## For the owner

These points are open; none is settled by this ADR. Where a proposal carries a number, the
number is a proposal only. The rule in Decision 5 states the existing-constant version until the
owner chooses. The two original items (5 and 6) are kept.

- **1. Vault horizon (`MIN_YEARS = 5.0`).** The protected period starts on 2025-01-01
  (`docs/adr/0105-futures-holdout-vault.md:38-42`), so a vault evaluation holds about 2 years
  today and cannot reach 5 OOS years before 2030. Options: (a) keep 5.0 for both carriers (the
  proposal): the limit is stated in Decision 1 and Consequences, and the vault level confirms
  or vetoes a walk-forward rather than replacing it; effect: a vault evaluation can only give
  `not_conclusive` or `no_edge_detected` today, and the walk-forward remains the positive
  carrier; (b) use a shorter existing threshold for the vault only, such as
  `VERY_SHORT_YEARS = 2.0` (`crucible/product/summary.py:25`) or the prop
  `MIN_START_YEARS = 2.0` (`crucible/prop/verdict.py:76`): effect: a vault evaluation can reach
  `some_evidence` today, but on a two-year sample that may sit in one market regime and below
  the product's five-year standard; (c) make the vault a veto/corroboration gate that never
  produces `some_evidence` itself: effect: the vault never replaces the walk-forward even after
  2030. The proposal is (a); `MIN_YEARS = 5.0` remains the rule in Decision 5 until the owner
  chooses.
- **2. Home-wide deflation (`dsr_low_home_wide`).** The product computes a home-wide DSR over
  every trial in the registry (`crucible/product/backtest.py:509-520`) and makes
  `dsr_low_home_wide` a blocker (`crucible/product/summary.py:225-239,301`). What the registry
  already offers: `total_trial_count()` counts distinct experiments across all families
  (`crucible/validation/trial_registry.py:489-495`), `all_trial_sharpes()` gives one Sharpe per
  experiment across all families (`497-506`), `trial_periods()` and `frequency_mismatch()`
  expose the incompatible-frequency rule (`471-487`, `180-194`), and per family
  `total_trials()` / `candidate_sharpes()` exist (`400-407`, `446-457`). What would have to be
  built: a futures-scoped home query over distinct futures candidates across all families (with
  a representative Sharpe per candidate, not per experiment); the registry has no path/kind
  column, so either filter on futures modes (`futures`/`pbo_panel`, excluding
  `prop_stress_parameter` rows whose Sharpe is null) plus `period_ns == 1 day`, or add an
  additive `kind` column. Declarations of other families are not stored in the registry, so
  either those declarations need persistent home storage or the home blocker counts registry
  trials only. Trying one mechanism family after another is also a search. Options: (a) blocker
  `dsr_low_home_wide` (the proposal): compute the home-wide DSR on the carrier's returns with
  the home futures candidate Sharpes and home count, and fire when home count > the carrier's
  `total_trials` and the home-wide DSR < 0.95; when the home-wide DSR cannot be computed
  (frequency mismatch or fewer than two Sharpes), report the reason and skip the blocker as the
  product does; effect: trying another mechanism family in the same home caps `some_evidence`
  at `not_conclusive`; (b) flag only: visible but never caps; (c) omit: no home-wide
  correction. Proposal (a); not settled.
- **3. Permutation null (`null_not_beaten`).** The product re-runs the strategy on
  shuffled-bar-returns data and compares Sharpe (`crucible/product/nulltest.py:1-10,58-112`),
  and makes `null_not_beaten` a blocker (`crucible/product/summary.py:240-250,302`). It cannot
  be computed from a futures daily series: per-period Sharpe is mean/std and does not change
  when the daily returns are reordered (`crucible/core/stats.py:48-57`), while the product's
  test shuffles bars and re-simulates the strategy; a sealed futures OOS chain has no single
  signal to re-run (per-fold candidates; `docs/SCHEMAS.md:1178-1187` has only daily aggregates,
  no fill rows or bars). A true futures permutation test would need a new harness that
  re-simulates shuffled minute bars (and decides whether selection is re-run) for each
  permutation. Options: (a) flag `null_not_assessed` (the proposal): reported, never changes
  the level; effect: a visible difference from the product while `some_evidence` remains
  reachable on the analytic zero-edge tests; (b) blocker `null_not_assessed` (eventually
  `null_not_beaten` if computed): effect: no futures `some_evidence` until the shuffled-bar
  harness exists (`not_conclusive` at best); (c) omit: no marker; effect: drops the guard
  silently. Proposal (a); not settled.
- **4. Selection on the same dates (`contaminated`).** Decision 5 no longer claims that
  out-of-sample membership is structural. The registry stores `family`, `experiment_id`,
  `candidate_id`, `mode`, `start_ns`, `end_ns` and `seq` on `trials`
  (`crucible/validation/trial_registry.py:101-127`), and `run_futures` records the run's first
  and last bar timestamps (`crucible/experiments/futures_run.py:831,885-895`). It already has a
  half-open overlap query, but only for `mode = 'optimization'` and without candidate or `seq`
  filters (`crucible/validation/trial_registry.py:531-547`). The walk-forward records its
  training submissions with `batch_id = wf_id`
  (`crucible/experiments/futures_walkforward.py:1145-1170`) but its OOS test runs only as
  trials, not submissions (`1237-1268`), and its later training windows overlap earlier folds'
  test dates by design. What would have to be built: a registry query for trials where
  `(candidate_id = ? OR family = ?)`, `start_ns < oos_end AND end_ns > oos_start`, and recorded
  before the carrier started (a `seq` cutoff captured before the walk-forward or vault run, or
  an additive `context_id`/`batch_id` on trial rows), so the walk-forward's own training and
  test runs are excluded; old rows without `start_ns`/`end_ns` or `candidate_id` cannot be
  checked (a null candidate falls back to the family). Options: (a) blocker `contaminated` (the
  proposal): any prior run of the same candidate or family overlapping the OOS dates caps a
  positive result at `not_conclusive` (the `no_edge_detected` floor stays); effect: selection
  on the test dates cannot reach `some_evidence`, and the check needs the new query or context
  column; (b) flag only: reported without capping; (c) omit: leaves the gap. Proposal (a); not
  settled.
- **5. Activity count (`fills` vs completed round trips).** The rule as written uses `fills`
  (`crucible/experiments/futures_artifacts.py:580-615`) and borrows `MIN_TRADES = 100` /
  `VERY_FEW_TRADES = 30` (`crucible/product/summary.py:20-22`), but `fills` counts every
  execution including `roll_close`/`roll_open` legs
  (`crucible/experiments/futures_artifacts.py:119-131`). Main proposal: count **completed round
  trips** excluding roll legs, and apply the same 100/30 thresholds to that count. What has to
  be added: `fills.parquet` has `kind`, `quantity`, `price`, `contract`, `fill_time` and
  `position_after` (`119-131`, `268-305`), so a run can count closed lots with the FIFO rule of
  `crucible/analytics/trades.py:37-106` adapted to the futures fill columns; add a descriptive
  `round_trips` metric to `metrics.json` and the futures-run document
  (`crucible/experiments/futures_artifacts.py:580-615` is where `fills` is built), and add
  `oos.round_trips` and `folds[].oos.round_trips` to `walkforward.json`
  (`crucible/experiments/futures_walkforward.py:897-922,1336-1369`), summing each selected test
  run's round trips from its fills (0 for a flat fold; the terminal exit cost is not a fill and
  is not counted). `oos_daily.parquet` stays unchanged: it carries daily aggregates only
  (`docs/SCHEMAS.md:1178-1187`). Fallback if no new metric is
  added: treat two fills per completed round trip and use `2 x MIN_TRADES = 200` fills and
  `2 x VERY_FEW_TRADES = 60` fills (proposal only, not settled; roll legs still count). Effects:
  main gives fewer `some_evidence` from roll-churned results and needs the new metric; fallback
  needs no document change but is stricter than the current 100/30 fills and still lets roll
  legs satisfy it; the literal current 100/30 fills stands if neither is chosen. Not settled.
- **6. No `single_instrument` blocker for futures.** The product makes `some_evidence`
  unreachable on one instrument (`crucible/product/summary.py:7-9,183-190,297`); this ADR
  deliberately does not import that guard because a futures run is one root by construction
  (ADR-0099 decision 1) and the carriers are OOS time folds/vault evaluation. If the owner wants
  a multi-root confirmation before `some_evidence`, the guard would be added as a blocker and
  effect would be that no single-root futures run can ever reach `some_evidence` until a
  multi-root evidence format exists. That is a policy choice for the owner, not settled by this
  ADR.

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
  fills (or 100 completed round trips if the For-the-owner activity proposal is adopted), at
  least 5 OOS years, full costs and next-eligible-bar-open fills. Single in-sample runs and the
  prop path's firm-rule question remain separate.
- Under the proposed `MIN_YEARS = 5.0`, a vault evaluation cannot reach `some_evidence` before
  2030: its protected period starts on 2025-01-01 (ADR-0105 decision 1). It can confirm or veto
  a walk-forward, not replace it as the positive-evidence carrier; For the owner item 1 lists
  the alternatives.
- `walkforward.json` and the futures-run document move to `schema_version` 2; Fathom must accept
  version 2 before relying on the level (PRD R5.6.3). A plain run stays null with a reason and is
  not negative evidence.
- The declaration is caller-side metadata: `WFA-` and `VR-` identities include it when present,
  `FUT-`/config/candidate ids do not, and a vault evaluation's sealed artifact bytes change with
  it. Existing futures config hashes and plain run ids stay stable.
- No existing golden fixture moves. The cost of a future verdict is a new pure module, the
  additive schema/registration fields, and the tests in 8; no market data, backtest or vault is
  touched by this design.
- The ADR remains `proposed` while the six For-the-owner items are open; until the owner
  decides them, the rule as written has no home-wide DSR guard, no permutation-null guard and no
  prior-selection check, and its activity count is `fills`.

# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project follows
[Semantic Versioning](https://semver.org/); while the version is below 1.0, a minor release may
change configuration fields, artifact schemas or results (see `docs/COMPATIBILITY.md` for how each
kind of change is recorded).

## Unreleased

### Fixed: ADR-0122 review follow-up after ADR-0125/0126 (merged with PR #66)
- **Merged `origin/main` (e8c281f).** ADR-0123 shared preparation, ADR-0125 trade-date rule-days and
  ADR-0126 close order/payouts/threshold fixes, and ADR-0128 verdict windows are in the branch;
  CHANGELOG entries from both sides are kept.
- **Harness updated for the new rules (ADR-0125/0126).** New synthetic scenarios (`adr_scenarios`)
  derive and assert the two-segment holiday rule-day, inactivity before a fill and the gap-7 safe
  case, calendar `time_limit` at `start + C - 1`, forfeit before same-close pass/payout and the
  post-forfeit threshold test, payout-group shared cycle, first-payout anchor at the first trade,
  `reject` keeping the position, `promote_phase` at the exact cap (below/exact/above),
  post-payout threshold failure with the payout counted, hard-over-soft close breach, ladders read
  after payout, one withdrawal in the gap test, and intraday trailing HWM at a flat-gap exit fill.
  The 380 hard-failure rules now have breach and safe scenarios that hit their own threshold one
  tick either side; the 180 drawdown rows shadowed by a smaller daily loss use multi-day paths that
  keep every earlier day below the daily limit so it resets (all 760 scenarios asserted).
- **The gap double subtraction is closed.** Removed the old workaround and expectation from
  `pass_and_payouts`/`_first_payout_lock_scenario` (the payout-day threshold sizing now uses the
  payout day's start balance per ADR-0126), and added a mutant that subtracts the withdrawal twice
  in `_gap_breach`, caught by the held-position synthetic scenario.
- **Coverage and mutations.** 378 shipped behavioral variants: 330 covered, 48 allowlisted in
  three written groups (compliance metadata 26, reset fees 16, payout day gates no stricter than
  consistency 6), 0 uncovered; the seven `fee when=at_pass` variants are now covered because
  ADR-0126 charges them when the evaluation phases pass. 48 single-behaviour engine mutants (the 36
  previous, with the time-limit strictness mutant replaced by one day late, plus 12 new: rule-day
  split at a holiday halt, inactivity after fill, pass/payout before forfeit, payout group not
  reset, first payout from phase start, reject closing the position, promote only above the cap,
  no threshold test after payout, soft close breach over hard, ladders before payout and the gap
  double withdrawal) are all caught.
- **Selection seam.** Numeric/Decimal fields may be declared as `(kind, field, "*")`; `resolve_engine`
  honours `"*"` only for numeric/Decimal annotations and refuses it for enum/string/boolean/
  structured fields, while undeclared fields are still refused. Rule variants are cached per
  ruleset. The stderr line prints only when the native module is installed or the choice is not
  `auto`, and never in a pool worker; `last_resolution` is unchanged. The ADR-0123 shared
  preparation carries the engine choice into its pool initializer and its in-process path, tested.
- **Unchanged:** no rule ported, no rule under `rulesets/` or golden fixture changed by this
  follow-up, and no artifact byte changed; 374 rulesets load and 105 verify.

### Added: prop-engine proof scenarios, variant coverage, engine mutations and variant whitelist (ADR-0122 review)
- **Proof harness (ADR-0122 section 7):** every one of the 374 shipped rulesets now has
  deterministic seeded scenarios built from its own target, drawdown, size, payout, lock,
  inactivity, time-limit and clock fields: pass with funded phase, two payouts, payout refusals by
  consistency/buffer/days, soft daily lock/unlock/entry block, HWM and first-payout locks,
  one-tick breach/safe boundaries, news block/flatten/cap, scaling up/down, rolls, gaps, brackets,
  shorts, early close, limits, censoring and boundary cases; synthetic ES cases cover exact and
  one-micro-dollar/one-tick target, drawdown, payout-minimum, split-rounding and consistency
  boundaries. Every field of `AttemptResult` is still compared through `equivalence`.
- **Coverage table and mutations:** 378 shipped behavioral variants (kind, all field values) are
  checked; 323 are covered by an observed effect and 55 are in four written allowlist groups
  (compliance metadata; reset fees; at-pass fees whose final pass is unreachable; payout day gates
  no stricter than the consistency minimum), with no uncovered variant. A parametrised mutation
  suite applies 36 single-behaviour faults to the Python engine (comparisons, rounding, lock
  offset, payout split/buffer/day counter, news/flat clock edges, fee, scaling, ordering, ...)
  and requires a field difference for every one. The small selection and synthetic boundaries stay
  fast; the full matrix, coverage and mutations are `@pytest.mark.slow`.
- **Selection seam:** the whitelist is now `(kind, field, canonical value)` and `resolve_engine`
  receives the whole ruleset; a new field or value is refused before simulating. The optional
  import is cached once per process, `last_resolution()`/one stderr line expose engine and reason,
  and the choice is carried into spawn workers (tested). ADR-0122 records the honest before/after
  harness status, the four allowlist reasons, the 9 mffu-studio micro-root limitation (synthetic
  ES-derived micro spec; no micro specs are added), and the milestone-2 CI plan (Linux and Windows
  on native changes, macOS only by `workflow_dispatch`). No rule is ported and no golden or
  artifact byte changes.

### Added: native C++ prop simulation engine milestone 1 (ADR-0122, proposed)
- **Design (ADR-0122):** optional `crucible-native` distribution (`native/`, C++20, nanobind,
  scikit-build-core, not in `[project].dependencies`), Python remains the reference, portable
  standard C++20 with strict FP flags and checked 64-bit money/ticks, internal `auto | python |
  native` selection seam, one batch call per attempt sequence with one shared read-only array copy,
  threads following `max_workers` (default cores, 1 works) in milestone 3. The ADR carries the
  full input/output/state/conversion inventory, the rule-kind counts over all 374 shipped rulesets,
  the measured present pool memory (2.62 GB peak summed RSS at 4 workers, 2.13 GB at 1) and the
  proposed design estimate (2.1–2.3 GB), alternatives, risks and the written but not-switched-on
  CI plan.
- **Skeleton and seam:** `native/` builds with MSVC 2022 on this machine, exposes interface
  version 1, `simulation_ready() == False` and a `probe_phase` over the real per-phase integer
  array layout with an FNV-1a checksum; `crucible/prop/engine.py` adds the typed selection seam
  (Python still does all work; `auto` selects Python, `native` refuses with a clear error);
  `crucible/prop/equivalence.py` adds the field-by-field `AttemptResult` comparison harness.
- **Proof harness:** `tests/property/test_prop_fast_path_identity.py` compares every field of
  `AttemptResult` between the fast path and the reference path over random synthetic bars and all
  374 shipped rulesets (using each ruleset's supported root and a participant profile), and proves
  the harness catches planted differences in a price, an event order, a payout and a fee. New unit
  tests pin the selection seam (`tests/unit/test_prop_engine_selection.py`) and the native probe
  (`tests/unit/test_native_probe.py`, skipped when the optional module is absent). No rule is
  ported, no golden fixture or artifact byte changes, and no ruleset is edited.

### Fixed: a withdrawal or forfeit was subtracted twice in the gap test (2027-01-01)
- After a payout or a forfeited excess, `PropAccountOverlay.begin_bar` tested the bar's open against
  breach prices computed from a balance that had the withdrawn amount removed twice, so a funded
  account holding a position could fail (or lock) at an open it survived. The amount is now removed
  once. Only phases with a payout or a forfeit before the bar are affected: evaluation pass rates of
  rulesets without `forfeit_excess` do not move; funded outcomes, payouts and net cash can.
- **Tests:** `test_prop_close_order.py::test_a_withdrawal_is_subtracted_once_in_the_gap_test_of_a_later_open`.

### Fixed: prop-account engine audit fixes (ADR-0125, ADR-0126)
- **ADR-0125 — rule-day, inactivity, activity window, calendar limit, halt-edge flat-by.**
  The rule-day is keyed by the CME trade date of the bar's session, not by applying a reset clock
  to the bar's open: a two-segment holiday/early-close session is ONE rule-day with one
  `DayStats`, one trading day and one EOD, and the daily loss does not reset between its segments.
  Calendar-day inactivity for trade date D is tested at D's first bar BEFORE any fill of D
  (comparison stays `gap > max_gap`); a `calendar_days` `activity_requirement` window holds N trade
  dates' calendar days ending today; a calendar `time_limit` has day 1 = the start trade date, the
  last tradeable trade date is `start + C - 1`, and it times out at that close or before any fill
  of the next session when that date has no session (the horizon check matches); a fixed `flat_by`
  inside a scheduled halt flattens at the last bar before the halt and blocks entries until its
  reopen.
- **ADR-0126 — one order for the close, payouts and post-payout tests.** The close is: day
  statistics; loss rules (hard breach wins over soft whatever the declaration order, as on fills);
  activity and time limit; daily profit cap (`promote_phase` at profit meeting/exceeding the cap,
  `forfeit_excess` only above it); pass; payout; post-forfeit/post-payout threshold tests at that
  close; balance-dependent ladders for the next day. A forfeit leaves the balance before the same
  close's pass and payout; the balance-keyed `scaling_plan`/`news_cap_ladder` and
  `daily_loss.reference: prior_eod_balance` read the post-forfeit/post-payout balance. No trade yet
  means no payout; `first_payout_after_calendar_days` counts from the phase's first trade (stored
  in the overlay snapshot); a `payout_group` shares its cycle anchors/base across paths while
  `count` (`max_usd_by_payout`/`max_payouts`) is per path; a payout on a soft-locked day is
  recorded and the account stays locked until its reset. After a payout or forfeit every loss
  threshold is re-tested on the new balance at that close; a payout already taken counts.
- **Drawdown, limits, fees and reporting.** Intraday trailing high-water marks count equity
  realised at a fill (a flat exit at the open after a favourable gap) using only a price the
  position held; `action: reject` refuses an increase or a flip and keeps the position (reductions
  and closes are allowed); `at_pass` fees are charged when the EVALUATION phases all passed
  (`evaluations_passed`, shared with `classify_attempt`; fee promotions still apply); an attempt
  that failed a later evaluation phase reports no `days_to_pass`; an unknown cost component keeps
  the run's own value as the labelled placeholder in the charged schedule (status stays
  `unavailable`, never 0); one breach is recorded once (no duplicate lock, a soft consequence
  never replaces a hard failure, `breach_time_ns` is the fill/gap instant); the dataset-backed
  `StoreComponentFees` emits the per-side fee-change warning. The `UPPER_BOUND_CASH_LABEL`
  docstring now states the direction correctly (an upper-bound cost makes the computed net cash a
  lower bound; the real net cash can only be higher).
- **Unhonoured schema values are refused at load (no shipped file changes).** Comparisons on
  static/trailing/daily loss other than `<=`, on `profit_target`/`time_limit` other than `>=`,
  `pct_of_peak_profit`/`non_decreasing`, `on_request`, reset seconds, a daily-loss reset different
  from the ruleset reset, phase-level max days, `min_trading_days`/`inactivity` units the engine
  does not model, `scaling_plan evaluated: intraday`, a non-`<=` profit-ladder comparison, a
  session-relative `flat_by` reopen, news action mixes the engine does not implement, and
  pass-scoped `consistency` with `since_last_payout` are refused with actionable errors (ADR-0126).
  Shipped-but-inert declarations (`inactivity >=`, `max_contracts >`, payout
  `lock_on_first_payout`, profit-ladder `<=`, ...) still load; they are listed as not read, with
  the reading applied, in `docs/modules/prop.md`. All 374 shipped files keep loading with unchanged
  hashes and verification sidecars.
- **Impact / shipped rulesets whose pass rate can change** (no ruleset file or hash changes;
  funded-only payout/outcome effects are separate):
  - rule-day/holiday (`ADR-0125`): evaluation phases with `daily_loss` (171 files) or
    `min_trading_days`/pass `consistency`/`activity_requirement` day counts (236 files, overlapping);
  - inactivity before the fill (118 files with evaluation `inactivity`); activity requirement
    (180 Apex files, funded phase only: funded outcome/windows);
  - calendar time limit (184 evaluation files): expiry date and fail-vs-timeout class can move;
    the shipped evaluations carry EOD targets, so their pass probability is unchanged;
  - intraday trailing equity HWM (104 evaluation files; 12 more funded-only), `action: reject`
    (180 Apex files), fixed `flat_by` in halts (122 evaluation files; 10 more funded-only), and
    soft-daily-loss/hard-threshold simultaneous breaches (165 evaluation files);
  - unknown cost components (C6): all 374 files have at least one unknown component; their
    mechanical pass rate moves only when the run's own `CostSchedule` carries a nonzero value for
    an unknown component (the default run schedule's component fees are 0);
  - payouts, forfeits, first-payout calendar wait, group state and post-payout/post-forfeit
    threshold tests are funded-phase effects (27 MFFU forfeit files, 4 Topstep Labs payout-group
    files, 41 MFFU first-payout-wait files, 16 Lucid promote-at-cap files, 35 FundedNext/Lucid
    post-payout lock files structurally, and 277 soft-DLL payout files structurally); fees move
    cash only; the close-order and threshold fixes can change funded outcome classes and cash.
- **Tests/docs:** new `tests/integration/test_prop_trade_date_rule_day.py` (ADR-0125),
  `tests/integration/test_prop_close_order.py` (B1-B8), `tests/integration/test_prop_limits_fees.py`
  (C1-C5, C7), `tests/unit/test_prop_refused_values.py` (D),
  `tests/property/test_prop_engine_properties.py` (net cash = payouts - fees, no payout above the
  balance, a refused order keeps the position, a holiday session is one rule-day), the
  dataset-backed fee-change warning in `tests/integration/test_prop_participant_profile.py`, and
  the halt-edge/holiday cases in `tests/unit/test_prop_skip_bar.py`. Existing tests updated:
  `test_prop_v2.py::test_peak_profit_daily_loss_is_refused_at_load` (the old ratcheting test now
  asserts the refusal), the payout-group/vocabulary payout tests now take a first trade (no trade
  = no payout), `test_rapid_pro_25k_funded_payout_is_600_gross_at_the_first_cap` expects the
  post-payout threshold failure (balance 25,600 - 600 = 25,000 <= 25,100), the cost tests expect
  the run's own 9.99 placeholders instead of 0, the confirm-batch reset mutation and the news flat
  cap setup stay valid under the new refusals, `test_futures_prop.py`'s ruleset helper no longer
  sets the refused phase-level max days (the test already declares a `time_limit` rule), and the
  fast-path property generator draws only honoured values. `docs/modules/prop.md`, `docs/TIMING.md`, `docs/COMPATIBILITY.md`, the ADR
  amendments and new ADR-0125/0126 were updated; the golden `prop_evaluation_golden.json`
  `attempts_sha256`/`manifest_sha256` were re-pinned (summary hashes and evaluation ids unchanged;
  reason in `tests/golden/fixtures/README.md`).

### Fixed: disabled cuts never read as assessed (PR #64 review, 2027-01-01)
- **The verdict counts cuts as assessed only when the calendar_year dimension was really tallied.**
  `_verdict_inputs` now sets `cuts_assessed` from the cuts block's `calendar_year` cuts, not from
  `cuts_block is not None`: `calendar.enabled: false` fires `cuts_not_assessed` instead of turning
  a check off to remove a blocker. Only regime, trend, roll or session disabled keeps it assessed.
- **The summary, manifest and report name disabled cut dimensions.** `PropCuts.disabled_dimensions`
  records the removed names in `summary.json["cuts"]["disabled_dimensions"]` (and the manifest
  cuts block) only when non-empty, so an all-enabled cuts artifact is byte-identical;
  `prop_report.md` prints `Not assessed (disabled in the cuts file): ...` and derives missing
  dimensions from an older artifact without the key.
- **An absent cut caveat never reads as clean.** The verdict flags `regime_not_assessed` when the
  regime cut rows are disabled or absent and `session_not_assessed` when the session-of-fails
  block is disabled or absent while the cuts are assessed; flags never change the level.
- **Tests/docs:** new parametrized evaluation-level cases in `tests/integration/test_prop_cuts.py`
  (calendar disabled -> `cuts_not_assessed`, only regime/trend/roll/session disabled -> not, summary
  disabled names, report line, not-assessed flags) and unit cases in
  `tests/unit/test_prop_verdict.py` (disabled and absent regime/session); ADR-0114 amendment
  2027-01-01, `docs/modules/prop.md`, `docs/SCHEMAS.md`, `docs/USAGE.md`, `docs/COMPATIBILITY.md`.

### Fixed: prop statistics on attempts (2027-01-01)
- **Scenario rule coverage comes from the attempts.** `futures_prop._scenario_summary` now builds
  the scenario's coverage with `coverage.attempt_coverage` over the attempts' own coverage rows: a
  rule is modeled only when EVERY attempt modeled it, and an attempt without coverage keeps its
  reason and materiality. A news rule the economic calendar covers in every attempt is now
  modeled (`evaluation_status: complete`), so its probability reasons, warnings and the verdict no
  longer accuse it; a rule uncovered in any attempt (or an event type the calendar lacks) stays
  material with the coverage reason (`the economic calendar does not cover the attempt period` is
  now in the unmodeled row's description).
- **The verdict blocks on coverage-unmodeled material/critical rules too.**
  `prop_verdict` adds `material_rule_unmodeled` whenever `evaluation_status` is
  `conditional_on_modeled_rules` or `blocked` (as well as when the materiality input names
  material/critical), matching ADR-0114 section 7; a covered news rule no longer blocks.
- **The verdict measures the effective window.** `_verdict_inputs` passes the same effective start
  and end dates as the null-reference match keys (`plan.start_dates[0]`, `plan.trade_dates[-1]`),
  not the requested window (`summary.json["window"]` still records the request). ADR-0128.
- **Window length is inclusive calendar days in calendar-year arithmetic.** `verdict._years` now
  uses one definition: both endpoints included, a calendar year is the anniversary of the start
  (29 February clamps to 28 February), exactly one year is `1.0` and two are `2.0`, one day less is
  below the boundary; no 365.25 divisor or tolerance. `very_short_sample`/`short_sample` follow.
  ADR-0128.
- **No cash number or interval beside `cash.status: unavailable`.** A stress cell now reports
  `mean_net_cash_usd = null`, `mean_net_cash_change_usd = null` and the baseline's unavailable cash
  interval when the baseline's cash is unavailable; the scenario's `funded.mean_net_cash_usd` is
  null in the same case; `prop_report` and the CLI text never render a stored number beside an
  unavailable status.
- **Null-reference documents are checked at load.** `load_null_reference` refuses a stored
  `null_bar` that is not the maximum over its cells, a `null_bar_cell` that names no cell or does
  not reach the bar, `risks`/`seeds` that do not match the cells' distinct values in first-seen
  order, and a malformed or reversed window, with the values and the `crucible futures prop-null`
  rebuild command. References built by `run_prop_null_reference` still load.
- **Cuts `enabled: false` removes the dimension.** `PropCuts.active_dimensions()` drives the
  tally, `check_partition`, `summary.json["cuts"]["dimensions"]`, `prop_cuts.parquet` and the
  report; `session.enabled: false` omits the `session_fails` block (and the report's session
  section, and the CLI's session lines). All-enabled output is unchanged.
- **Trend warm-up counts only prior dates with a trend value.** `trend_labels` uses
  `k - trend_lookback - 1` admissible prior values (a trend value exists at `j >=
  trend_lookback + 1`), so one boundary date is `warmup` instead of a regime cut. The unit test's
  hand calculation is corrected next to it.
- **The report prints `insufficient` as such.** `_interval_text` renders the artifact's interval
  status verbatim (`available`/`unavailable`/`insufficient`) with its reason instead of calling
  every non-available interval `unavailable`.
- **The `cost_upper_bound` flag states the direction correctly.** A ceiling on costs means real
  costs can only be LOWER (net cash can only rise), never "worse"; the flag text now says so. The
  same inverted docstring remains in `crucible/prop/costs.py` (`UPPER_BOUND_CASH_LABEL`), outside
  this change's files, for its owner to correct.
- **`vol_lookback` wording.** The schema description, `docs/modules/prop.md`, `docs/USAGE.md` and
  `examples/futures/prop_cuts.yaml` now state that the labeler uses `vol_lookback` daily settlement
  closes and `vol_lookback - 1` returns; the code is unchanged. ADR-0113 amendment 2027-01-01.
- **Impact:** no config field or evaluation id moves. `summary.json` changes for every prop
  evaluation (`verdict.compared.window_years` and the verdict blocker/flag at window boundaries;
  scenarios re-pin in the golden fixture with `attempts_sha256`, `stress_sha256` and `evaluation_id`
  unchanged). Published verdicts on a requested window crossing a year boundary with a shorter
  effective sample can gain `very_short_sample` (worse for the trader); exact calendar-year windows
  lose a spurious `very_short_sample`/`short_sample`; a covered news rule loses a spurious
  `material_rule_unmodeled`/conditional status, an uncovered one gains the required blocker;
  unavailable-cash stress cells and funded means become null (never a misleading number); cuts
  with a disabled dimension shrink to the requested set.
- **Tests/docs:** new `tests/unit/test_prop_coverage.py`; new cases in
  `tests/unit/test_prop_verdict.py`, `tests/unit/test_prop_cuts_grid.py`,
  `tests/integration/test_futures_prop.py`, `tests/integration/test_prop_cuts.py`,
  `tests/integration/test_prop_stress.py`, `tests/integration/test_prop_verdict_wiring.py`; golden
  `prop_evaluation_golden.json` re-pinned with the reason above (fixtures README line);
  `docs/modules/prop.md`, `docs/SCHEMAS.md`, `docs/USAGE.md`, `docs/COMPATIBILITY.md`,
  `docs/adr/0113-prop-pass-cuts.md` amendment, ADR-0128, `examples/futures/prop_cuts.yaml`.

### Changed: 19 version 3 prop rulesets confirmed by a delegated agent (ADR-0107 section 2)
- On 2027-01-01 the owner delegated the review and `crucible prop confirm`, a third one-off time,
  to a Claude Sonnet 5.6 agent, which found all 19 version 3 files matching the firms' public pages
  of that day and confirmed them: `mffu` 10, `topstep` 6, `fundednext` 3. Each new sidecar names the
  agent in `confirmed_by`. No ruleset YAML, hash or earlier sidecar changed; the verified set is now
  105 of 374. Results of the 19 files now carry `verified`.
- The owner-only rule is unchanged for every other ruleset, version and future confirmation.
- **Tests/docs:** `tests/prop_verified.py` gains `THIRD_DELEGATION` and the tests that count the
  verified set are updated; ADR-0107 section 2 records the exception.

### Fixed: derived configs keep an unset `periods_per_year` unset (2026-10 audit, M5 follow-up)
- **Engine bugfix:** every place that derives one `ExperimentConfig` from another — sensitivity
  sweeps, `optimize_1d` (event and vectorized), `walk_forward`, `perturb_execution` /
  `perturb_strategy_param`, the null tests and scenario fan-out — now rebuilds through ONE helper,
  `config.derive_config(config, edit)`. It carries over only the fields the author SET, at every
  depth, plus discriminated-union `Literal` tags (a defaulted `NoSpreadConfig().type` is union
  identity, not a setting: plain `model_dump(exclude_unset=True)` drops it and the union refuses to
  re-validate). `model_fields_set` therefore survives, and an unset `periods_per_year` still
  derives from the bars exactly as the base run does. Previously each derived config dumped every
  default and re-validated, marking the field explicitly set to the daily 252.
- **Impact:** only intraday derived runs moved (daily configs and any config naming
  `periods_per_year` are byte-identical, and no golden fixture changed). For a config that left
  `periods_per_year` unset, a derived run annualized with 252 instead of
  `252 x bars per session` (hourly XNYS: 1764): `sharpe`, `volatility` and their bootstrap
  intervals were understated in magnitude by `sqrt(bars per session)` (hourly XNYS: factor
  `sqrt(7)` = 2.646; a true 20.91 Sharpe was reported as 7.90), and `cagr` (and its interval)
  was pulled toward zero because `len(returns) / periods_per_year` counted `bars per session`
  too many years. Affected outputs: every swept/optimized trial's `metrics.json` and the sweep's
  metric table (optimize ranking is unchanged — the same positive factor scales every point;
  `optimize --vectorized` too); `walk_forward` fold test metrics and the summary mean/std
  (selection unchanged); perturbed runs and the Monte Carlo stats (`perturb_execution`'s base run
  was and is the untouched config, so its base-vs-perturbed comparison mixed factors);
  `sensitivity_surface` values (a Sharpe-based plateau/spike drop ratio is scale-free);
  `scenario_decay.json`/`.html` (the base run annualized correctly while every scenario did not,
  making decay look worse); and the null tests, where the real run was annualized correctly and
  the null runs were not (default `sharpe`: a positive real edge looked more significant than it
  was, because the null distribution was shrunk by `sqrt(bars per session)`). Per-period Sharpe,
  DSR/PSR and the trial registry, PBO, the reality check, max drawdown, net PnL, trades and
  equity are unchanged. `config_hash`, the experiment id, the canonical `config.yaml` and every
  trial-registry row do not move. Earlier derived intraday runs of those features were produced
  by buggy code.
- **Tests/docs:** new cases in `tests/integration/test_derived_configs.py` (an hourly XNYS sweep
  point equals a single run, every derivation site keeps the field unset and derives 1764, an
  explicit value stays set, and hash/id do not move) and `tests/unit/test_experiment_config.py`
  (`derive_config` keeps nested unset fields unset and a defaulted union tag valid);
  `docs/modules/experiments.md` and `docs/COMPATIBILITY.md` §3.

### Fixed: `code_fingerprint` hashes raw git output bytes (ADR-0079)
- `_compute_code_fingerprint` ran `git rev-parse`, `git status --porcelain` and
  `git diff HEAD --binary` with `text=True`. A tracked file holding a byte the console code page
  or UTF-8 cannot decode raised `UnicodeDecodeError` (and on Windows the reader thread failed
  silently, truncating the diff into a different hash). The three outputs are now captured as
  bytes and joined/hashed directly: the value is unchanged on ASCII trees and matches Linux on
  non-ASCII ones. A run recorded on Windows from a non-ASCII diff under the old decoding may
  differ once and need `--overwrite`. Test:
  `tests/integration/test_artifact_overwrite.py::test_the_code_fingerprint_reads_a_diff_that_is_not_locale_text`;
  `docs/modules/experiments.md`, `docs/COMPATIBILITY.md` §3 and the generated `docs/SCHEMAS.md`.

### Docs: the opposite-side `submit_oco` refusal is documented where users look
- The rule (both legs of an OCO must be on the same side; an opposite-side pair raises
  `ConfigurationError`, so a breakout straddle is two separate orders) was only in the engine's
  error message. It is now in `docs/modules/execution.md`, `docs/modules/orders.md`,
  `docs/modules/strategy.md`, and the docstrings of `OrderSubmitter.submit_oco`
  (`crucible/orders/interfaces.py`), `OrderRouting.submit_oco` /
  `EngineOrderSubmitter.submit_oco` (`crucible/strategy/context.py`) and
  `BacktestEngine.submit_oco` (`crucible/core/engine.py`). No behaviour change.

### Changed: 90 Apex Trader Funding v2 rulesets remove the evaluation consistency rule (follows ADR-0119)
- **90 new v2 files** (`rulesets/prop/apex/*.v2.yaml`, all `unverified`; the 90 v1 files, the 201 v1
  hashes, all sidecars and the 86 verified files are untouched; no `crucible prop confirm` ran):
  every v2 evaluation removes the `consistency_eval` pass condition (30% best-day share,
  `applies_to: pass`, `window: all_time`, `<=`), its assumption
  `consistency_30_is_best_day_share_of_total_profit` and the conflict `evaluation_consistency`
  (whose alternative was `absent`), and replaces the old `evaluation_daily_profit_percent_field`
  `not_modeled` entry with ONE immaterial `evaluation_consistency_store_fields` entry quoting the
  store fields `"consistency_rule_percentage":30` and `"max_eval_daily_profit_percent":30` and the
  official statements against them. The 48 intraday files cite the intraday FAQ ("Why is there no
  consistency rule in the Evaluation?") and the Account Parameters table; the 42 EOD files cite
  the EOD Account Parameters table (`Consistency Not Applied ...`) and the home page
  (`NO Eval consistency rules`), saying the EOD page has no FAQ. The owner re-read the intraday
  FAQ live on 2026-12-31 and approved the change; the site was not fetched and the saved November
  2026 snapshots were used unchanged, so the quotes keep their real `retrieved_at` and
  `as_of`/`effective_from` stay 2026-11-22 (no claim of a December re-read). The Performance
  Account consistency rule (`consistency_payout`: strictly below 50%, `since_last_payout`) and
  every other rule, value, quote and hash are unchanged; no engine field, no golden fixture and no
  bench changed (old reference numbers stay on v1).
- **Impact:** removing an evaluation pass condition can only allow an evaluation pass that v1
  refused, never block one v1 allowed; the funded phase is identical. No numeric effect is claimed
  without a run. `rulesets/prop/INDEX.json` gains the 90 unverified v2 entries (374 rulesets in
  all; the verified set is still exactly 86).
- **Tests/docs:** new `tests/unit/test_prop_apex_v2.py` (per-field v1 -> v2 diff for all 90, a
  hand-computed one-day-target run where v1 does not pass and v2 does, and the PA consistency
  blocking a payout at exactly 50% while allowing 49.975%); updated INDEX count assertions;
  `rulesets/prop/apex/RESEARCH.md` section 16, `docs/COMPATIBILITY.md` and regenerated
  `rulesets/prop/INDEX.json`.

### Added: one prepared run and one process pool for many prop rulesets (ADR-0123)
- **Batch form of the prop evaluation:** `run_prop_evaluations(config, *, ruleset_paths, ...)`
  evaluates several rulesets on one futures run in one call, sharing `_SharedRun` (prepared bars,
  targets, rolls, raw bars, calendar and plan, auxiliary coverage, hashes, run id, cost
  schedule/policy, slim frames and the `_AttemptInputs` context) and one `_AttemptPoolSession`
  process pool across rulesets and non-parameter stress cells. Every ruleset still passes every
  single-call check and writes its own sealed `PRP-<16 hex>/` artifact byte-identical to the single
  call (only the seal's `created_at` is a clock); a refused ruleset is reported per ruleset
  (`PropEvaluationOutcome(status="refused")`, batch document top-level
  `error.code = "rulesets_refused"`, CLI exit 1) without losing the others. `max_workers=1` runs
  in-process on the parent's one shared context; each worker keeps one shared context and swaps
  only its ruleset bundle, clearing its `rule_day_arrays` cache between rulesets.
- **Surfaces:** CLI `crucible futures prop --ruleset FILE [FILE ...]` (repeat the flag or list
  files; a single ruleset keeps its existing text and `summary.json` output; several print the new
  `prop_evaluation_batch` JSON document); MCP `crucible_futures_prop` accepts `ruleset` as one path
  or a list; library `PropEvaluationBatchResult`/`PropEvaluationOutcome`/`PropEvaluationRefusal`.
  The superseded-file identity scan and the cuts daily closes are shared; the effective-trial
  count is cached only when no stress parameter cell can record a trial; `run_prop_null_reference`
  prepares each seed once for its risk cells (caller order preserved), still one evaluation and
  pool per cell.
- **Measured (ES 2024, `es_sma_cross`, Topstep 50K v2 first and then the other Topstep v2 files,
  H = 20, one at a time, peak process-tree RSS):** the before/after table for 1, 6 and 24 rulesets
  at 1 and 4 workers is in ADR-0123. No golden fixture, ruleset file/hash/sidecar, artifact schema
  or `schema_version` changed; no `*.verification.yaml` was written and no `prop confirm` was run.
- **Tests/docs:** new `tests/integration/test_prop_batch.py` (byte identity single vs batch at 1
  and 2 workers, with stress, cuts, a null reference and a refused ruleset; preparation counted
  once; CLI batch report and exit 1; null-reference preparation count and order),
  `tests/unit/test_prop_fast_path_switch.py` tracks the pool opener, an MCP list-argument test,
  `docs/adr/0123-many-rulesets-one-preparation.md`, `docs/modules/prop.md`,
  `docs/modules/experiments.md`, `docs/modules/cli.md`, `docs/modules/mcp_server.md`,
  `docs/USAGE.md`, `docs/SCHEMAS.md`, `docs/COMPATIBILITY.md`, `docs/CONVENTIONS.md`,
  `docs/EXTENSION_POINTS.md`, `docs/WHERE_THINGS_GO.md`, `docs/GLOSSARY.md`, `tests/README.md`.

### Fixed: prop fee timing follows `when` (ADR-0121)
- **Engine bugfix:** `crucible.prop.attempt._fees` now dispatches on `when`, not `fee_kind`:
  `at_start` once (whether or not the attempt passes), `at_pass` once only on a pass, `per_month`
  for every started calendar month on the unchanged F14 window, and `on_reset` per reset bought.
  Every `per_month` fee goes in `monthly_usd` whatever its `fee_kind`; the other buckets follow
  `fee_kind`. An unknown `when` (or `fee_kind`) raises instead of falling into a default bucket.
  `simulate_attempt` now computes the fee breakdown from `promoted_ruleset`, so a fee promotion
  applies in the run and in every started month.
- **Impact:** the 48 released Topstep Combine files (24 v1 + 24 v2, 18 of them verified) declare
  `combine_subscription` with `when: per_month` and `fee_kind: evaluation` and were charged once,
  understating every attempt longer than one started month. `topstep-trading-combine-50k.v2` from
  2026-01-08 to 2026-03-09 moves from $49 to $147; three-month totals by price group move
  49 -> 147, 95 -> 285, 99 -> 297, 149 -> 447, 199 -> 597 and 229 -> 687 (eight files each).
  An attempt inside one started month keeps its total (its bucket moves from
  `fees_evaluation_usd` to `fees_monthly_usd`). Pass rates do not change: fees are computed after
  the outcome and never enter account equity or a threshold. No golden fixture changes, no v1/v2
  ruleset file, hash or sidecar changes, and all 86 verified files stay verified. The 50 MFFU
  activation entries are `at_start` with amount 0, so no MFFU result changes; the 24 Topstep and
  48 Apex nonzero activation fees are `at_pass` and unchanged. The six unverified v3 Topstep
  descriptions lose their obsolete "v2 charged it once" parenthetical, moving only those six
  hashes in `INDEX.json` (still 19 unverified v3 entries, 284 total, 86 verified).
- **Stored results:** `attempts.parquet` stores `fees_evaluation_usd`, `fees_activation_usd`,
  `fees_monthly_usd`, `fees_reset_usd`, `fees_usd` and `net_cash_usd`; `summary.json`,
  `prop_stress.parquet` and `prop_cuts.parquet` store cash and fee statistics. A sealed `PRP-*`
  directory is never reused silently (`_replace` raises unless `overwrite=True`). A null reference
  stores only pass probabilities, starts, complete starts and `null_bar` plus match keys including
  the ruleset hash; it stores no fees or net cash, and pass probabilities are unchanged, so an
  existing reference remains valid and no schema changes.
- **Tests/docs:** new cases in `tests/integration/test_prop_attempt_accounting.py` pin the
  49 -> 147 case, the pass-only activation, the every-month fee promotion in a simulated attempt,
  an unhandled `when`, the fixed-fee stress multiplier, and the 284-file old/new table;
  `docs/adr/0121-fee-timing-follows-when.md`, `docs/modules/prop.md`, `docs/COMPATIBILITY.md`,
  `docs/SCHEMAS.md`, `rulesets/prop/topstep/RESEARCH.md` section 17 and the six v3 descriptions.

### Changed: 19 version 3 prop rulesets correct the 2026-12-31 review findings (follows ADR-0119)
- **19 new v3 files** (`rulesets/prop/{mffu,topstep,fundednext}/*.v3.yaml`, all `unverified`; the
  265 v1/v2 ruleset files, the 86 verified files and their sidecars are untouched): MFFU Builder 5
  (the funded drawdown lock adds the `hwm` trigger beside `first_payout`, with `at_offset_usd` =
  the file's MLL + 100 and `locked_offset_usd` 100, quoting the Builder guide lock sentence and
  the payout policy reset sentence); MFFU Signature 3 (quotes only the stable
  no-daily-profit-cap sentence); MFFU Rapid EOD DLL 2 (declares the fee as the plain-plan price
  assumption with its error direction); Topstep No Activation Fee + DLL 6 (declares the recurring
  monthly DLL discount as a promotion on `combine_subscription` and changes `fee_kind` from
  `evaluation` to `monthly`; ADR-0121 makes the engine bill every `when: per_month` fee for every
  started calendar month; verified with hand-computed three-month runs); FundedNext Rapid Daily 3 (drops the
  Rapid Pro "every 3 days" assumption and quotes Rapid Daily's every-day sentence;
  `min_days_since_last` stays 0). `INDEX.json` gains 19 entries (284 total; the verified set is
  still exactly 86).
- Docs/research: `rulesets/prop/mffu/RESEARCH.md` section 14, `rulesets/prop/topstep/RESEARCH.md`
  section 17, `rulesets/prop/fundednext/RESEARCH.md` section 15 and `docs/COMPATIBILITY.md`; new
  `tests/unit/test_prop_v3_corrections.py` (per-field v2 -> v3 diff, hand-computed A lock runs and
  B three-month fee runs) and updated INDEX count assertions. No golden fixture changed, no example
  changed, no `*.verification.yaml` written and no `crucible prop confirm` run (the fee-timing
  engine fix is the separate entry above).
- Same-mistake search over all 25 unconfirmed latest rulesets reported in the research sections:
  the 18 confirmed Topstep v2 files carried the same `combine_subscription` `fee_kind: evaluation`
  / `when: per_month` mismatch, fixed without editing them by ADR-0121 (all 48 released Topstep
  Combine files now charge monthly); the Rapid EOD page's embedded product
  config carries `moveMllToLockOnFirstPayout: true` while the MFFU Rapid EOD files lock on `[hwm]`
  only (same locked +$100 level, hwm lock point = buffer); the Pro funded lock `[first_payout]`
  matches its page FAQ.

### Changed: 39 more prop-firm rulesets are verified, 86 in all (second one-off delegation, ADR-0107 section 2)
- On 2026-12-31 the owner delegated the review and the `crucible prop confirm` step for 58 version 2
  rulesets, once more, to a Claude Sonnet 5.6 agent, on the condition that only files matching that
  day's public pages are confirmed. It confirmed 39: 6 `ftmo`, 9 `fundednext`, 6 `mffu` and 18
  `topstep`. The other 19 delegated files stay `unverified` because the review found something to
  correct. Each new `*.verification.yaml` names the agent in `confirmed_by`; the owner-only rule is
  unchanged.
- No ruleset file or content hash changed. `rulesets/prop/INDEX.json` now reports 86 files as
  `verified` and 179 as `unverified`. Results computed on the newly confirmed files are no longer
  labelled `unverified_ruleset` and their prop verdict no longer carries the `ruleset_unverified`
  blocker; every other blocker still applies.

### Fixed: FundedNext Direct weekly inactivity entry is immaterial after ADR-0120
- With the ADR-0120 calendar-day anchor fix (commit `32ae8bba4b`), a complete Monday-Friday week
  without a trade is always caught by the 7-day inactivity rule by the start of the next Monday's
  rule-day at the latest, so the 3 Direct v2 files' `direct_inactivity_trading_week_requirement`
  entry is now **immaterial** and carries both the Direct page quote (source) and the inactivity
  article quotes (description); only the partial purchase week remains open. Only the 3 Direct v2
  hashes move in `INDEX.json`; no sidecar, no other ruleset/hash and no golden fixture changed.
- `rulesets/prop/fundednext/RESEARCH.md` section 14 and `tests/unit/test_prop_fundednext_v2.py`
  updated to match.

### Fixed: calendar-day inactivity counts from the phase start before a trade (ADR-0120)
- **Engine bugfix:** `Inactivity.on_new_day` counted rule-days before the first trade of a phase
  even when `unit: calendar_days`, so a phase with an idle start was optimistic: a Monday
  2024-01-08 start with `max_gap: 7` failed on 2024-01-17 (9 calendar days) instead of 2024-01-15,
  and `max_gap: 30` failed on 2024-02-19 (42 days) instead of 2024-02-07. Before the first trade
  the gap now counts from the day before the phase's own `start_day` (the start day is an idle day
  until a trade happens); after a trade the anchor remains the last trade date and `trading_days`
  is unchanged. A funded phase after a pass gets its own start from its first bar, and the
  overlay snapshot stores `last_trade_date` so resume keeps the anchor.
- **Tests/docs:** new `tests/integration/test_prop_inactivity.py` (7- and 30-day no-trade cases,
  Wednesday start, Good Friday, last-allowed-day trade and day-after failure, every start weekday
  failing by the Monday after a complete idle week, funded phase anchor, snapshot/restore,
  unchanged trading-days count, and fast/reference path identity); `docs/adr/0120-...md`,
  `docs/modules/prop.md` and `docs/COMPATIBILITY.md`. `tests/unit/test_prop_ftmo_v2.py`'s helper
  now hands the first bar's trade date `2024-01-08` as `start_day` (it passed `2024-01-07`) so its
  29/30/31-day cases keep their expected values.
- **Result scope:** attempts with a long idle start can fail earlier (or where they previously
  survived). Any run that trades within the limit is unchanged, including the null probe with one
  entry per session. No ruleset hash changed and no golden fixture changed.

### Changed: the 12 FundedNext Futures rulesets gain v2 files (follows ADR-0119)
- **12 FundedNext v2 files** (`rulesets/prop/fundednext/*.v2.yaml`, all unverified; the 15 v1
  files untouched and the 3 verified Flex files stay at v1 with no v2 and no sidecar change):
  every attribution of the 9 Rapid Pro / Rapid Daily files is re-sourced from the four removed
  help articles (17229677, 17229713, 17229762, 17229779 — all 404 today) to the two replacement
  articles (18568699 Rapid Pro, 18568768 Rapid Daily), with today's quotes, hashes and
  `retrieved_at`; no value only the removed pages stated had to be dropped. Prices move to the
  now-agreed account-prices rows: Direct list price 249.99 / 516.99 / 666.99 with first-purchase
  promotion 129.99 / 269.99 / 349.99 (was 284.99 / 584.99 / 754.99 and 144.99 / 309.99 /
  399.99), and Rapid Pro / Rapid Daily 25K and 100K list price 125.99 / 483.99 (was 159.98 /
  499.98; 50K stays 299.99, the three DLL Add-On bundles stay 105.99 / 259.99 / 433.99 and every
  reset fee, add-on first/recurring price and other trading rule agrees with today's pages). The
  temporary inactivity pause (22 December 2026 to 4 January 2027) is recorded as an immaterial
  `not_modeled` entry (`inactivity_pause_december_2026`) while the normal 30/7-day rule stays.
  The Direct page's one-trade-per-Monday-Friday-week wording is recorded as the material
  `not_modeled` entry `direct_inactivity_trading_week_requirement` beside the 7-calendar-day
  inactivity rule from the inactivity article (unresolved page disagreement, flagged; not an
  inert conflict scenario). Every other value — targets, MLL/locks, DLL, contracts, consistency,
  buffers, minima/maxima, split, caps, 5 payouts, cycle minimum, cadence, commissions,
  instruments (no NKD), compliance — is unchanged.
- **Docs/tests:** `rulesets/prop/fundednext/RESEARCH.md` section 14 (20261231 snapshots, the
  v1 -> v2 value table, the assumptions/conflicts/not_modeled decisions, and the Flex
  verification), `tests/unit/test_prop_fundednext_v2.py` (typed values, fees at purchase/reset/
  add-on, `confirm --firm fundednext --review` selection, and hand-computed funded payout runs
  for Direct, Rapid Pro and Rapid Daily), the INDEX count (`265` ruleset entries; the verified
  set is still exactly 47), `docs/COMPATIBILITY.md`.
- **No engine change and no golden fixture changed.** All 201 v1 hashes and all 47 verified
  rulesets are unchanged; the 12 new v2 entries join `INDEX.json` unverified. No example or
  bench referenced a FundedNext ruleset file.

### Changed: the 20 MyFundedFutures rulesets gain v2 files (follows ADR-0119)
- **20 MFFU v2 files** (`rulesets/prop/mffu/*.v2.yaml`, all unverified; v1 untouched): NKD is
  removed from the instruments, the per-side commissions and the instrument-list quote (the live
  list has no Nikkei row; the 8 equity-index prices are unchanged). Rapid 50k: the evaluation
  contract cap is 4 mini / 40 micro (the 8 December 2026 note for new purchases), and the funded
  contract cap becomes 4 mini / 40 micro from the plans page's Sim-Funded row (the article's 5
  minis / 50 micros is the sensitivity scenario `rapid_funded_contract_limit#0`; the old 2-vs-5
  conflict is obsolete). The four Rapid files quote the evaluation table with its unmodelled
  `w/ DLL` column (variant described in RESEARCH.md, no ruleset added). Pro: the obsolete
  `pro_buffer_withdrawal_while_in_buffer` entry is removed and the payout rule cites "Withdrawal
  While in Buffer: No. Buffer must be cleared to be eligible for a payout"; the funded `3 mini /
  3 micro` cap is modelled literally per instrument (`per_instrument` 3/6/9, the restrictive
  reading) under `pro_funded_micro_limit_literal_per_instrument`. Studio is renamed Signature
  5k/10k/20k (ruleset_ids kept), re-sourced to the Signature guide, with the rename sentence
  quoted and the base split 80/20 (the 90/10 and 95/5 add-ons are recorded in RESEARCH.md); the
  evaluation fee is the one v1 -> v2 value that changes: conflict `signature_evaluation_fee`
  selects the plans-page struck-through list price ($233 / $467 / $125 for 10k / 20k / 5k) over
  the Signature guide's $140 / $280 / $75 (sensitivity scenario `signature_evaluation_fee#0`),
  with the plans page's 50% current promotion declared as `new_trader_50_off_first_evaluation`
  (`multiplier: 0.5`, `ends_on: unknown`, applied only through a qualifying participant profile);
  the plans page's `Minimum trading days 1` vs the guide's `None` and its Christmas promo
  removing the daily profit cap until Jan 7 (ET) are declared in `not_modeled`. Every other value
  agrees with today's pages.
- **Docs/tests:** `rulesets/prop/mffu/RESEARCH.md` section 13 (20261231 snapshots, the v1 -> v2
  value table, conflicts/assumptions/not_modeled, unmodelled products), `tests/unit/test_prop_mffu_v2.py`
  (typed values plus hand-computed Rapid 50k limit/conflict scenarios, Pro per-instrument cap,
  Pro buffer-cleared payout runs and the three Signature fee-conflict scenarios), the INDEX count
  (`253` ruleset entries; the verified set is still exactly 47), `docs/COMPATIBILITY.md`.
- **No engine change and no golden fixture changed.** All 201 v1 hashes and all 47 verified
  rulesets are unchanged; the 20 new v2 entries join `INDEX.json` unverified.

### Changed: the 6 FTMO Futures rulesets gain v2 files (follows ADR-0119)
- **6 FTMO v2 files** (`rulesets/prop/ftmo/ftmo-futures-{growth,pro}-{50k,100k,150k}.v2.yaml`):
  the Sim-Funded payout gate becomes the per-payout-cycle Consistency Rule
  (`funded_consistency`: `applies_to: payout`, `action: block_payout`, `window:
  since_last_payout`, `comparison: <=`, 40% Growth / 50% Pro); the qualifying-days and
  request-cadence gates are removed (`min_profitable_days: 0`, `min_day_profit_usd: '0'`,
  `min_days_since_last: 0`) because today's pages no longer state them; `funded_inactivity` goes
  from 60 to 30 calendar days with a `provisional_conservative` "may be closed" assumption and
  the `inactivity_warning_30_days` `not_modeled` entry is removed; NKD is removed from
  `instruments` and `commissions.per_side_usd` (8 equity-index roots remain); evaluation targets,
  drawdown, consistency, contracts, fees, Sim-Funded drawdown/daily loss/scaling, payout
  cap/share/split/minimum/new-profit share and the commissions are unchanged. All six v2 files
  stay unverified; the six v1 files are untouched.
- **Docs/tests:** `rulesets/prop/ftmo/RESEARCH.md` section 17 (20261230 snapshots, v1 -> v2 value
  table, assumptions and the zero/negative-profit reading), `tests/unit/test_prop_ftmo_v2.py`
  (data plus hand-computed funded consistency/payout and 29/30/31-day inactivity runs), the INDEX
  count (`233` ruleset entries; the verified set is still exactly 47), `docs/COMPATIBILITY.md`.
- **No engine change and no golden fixture changed.** The new rules use the existing consistency
  and inactivity evaluators; v1 hashes and all 47 verified rulesets are unchanged.

### Changed: the 26 Topstep rulesets gain v2 files (ADR-0119)
- **24 Trading Combine v2 files** (`rulesets/prop/topstep/*.v2.yaml`): the funded phase's Tier 1
  news micro cap becomes the balance-keyed `cap_ladder` from the Express Funded Accounts table
  (1 micro = 0.1 weight; comparison `>` so an exact boundary and a negative balance take the
  lower/floor rung; read at the rule-day close for the next rule-day), while the evaluation phase
  keeps the 3/6/9 micro flat caps. The flat-by quote and description now say **before** 3:10 PM CT
  (a position open at 15:10:00 is not compliant; the engine's forced flat already liquidates at
  the bar open, 15:09:00 on a one-minute bar ending at 15:10:00). The Scaling Plan wording and the
  payout-cap promotion sentence are re-quoted; the promotion values are unchanged.
- **2 Topstep Labs v2 files**: re-sourced from the Labs help article (today's Labs page no longer
  lists the drop), with every value replaced from the help article or the firm's Daily Loss Limit
  article: the EOD one-time fee changes to $119 (Static stays $149) and the DLL soft-lock wording
  comes from the Daily Loss Limit article. Tier 1 caps use the lower candidate (2 micros from the
  `$50K Static` Combine row) as declared assumptions (evaluation flat 0.2; funded ladder floor
  0.1, 2 micros above $2,000). The page's contradiction on intraday-vs-after-4:00-PM-CT payout
  requests is a material `not_modeled` entry `labs_daily_payout_intraday_request` (the engine
  evaluates payouts only at the rule-day close, 17:00 CT, so intraday requests are not simulated
  and their effect on results is unknown); the new net-positive-day gate is
  `min_profitable_days: 1`; `labs_drop_availability` records in `not_modeled` that whether the
  drop is still sold is unknown. Both files stay unverified.
- **Docs/tests/examples:** `rulesets/prop/topstep/RESEARCH.md` section 16 (new snapshots, value
  table, assumptions/conflicts/not_modeled and removed-page-only values), docs/COMPATIBILITY,
  ADR-0119, `tests/unit/test_prop_topstep_v2.py`, the INDEX count (`227` ruleset entries; the
  verified set is still exactly 47), and the current-rule example commands now use the v2 file
  (bench tests that reproduce old numbers stay on v1).
- **No golden fixture changed.** The only engine schema addition in this PR is the optional
  `news_restriction.cap_ladder` (omitted when absent), which changes no historical content hash or
  artifact bytes.

### Added: superseded ruleset versions are derived, listed and kept out of confirmation (ADR-0119)
- **`crucible prop list`** (text and JSON) derives `superseded`/`superseded_by` per
  `(firm, ruleset_id)` from the versions in the files (never written in the YAML); text appends
  `superseded by vN`. `crucible prop confirm --firm` selects only the latest version of each id
  and prints the superseded files it left out (`Left out (superseded): ... path -> latest (vN)`);
  `--json` reports `left_out`. Naming a superseded FILE explicitly (single or batch) is refused
  with an actionable message naming the latest file and the `--firm` alternative.
- **An evaluation on a superseded file** still runs; its `summary.json` and `manifest.json` gain a
  `superseded` block only in that case (newer version/file named), the CLI prints a `superseded:`
  line and `prop_report.md` labels it. No `schema_version` bump, no current-version artifact byte
  changes, no golden change, and results already computed on v1 stay loadable.
- **Tests:** `tests/integration/test_prop_confirm_batch.py` (derived list fields, latest-only
  selection and left-out print, explicit superseded refusal, latest accepted) and
  `tests/integration/test_futures_prop.py` (a superseded evaluation still runs and says so, a
  current version has no block).
- **Docs:** ADR-0119 (extended), `docs/modules/prop.md`, `docs/modules/cli.md`,
  `docs/modules/mcp_server.md`, `docs/COMPATIBILITY.md`.

### Added: a balance-dependent news contract cap (ADR-0119)
- **`news_restriction.cap_ladder`**: an optional `ScalingStep` ladder for `effect: contract_cap`,
  sharing the `min_balance_usd` rung reader and boundary semantics of a balance-keyed
  `scaling_plan`. With `contract_cap`, EXACTLY ONE of `cap_contracts` or `cap_ladder` is declared;
  `block` declares neither. The rung is read from the balance at the rule-day's close for the
  whole next rule-day (the first day reads the starting balance, a negative balance keeps the floor
  rung, a balance rising inside a day cannot raise the cap until the next rule-day). An absent
  `cap_ladder` is kept out of the canonical content, so every existing `ruleset_sha256` is
  unchanged; a declared ladder enters the hash. The confirm review, `prop validate` (JSON and
  readable `ladder:` line) and the JSON Schema show the ladder, and mutating any rung changes the
  review text.
- **Tests:** `tests/unit/test_prop_news_cap_ladder.py` (schema refusals, content-hash invariance
  against the INDEX lock, every rung and both sides of each boundary, the exact boundary, first
  day, negative balance, intraday rise, review rendering and mutation) and
  `tests/integration/test_prop_news_cap_ladder_overlay.py` (micros sharing the 0.1 weight, the
  cap rising only at the next rule-day, snapshot/restore and ADR-0116 fast/reference parity).
- **Docs:** ADR-0119 (new), `docs/modules/prop.md`, `docs/SCHEMAS.md`.

### Changed: 47 prop-firm rulesets are verified (one-off delegation, ADR-0107 section 2)
- On 2026-12-30 the owner delegated the review and the `crucible prop confirm` step, once, to a
  Claude Sonnet 5.6 agent. It confirmed all 44 `lucid` rulesets and the 3
  `fundednext-futures-flex-*` rulesets; each new `*.verification.yaml` names the agent in
  `confirmed_by`. The other 154 rulesets stay `unverified`, and the owner-only rule is unchanged.
- No ruleset file or content hash changed. `rulesets/prop/INDEX.json` now reports the 47 as
  `verified`. Results computed on them are no longer labelled `unverified_ruleset` and their prop
  verdict no longer carries the `ruleset_unverified` blocker; every other blocker still applies.

### Added: batch mode for `crucible prop confirm` (ADR-0118)
- **`crucible prop confirm`** now accepts a batch of one firm's rulesets: several `FILE`
  arguments or `--firm FIRM [--root DIR] [--exclude GLOB ...]` (a glob matching nothing, an empty
  selection, FILEs plus `--firm`, mixed firms and unverifiable/invalid files are refused before
  anything is printed). Every file is loaded and validated up front; already verified rulesets
  are skipped and listed as skipped; synthetic/incomplete-attribution rulesets refuse the batch by
  name. The review groups identical items (rule / pass condition / fee / not_modeled / conflict,
  compared on full content including phase, values, evidence, source and assumption) once with
  the rulesets they apply to (`all N` or the ids), prints the actual rule values and ruleset
  context (instruments, commissions, reset), then a per-ruleset line with id, version, size, full
  content hash and conflicts/assumptions/material-not_modeled counts. `--review` prints that same
  review with no TTY and writes nothing.
- **Confirmation** still requires a real TTY. The batch digest is the SHA-256 of the canonical
  sorted `(ruleset_id, version, ruleset_sha256)` list; the owner types the exact number of
  rulesets and the first 12 hex of the digest. After the prompts every file is reloaded and any
  content hash changed since display refuses the batch with nothing written. One ordinary sidecar
  is written per ruleset through `write_verification_sidecar` with a batch `confirmation_note`
  (count and full digest); a mid-write failure names what was written and what was not and a
  rerun skips the written ones. `--json` reports written sidecars, skipped ones and the batch
  digest. Single-file mode is unchanged and `prop confirm` stays absent from MCP.
- **Tests:** `tests/integration/test_prop_confirm_batch.py` (selection/refusals, mixed firms,
  invalid and synthetic files, skipped verified, grouping and values, review completeness over
  all 201 real rulesets read-only, `--review` without TTY, wrong count/digest, hash change between
  review and write, mid-write failure and rerun, sidecar verifies and tamper unverifies, single
  mode unchanged, CLI `--json`, no MCP confirm tool).
- **Docs:** ADR-0118 (new; amends ADR-0107 section 2 with a pointer), `docs/modules/cli.md`,
  `docs/modules/prop.md`, `docs/USAGE.md`, generated docs regenerated (`tools.docgen`).

### Changed: prop confirm batch review numbers rulesets and dedupes source URLs (ADR-0118)
- **`crucible prop confirm` batch review / `--review`** now numbers the rulesets in the
  Per ruleset list (`#1 ...`, sorted order, full sha256 retained) and says at the top that `#n`
  refers to that list. Everywhere else only those numbers appear, compressed as ranges
  (`-> #3-10, #15`, `all 26`, `all but #1-2`, `only in #1-2`). Each `source [S12]` header now owns
  its `quote:` and `url:` lines, with `-> #1-5` only when the source variant's members differ from
  the block's members; a source repeated within one phase prints the quote again but omits the URL
  (the Sources appendix keeps it). Tests cover numbering/ranges, source header and per-phase URL
  suppression, and swapping two rulesets' values changes the text; docs updated.

### Changed: prop confirm batch review is grouped readable text, not raw JSON (ADR-0118)
- **`crucible prop confirm` batch review / `--review`** now renders an internal grouped model as
  plain text wrapped at 100 columns instead of per-member JSON. Order: per-ruleset list first
  (id, version, size, full hash, conflict/assumption/material-not_modeled counts), then conflicts,
  "Assumptions to accept" (each distinct assumption with rationale and touched rules/rulesets;
  rules refer to it by name), material not_modeled, rules by phase, immaterial not_modeled,
  ruleset context by field, and a numbered Sources appendix (`[S12]`, each distinct source once;
  quote and URL next to each block, hashes/transcription data only in the appendix). Identities
  group by `(section, phase_id, rule/pass/fee, rule_id, kind)`, not_modeled by rule, conflicts by
  conflict id and context by field; shared fields print once, differing values (including
  descriptions, quotes, sources, evidence, assumptions and `(not set)`) print one line per
  distinct value with the rulesets it applies to, and scope is `all N`, `only in:` or `all but:`
  when shorter. Phase starting balance and limits are a separate short block. Null/empty/
  false-default fields are omitted with "fields not shown are not set" at the top. Confirmation
  prints a short recap (count, firm, conflict/assumption/material-not_modeled totals, digest)
  before the two prompts. Selection, digest, reload check, write logic and single-file mode are
  unchanged.
- **Tests:** `tests/integration/test_prop_confirm_batch.py` now proves structural completeness on
  every real ruleset of every firm (each ruleset/identity/field-path/value reconstructs from the
  model and every model entry renders), plus a parametrized single-value mutation test over a real
  ruleset; removed obsolete aliases `batch_review_lines`, `BatchResult.digest` and `list._files`.
- **Docs:** ADR-0118, `docs/modules/cli.md`, `docs/modules/prop.md`, `docs/USAGE.md`.

### Fixed: the null probe uses its run root's session calendar (ADR-0117)
- **`examples/null_probe/futures_signal.py`** placed bars against `calendar_for(DEFAULT_ROOT)`
  unconditionally, while `null_probe_config` accepts any supported root: a probe on a root whose
  CME schedule differs from ES (NKD trades on US holidays and has different holiday sessions) would
  silently place sessions on the wrong calendar. The signal takes a `root` param (default `ES`, so
  existing configs and ES results stay byte-identical; an unknown root is refused with the covered
  roots and "omit root to use ES"), places bars and session windows on `calendar_for(root)`, and
  `null_probe_config` writes `root` into `strategy.params` when it is not the default ES (omitted
  for ES, leaving `examples/futures/null_probe.yaml` unchanged). `probe_entries` takes the same
  `root` keyword (default ES).
- **Tests:** `tests/unit/test_null_probe.py` (NKD vs ES on 2024-01-01, where NKD trades and ES's
  next session opens that evening; lowercase normalization; `probe_entries` root; unknown root
  refusal; config builder carries NKD and omits the default ES).

### Fixed: the null probe entered a second trade in the evening session (ADR-0117)
- **`examples/null_probe/futures_signal.py`** kept its score nonzero from `10:00` New York until
  midnight New York (`tod >= entry_time`), so the CME evening session of the next trade date —
  which opens at `17:00` Chicago = `18:00` New York on the SAME New York date — saw a nonzero
  target and the simulator opened a second trade. On ES 2024 (seed 1, shipped cell) this was
  253 morning entries plus 199 evening entries (17:01 Chicago) instead of one entry per trade-date
  session; every evening trade ended at the bracket or at the midnight signal reset, not at
  11:55 Chicago. The engine is not at fault (`session.exit_at` is per trade date as documented,
  ADR-0091/ADR-0115): the probe now places bars in their CME trade-date session
  (`cme_sessions.assign_bars`), takes the FIRST bar closing at `entry_time` in each session as
  its entry (one row per trade-date session; a Monday-holiday split session enters on its first
  10:00 bar), and scores its direction from that bar through the session's close and 0 outside it.
  The direction draw (`default_rng([seed, entry bar's New York date])`) is unchanged; a bracket
  exit cannot re-enter the session and the evening open of the next trade date scores 0.
- **Null references are versioned and stale ones are refused.** `prop_null_reference.json` moves
  from `schema_version` 1 to 2; `load_null_reference` refuses a version 1 (or any non-current)
  file with an actionable error naming the path, the version found and required, the
  evening-reentry reason, and `crucible futures prop-null` as the rebuild command. Every earlier
  null pass probability and null bar is invalid (the extra trades were an anti-conservative cost
  drag on the null bar). `docs/COMPATIBILITY.md` records the bugfix and schema bump; no config
  field, engine code, run artifact schema or golden fixture changed (the prop-evaluation golden's
  `null_probe_manual` synthetic bars have no evening session and stay byte-identical).
- **Measured (ES 2024, seed 1, shipped cell):** 253 morning + 199 evening entries (452) before;
  253 morning + 0 evening after, one per trade-date session, artifact id moves
  `ART-fc4358dac5394022` -> `ART-bd020269809fea8c`, experiment id unchanged. One Topstep 50K
  null-probe prop evaluation (risk 0.005, H=60, manual, `upper_bound_v1`) keeps pass probability
  0.0, failure share 227/253 (89.7 %) and timeout share 0/253 on both sides, while the 251/253
  per-attempt `min_buffer_usd` values move because the evening trades are gone.
- **Tests:** `tests/unit/test_null_probe.py` (the reproduction across a Sunday open, the
  Presidents Day split session and the 2024-07-03/05 early close and reopen; one entry per
  trade-date session; the score held inside the session and 0 outside),
  `tests/integration/test_null_probe_run.py` (bracket target exit then rebound; the next trade
  date's evening session stays flat), `tests/unit/test_prop_verdict.py` (a version 1 reference is
  refused with the rebuild message); the lookahead harness
  `tests/lookahead/test_null_probe_poisoned_future.py` still passes; `tests/golden`
  `test_prop_evaluation_golden.py` unchanged and green.
- **Docs:** ADR-0117 (new; amends ADR-0111 through the new ADR), `docs/modules/experiments.md`,
  `docs/modules/prop.md`, `docs/USAGE.md`, `docs/GLOSSARY.md`, `docs/COMPATIBILITY.md`,
  `examples/futures/null_probe.yaml` comments, generated docs regenerated (`tools.docgen`).

### Faster prop evaluations with byte-identical results (ADR-0116)
- **Shared per-run preparation and a bar-skipping fast path.** `crucible/prop/attempt.py` prepares
  the run's tick-converted bars, schedule placement/close, validated targets, contract switches
  and whole-series spread/slippage tables once per process (`_AttemptInputs`, reused by
  `_CellRunner` in each worker); each phase slices those arrays instead of re-running `_window`
  and re-converting the Polars frames. `simulate_attempt` uses
  `crucible.execution.futures_sim._simulate_futures_fast`, which stops once the overlay closes,
  allocates no per-bar output arrays/frames for the prop path, skips flat no-op bars through
  `PropAccountOverlay.nothing_can_happen` and jumps between candidate bars (decision changes,
  rule-day changes, session closes, segment boundaries, rolls and forced-flat clocks). No result,
  config field, default, artifact schema or golden fixture changed. A private
  `crucible.prop.attempt._reference_path()` switch forces the original path and is carried into
  spawn pool workers through the initializer's arguments, so reference runs with `max_workers >= 2`
  also run the reference path.
- **Pool fixed cost cut.** The spawn pool now sends only the columns the prop attempt reads
  (bars/targets/rolls/raw) and writes the pickled pool inputs once to a private temp file that
  each worker initializer reads (cleaned in `finally`), instead of serialising ~73 MB per worker
  through `initargs`. `_cost_tables` looks up each unique Chicago minute once.
- **Profile and timing (ES 2024, H = 20, Topstep 50K, risk 0.005, seed 1, `upper_bound_v1`,
  manual).** One null-probe evaluation: 189.09 s -> 29.00 s in-process (6.5x) and 78.15 s ->
  17.78 s at 4 workers (4.4x). One `es_sma_cross` evaluation (2024-01-16..12-31): 104.02 s ->
  13.86 s in-process (7.5x) and 44.51 s -> 12.49 s at 4 workers (3.6x).
- **Identity proof.** 28 baseline evaluations (four rulesets x three risks x two seeds, both
  `es_sma_cross` rulesets, a `--cuts` evaluation and a C7e verdict/`prop-report` evaluation; 116
  files) hash byte-identically after the change; `max_workers=1` and `4` agree; the golden prop
  evaluation test is unchanged and green; `tests/property/test_prop_fast_path_identity.py` compares
  fast and reference `AttemptResult`s over random synthetic bars/targets/rulesets;
  `tests/unit/test_prop_skip_bar.py` pins the predicate's rule-day, early-close/halt, working-order,
  locked-target and timed-exit cases.

### Fixed: a null reference's window must match the evaluation's exactly
- **`crucible/prop/null_reference.py::check_match`** accepted a reference measured on a SUPERSET of
  the evaluation's window. A wider window's maximum pass probability is not an upper bound for a
  sub-window's (the module docstring already recorded that a sub-window's maximum cannot be assumed
  below a full-window one), so the "conservative" bar could be lower than the one that would have
  been measured on the evaluation's own starts. It now requires `start == start` and `end == end`,
  and the refusal names both windows and says to rebuild with `crucible futures prop-null` on
  exactly this window (ADR-0114, amended 2026-12-08). A verdict computed against a wider reference
  is not a conservative comparison; rebuild the reference on the evaluated window.
- **Tests:** `tests/unit/test_prop_verdict.py` (the working-year case, every non-identical window,
  the identical window).

### Fixed: a null reference records the evaluation's effective window
- **The recorded window is the EFFECTIVE one** in both artifacts: the first attempt start and the
  last trade date the data holds, after any data-driven narrowing of the requested window.
  `run_prop_evaluation`'s match keys and `run_prop_null_reference`'s document now use it, so a
  reference built on a request and an evaluation built on the same request agree even when the data
  starts later or ends earlier than the request. `summary.json` is unchanged and no golden fixture
  moves; existing reference files that hold a requested window must be rebuilt.
- **Tests:** `tests/integration/test_prop_verdict_wiring.py` (a request wider than the data gives a
  reference and an evaluation the same effective window).

### Fixed: a timed exit crossed an early close or a holiday halt
- **`crucible/data/cme_sessions.py::session_rule_masks`** resolved `session.exit_at` on the
  trade-date clock (`trade_date_instant`), which maps an `HH:MM` clock from the regime's 17:00
  evening open. A session that opens a day early — a Monday holiday's Sunday 17:00 open — got the
  clock a day late, so a position opened on the holiday morning was held across the early close or
  halt. On the 2024-02-20 ES trade date (Presidents Day) the null probe's 11:55 flat clock resolved
  to Tuesday 11:55, the Monday-morning bars carried no `force_flat`, and a position crossed the
  Monday 12:00 halt with +1,591.80 USD into the next rule day. The clock now resolves with
  `session_instant` (its first occurrence at or after the session's open), and every segment that
  closes at or before it — plus the segment containing it when it falls in that segment's final bar
  — is flattened by its close: decision at the penultimate scheduled bar, fill at the final bar's
  open. A normal session has one segment and is byte-identical (ADR-0115; `docs/TIMING.md` §7.1).
  Runs of the affected dates before this change were produced by buggy code. The 2024 ES dates with
  two segments are 2024-02-20, -05-28, -06-20, -07-05, -09-03 and -11-29; 2024-07-03, -11-29 and
  -12-24 close early. No golden fixture changed.
- **Tests:** `tests/unit/test_cme_sessions.py` (a synthetic two-segment early-close day before and
  inside the halt, the single-segment 2024-12-24 early close, the Thanksgiving halt, a normal day,
  and a property over representative sessions that no bar after the resolved instant is open and
  every segment closing before it is flat from its penultimate bar) and
  `tests/lookahead/test_futures_exit_at_prefix.py` (the masks at a bar never read a later bar).

### Fixed: an attempt could pass without its EOD profit target
- **`crucible/prop/overlay.py::_check_pass`** tested only the `evaluated: intraday` bucket on an
  intraday close, so a phase whose profit target was `evaluated: eod` could pass at any balance once
  its frequency-less conditions (`min_trading_days`, `consistency`) held. A $50,000 phase with a
  $1,000 EOD target and a two-day minimum passed on the first bar of the third rule-day at
  49,958.50, a loss, instead of waiting for the rule-day's close (ADR-0106 section 3 step 8,
  ADR-0107 section 9, amended 2026-12-05). The pass test is now the conjunction of EVERY pass
  condition at a point where each can be evaluated: any `evaluated: eod` condition holds the whole
  phase back to the rule-day's last bar; an intraday pass needs every condition to be intraday.
- **All prop pass probabilities published since C7b are overstated** for a ruleset that combines an
  `evaluated: eod` target with intraday or frequency-less pass conditions, and those runs are
  flagged as produced by buggy code. Bugfix golden change under `docs/COMPATIBILITY.md` section 6:
  `prop_evaluation_golden.json`'s `null_probe_manual` case now carries the mixed-frequency shape
  and is re-pinned (before: 10 passes / 4 fails / 2 censored of 16 starts; after: 0 / 5 / 7 / 4);
  every other golden case is byte-identical.
- **Tests:** `tests/unit/test_prop_pass_every_condition.py` (an EOD target is never skipped by an
  intraday minimum, an all-intraday phase still passes intraday, an EOD-only target passes only at
  the close) and `tests/property/test_prop_pass_conditions.py` (no pass with any pass condition
  failing at the pass instant).

### A conservative prop verdict and a null reference (C7e, ADR-0114)
- **`crucible futures prop --null-reference FILE`** attaches a `verdict` block to
  `summary.json` and compares the pass probability with the null bar: the maximum pass probability a
  zero-edge probe reached under the same ruleset, window, horizon, execution mode, cost assumption
  and participant profile, over a risk grid x seeds. The levels are the product vocabulary
  (`some_evidence | not_conclusive | no_edge_detected`); the compared interval is the summary's own
  bootstrap resample at `1 - 0.05 / max(1, effective_trials)` (C6's effective trials, with the
  registry's total as the conservative stand-in). Ten blockers cap the level at `not_conclusive`
  (`null_not_assessed`, `ruleset_unverified`, `material_rule_unmodeled`, compliance/eligibility,
  `few_independent_attempts`, `very_short_sample`, `not_above_null`, stress not assessed or fragile,
  cuts not assessed or an uneven calendar year, `estimate_not_conditional`); flags are reported and
  never block. Every current ruleset is unverified, so every current verdict is `not_conclusive`.
  Invariant I17 refuses a level that rises when a blocker is added.
- **`crucible futures prop-null --config PROBE.yaml --ruleset ... --horizon ... --execution-mode ...
  --seeds N --risks ...`** measures the reference (`prop_null_reference.json`) once per firm file
  and window: 60 full evaluations by default, run in a scratch directory and discarded. The
  reference records ruleset hash, window, H, mode, payout policy, cost-assumption hash, participant
  profile hash and a data fingerprint; a comparison with different keys is refused.
- **`crucible futures prop-report DIR`** renders `prop_report.md` from a sealed evaluation: verdict,
  probability against the bar, labels, stress, cuts and the session of fails, cash per attempt and
  provenance. No new number, deterministic.
- **Schema**: `summary.json` `schema_version` 2. The `verdict` block is additive (no key changed) but
  moves the bytes and the seal, so the prop golden's `summary.json` and manifest hashes are re-pinned
  once with that reason; `evaluation_id`, `attempts.parquet`, `prop_stress.parquet` and
  `prop_cuts.parquet` are unchanged. `crucible schema --kind prop-null-reference` is new.
- **Vocabulary**: `Flag` and `VERDICT_LEVELS` moved to `crucible/core/types.py` so the product
  summary and the prop verdict share one definition; `percentile_interval` moved to
  `crucible/core/stats.py`; `bracket_ticks` moved from the null-probe example into
  `crucible/prop/null_reference.py` so the CLI and the example share it.
- **MCP**: `null_reference` on `crucible_futures_prop`, and the tools `crucible_futures_prop_null`
  and `crucible_prop_report`.

### Cut a prop pass probability by year, regime, session and roll (ADR-0113)
- **`crucible futures prop --cuts FILE`** breaks the baseline's attempts into per-dimension cuts —
  calendar year/quarter, a causal volatility regime (an expanding tercile of realized volatility
  over a lookback ending the day BEFORE the start, never a full-sample percentile), a causal trend
  regime, the session of the terminal event (fails only) and roll exposure — and reports each cut
  with the same fields as the pooled result: the starts, the complete attempts, the five outcome
  counts, the conditional pass probability with its interval (the same seeded circular block
  bootstrap, restricted to the cut), the dominant failure rule, the median days to the terminal
  event and the mean net cash. A cut below `min_attempts` complete attempts reports `insufficient`;
  there is no threshold and no verdict.
- **Additive artifact**: `prop_cuts.parquet`, a `cuts` block in `summary.json` (with the
  session-of-fails breakdown) and the `terminal_trade_date` column on `attempts.parquet`, all
  written only with `--cuts` — without it the artifact and the evaluation id are byte-identical
  (the PR #42 golden passes unchanged).
- **New `crucible/prop/cuts.py`** holds the cuts file, the causal labelers and the per-cut tally;
  `docs/INVARIANTS.md` gains I16 (the per-cut counts sum to the pooled counts), registered and
  raised from `crucible/prop/cuts.py::check_partition`.

### Parallel prop attempts and a rule-day cache, without moving a byte (ADR-0112)
- **`run_prop_evaluation(..., max_workers=None)`** simulates the independent attempts in a spawn
  process pool and merges them in start-date order, never completion order, so the artifact is
  byte-identical for every worker count (`None` auto-sizes to every core once there are at least 64
  attempts; `1` is the in-process reference; `N >= 2` always spawns `N` workers). The same pool
  replays every non-parameter stress cell; a parameter cell re-prepares the signal and stays
  sequential (a different candidate, recorded as a C6 trial).
- **`crucible.prop.rules.local_day` and `day_instant_ns`** (the per-bar rule-day boundary
  arithmetic, the single hottest calls in the profile) now carry a bounded `lru_cache`, so the
  overlapping attempts' repeated `datetime`/`ZoneInfo` conversions become dict lookups;
  `clear_rule_day_cache()` drops both.
- **Measured on the null-probe cell** (Topstep 50K, 0.5 %, seed 1, ES 2024, H=20, 253 starts):
  one `run_prop_evaluation` drops from ~540 s to ~74 s (best of 3, 16 cores); the profiled baseline
  was 792 s with 93 % inside the per-bar overlay loop. The number is a pure measurement of the
  ruleset at a given risk cell (ADR-0111), never a strategy result.
- **Tests**: `tests/golden/test_prop_evaluation_golden.py` pins the byte-identical
  `attempts.parquet`, `summary.json`, `prop_stress.parquet` and manifest (minus the wall-clock
  `created_at`) across seven rule shapes, execution modes and a stress grid, and a worker-count test
  pins `max_workers=1` against `max_workers=2`. The golden is committed BEFORE the optimization and
  passes unchanged after every step.

### The null probe: a zero-edge signal that calibrates prop-firm rule harshness (ADR-0111)
- **`examples/null_probe/futures_signal.py`** is a `FuturesSignalFunction` with no edge by
  construction, a PROBE and never a strategy: one ES contract, exactly one entry per session,
  decided on the bar that closes at `entry_time` (`HH:MM`, default `10:00` `America/New_York`) and
  filled at the next bar's open (a session without that bar has no trade; the probe never enters
  late); long or short with probability 1/2 from `numpy.random.default_rng([seed, trade_date])`,
  so the direction reads no market data and is identical for a date whatever the window start; the
  position is held to a symmetric 1R bracket or the run's declared flat clock (`session.exit_at`,
  `11:55` Chicago = `12:55` New York: a fixed clock, because the data's MLK 2024 early close is not
  in the transcribed CME table).
- **The 1R bracket is derived, not literal**: `bracket_ticks(risk_fraction, account_size_usd,
  tick_value_usd)` is `round(risk_usd / tick_value)` whole ticks (Decimal, half up, refused below
  one tick) and `null_probe_config(...)` writes the whole run cell, so
  **`examples/futures/null_probe.yaml`** (50,000 USD at 0.5 % = 20 ES ticks) is that function's
  output and a test fails if the two drift apart.
- **Tests**: `tests/unit/test_null_probe.py` (determinism, window-start independence, a binomial
  bound on the 50/50 split, the nine hand-computed bracket cells 25K/50K/150K x 0.25/0.5/1 %, one
  entry per session, no trade without the entry bar, the example = the builder),
  `tests/integration/test_null_probe_run.py` (the run: one entry at the clock, the bracket exit
  inside the session, no fill on the session without the bar) and the lookahead harness
  `tests/lookahead/test_null_probe_poisoned_future.py` (a poisoned future changes no target, and a
  price-reading canary proves the poison has teeth).
- **Docs**: `docs/modules/experiments.md` (the probe on the futures signal bridge),
  `docs/USAGE.md` §14 (the calibration run), `docs/GLOSSARY.md` ("null probe"),
  `docs/EXTENSION_POINTS.md` (`FuturesSignalFunction` is `implemented`), and `docs/INVENTORY.md`
  regenerated (the doc generator now scans `examples/*/futures_signal.py`).

### A prop pass probability stressed against costs, slippage, delay and parameters (C7c, ADR-0110)
- **`crucible futures prop --stress GRID`** (and the `stress` option of the MCP
  `crucible_futures_prop`) replays the evaluation's SAME start dates under every cell of a grid and
  reports, per cell, what changed: the cost multiplier on the per-side cost actually charged (fixed
  fees excluded), extra adverse slippage ticks per market fill (clipped to the bar and counted), a
  one-bar execution delay, an optional fixed-fee multiplier and an optional parameter neighbourhood
  (each numeric `strategy.params` entry moved by +/-10%, one at a time). One-at-a-time around the
  baseline plus the joint worst corner; the values come from the grid file
  (`examples/futures/prop_stress_grid.yaml`), never from the engine.
- **Determinism.** Every cell uses the baseline's start dates and bootstrap seed (common random
  numbers) and records its bootstrap; two cells differ because of the stress. The grid's SHA-256
  joins the evaluation basis ONLY when a grid is given, so a run without `--stress` keeps its
  evaluation id, its three result files and its manifest byte for byte.
- **New artifact surface:** `prop_stress.parquet` (one row per scenario, cell and start) and a
  `stress` block in `summary.json` (`crucible schema --kind prop-stress`), written only with a grid.
  A cell inherits the baseline's labels (its probability is `conditional_pass_probability`, an
  `upper_bound` cost file stays `cost_bound: upper`); there is no threshold and no verdict.
- **Invariant I15** (`crucible/core/invariants.py`, `docs/INVARIANTS.md`): a higher cost or slippage
  never turns an attempt-level `fail` into a `pass` on the same path. A ruleset declaring a
  consistency share, a payout cap, a scaling plan or an activity requirement is excluded from the
  check and its rule ids are listed in the artifact.
- **A parameter cell counts as a C6 trial** (a different candidate): recorded with
  `mode = prop_stress_parameter`, it moves `unique_candidate_count`/`total_trials` and never
  `submission_count`. A cost or execution cell records no trial.
- Tests: `tests/unit/test_prop_stress_grid.py`, `tests/unit/test_futures_stress_axes.py`,
  `tests/integration/test_prop_stress.py`, `tests/property/test_prop_stress_monotone.py` and the
  delay case of `tests/lookahead/test_prop_overlay_lookahead.py`, with the hand-computed 1.25x/1.5x
  pass-to-fail flip at the exact bar.

### FTMO rulesets: the owner review's decisions applied (ADR-0107 amendment, 2026-11-27)
- **The six files are corrected in place** (all still `verification.status: unverified`, no
  `prop confirm`, no sidecar, version 1) and every question of `internal/reviews/ftmo.md`
  (F1-F22) is answered in `rulesets/prop/ftmo/RESEARCH.md` section 16 with where each decision
  landed. No rule VALUE moved; the round is declarations.
- **The four payout sentences are `supporting_sources` (F3)**: the per-size cap (2,500 / 3,000 /
  4,000 Growth, 5,000 / 6,000 / 8,000 Pro), the 90/10 ratio, the $20 minimum and the 50% / 100%
  withdrawable share, each verbatim with url and sha256, and `min_profit_since_last_usd: 0` is an
  `owner_decision` assumption (F17).
- **Both session-relative `flat_by` rules are `provisional_conservative` (F4)** with the absolute
  4:10 pm ET clock as a supporting source (on an early close it flattens earlier, the more
  restrictive reading, on BOTH phases); **`funded_inactivity`'s 60-day close is one too and the
  30-day warning is an immaterial `not_modeled` entry** (F5).
- **The automation ban is a second condition for automated runs (F18).** The unfair-advantage /
  HFT sentence is now `compliance_no_unfair_advantage_automation` (`action: block`, `materiality:
  material`, `automated` only), with "Automated trading is permitted." kept as the context; the old
  `not_modeled:hft_and_latency_arbitrage_ban` entry is removed. `practical_eligibility` is
  `eligible_conditional` in BOTH modes (F12): automated lists the copy-trading rule AND this ban,
  manual lists the copy-trading rule.
- **`cross_account_hedging` takes the cross-firm id and its condition (F10)** ("becomes material
  if several accounts, copy trading or coordinated strategies are simulated"), and the other four
  immaterial entries with a real condition state what would make them bind.
- **The material rules stay material (F6-F9)**; `clearing` and `other` stay `unknown` (F1, F2); the
  nine equity-index roots are the confirmed scope (F19); `eval_consistency`'s `<=` is confirmed on
  "does not represent more than 40%" (F20); `as_of` stays 2026-11-22 because the 2026-11-27 pages
  changed only a promotional banner (F22), and the offer is an open item, not a promotion (F13).
- **A test pins the declarations**: `tests/unit/test_prop_ftmo_rulesets.py` (13 tests over the six
  files: attribution counts, ids, kinds, assumptions, `becomes_immaterial_if`, the two conditions
  per mode, the consistency boundary and the instrument scope). `rulesets/prop/INDEX.json` is
  regenerated with the six new content hashes.
- **Engine findings F14-F16** are the three entries below; they change the reference run's fees,
  one estimate reason and `trading_days`, never a rule value.
- **Reference run (ES, 2024-01-02 .. 2024-12-31, H = 20, `upper_bound_v1`, both modes):** 253 starts
  (234 complete), 253 fail / 0 pass on `eval_max_drawdown`, `conditional_pass_probability` 0.0,
  estimate `partial` with no news-coverage reason, cost `upper` / cash `lower_bound`, mean net cash
  **-119.508547 USD** per complete attempt (from -225.286325 before F14), practical eligibility
  `eligible_conditional` with two conditions automated and one manual. The 2024-01-02
  first-session failure reports `trading_days` **1** (was 20) and a monthly fee of **119.00**
  (`rulesets/prop/ftmo/RESEARCH.md` section 16.1).
- **Docs:** `docs/modules/prop.md` (the fee window, the news-coverage reason, `trading_days`), ADR-0107
  (three amendments of 2026-11-27) and `docs/SCHEMAS.md` (the `fees_monthly_usd` comment).

### `trading_days` counts the days the phase lived, not the analyst's window (ADR-0107 amendment, 2026-11-27, FTMO F16)
- `PhaseOutcome.trading_days` was built from `dates[first : last + 1]`, where `last` is the analyst's
  H-day window end and never moves, so an attempt that failed in its first session reported one
  trading day per trade date of the horizon (20 on the packet's H = 20).
- The count now runs to the phase's terminal bar, read from `_terminal_bar` (the same helper the F14
  fee window uses): a pass records `passed_at`, a hard failure or timeout is the overlay's last
  event, a censored or still-running phase ends at the window's last bar. A first-session failure
  reports 1; a failure on the second of three sessions reports 2.
- `last_bar` and `min_buffer_usd` are unchanged, no artifact column, key or `schema_version` moves.
- Hand tests: `test_a_first_session_failure_reports_one_trading_day` and
  `test_the_count_is_the_days_elapsed_up_to_the_terminal_event` in
  `tests/integration/test_prop_attempt_accounting.py`.

### A news-coverage reason needs a news rule (ADR-0107 amendment, 2026-11-27, FTMO F15)
- `estimate_status` listed "the economic calendar does not cover the attempt period" whenever
  `news_covered` was not `True` and any unmodeled coverage row's id contained "news". No FTMO file
  declares a `news_restriction` rule (the firm allows news trading), but its discretionary
  `not_modeled: news_event_concentration` entry matched, so every attempt looked like a news gap.
- The reason is now listed only when `news_covered is False`, which `simulate_attempt` sets only
  when a news rule requested an event type the calendar does not cover. A ruleset with no news rule
  is never gapped; the `news_coverage_gaps` reason (an event with no release time) is unchanged.
- The FTMO reference run's `summary.json` estimate reasons lose the line and keep the four material
  unmodeled rules; no column, key or `schema_version` moves.
- Hand tests: `test_a_ruleset_with_no_news_rule_never_reports_a_calendar_gap` and
  `test_a_requested_event_type_without_coverage_still_reports_the_gap` (both in
  `tests/integration/test_prop_attempt_accounting.py`).

### The monthly subscription is charged to the attempt's terminal event (ADR-0107 amendment, 2026-11-27, FTMO F14)
- `simulate_attempt` passed the DATA window's last trade date to `_fees`, so a monthly subscription
  was charged for every calendar month of the analyst's H-day horizon: the FTMO reference run had
  209 of 253 attempts paying `2 x 119 = 238` although they failed on their first session.
- A monthly fee is now charged for every calendar month STARTED from the purchase up to and
  including the month of the attempt's terminal event (fail, pass, timeout or horizon end), and no
  month after it. A first-session failure pays one month; a censored attempt pays for the months it
  lived through. The reset and activation fees are unchanged.
- No column, key or `schema_version` moves. `fees_monthly_usd`, `fees_usd` and `net_cash_usd` fall
  (net cash rises) for every attempt that resolved before its horizon, by `119` per dropped month in
  the FTMO run (`209 x 119 / 253 = 98.30` USD per attempt on average).
- Hand tests: `tests/integration/test_prop_attempt_accounting.py` (first-session failure 119.00 not
  238.00; a failure on 2024-01-09 with the data running to 2024-03-08 pays 119.00; a censored start
  on 2024-01-08 ending 2024-03-08 pays 3 x 119.00 = 357.00).

### FundedNext rulesets: the owner review's decisions applied (ADR-0107 amendment, 2026-11-24)
- **The fifteen files are corrected in place** (all still `verification.status: unverified`, no
  `prop confirm`, no sidecar, version 1). Every question of `internal/reviews/fundednext.md` (F1-F25)
  is answered in `rulesets/prop/fundednext/RESEARCH.md` section 0; each decision is a named
  `assumption_kind: owner_decision` assumption whose rationale says "delegated to the coordinator
  2026-11-24", or a verbatim quote.
- **The reset-fee quote passes again (F20).** The 12 Challenge files dropped the zero-width space
  the page prints after "Your balance returns to the initial amount."; with it restored, all
  fifteen files pass `crucible prop validate <file> --snapshots-root ...` (534 attributions, 0
  quotes missing, 0 `synthetic`).
- **A discount is a promotion on the list price (F4, F21).** Flex carries the first-two-purchases
  price, Rapid Pro, Rapid Daily and Rapid Pro + Add-On the first-purchase price, Direct the
  first-purchase price, each gated on `account_purchase: new` plus a `purchase_ordinal` the run
  declares. The base is the HIGHEST published original or current price for the account, so four
  files moved (Rapid Pro and Rapid Daily 25K 125.99 -> 159.98, 100K 483.99 -> 499.98) and every
  published figure is recorded.
- **Two sentences the timing depended on are now sources (F2, F9).** The inactivity clock ("no trade
  is placed by 04:01:00 PM CT") and the rule-day reset ("It updates once per day at the end of the
  trading day (05:00 PM CT)", "Resets daily at 5:00 PM CT.") are `supporting_sources` on the rules
  whose timing they set, and the Rapid Pro consistency's current-cycle window cites the payout
  criteria's "current cycle" column.
- **Readings confirmed and declared (F5, F10, F11, F12, F13, F17, F22, F23, F25).**
  cross-account hedging becomes `immaterial` with its `becomes_immaterial_if`; the 3-day reward
  cadence counts trading days (`provisional_conservative`); the Rapid Pro and Rapid Daily funded
  maximum loss limit now locks at initial + $100 on the FIRST payout (`lock.on: [hwm,
  first_payout]`, `threshold_after_payout: lock_on_first_payout`, `provisional_conservative` — the
  more restrictive reading of a silent page, with `unchanged` recorded in `RESEARCH.md` because a
  scenario can only carry a contradiction); the lock level, the deactivation-as-failure, the
  profit target's end-of-day observation, Direct's cycle-balance denominator and both Flex payout
  caps are `owner_decision` assumptions.
- **The commission stays a gap (F7).** NinjaTrader's and Tradovate's public pricing pages were read:
  they agree with each other, publish three plan tiers per market class and state the amounts
  EXCLUDE the exchange, clearing and NFA fees, so no single per-root value holds. The rulesets are
  not split and `commission` stays a material gap on ES, MES and MNQ; after the cost-label fix
  above, every non-NQ attempt reports the cash statistic `unavailable`, which is correct.
- **`other` stays `unknown` (F8), the four-root universe is confirmed (F18), Legacy stays undrafted
  with the firm's discontinuation notice quoted (F19), and F14/F15/F16 stay `material`.** F1 (a
  `material` + `block` compliance rule making automated eligibility `eligible_conditional`) is an
  engine change, not a ruleset one: these files still carry no `effect: condition`, and with the
  Lucid round's amendment of ADR-0107 (2026-11-24) merged, `practical_eligibility` now lists one
  condition per applicable material block, so both execution modes of the reference run below
  report `eligible_conditional` (`challenge_compliance_copy_and_group_trading:
  copy_and_group_trading`, `funded_compliance_copy_and_group_trading: copy_and_group_trading`)
  instead of `eligible`.
- **Reference run (ES, 2024-01-17 .. 2024-12-31, H = 20, `upper_bound_v1`, automated and manual):**
  242 starts, 242 fails on `challenge_max_loss_limit`, 0 passes, `conditional_pass_probability`
  0.0, cash `unavailable` with the reason naming `commission`, `cost_bound: upper`, estimate
  `partial`, and practical eligibility `eligible_conditional` in BOTH modes with the two
  conditions above.
- **Docs:** `docs/modules/prop.md` (a scenario cannot carry a silent default; a promotion's
  `requires` has no range operator), `rulesets/prop/fundednext/RESEARCH.md` (the whole review round)
  and `rulesets/prop/INDEX.json` (regenerated).

### MFFU review round: the cost page's inclusion, promotions, supporting sources and re-quotes (ADR-0107 amendment)
- **Costs (F.1-F.5).** The instrument list's subtitle "Includes Contract Specifications,
  Commissions, and Trading Fees" is a firm statement of what its Total Cost Round Trip column
  contains, so `exchange` and `nfa` are `included` in all 20 MFFU files and `clearing` and `other`
  stay `unknown`.
  - Under `rulesets/prop/cost_assumptions/upper_bound_v1.yaml` one ES side moves from 5.36 to
    **3.34 USD** (2.34 + 0.50 + 0.50), and MES from 2.74 to 1.45.
  - `tests/unit/test_prop_mffu_rulesets.py` pins the arithmetic and the declarations.
- **Promotions (F.8).** Every published discount is a `promotion` on the evaluation fee it
  discounts, with the list price as the base:
  - CLUB 40% off any plan and 50% off the first evaluation, each quoting the file's own plan page;
  - the Builder 50K 30% and 40% pricing rows as their printed values.
  - `ends_on: unknown` where no end is stated; the 3 Studio files carry none because their fee's
    source page is gone.
- **Supporting sources (F.7, F.27, F.29, F.30).** The sentence a rule's action or timing rests on
  is now a `supporting_source`: the flat clock's auto-liquidation sentence and the CME session row,
  the drawdown locks, the news flatten example, the soft-pause DLL, the inactivity purchase date,
  and the copy-trading article.
- **Readings (F.9-F.12, F.20, F.24-F.28, F.31).**
  - `cross_account_hedging` states the fact that would make it material, including a copier across
    the trader's own accounts.
  - The two firm-specific assumptions are `provisional_conservative`; the session-relative flat and
    the inactivity `fail` are declared as `owner_decision` and `provisional_conservative`.
  - The Pro files carry the current "Excess profits beyond $100,000 Sim cap will be placed in
    Reserve Program, up to $5,000 per account" wording, the 60% in-buffer withdrawal and the dated
    active-account rule as `not_modeled` entries.
  - The consistency share stays primary; the page's `target / 2` example is declared `not_modeled`
    material because no field expresses it.
- **Re-quotes (F.34, F.35).** 25 attributions now quote a span that contains their own number, and
  the Pro 100K/150K post-payout locks quote their own cells. No value changed.
- **Automation (F.6) is the engine's, not the files'.** The change that landed with PR #36 makes a
  `material` + `block` compliance rule condition the eligibility of every mode it lists, so an MFFU
  run now reports `eligible_conditional` - 5 conditions for `automated`, 4 for `manual` - and no
  MFFU file needed an `effect: condition`. The Studio files stay `unverified` with a "do NOT
  confirm" decision because their only source answers 404, and the Signature successors are a
  recorded follow-up.

### A cost gap the assumption file leaves keeps the cash `unavailable` (ADR-0107 amendment, 2026-11-24)
- **The bug.** When a cost-assumption file left a component unpriced (the FundedNext review's case:
  the firm states a commission for NQ only, and ES's `commission` stayed a gap), every attempt
  recorded `cost_status: unavailable` with `cost_gaps: [commission]`, the sealed manifest listed
  `remaining_gaps: [commission]`, and `summary.json` still labelled the cash `lower_bound` with a
  mean and the reason "cost assumption 'upper-bound-v1' covered every cost gap".
- **The fix.** `crucible.prop.attempt.cash_estimate` takes the remaining `cost_gaps` and returns
  `unavailable` whenever one survives the assumption file, BEFORE it can reach `lower_bound` or
  `conditional`; its reason names each remaining component (`cost assumption 'upper-bound-v1' does
  not price commission, so the net cash is not a number`). A ceiling on some components is not a
  ceiling on the cost. A bound that prices every gap still yields `lower_bound`, and a
  `point_estimate` that prices every gap still yields `conditional`.
- **Every surface agrees.** `attempts.parquet` (`cash_estimate_status`, `cost_gaps`), `summary.json`
  (worst attempt status, no mean when unavailable), the `crucible futures prop` text (which now
  claims a `lower_bound` net cash only when the statistic carries that label) and the MCP tool
  (which returns the CLI's `--json` document). `UPPER_BOUND_REASON` reads `costs are an upper bound:
  the probability is pessimistic and any net cash under it is a lower bound`, true in both cases.
- **No schema change.** No column, key or `schema_version` moves; `experiments/manifests/` held no
  blessed reference run with either label, so no golden fixture was regenerated.
- **Docs:** `docs/modules/prop.md`, `docs/USAGE.md`, `docs/GLOSSARY.md`, ADR-0107 (2026-11-24
  amendment). Tests: the two hand-computed label cases plus one that pins summary, parquet, CLI text,
  CLI `--json` and the MCP document to the same `unavailable` label.

### Fathom C7b.1: participant profile, breach on fill, promotions, Topstep review decisions (ADR-0106, ADR-0107 amendments)
- **Participant profile.**
  - A run declares an immutable participant profile (dimension to value); its sha256 is in the
    manifest, the summary, every attempt row and the evaluation id.
  - Each fee row names the classification dimension it needs and is resolved against the
    profile. A missing or `unknown` dimension leaves that component a named gap; there is no
    default classification.
- **"other" fee rows.** Accepted only as a specific, named per-side charge from cmegroup.com,
  with:
  - its quote;
  - evidence that it applies;
  - a statement of why it is distinct from exchange, clearing and NFA.

  Refused: generic names, monthly or platform charges, an exchange row covering `other`, and
  duplicates.
- **Breach on fill.** An intraday loss threshold is tested after every fill and cost posting,
  flat or not, and fails at that fill. Previously a flat account below its maximum loss limit
  kept trading until its next position crossed it.
- **Blocked entries.** A blocked entry is attributed to the rule that blocked it
  (`session_entry_block`, `news_entry_block`), not to the size limit.
- **Promotions.**
  - A rule value may carry eligibility-gated promotions, applied only when the profile proves
    every requirement and the purchase date is inside the window.
  - An unknown end date never extends past the ruleset's `as_of`.
- **Assumption kinds.** Every assumption declares `section7_default`, `provisional_conservative`
  or `owner_decision`.
- **Topstep rulesets (26, all still unverified).** The owner's review decisions are applied:
  - the DLL doubled payout cap is a promotion over the standard cap;
  - XFA inactivity is a provisional conservative close on day 31;
  - Labs inactivity is sourced from the Labs page;
  - the Labs post-payout static drawdown is `not_modeled` (critical) instead of approximated by a
    trailing one;
  - the scope is TopstepX, without metals, as of 2026-11-22.
- **Ruleset lock.** A verified ruleset can never change. An unverified one may be corrected in
  place, and its owner confirmation is bound to the content hash.
- **Conditions on practical eligibility (round 2 of the Topstep review).**
  - A `compliance` rule may declare `effect: condition` with a required `condition` text: an
    obligation the simulation cannot prove, which the trader must meet.
  - Practical eligibility gains `eligible_conditional`, listing every applicable condition in
    `summary.json` and `attempts.parquet`. A mechanical pass under a condition is reported as
    `conditionally_valid_passes`, never as `practically_valid_passes`, and a
    `blocked_by_compliance` verdict still wins over a condition.
  - `practical_eligibility()` returns a `PracticalEligibility` (`status`, `conditions`, `blocker`)
    instead of a bare string.
- **What would change an unmodeled entry's materiality.** A `not_modeled` entry may declare
  `becomes_immaterial_if`: the audited fact that would let its materiality change. The declared
  materiality never changes by itself, and the condition is reported in `rule_coverage`, in
  `summary.json` (`unmodeled_rules`) and in the firm's `RESEARCH.md`.
- **Topstep rulesets (26, re-hashed in place, all still unverified).**
  - Automated trading becomes `eligible_conditional`: six `effect: condition` rules quoted from
    the TopstepX API Access article (API only in the Combine and the XFA, never a Live Funded
    Account; HFT prohibited; orders from the trader's personal device; no VPS/VPN/remote-server
    order entry; the algorithm stays subject to every rule).
  - The XFA scaling plan keeps `material`, is re-quoted to the article that makes it an XFA
    objective, names the saved ladder image and its sha256, and no longer reads as "the funded
    account has no contract limit".
  - Materialities: the 2% price-limit rule, the volatility position-limit tightening and the
    sub-minute scalping entry are material (each with the condition an audit would have to
    establish), the discretionary full-size news rule stays material, and cross-account hedging
    stays immaterial with the condition that would make it bind.
  - The payout policy's "at least $0.01 since your last Payout" gate is declared on every funded
    payout rule where it can bind; the Labs drops re-source the 90/10 split to their own page, keep
    $250 on the Daily Payout path (with $125 as the sensitivity), declare $125 on the 5 Winning
    Days path as an owner decision, and keep each variant's own maxima.
  - The Labs drops declare the page's own 90-calendar-day lifespan and 30-calendar-day inactivity
    in the evaluation phase, counting executed trades only, and no funded-phase inactivity the
    page does not publish.
- **Values printed only inside an image (ADR-0107 amendment, 2026-11-23).**
  - New evidence type `official_image_transcription`: a rule whose value is printed only in a saved
    picture carries the image's own sha256, its path under the private snapshots root, the values
    exactly as printed, and who transcribed them when. The evidence and the block must agree in both
    directions, and the block is all-or-nothing.
  - `crucible.prop.sources`: the evidence self-check as code. Every attribution's page hash must
    resolve to a saved file and its quote must appear in THAT page; an image transcription's file must
    hash to its declared sha256. `crucible prop validate <file> --snapshots-root DIR` runs it and
    refuses a mismatch (no more "the quotes verify" as a paragraph in a review). A transcription is
    never compared with page text: the numbers exist only in the picture.
  - `supporting_sources` on a rule (attributions that support its basis, timing or units without
    carrying its value) and `assumptions` (further named readings the one value depends on, each
    reported with the value).
- **`scaling_plan` balance tiers.** A step may be keyed on `min_balance_usd` (the absolute balance at
  the rule-day's close) instead of `min_profit_usd`; the first step may omit its threshold and is then
  the floor rung (so a zero or negative balance has a size); a balance ladder requires `basis:
  balance` and `evaluated: eod` and takes its rung boundary from its own `comparison` (`>=` upper
  rung, `>` lower rung). The profit form is unchanged, including its vestigial `comparison`.
- **Topstep XFA scaling-plan ladder (24 Trading Combine files, still unverified).**
  - The funded phase declares `xfa_max_contracts`, the ladder transcribed from the official image for
    its own size (50K: 2/3/5 lots; 100K: 3/4/5/10; 150K: 3/4/5/10/15), keyed on the balance, with the
    boundary in the LOWER rung, a floor tier for a zero or negative balance, and `clip` on excess.
  - The page quotes for the basis ("Your XFA starts at a $0 balance"), the timing ("Your max
    contracts do not increase mid-session"), the 10:1 mini/micro ratio and the 10-second excess
    tolerance are `supporting_sources`; three delegated decisions (boundary, negative balance, clip)
    are `assumption_kind: owner_decision` assumptions naming the delegation of 2026-11-23.
  - `xfa_scaling_plan_ladder` leaves `not_modeled` in those 24 files and stays in the 2 Labs files,
    where the article's table is not extrapolated to the Labs XFA.
  - The Trading Combine's maximum position size is never the XFA limit, and nothing in a funded
    phase changes size mid-session.

### A preliminary cross-firm cost: the versioned upper-bound cost-assumption file (ADR-0107 amendment, 2026-11-23)
- **`kind` on a cost-assumption file (REQUIRED): `point_estimate` or `upper_bound`.**
  - `point_estimate` keeps the meaning: the owner's best single figure, and an amount on a cost
    the firm already has is refused.
  - `upper_bound` states ceilings, fills only the gaps a firm's own sources leave, and skips (never
    charges, never refuses) an amount on an `included` component, one the fee dataset priced or a
    commission the firm states.
  - Existing fixtures gained `kind: point_estimate`; a file without it is refused by name.
- **`rulesets/prop/cost_assumptions/upper_bound_v1.yaml`.** The owner's explicit, unverified bound
  per root and component (ES/NQ/YM/RTY: exchange 2.00, clearing 0.50, NFA 0.02, other 0.50; NKD:
  3.00, 0.50, 0.02, 0.50; MES/MNQ/MYM/M2K: 0.60, 0.25, 0.02, 0.25 USD per contract per side), with
  the rationale per row in its evidence. Hashed like a ruleset: an INDEX.json entry of kind
  `cost_assumption` plus the run's summary, manifest and attempt rows. A change is a new file
  (`upper_bound_v2.yaml`), never an edit in place. It is not a fee table and never feeds
  `exchange_fees_v1`.
- **Labels under an upper-bound file.** `cost_bound: upper` in `summary.json` (top level and every
  scenario) and in every `attempts.parquet` row; the cash statistic is `lower_bound`
  (`cash.status`, `cash_estimate_status`); the pass probability reasons carry `costs are an upper
  bound: the probability and the net cash are pessimistic (lower bounds) under it`; every report
  carries the comparability note (`firms with fewer sourced cost components receive more of the
  bound, so cross-firm comparisons under it are pessimistic for the less documented firms`). The
  estimate stays `conditional`, never `complete`.
- **The per-firm cost-component table is unchanged:** no ruleset value, hash or verification status
  moved. `crucible prop list` keeps listing rulesets only, and the new directory is excluded from it.
- **Docs:** `docs/modules/prop.md`, `docs/USAGE.md` (how to run the analysis and read the labels),
  `docs/GLOSSARY.md` (upper-bound cost assumption), `docs/data/cme-exchange-fees.md` (the file is
  not the fee table) and `docs/SCHEMAS.md` (the new columns and keys).

### CI shape: shard the suite across runners, prove the shards add up (ADR-0109)
- **One run per change.** `on: push: branches: [main]` plus `pull_request` (a PR branch used to run
  the whole workflow twice) with `concurrency` + `cancel-in-progress`, so a superseded push stops
  instead of queueing.
- **The suite is sharded across runners, not only across cores.** `pytest-split` gives 6 shards on
  ubuntu and macOS and 8 on Windows, each on `-n auto --dist loadscope`; every shard is a runner of
  its own, so the full suite still runs on every OS for every PR.
- **`tools/check_shards.py` and the `shard-union` job prove it**: each shard uploads the JUnit report
  of what it ran, and the union of those reports must *be* the whole suite, per OS (no gap, no
  duplicate). A `-k`/`--deselect` on a shard fails the PR.
- **`.test_durations`** is committed and refreshed from ubuntu by a `workflow_dispatch` job; a stale
  file only unbalances the shards.
- **The code fingerprint is pinned once per test session** (0.143 s per backtest, ~21 s of the serial
  suite). Production behaviour is unchanged and the overwrite guard still catches an edit between two
  runs.
- Each job's `timeout-minutes` is a budget at about 2x its measured p95, not a widened limit.
- Measured on three green runs: the workflow went from 7.2 min p50 / 12.4 min p95 to
  3:52 / 4:22 / 4:53 (median 4:22). The 2-minute target is not met; ADR-0109 records why (one
  durations file for three different runners, the ~20-job concurrency ceiling, per-job fixed cost,
  and the union job's tail).
- **Amendment (ADR-0109): one durations file per OS, and a plan that fits in one wave.** The single
  ubuntu-derived file left macOS and Windows shards 1.2-1.8x over plan; there are now three
  (`.test_durations.ubuntu|macos|windows`, one `durations` matrix job each) and 6/3/6 shards, so the
  workflow runs 18 jobs at once instead of 23 and no shard waits for a slot (every ubuntu and Windows
  shard starts in 2-3 s). Measured on the final shape: 4:01, 6:53 and 12:53 of workflow wall, with
  `checks` 33-52 s, `shard-union` 24-32 s and `clean-install` 18-20 s. macOS is the tail and the
  reason the 2-minute target is still out of reach: its ~600 s suite over the 3 runners the pool
  gives is ~200 s a shard, and on 2026-11-24 a macOS job waited 604 s (or was cancelled with no
  runner) while every other shard started in 3 s.

### One seed for the whole sharded run (ADR-0109 amendment 2)
- The shard jobs now run with `--randomly-seed=${{ github.run_id }}`: `pytest-split` assigns tests by
  their position in the shuffled collection, so per-process seeds let two shards take the same test
  (and skip another) whenever a test is missing from the durations file -- which is what a PR that
  adds one does. One seed per run keeps the order random, differs per run, and keeps the partition
  exact; `tests/unit/test_ci_shard_plan.py` pins it.

### Faster, order-independent test suite (ADR-0108)
- **The suite runs in random order** (`pytest-randomly`, a dev dependency) and prints its seed;
  three seeds must pass before work is handed back (`AGENTS.md` §7, `tests/README.md` §3). A test
  that only passes in one order is a bug in the test and is fixed at its root — nothing is retried,
  skipped, deselected or weakened, and the collected count is unchanged.
- **No test spends wall-clock time sleeping.** `econ_events.fetch_raw` pauses between pages only
  for the real transport: an injected `transport` is a seam, not a crawl (18 s per fetching test).
- **Repeated expensive work is shared, not rebuilt.** The futures walk-forward of
  `test_futures_walkforward.py` runs once per module (12 tests read it; the re-run test copies the
  artifacts root first), saving 32 s.
- **`rulesets/prop/INDEX.json` is parsed by libyaml** when PyYAML ships it
  (`crucible/prop/_yaml.py`, falling back to `SafeLoader`): 8.5 s -> 0.8 s for the 201-file registry,
  which was the whole cost of `python -m tools.docgen --check` and of `crucible prop list`. Both
  loaders are pinned to agree on every shipped ruleset.
- Measured on the same machine (3,136 collected tests before, 3,139 after: three new tests):
  serial 1065 s -> 919 s, `-n 4 --dist loadscope` 371 s -> 301-336 s over four runs. `--dist
  loadscope` stays, re-measured against `worksteal` (328/352/308 s), `loadfile` (352 s) and `load`
  (504 s).

### Fathom C7b: firm rulesets and prop evaluation over a futures run (ADR-0107)
- **201 sourced firm rulesets.**
  - Files `rulesets/prop/<firm>/` cover Topstep, Apex, MyFundedFutures, Lucid, FTMO and FundedNext.
    They include every futures product currently sold, with every size and every rule-, fee- or
    platform-changing variant.
  - All are `unverified`. Every value carries an official URL, a verbatim quote, a page snapshot
    hash and a retrieval time.
  - `RESEARCH.md` per firm holds the product matrix, conflicts, assumptions and an owner review
    checklist.
  - `rulesets/prop/INDEX.json` hash-locks every version and is append-only.
  - Verification is a sidecar bound to the content hash. Only the owner writes it, with
    `crucible prop confirm` (TTY only).
- **Ruleset schema 2.**
  - Every rule declares its metric and basis, threshold, observation frequency, reset, comparison
    and action, with no defaults.
  - Evidence types are `official_quote`, `owner_provided`, `assumption` and
    `conflict_resolution`.
  - Conflicts keep both sources and generate sensitivity scenarios.
  - Day units are explicit. `unlimited`, `unknown` and `not_modeled` are distinct, and numeric
    sentinels are refused.
  - Commissions per root are declared, and each cost component (exchange, clearing, NFA, other)
    is declared separately as `included`, `excluded` or `unknown`, with its evidence. Cost
    statistics are `complete` only when no component is unknown or unpriced.
  - An unpriced gap is priced only by an explicit cost-assumption file (unverified, hashed, per
    root and component, added to the cost). The result is then `conditional`.
  - Owner-provided CME fee files record the source URL, effective dates, root, participant type
    and the components each amount covers. Lookups are historical and per root, with no
    extrapolation across contracts.
  - Compliance rules feed practical eligibility (for example, a critical automation ban).
  - The account lifecycle is a state machine (payout cycles, post-payout effects).
- **New vocabulary.**
  - Payouts:
    - caps that are a number, `unknown` (paid as an upper bound) or `unlimited`;
    - caps by payout index, as a percentage of the balance or as a share of the withdrawable;
    - windows since the last payout;
    - cycle goals and a first-payout gate;
    - payout groups;
    - a minimum new-profit share.
  - Trailing: a separate high-water-mark basis, and multi-trigger locks.
  - Daily loss: tiered and ratcheting limits.
  - Scaling: `on_excess`.
  - Other rules:
    - daily profit cap;
    - session-relative flat, which blocks entries until the session close;
    - inactivity and activity requirements;
    - monthly and reset fees;
    - news restrictions (block or contract cap).
- **New data.**
  - `econ_events_v1` and `v2` hold FOMC statements, press conferences and minutes, CPI, PPI and
    NFP from federalreserve.gov and bls.gov.
  - An event without a stated time is a coverage gap, never a window at an invented time.
  - `exchange_fees_v1` holds the official NFA rows. CME exchange fees are taken only from
    owner-provided files.
- **Prop evaluation.** `crucible futures prop` (and `crucible_futures_prop`):
  - One causal signal, and attempts on every eligible start date.
  - Outcomes are `pass`, `fail`, `timeout`, `horizon` and `censored`.
  - `p` is computed over complete starts, with bounds for the censored starts.
  - A seeded circular block bootstrap uses blocks of at least H days.
  - `pass_probability` is reported only when nothing is unmodeled, unverified or uncosted.
    Otherwise it is `conditional_pass_probability` with `definitive: false` and the reasons.
  - Practical eligibility is reported separately.
  - The sealed artifact is `PRP-`. It is not a trial.
- **Fixes found during C7b.**
  - An EOD-evaluated pass condition is now tested only at the rule-day's last scheduled bar.
  - Days to pass are measured from the attempt's own start.
- **Scope:** no verdict (C7e). Market data stay before 2025-01-01 and the vault is closed. Current
  rules on pre-2025 data are labelled a counterfactual application.

### Fathom C7a: generic prop-firm rule engine (ADR-0106)
- **The rules run inside the simulation, bar by bar.**
  - `simulate_futures` gains an optional `account` (the `AccountOverlay` Protocol in
    `crucible/execution/interfaces.py`).
  - Without an account, the output is unchanged byte for byte, so every golden and run id is
    unchanged.
  - With an account, the per-bar order is fixed:
    1. rule-day transition and the gap-at-open test;
    2. forced flat;
    3. admission (contract limit by contract weight, scaling plan, locks);
    4. the favourable extreme, then the adverse walk, which merges lot stops and breach prices in
       path order;
    5. the close, with the EOD rules and the pass conditions.
- **Conservative OHLC semantics (`high_before_low_conservative`).**
  - An intraday high-water mark moves on the favourable extreme before the adverse extreme is
    tested.
  - Both are applied together, as a declared approximation biased against passing.
  - A breach or stop touched in a bar blocks that bar's targets.
- **Breaches liquidate at market, never at a guaranteed threshold fill.**
  - A breach fills at the first tick against the strategy, at the open when the bar gapped, or at
    the close for an EOD-evaluated breach.
  - It pays spread and slippage, plus `liquidation_extra_slippage_ticks` charged as a cost.
  - Fills stay inside the bar.
- **The new package `crucible/prop/` holds the engine.**
  - Rulesets are versioned and immutable, with a per-rule source attribution (URL, quote, snapshot
    hash, retrieval time).
  - A ruleset stays `unverified` until the owner confirms it.
  - Rule kinds: profit target, static, trailing (intraday or EOD, with lock) and daily-loss
    thresholds, each with a required `evaluated`; max contracts; scaling plan; flat-by; minimum
    trading days; consistency; time limit; fees; payouts.
  - Phases run in order, each with a fresh, flat account.
  - Rules the engine cannot express are declared `not_modeled` with a materiality.
  - `simulate_attempt` returns `pass`, `fail`, `timeout` or `censored`. The result also carries the
    breached rule, the minimum buffer, `rule_coverage`, `evaluation_status`, `material_unmodeled`
    and `counterfactual_application`.
  - It contains no firm values: a test checks that no firm name appears in `crucible/`.
- **Entry points:** `crucible prop validate`, `crucible schema --kind prop-ruleset|prop-attempt`,
  and the MCP tools `crucible_prop_validate` and `crucible_prop_schema`.
- **Scope:** synthetic rulesets only. Firm rulesets, attempt sequences and pass probability are
  C7b; no verdict before C7e.

### Fathom C6c: futures holdout vault (ADR-0105)
- **The protected period.**
  - Globex trade dates from 2025-01-01, open-ended.
  - The universe is ES, NQ, YM, RTY and NKD.
  - The scope is the family, so creating another family does not bypass it. A single-root vault
    must be declared explicitly.
  - The period was chosen after the 2026-11-19 exposure audit. It has no strategy-level exposure;
    the residual exposure (the simulator acceptance path and the integrity counts) is documented.
- **Data-layer guard** (`crucible.data.vault.VaultGuard`).
  - `ParquetDataStore.read` and `data_path` consult it on every construction path.
  - A read of a protected root whose `as_of` reaches the vault start (2024-12-31 23:00 UTC, the
    17:00 CT open of the 2025-01-01 session) raises `VaultLockedError`. So does access to a whole
    file.
  - A `metadata` access (counts, hashes and date bounds) is still allowed for the catalog.
  - Every attempt is appended to a persistent access log.
  - The declaration lives in the store root and in the Crucible home, and is enforced if either
    copy exists. It can only be widened.
- **Protocol** (`crucible vault declare|status|register|authorize|evaluate|log|set-admin`).
  - A registration (`VR-`) records the full config hash, the dataset hashes, the candidate id and
    the window.
  - Authorization needs the human admin token. It is checked against a salted scrypt hash that
    `set-admin` writes outside the repository, from interactive TTY input only. The token is never
    generated or stored in clear.
  - Each registration allows one evaluation.
    - The open counter is incremented before any data is read, so a crash still consumes the
      evaluation.
    - The config hash is re-checked.
    - The result is sealed under `VAULT/<VR->`.
    - A second evaluation is refused and logged.
  - Results stay hidden until the evaluation has run. `compare` and `trials` exclude vault
    artifacts unless asked explicitly.
  - The MCP server exposes only `status`, `register` and `log`.
- **Read horizon.** Futures runs now read up to the close of `window.end` instead of an
  open-ended `as_of`. The rows read and the results are unchanged; on real ES, `es_zscore_reversion`
  still gives 2,167 fills and a final equity of 6,526.5.
- **Tests.**
  - The test suite runs with a throwaway Crucible home (`tests/conftest.py`).
  - The real-data benches (simulator acceptance, continuous builds) now stop before 2025.
- **Consequence.** Once the vault is declared, rebuilding a continuous dataset of a protected root,
  which reads the whole raw series, is refused like any other read that reaches the vault.

### Fathom C6b: effective trials, supplementary DSR and PBO on futures candidate panels (ADR-0104)
- **Effective trials** (`crucible.validation.effective_trials`, numpy only).
  - Agglomerative clustering with average linkage on `d = sqrt((1 − ρ)/2)`, with a default
    threshold of ρ* = 0.5. Ties go to the lexicographically smallest pair.
  - Every report includes a sensitivity table for ρ* ∈ {0.3, 0.5, 0.7, 0.9}.
  - The result is labelled an estimator: threshold-dependent, and not a count of independent
    hypotheses.
  - The correlations follow the C5c rules: intersection of trade dates, equal comparison keys and a
    minimum overlap.
  - If any pair lacks a valid correlation, the estimate is `unavailable` and the reasons are listed.
    No value is substituted.
- **Supplementary DSR.**
  - `dsr_effective_trials` uses the same Sharpe and dispersion as the primary DSR, with N replaced by
    the effective count.
  - It is reported under `supplementary`. The primary `dsr` over `total_trials` is unchanged and
    remains the conservative result.
  - It never feeds a verdict, which stays `robustness_not_assessed`.
- **Entry points.** `crucible futures trials --family F`, the MCP tool `crucible_futures_trials` and
  `schema --kind futures-trials`. They write `EFT-<id>/trials.json` with the counts, the candidates,
  the pairs, the estimator and the sensitivity table.
- **PBO by CSCV.**
  - **On a batch.** The panel is the distinct candidates, and every candidate must have an
    identical set of trade dates. Otherwise PBO is `unavailable`.
  - **On a walk-forward.** It uses a separate full-window panel with one run per candidate, never
    the selected OOS path.
  - The option is `pbo: {n_groups}`, which must be even and at least 4.
  - Panel runs are recorded as trials with `mode = 'pbo_panel'`. They do not change
    `submission_count` or `total_trials`.
- **Fix: a sealed `commission_only` config now reloads.** The canonical dump no longer writes the
  unset spread and slippage ticks.
  - Before this, comparisons and the estimator marked screen-fidelity runs `unverified`.
  - The config hash and the run ids do not change; only those runs' `config.yaml` bytes do.
  - A reload failure is now reported as `config_reload_failed: <error>`.

### Fathom C6a: futures statistics (ADR-0103)
- **Inferential statistics begin; the verdict does not.**
  - Every futures output keeps `verdict_level: null`, now with
    `verdict_reason.code = "robustness_not_assessed"`. This covers the run document, `batch.json`,
    `walkforward.json` and `cross_run.json`.
  - No edge is stated before C7.
- **Daily returns on fixed capital** (`crucible.experiments.futures_stats`).
  - `(closing_equity_t − closing_equity_{t−1}) / initial_capital`, with marked P&L and all costs
    counted once.
  - A session with no position is a real zero. A missing session is excluded and counted in
    `missing_sessions`, never zero-filled.
  - One function serves standalone runs, batch candidates, walk-forward OOS and comparisons.
- **New metrics.**
  - The per-period Sharpe, which feeds PSR and DSR, and an annualized Sharpe (√252) for
    presentation only, its convention recorded in the manifest.
  - Mean daily return.
  - PSR with the skew and kurtosis correction (`validation.dsr.probabilistic_sharpe_ratio`, now
    public).
  - DSR deflated by the family's `total_trials`, null with a reason below two candidate Sharpes.
- **Seeded circular block bootstrap intervals.**
  - The manifest records the RNG (PCG64), seed, block-length policy, block length, resamples and
    confidence.
  - Each seed is derived from the artifact id and the statistic name, so results do not depend on
    execution order or parallelism.
- **Information coefficient.** The daily Spearman correlation of the expression score with the
  `h`-bar forward return on the signal series. Pairs that cross a session edge or a roll are
  dropped, and a day with fewer than 10 pairs has no IC. Mean IC comes with an interval, and IC is
  also given per month.
- **Candidate identity and trial counts.**
  - `CND-<16 hex>` covers the strategy (structure and parameterization), size, root, datasets,
    execution, costs, effective fidelity, session and signal. It excludes window, warm-up, name,
    family, capital and statistics.
  - The registry gains additive columns (`trials.candidate_id`, `trials.n_obs`, `trials.seq`,
    `submissions.candidate_id`).
  - It reports `submission_count`, `unique_candidate_count` and `total_trials`. A duplicate is
    recorded but never counted twice, and a candidate evaluated across walk-forward folds counts
    once.
- **Configuration.** `FuturesRunConfig.statistics` takes `ic_horizon_bars`, `resamples` and
  `confidence`.
- **Compatibility.** The new section renames every futures run id, because the config hash dumps
  defaults. A futures trial's period is now one trade date. Simulation results are unchanged.
- **Test fix.** `test_product_backtest.py::test_a_second_variant_is_a_second_trial` no longer
  depends on test order.

### Fathom C5c: futures cross-run metrics and descriptive daily P&L correlation (ADR-0102)
- **C5 stays descriptive.** No Sharpe, IC, PSR, DSR, p-values, confidence intervals, significance
  or ranking by a statistic is added. Every metric and correlation keeps
  `assessment: "descriptive"` with null intervals, and the verdict stays `not_assessed`. C6 is the
  first stage that may add inference.
- **Entry points:** `crucible futures compare --target ID`, the MCP tool `crucible_futures_compare`
  and `crucible schema --kind futures-compare`. The target and the pool members are sealed futures
  runs (`FUT-`) and walk-forwards (`WFA-`, whose series is the concatenated OOS).
- **Metrics per member.**
  - P&L: `marked_pnl_usd` and `realized_pnl_usd`.
  - Costs, closing drawdown and intraday drawdown.
  - Trades: position episodes, where a long-to-short flip counts as two.
  - Fills, turnover in contracts (total and per trade date), and days in market.
  - Window stability: net P&L per calendar month, with the counts of positive, negative and flat
    months, plus per-fold OOS P&L for a walk-forward.
- **Correlation.**
  - It is Pearson's correlation of the daily marked P&L over the intersection of trade dates only.
    A missing date is excluded, never treated as zero.
  - Fewer than `--min-overlap` overlapping dates (default 20, floor 10) gives
    `insufficient_overlap`. A constant series gives `constant_series`. Neither has a value.
  - Only members with an equal comparison key are correlated. The key covers the simulator
    version, fidelity, execution, session and signal input. Other pairs are `incompatible`, and
    the differing keys are listed.
  - A member whose seal fails is listed as `unverified`.
- **Output.** `cross_run.json` goes under `CMP-<16 hex>/`, outside every sealed run. The pool is
  sorted by id, never by correlation.
- **Example.** The two shipped ES examples are `incompatible`, because their bracket tick settings
  differ.

### Fathom C5b: futures walk-forward with constrained in-sample selection and concatenated OOS (ADR-0101)
- **C5 stays descriptive.** No Sharpe, IC, PSR, DSR, p-values, confidence intervals or statistical
  edge claims are added. Every metric keeps `assessment: "descriptive"` with null intervals, and
  the verdict stays `not_assessed`. C6 is the first stage that may introduce them.
- **Signal warm-up** (`window.warmup_trade_dates`, default 0).
  - The run reads the N Globex trade dates before `window.start` to compute the signal only. The
    warm-up produces no fill, mark, ledger row, position or roll.
  - A warm-up that does not cover the expression's warm-up bars is refused.
  - The manifest gains an additive `warmup` block.
  - With 0, every output is unchanged.
- **Walk-forward** (`crucible futures walkforward --config FILE`, the MCP tool
  `crucible_futures_walkforward` and `crucible schema --kind futures-walkforward`).
  - Folds are counted in trade dates, `rolling` or `anchored`. Test windows are contiguous and
    never overlap; a remainder is reported as `unused_trade_dates`.
  - Every candidate runs on the training window under the base config; only the strategy changes.
  - A candidate is eligible only if its training run meets every constraint:
    `max_intraday_drawdown_usd` (required), and optionally `min_equity_usd`, `max_fills` and
    `max_time_in_market`.
  - The selection is the largest training net P&L among the eligible candidates, with ties going
    to the earliest submission.
  - A fold with no eligible candidate is evaluated flat, with status `no_eligible_candidate`.
  - The selected candidate runs on the following test window only.
  - A position open at a test window's last bar is charged one side of the run's per-contract cost
    (`terminal_exit_cost_usd`). Every fold therefore starts and ends flat.
- **Outputs.** `walkforward.json` (`WFA-<16 hex>`, schema_version 1) and `oos_daily.parquet`.
  - The `oos` summary is computed only from the concatenated test-window series. A fold's OOS P&L
    is its marked P&L minus its terminal exit cost.
  - `window_stability` lists each fold's OOS P&L and counts folds that are positive, negative or
    flat.
  - Training results are kept under `in_sample_audit`, each marked `in_sample: true`, and never
    under `oos`.
  - Every training candidate is recorded in `submissions`, with the walk-forward id as the batch id.
- **Compatibility: every futures run id changes again.** `FuturesWindow` gained
  `warmup_trade_dates`, and the config hash dumps defaults. Results at warm-up 0 do not change.
- **Example.** `examples/futures/es_walkforward_screen.yaml` covers ES from January to June 2024 at
  15m with commission-only costs: 3 candidates, train 20 and test 10 trade dates, warm-up 5. It
  produces 10 folds, two of them with no eligible candidate. Its base sets
  `allow_unverified_sessions`, because the 2024-01-15 early close has no verified final bar.

### Fathom C5a: futures fidelity levels and batch evaluation (ADR-0100)
- **C5 stays descriptive.** No Sharpe, IC, PSR, DSR, p-values, confidence intervals or statistical
  edge claims are added. Every metric keeps `assessment: "descriptive"` with null intervals, and
  every verdict stays null with reason `not_assessed`. C6 is the first stage that may introduce
  them.
- **Causal session-bounded resampling** (`crucible.data.resample.resample_session_bars`).
  - It builds 5m and 15m bars from 1m bars. A bucket collects the bar ends in `(k·m, (k+1)·m]` and
    is clipped to its CME trade-date session, so no bar spans the maintenance break or a session
    edge.
  - Off-schedule bars are dropped and counted, and an empty bucket produces no bar.
  - `available_at` is the later of the bucket label and its constituents' `available_at`.
  - A bucket that mixes contracts is refused.
- **Fidelity in the futures run.** The new `fidelity` field takes `resolution` (`1m`, `5m` or
  `15m`), `cost_detail` (`full` or `commission_only`) and an optional `preset` (`screen`,
  `standard` or `full`). `FIDELITY_TABLE_VERSION` is "1".
  - A preset that contradicts an explicit field is refused.
  - `commission_only` refuses explicitly non-zero spread or slippage ticks, and the manifest
    records it as an optimistic approximation.
  - The manifest and the futures document gain an additive `fidelity` block. Neither
    `schema_version` changes.
  - A coarse run refuses a partial (session-clipped) bucket. None occurs on the current session
    table.
- **Causal roll on a coarse grid** (`simulate_futures`).
  - A causal roll executes at the open of the first simulated bar that is at or after its decision
    and at which both contracts have a raw 1m bar opening. Both legs are priced at those raw 1m
    opens.
  - At 1m this is the previous rule, and every 1m output is byte-identical. `SIMULATOR_VERSION`
    stays 2.
  - At 1m, a missing first joint minute in the series now moves the roll to the next bar where
    both contracts trade, where strict mode used to refuse it.
  - The policy records `roll_execution_grid_seconds` and `roll_execution_grid`.
- **Batch evaluation.**
  - Entry points: `crucible futures batch --batch FILE`, the MCP tool `crucible_futures_batch` and
    `crucible schema --kind futures-batch`.
  - Every candidate shares the base config. Only the strategy and the run name change.
  - The batch id is `BAT-<16 hex>`.
  - A canonical duplicate or an already sealed run is `cached` and never recomputed.
  - `batch.json` lists the candidates in submission order, never ranked, with descriptive dollar
    metrics.
- **Every submission is recorded.** The trial registry gains an additive `submissions` table keyed
  by (batch_id, position). The `trials` table is unchanged, and C6 decides how submissions count
  toward the trial total.
- **Compatibility: every futures run id changes.** `FuturesRunConfig` gained `fidelity`, and the
  config hash dumps defaults (`docs/COMPATIBILITY.md` §2). So every existing futures config gets a
  new `FUT-` id, even at 1m, although its marks, fills, ledger and metrics do not change. Old run
  directories stay valid as names of old runs.
- **Examples.** `examples/futures/es_zscore_screen.yaml` and `es_batch_screen.yaml` run on the real
  store: three candidates, two distinct runs and one `cached`, at 15m with the March 2024 roll
  executed causally.

### Fathom C4c: cross-sectional rank, structural similarity, incremental evaluator (ADR-0099)
- **`cs_rank` is evaluated on a panel.**
  - The universe at each `event_time` is the symbols with a row exactly at that time and a
    non-null argument, with no forward-fill.
  - Fewer than three members give null. Ties take the average rank, normalized to [0, 1].
  - `decision_at` is the latest `available_at` in the universe.
  - `cs_universe` records the members and their count per timestamp.
  - A futures run (one root) refuses an expression that uses it.
- **Structural similarity** (`crucible.dsl.similarity`).
  - The measure is Sørensen–Dice, `2·common/(nodes_a+nodes_b)`. `common` is the node count of the
    largest complete subtree shared by the two canonical ASTs.
  - Parameters are typed placeholders renumbered inside the subtree, so repeated and independent
    parameters stay distinct.
  - `pool_similarity` and `max_similarity` rank a pool.
- **Incremental evaluator** (`crucible.dsl.incremental.IncrementalEvaluator`).
  - It is `Snapshottable` and keeps per-symbol state for the same immutable `CompiledSignal`.
  - It refuses out-of-order timestamps and enforces the availability rules at every step.
  - It refuses a snapshot taken for another `compiled_id`.
- **Parity** (`crucible.dsl.parity`).
  - Nulls, booleans and decision times must match exactly. Scores must match within a relative
    1e-9, and no decision may flip sign.
  - On one real week of ES ratio-adjusted bars the two paths are bitwise equal.
- **Fix: `ts_std` on a constant window.** It now uses Welford's one-pass form, so the result is
  exactly 0 and `ts_zscore` is null. The two-pass residue had produced a huge z-score in the
  incremental path.

### Fathom C4b: DSL evaluation, the CompiledSignal, and expressions in the futures run (ADR-0098)
- **Evaluation.** `crucible.dsl.evaluate` evaluates expressions per symbol stream with fixed
  semantics:
  - windows count rows and include the current one;
  - null propagates, and every non-finite value becomes null;
  - `and`, `or` and `not` follow Kleene logic;
  - `ts_std` uses ddof = 1;
  - `ts_rank` averages ties and is normalized to [0, 1];
  - `ema` uses `adjust=False`, as in `strategy_spec`.

  `warmup_bars` gives the static warm-up. `cs_rank` is refused until C4c.
- **Versions.** Each operator now declares `min_window`. New session features `minutes_since_open`
  and `minutes_to_close` come from the CME calendar. `GRAMMAR_VERSION` and
  `OPERATOR_TABLE_VERSION` are now `"2"`, so every `structure_id` changes.
- **Availability.** `check_availability` enforces C2's `available_at`. It refuses a value before
  `event_time`, a non-monotone sequence, and a latency longer than one bar.
- **`CompiledSignal`.** `crucible.dsl.compile.compile_expression` gives an immutable, stateless,
  versioned `CompiledSignal` (`COMPILER_VERSION = "1"`).
  - Its `compiled_id` covers the input roles, not dataset hashes.
  - On ratio-adjusted input it refuses a score of non-zero price degree (ADR-0086).
- **Futures runs.** `strategy.expression` is a third strategy source. `params` bind its `$`
  parameters and `contracts` is required. The target is `sign(score) × contracts`, and a null
  score gives flat. The session policy and the empirical scale check apply.
  - The signal record carries `strategy_kind: dsl` and the three ids.
  - `futures check` prints the canonical text and the ids.
  - New example: `examples/futures/es_zscore_reversion.yaml`.

### Fathom C3c: a futures-run document Fathom can read (ADR-0097)
- **One constructor.** `crucible.experiments.futures_document.futures_document(run_dir)` builds the
  document from the sealed run directory, `schema_version` 1. Its schema is printed by
  `crucible schema --kind futures-run-document`. `futures run --json` and
  `artifact show <ART-…> --json` both use it, so the two emit the same document.
- **No verdict, and the document says why.** `verdict.verdict_level` is `null`, and
  `verdict_reason.code` is `not_assessed`: no statistical assessment happens before C6 and C7. The
  message states that this is not evidence of no edge.
- **Metrics carry an assessment status.** Every metric is
  `{value, ci_low, ci_high, assessment, unit}`. Each one is `descriptive`, with null intervals. No
  statistic is computed (the ADR-0095 restriction stands).
- **`--home`.** `futures run`, `artifact show` and `artifact verify` accept `--home`, resolved as
  `backtest` resolves it. The artifacts root, and with it the only trial registry, become
  `<home>/experiments`, and `--store` defaults to `<home>/data`. `--home` together with
  `--artifacts` is refused. Without `--home`, `futures run` now refuses a missing `--store` with a
  structured `configuration_error` (it used to be an argparse error).
- **Data catalog.** `crucible data catalog` reports `futures_run` support per root: a calendar, a
  contract spec and the four default datasets.
- **MCP.** `crucible_futures_run` and `crucible_artifact` pass `home` through.
- **Breaking:** the `futures run --json` document shape changed from the C3b-3 ad-hoc dict. Use
  `experiment_id` and `metrics`; `summary` and `manifest` are gone.

### Fathom C4a: the DSL core (ADR-0096)
- New package `crucible.dsl`, a typed causal expression language. This release covers syntax,
  types and identity only; evaluation arrives in C4b.
  - **Grammar** (`GRAMMAR_VERSION = "1"`). It refuses ambiguous text: `==`, chained comparisons,
    exponent numbers and unknown names.
  - **Types.** Every node carries price and volume exponents, so a price level compared with a
    constant is refused (ADR-0086).
  - **Operator table** (`OPERATOR_TABLE_VERSION = "1"`), with a semantic version per operator.
  - **`$` free parameters.** Repeated references share one binding. An unbounded parameter can be
    extracted and bound but is not optimizable.
  - **Bounded canonicalization.** Literal folding, the exact identities `x*1`, `x/1` and `x-0`,
    double negation, and sorting of the direct operands of `+ * min max`. `x + 0` is kept because
    it changes the sign of zero.
  - **Three ids:** `structure_id` (`DSX-`), `parameterization_id` (`DSP-`) and the `compiled_id`
    basis (`DSC-`).
  - **Structural metrics.**
- `crucible.core.canonical.canonical_json` now holds the canonical-JSON function.
  `experiments.artifact_id` re-exports it, byte-identical.
- A new import layer for `crucible.dsl` sits between `execution | portfolio` and `data`. The
  `strategy_spec` row of `docs/ARCHITECTURE.md` is corrected.

### Fathom C3b-3: the futures run (ADR-0095)
- **Config and runner.** `crucible.experiments.futures_config.FuturesRunConfig` (`kind: futures_run`)
  and `futures_run.run_futures`: a futures backtest of one root on its continuous datasets.
  - The window is in Globex trade dates.
  - The strategy is a spec or a `FuturesSignalFunction`.
  - Contracts, capital, costs, tick brackets, signal input and CME session rules are all set in the
    config.
  - A trial family is required, and every run is registered in it (mode `futures`, no Sharpe).
- **The sealed artifact** (`FUT-` run id, `ART-` artifact id) holds:
  - `marks.parquet`: per bar, the position, the balance, the close equity, and an OHLC estimate of
    the intrabar low and high equity, labelled as an approximation;
  - `daily.parquet`: per trade date, the scheduled session bounds, the opening and closing balance
    and equity, realized P&L, costs by kind, the unrealized P&L at the close, the minimum and
    maximum equity and the maximum contracts;
  - `fills.parquet`, with the position after each fill;
  - `rolls.parquet`;
  - `metrics.json`, with descriptive totals only.
- **Ledger and manifest.** The daily-ledger identities are checked before writing
  (`check_daily_ledger`). The manifest records the datasets with their hashes and adjustments, the
  signal record, the execution policy, the calendar summary, the marking policy and the
  approximations.
- **CLI and MCP.** `crucible futures run|check`, `crucible schema --kind futures-run`, and the MCP
  tools `crucible_futures_run` and `crucible_futures_check` (thin wrappers, ADR-0066).
- **Example.** `examples/futures/es_sma_cross.yaml`, with an opt-in real-data test.
- **Docs.** `tools.docgen` now documents `pl.Decimal(p, s)` columns.

### Fathom C3b-2: futures brackets per lot and the futures signal bridge (ADR-0093, ADR-0094)
- **Brackets per lot.** `simulate_futures` keeps a stop and a target in ticks per lot, measured
  from each lot's own fill:
  - an add opens a lot and a reduction closes lots FIFO;
  - a flip anchors one new lot, and a roll shifts each lot's levels by the executed spread;
  - if any lot's stop is touched in a bar, only stops fill in that bar;
  - after a partial bracket exit, `require_signal_reset` does not buy the stopped lots back.

  The simulator is now version `2`, and runs with one lot per position are unchanged.
- **Off-schedule bars.** An optional `on_schedule` column in the bars makes off-schedule bars
  ineligible for fills and bracket exits.
- **Ticks are whole.** `stop_ticks`, `target_ticks` and `target_fill_through_ticks` must be plain
  integers.
- **Futures signal bridge.** `crucible.experiments.futures_signals.futures_targets`:
  - turns a strategy spec or a Python `FuturesSignalFunction` (signed contracts) into contract
    targets;
  - signals on the ratio-adjusted series by default, with `signal_input="unadjusted"` as the
    explicit option;
  - checks that the execution and signal datasets have the right price bases, and that they are
    aligned exactly on `event_time` and `contract`;
  - enforces scale invariance: statically for specs, by declaration for functions, and
    empirically for both with prices x16 and x1/16;
  - refuses percentage stops and targets, `max_holding_bars`, explicit sizing or `stop_fill`,
    `time` conditions and the spec `session` block;
  - applies the CME session rules (`FuturesSessionPolicy`), refusing a missing final bar under
    `flat_by_close` and unverified sessions;
  - returns a provenance record with both dataset ids, hashes and price bases, and the calendar
    version.
- **New spec functions.** `crucible.strategy_spec.scale` (`scale_violations`,
  `assert_scale_invariant`) and `compile.spec_positions`.

### Fathom C3b-1b: Globex trade dates from the session calendar; continuous datasets v3 (ADR-0092)
- **Behaviour change (data).**
  - The continuous builder and the integrity report's `cme` rule now date bars by the CME session
    calendar (ADR-0091) instead of the 17:00 wall-clock rule of ADR-0087, which was wrong in
    three cases:
    - before trade date 2012-11-19, when the session opened at 15:30;
    - on holiday Mondays and Thanksgiving, which it made into 87 false short sessions;
    - on the Fridays booked to a Monday trade date.
  - `calendars.cme_trade_date_expr` is removed. `continuous.DATASET_VERSION` is `v3`, and the
    `*_v2` datasets are reported as superseded.
  - On the real store, ES re-dates 123,953 of 5,745,346 bars and has 4,146 sessions instead of
    4,233. No roll of ES, NQ, YM or RTY moves.
- **Out-of-coverage bars are refused.**
  - Raw bars outside the calendar's coverage are refused.
  - `crucible data continuous --trim-to-calendar` (or `build_continuous_datasets(trim_to_calendar=True)`)
    drops and counts them. The manifests record `trimmed_rows` and the calendar version and hash.
  - `nkd_*_v3` starts at NKD's coverage (contract NKDZ2012, 314,040 raw bars trimmed). It has 56
    rolls; the futures-simulator acceptance figures for NKD become 56 rolls, 31 delayed and a
    mean reference error of $77.23.
- **Integrity report.**
  - Under `cme`, the root is read from the symbols.
  - A root without a calendar is refused, with a hint to use `--session utc`.
  - Bars outside the calendar are counted per symbol in `outside_calendar_bars` and are not dated.
- **New functions.**
  - `cme_sessions.session_trade_dates`: an off-schedule print takes the last session that opened
    before it, and is flagged.
  - `cme_sessions.coverage_span`.
  - `continuous.trade_dates`, `continuous.calendar_for` and `continuous.outside_calendar`.
- **Fix in `cme_sessions.assign_bars`.** It now loads a week of sessions on both sides of the bars.
  Before, a lone bar in a session that opened four days before its trade date (Monday's on the
  Thursday of a Friday holiday) was left off schedule.

### Fathom C3b-1: CME Globex session calendar (ADR-0091)
- **`crucible.data.cme_session_table`**: a versioned table (`cme-equity-sessions-1`, hashed) of the
  Globex sessions of ES, NQ, YM, RTY and NKD from 2010-06 to 2027-12, transcribed from CME
  documents with their URLs and SHA-256s: four regimes (15:30 open and 16:30 maintenance before
  2012-11-19; 16:15 close and the 15:15-15:30 halt to 2015-09-18; 16:00 close; halt removed from
  2021-06-28; NKD's own changes), every holiday and early close, and the special closures (Hurricane
  Sandy 2012, the 2018 and 2025 national days of mourning, U.S. roots only).
- **`crucible.data.cme_sessions`**: `SessionCalendar` (scheduled segments per trade date; refuses
  overlaps, a session after a closed weekday without an explicit open, dates outside coverage),
  `assign_bars` / `trade_date_of`, `session_rule_masks` (`flat_by_close` decided on the penultimate
  scheduled bar and filled at the final bar's open; `exit_at` and entry windows on the trade-date
  clock; missing final bars reported, not replaced; off-schedule bars not tradable) and
  `schedule_report` (observed bars vs the schedule; never changes it).
- Unsourced: most 2023 holidays, MLK 2024 and NKD on the 2023-2025 ES-only dates; those sessions
  are flagged unverified. Findings: the table agrees with every raw bar except prints in the minute
  after a close; the 2012-11..2014-02 holiday morning segments are missing from the Databento
  batch; the ADR-0087 17:00 trade-date rule is wrong before 2012-11-19 (fix pending).
- `calendars.chicago_wall_to_utc_ns` / `utc_ns_to_chicago_wall`: the wall-clock boundary converters.

### Fathom C3a: futures execution simulator in contracts and dollars (ADR-0090)
- **`crucible.execution.futures_sim.simulate_futures`**: signed whole-contract targets decided at
  each bar's close, filled at the next eligible bar's open by default (`signal_bar_close` is the
  declared, optimistic alternative); costs per contract per side (`commission` required, exchange,
  clearing and regulatory fees, `spread_ticks / 2 + slippage_ticks` times the tick value, flagged
  uncalibrated, with Chicago-time session overrides); stop/target brackets in ticks from the fill
  price, stop first when a bar touches both, a target only on a trade through and at its limit;
  re-entry `require_signal_reset` by default. Per bar: realized and unrealized P&L, costs by kind,
  balance and equity in USD as exact `Decimal(38, 6)` (integer ticks and micro-dollars inside).
- **Rolls are two causal trades**: both legs at the raw opens of the first minute at or after the
  roll decision in which both contracts traded; strict mode refuses a roll it cannot execute so;
  `reference_approximation` is labelled and makes `strict_execution` False. Each roll reports its
  approximation error in ticks and USD per contract (real data: mean $28.79 ES to $67.80 NKD).
- **`crucible.data.futures_specs`**: the versioned contract specification table for ES, NQ, YM,
  RTY, NKD (tick size, point value, tick value, source, effective dates, version and SHA-256);
  execution prices off the tick grid are refused.
- `execution_policy()` records every execution assumption. The prop-firm rule engine stays a
  separate component (milestone C7); the wiring to the strategy spec, CLI and run manifest is next.

### Fathom C2e: dataset registry derived from manifests (ADR-0089)
- **`crucible data catalog --store S`** (and the MCP tool `crucible_data_catalog`): per dataset the
  identity (schema version, content hash, rows, build time), origin and root origin (the provider,
  reached through the `from=<dataset>@<hash>` lineage), price basis, data contract and range (first
  and last `event_time`, symbols). Derived at query time, never stored. A manifest that disagrees
  with its data file (row count, name, missing file; SHA-256 with `--verify`) sets `ok: false` and
  exit code 1; a rebuilt or missing parent and a superseded continuous builder are findings.
- `ParquetDataStore.data_path(dataset)`: the data file's path, for hashing and metadata.

### Fathom C2d: minute-level integrity report (ADR-0088)
- **`crucible data integrity --store S --dataset D`** (and the MCP tool `crucible_data_integrity`):
  per symbol and per session (Globex trade date, or the UTC day) it reports the bars, the minutes
  absent inside the session's own span, the largest hole, sessions under half the median bars,
  weekend-dated sessions and zero-volume bars, plus an optional comparison of session dates with an
  `exchange_calendars` calendar (`--calendar CMES`). Rows that break the data contract (duplicates,
  nulls, non-positive prices, OHLC outside its bounds, `available_at < event_time`, negative volume)
  set `ok: false` and exit code 1; gaps are findings and never fail it. Read-only: nothing is
  repaired, filled or dropped.
- `ExchangeCalendarAdapter.session_dates(start, end)` lists session labels. Real-data results for the
  five continuous datasets: `docs/data/glbx-futures-1m.md`.

### Fathom C2c: CME trade date from the Chicago wall clock (ADR-0087)
- **Corrects ADR-0086's trade-date rule.** `date(open + 2h UTC)` sent the last 13-15 minutes of every
  Friday of 2012-12..2015-03 (the session then closed at 16:15 CT) to a Saturday: 49 stub "sessions",
  and a one-hour error in winter generally. The trade date is now the Chicago date of the open's wall
  clock + 7 h (`crucible.data.calendars.cme_trade_date_expr`, hand-computed cases across both DST
  transitions in `tests/unit/test_cme_trade_date.py`).
- **The continuous datasets are `v2`** (`{root}_1m_cont_v2`, `_cont_ratio_v2`, `_rolls_v2`;
  `continuous.DATASET_VERSION`, manifest `source` tag `continuous:v2`). The roll sequence of ES, NQ, YM
  and RTY is unchanged; a few effective roll dates move (ES 5, NQ 4, YM 4, NKD 4) and NKD's reasons go
  from 58 backstop + 8 volume to 62 + 4. `v1` is superseded; no golden fixture changed.

### Fathom C2b: continuous futures series (ADR-0086)
- **`crucible data continuous`** builds, per root, `{root}_1m_cont_v1` (the held contract's own
  bars, `price_basis=raw`), `{root}_1m_cont_ratio_v1` (ratio back-adjusted, `price_basis=adjusted`)
  and `{root}_1m_rolls_v1`, from the raw per-contract datasets. The roll is causal: previous-session
  volume of the successor vs the held contract (`--threshold`, default 1.0), plus a backstop that
  keeps the series out of a contract's final session (`--backstop-sessions`, default 1); one-way.
  New schemas `CONTINUOUS_BAR_SCHEMA` and `ROLL_SCHEMA`; `contract`-tagged bars.
- **ADR-0086** records the decision and an erratum: the evidence it was written from had the sign
  of the adjustment reversed (a difference adjustment adds the gaps; it does not give NQ negative
  prices) and the expiry proxy invented a roll on contracts still trading at the end of the data.
  The decision stands on the corrected evidence (the difference adjustment rescales early-year
  percent returns, the ratio one does not).

### Fathom C2a: Databento futures ingestion (ADR-0085)
- **`kind: databento_dbn`** for `crucible data build`: reads `ohlcv-1s|1m|1h` DBN files into one raw
  dataset per root (`{root}_1m_raw`), one symbol per individual contract with its expiry year
  (`ESH2024`). `event_time` is the bar close (Databento stamps the open); calendar spreads and
  other products are dropped and counted; `instrument_id` is resolved by date (the provider reuses
  ids); `expected_sha256` verifies the provider's checksum. Example spec
  `examples/imports/glbx_futures_1m.yaml`.
- **`databento` is an optional extra** (`uv sync --extra databento`), imported only by the importer
  (its decoder is Rust; AGENTS.md §9 keeps that out of the core).

### Fathom C1: the artifact contract (ADR-0084)
- **`artifact_id`** (`ART-<16 hex>`) beside `experiment_id` (unchanged): SHA-256 over the canonical
  manifest and a digest of `config.yaml`, `metrics.json` and every `*.parquet`. Both runners seal the
  manifest after the last result file; `RunArtifacts.artifact_id`. The identity excludes `created_at`,
  `factor_regression` and the trial-registry statistics (`trial_count`, `dsr*`, `contamination*`), so
  a run keeps its id when the family grows. `created_at` is kept by an idempotent re-run.
- **The manifest says what was run**: new keys `datasets`, `window`, `execution`, `expression`,
  `results_digest`, `artifact_id`, `created_at`. Additive: run-artifact `schema_version` stays 1.
- **`crucible artifact show|verify`** and `crucible_artifact` (MCP): a run by artifact id, compact by
  default, `--detail` for the full manifest and file inventory; `verify` recomputes the id from the
  files and refuses an edited artifact. `run` and `run-vectorized` take `--detail`.
- **Versioned documents and schemas**: the run document gains `schema_version`, `kind`, `artifact_id`;
  `crucible schema --kind run|verification|error|manifest` (generated from the models and
  `MANIFEST_FIELDS`); `crucible_schema(kind)`.
- **Structured errors**: `CrucibleError.code` (snake_case class name) and `.at(**location)`; the
  `--json` envelope is `{"error": {schema_version, code, type, message, location}}`. MCP tool errors
  for a `CrucibleError` are now that JSON document (was `Type: message`). Renaming an error class now
  changes its `code`.

### Return-sequence risk, a reality check and cost stress (ADR-0083)
- **Two kinds of statement, kept apart.** *Return-sequence risk* resamples the one history a
  backtest produced: how much the final value, the worst drawdown, the chance of finishing below
  the start or of touching a ruin level depend on the sample and its order. It is centred on the
  realized result, so a lucky or overfit run also looks safe; it is **not** evidence of an edge.
  *Edge evidence* is the nulls and the corrections for the search.
- `validation/resampling.py`: the stationary bootstrap and an automatic block length (Politis-White).
  `validation/paths.py`: bootstrap equity paths of per-bar returns or of per-trade returns, with
  terminal-value, max-drawdown, probability-of-loss, ruin and drawdown-threshold distributions and a
  P5/P25/P50/P75/P95 fan; paths are kept only on request.
- **The one-step backtest** gains `sequence_risk` and a fixed `sequence_table` (with the note that
  it is not evidence of an edge) in its document, and a fan chart in the report (additive; golden
  unchanged; one more row, `cost_stress`, in the results table, now 24 rows).
- **`crucible simulate-paths RUN`** resamples any finished run (folder or experiment id) and, with
  `--export-paths FILE`, writes every simulated path to Parquet (path, step, multiple).
- **`validation/reality_check.py` and `crucible optimize`**: White's Reality Check and Hansen's SPA
  over the sweep's return panel, printed and emitted (`reality_check`) beside PBO and the deflated
  Sharpe: does the best swept value beat zero once the search is paid for? Calibrated by simulation
  (with 20 zero-edge candidates the naive best-candidate test rejects 65% of the time, White 4.8%,
  Hansen 5.8% at a nominal 5%).
- **Cost stress**: `diagnostics.cost_stress` re-prices the run at 1x, 2x, 3x and 5x its costs (the
  engine's costs are linear in turnover, so no re-run), verified against a real re-run at doubled
  costs; the table shows the Sharpe at 2x / 3x / 5x.
- Evaluated and not built (reasons in the ADR): a default store of every path, a regime-conditioned
  bootstrap, a bootstrap test of the mean, a random-entry null, an event-driven stress grid.

### Audit fixes: result integrity, execution, accounting and statistics (ADR-0079)
- **Experimental provenance no longer depends on the working directory.** `commit` and
  `env_lock_hash` were resolved relative to the process cwd, so a run from a notebook, a
  worktree or an installed wheel recorded `unknown` for both, silently. They are now resolved
  from the checkout that contains the loaded package, and every manifest also records
  `crucible_version` (additive; `schema_version` stays 1).
- **A finished run is not silently overwritten by different code.** The experiment id hashes
  the config and the data, not the code, so re-running after a code change wrote into the same
  directory. A new `code_fingerprint` (HEAD + `git status` + the working-tree diff) is recorded
  and compared; a different fingerprint raises `ExperimentError` before any file or trial is
  written, with `--overwrite` (CLI) to replace it on purpose.
- **A degenerate return series no longer invents a Sharpe of ~1e14.** A constant per-period
  return has float-dust standard deviation, which `std == 0.0` missed; the value was then
  stored in the append-only trial registry and deflated every later trial in the family. The
  Sharpe/volatility estimators share one definition (`crucible/core/stats.py`), report `0.0`
  for a series with no dispersion, and the runners record `NULL` instead of a Sharpe for it.
- **Futures delisting booked the whole notional as cash** (2 ES at 4520 credited +9040 instead
  of the price delta, leaving equity 8040 too high). The liquidation now realizes
  `price_delta * multiplier` like any futures close, with no settlement lag, and a cash
  dividend on a futures symbol is refused.
- **Annualization**: an experiment config that leaves `periods_per_year` unset now derives it
  from the bars (252 sessions x median bars per session; 365 for `24/7`) instead of assuming the
  daily 252. Intraday Sharpe/volatility/CAGR were understated by `sqrt(bars per session)`
  (hourly on XNYS: 0.81 vs 2.13 for the same series); set the field explicitly to keep the old
  value. The one-step product already derived it; now both paths share the rule in
  `crucible.data.calendars`. Bars are counted by distinct time, not by row: with several symbols
  the rule counted every symbol's row, so two symbols on daily bars were annualized with 504
  instead of 252 (Sharpe and volatility too large by sqrt(2)), in the one-step product too.
- **`equity.parquet.cash` is every currency converted to the base**, as documented; it was the
  base-currency wallet only, so `cash + positions` disagreed with equity in a multi-currency
  run. `fees_paid` has the same fix (`PortfolioBalances.fees_by_currency`, converted at the mid
  instead of adding dollars to euros); a past fee is valued at the snapshot's rate. A zero balance no longer demands an FX rate, and a non-finite or non-positive mid rate
  is refused instead of silently zeroing or inverting equity.
- **Execution:** a partially filled OCO leg now cancels its sibling (the take-profit used to
  fill afterwards, taking a 100-lot pair to -110); a DAY order expires after the one full bar
  ADR-0010 specifies (it survived two); a participation cap whose ADV history is too short
  rejects the order instead of killing the run; an algo slice is no longer labelled
  "liquidity constrained"; a fill clamped into `[low, high]` now records the spread/slippage it
  dropped in the order's reason trail.
- **Vectorized engine:** a signal function that drops, duplicates or invents rows is refused
  (the lag is by row, so a sparse score frame silently re-timed every later weight and
  compressed the equity curve); a bars dataset with a duplicated `(symbol, event_time)` row is
  refused too.
- **`crucible walk-forward`** (ADR-0081): a first out-of-sample evaluation command. Each fold
  selects a 1-D parameter on its train window and reports only the following test window, with
  the per-fold table, the mean/spread across folds, the share of positive folds and an optional
  protected holdout; summary in `<artifacts>/walk_forward.json`. Test runs do not record trials,
  so the per-fold selection is not deflated (stated in the output). The concatenated
  out-of-fold series and its DSR are the next increment.
- **Strategy-spec stops now fill inside the bar** (ADR-0082). `risk.stop_fill: level` (the new
  default) triggers on the bar's high/low instead of only its close, fills at the stop/take level
  (or at the open when the bar gapped through it), and lets the stop win when one bar touches
  both; the vectorized engine values that bar at the fill, not at its close. **Behaviour change**
  for any spec with `stop_loss_pct`/`take_profit_pct`: exits that used to wait for a closing
  breach now happen where the market went. `stop_fill: close` reproduces the old model. The
  product golden's numbers are unchanged (its spec has no stops); its artifact hash moved because
  the canonical spec now records `stop_fill`, so spec-run experiment ids change (documented in
  `docs/COMPATIBILITY.md`). The promoted run still exits at the next open (it cannot fill inside a
  bar), and the vectorized multi-currency path refuses `stop_fill: level`.
- **Invariant I2 is registered** (ADR-0080): at every mark, equity must tie out to
  `initial + realized + unrealized − fees + dividends/borrow/financing` (1e-9 relative, for the
  Decimal average-cost residue). `docs/INVARIANTS.md` called I2 "derived" while it was neither
  registered nor true once a dividend was paid; the futures-delisting defect above passed
  I1/I3/I4 and would have tripped this check. The fold gains `income_by_currency`.
- **Statistics:** `optimize` applies the same frequency-mismatch gate as the runners before
  reporting a DSR (it used to deflate across daily and hourly trials), and ranks
  `volatility`/`max_drawdown` by the smallest value rather than the largest.

### Shuffled-returns test: 1,000 shuffles by default (ADR-0078)
- `null_iterations` defaults to 1,000 (it was 100) in `crucible backtest` and the MCP tool: the
  Monte Carlo p-value's standard error drops from about 0.04 to 0.013 at p = 0.2. **Behaviour
  change:** a default run takes about 30 seconds for ten years of daily bars (it took about six
  seconds); `--null-iterations 100` restores the quick run. Default-run p-values and their
  wording change (0.228 became 0.215 on the SMA example); no seed, trial count, DSR or golden
  changed (the golden fixes `null_iterations`). A p-value below 0.001 is now shown with four
  decimals instead of `0.000`.

### One fixed results table (ADR-0077)
- `crucible backtest` (terminal, `--json`, the MCP tool and the HTML report) now takes its metric
  table from one builder: the same 23 rows, in the same order, with the same labels and number
  formats in every run, and `n/a` where a value does not exist. The JSON document gains
  `results_table` (`columns`, `rows` with stable ids, and a ready-made `markdown` text); additive,
  `schema_version` stays 2 and the product golden is unchanged. The terminal and report tables grew
  from 6-7 rows to 23. Beyond volatility, total return, bars held, time in the market and the
  validation rows, they now answer "does the edge survive?": cost drag per year, turnover, the
  break-even cost per side (from one extra frictionless run: costs are linear in turnover),
  winning trades after costs, net expectancy per trade with a 95% range, profit factor, average
  win over average loss, alpha and beta against buy-and-hold with a Newey-West t-statistic,
  return per unit of exposure, and the share of the Sharpe kept under the realism check. The
  deflated-Sharpe label no longer says "chance the Sharpe is real". The numbers are also in the
  document as `diagnostics` (additive; the golden surface is unchanged). `AGENT_GUIDE.md` and the
  `crucible_backtest` tool description tell agents to show `results_table.markdown` unchanged.

### Shorter Windows and macOS CI jobs (ADR-0076)
- A `single_os` marker labels OS-independent plumbing tests (CLI wrappers over library calls,
  the runtime flag, perturbation, sensitivity and trial-count orchestration, three MCP plumbing
  tests): CI runs them on Ubuntu only. Every OS-sensitive test and the golden, lookahead, property
  and unit tiers still run on all three OSes, and a local run still runs everything. A guard test
  fixes which modules may use the marker.

### Faster test runs (ADR-0075)
- The suite runs on worker processes (pytest-xdist, dev-only): `tools.check` on up to four,
  CI on every core of the runner; `tools.check --serial` runs one process.
- The two Phase 3 null tests moved to `tests/integration/test_phase3_null_acceptance.py` (one class
  each) and the market-on-close / `exit_at` / `time` end-to-end tests to
  `tests/integration/test_product_time_rules_e2e.py`, so the slowest pieces run side by side; the
  time-of-day backtests use two months of hourly bars instead of six. No assertion, seed or
  iteration count changed.

### Market-on-close orders, `exit_at` and `time` in conditions (ADR-0074)
- `OrderType.MARKET_ON_CLOSE` with `OrderSpec.close_at`: fills at the closing bar's close (spread
  and slippage still apply) if it reached the market ten minutes before the close (the NYSE/Nasdaq
  15:50 cutoff); later it is rejected, without a closing bar it expires. Checkpoint
  `SCHEMA_VERSION` 6.
- `session.close_with: market_on_close` lets `flat_by_close` keep the last bar: both engines exit at
  the closing price. `session.exit_at: "HH:MM"` closes positions from a clock time on. Conditions can
  read `time` (`time >= 10:30`). CLI `--market-on-close`, `--exit-at`; MCP `market_on_close`,
  `exit_at`.

### Time-of-day rules (ADR-0073)
- Strategy specs gain an optional `session` block for intraday bars: `flat_by_close` (nothing held
  overnight; the position is closed on the session's next-to-last bar so the realistic re-run also
  exits before the close) and `entry_window` (open positions only on bars ending between two
  times, exchange local time). CLI `--flat-by-close`, `--entry-window HH:MM-HH:MM`; MCP
  `flat_by_close`, `entry_window`. The schedule comes from the calendar, never from later bars
  (lookahead harness extended). Specs without `session` are unchanged, ids included.

### Intraday bars in the one-step backtest (ADR-0072)
- `crucible backtest --interval` and the MCP tool's `interval`: `1d` (default) or `1h`, `30m`,
  `15m`, `5m` (yfinance). Sharpe, volatility and CAGR are annualized from the bars per session in
  the data (hourly XNYS: 7 x 252, not 252), the warm-up is checked in bars, intraday trades carry
  `entry_time`/`exit_time` and bars are stamped to the minute. Daily results are byte-identical.
- The agent guide no longer says "daily bars only"; it explains intervals, bar-counted windows and
  Yahoo's intraday history limits.

### Drawdown, dataset identity, DSR assumptions and point-in-time semantics (ADR-0071)
- **Fixed: the maximum-drawdown bootstrap dropped a first-period loss.** Resampled paths started
  at `1 + r_1` instead of 1.0 (`[-0.10, 0.10]` scored 0 %), so the interval targeted a different
  statistic than the point estimate. One definition now lives in `crucible.core.drawdown` and is
  used by the metrics and the Monte Carlo tests; invalid inputs are refused. The momentum golden's
  `metrics.json` hash moved; every simulation artifact is unchanged.
- **Fixed: one-step datasets ignored the calendar.** The calendar (canonicalised, so `nyse` and
  `XNYS` are one) is part of the dataset name, `request.json` records the effective request, and a
  stored dataset is reused only when it matches. A replaced dataset is archived under
  `<home>/archive/`. Datasets from before this change are fetched again on first use.
- **Fixed: DSR could undercount `N`.** `deflated_sharpe_ratio(..., n_trials=)` counts trials
  without a recorded Sharpe, refuses too few Sharpes to estimate the dispersion, non-finite ones
  and families that mix return frequencies (the registry now records `period_ns`, migrated in
  place). Run manifests gain `dsr_n_trials_with_sharpe` and `bars_price_basis`.
- **Fixed: `history` counted a revised observation twice.** It now returns the latest version
  available at `as_of` once per `event_time`.
- **New guard:** adjusted bars with a cash-dividend corporate-actions dataset are refused (each
  dividend would be counted twice).
- `tools/dsr_calibration.py` measures the best-of-N DSR rule: about 5 % false positives with one
  trial, 0-0.5 % with N = 10-100 (4 % for highly correlated trials), and low power (7-11 % for an
  annualized Sharpe of about 1.27 over five years). Documented as conservative, not calibrated.
- Docs separate query-time restriction, availability timestamps, version integrity (not provided)
  and price basis.

### Statistical correctness audit (ADR-0070)
- **Fixed: the null-test transforms dropped every overnight gap.** Shuffled, sign-flipped and
  synthetic bars were rebuilt with `open[k+1] = close[k]`, so the "shuffled returns" null had only
  the open-to-close drift (AAPL 2009-2025: 11.3 % a year against 26.8 % close-to-close) and any
  long-biased strategy beat it. `shuffle_bar_returns` now permutes whole bars (gap, intraday
  return, wicks, volume) and preserves every close-to-close return and the final close exactly;
  new `shuffle_intrabar_returns` and `shuffle_overnight_gaps` test the two halves separately.
- **Fixed: PBO counted ties as overfitting.** Identical or all-flat trials scored PBO = 1.0; ties
  are now resolved by expectation under random tie-breaking (identical trials score about 0.5),
  `PboResult.n_tied_splits` and the `crucible optimize --json` `pbo.n_tied_splits` key report
  them, and NaN/infinite returns, too-short partitions and constant non-zero rows are refused.
- **Fixed: Monte Carlo p-values could be 0.** `compare_to_null` returns `(k + 1) / (B + 1)` with
  `n_exceedances`, `n_valid`, `n_invalid` and a Monte Carlo standard error; NaN null values are
  excluded instead of counted as non-exceedances. The sign-flip uses the new
  `compare_to_single_null`, which has no p-value. One-step result: `validation.null_test` gains
  `exceedances`, `invalid_iterations`, `p_value_method`; `schema_version` 2.
- **Fixed: DSR printed a probability for an undefined Sharpe.** Zero-variance (and non-finite)
  return series are refused and reported as "not computable" (`dsr_error`); constancy is tested
  exactly in DSR and PBO, so a constant series no longer gets a ~1e16 Sharpe ratio.
- **Changed: the one-step default trial family is the symbol set** (`quick:<symbols>`), not
  symbols plus window, so trying another period counts as another trial. A second, home-wide DSR
  counts every one-step trial in the home (`validation.home_trial_count`, `dsr_home_wide`,
  `dsr_home_wide_error`); when it falls under 0.95 while the home has seen more trials than the
  family, the new flag `dsr_low_home_wide` blocks `some_evidence`. The result gains
  `validation.trial_family_source` and `validation.trial_count_scope`, and `provenance` gains
  `price_basis_note` and `execution_assumptions`.
- `tools/bootstrap_coverage.py` measures the empirical coverage of the Sharpe interval on
  synthetic processes; the interval is now documented as approximate, with the measured numbers
  in ADR-0070.
- Docs: README, guide, FAQ and agent guide no longer claim an interval on every number or
  point-in-time prices; yfinance is described as the core dependency it is (docstrings, error
  message, `docs/modules/data.md`, `docs/data/providers.md`).
- Golden: `sma_cross_spec_golden.json` `sha256` regenerated for the null-test, family and wording
  changes above; final equity, benchmark equity, trade count and verdict unchanged.
- **Fixed: walk-forward splits could leak forward-looking labels.** `WalkForwardSplitter` and
  `WalkForwardConfig` gain `purge` (default 0, unchanged behaviour); set it to the label horizon.
- Accounting: I2 (realized + unrealized - costs) is now property-tested over random fills,
  partial closes and reversals; its documented precision is corrected (exact up to the 28-digit
  rounding of the average cost). Unsupported corporate actions (splits and others) are pinned as
  refused.
- Determinism: resume equivalence at every boundary of a small run and eight of a randomized
  one; experiment-id sensitivity tests; a seed test that shows sub-second latency is inert on
  daily bars.
- Execution: an execution-modes table and validated-scope statement in
  `docs/modules/execution.md` (no HFT or order-book claim); mirror-case order tests; the
  slippage/spread clamp at the bar's edge is documented and pinned as a known gap.
- Acceptance scenarios indexed in `tests/README.md` §9; new edge-disappears-after-costs and
  metamorphic (scale, row-order) tests.
- CI: tests on Ubuntu, Windows and macOS; a clean-install job of the built wheel with runtime
  dependencies only. `mcp` no longer described as an optional extra.

### Product layer: a no-code, one-step backtest (ADR-0067, ADR-0068, ADR-0069)
- Declarative **strategy specs** (`crucible/strategy_spec/`): moving-average crossovers, threshold
  rules on `rsi`, `roc`, `highest`/`lowest`, Bollinger bands, long-only or long/short, `all_in` or
  fixed-fraction sizing, stop-loss, take-profit and maximum holding; validated with actionable
  refusals, compiled to the vectorized signal path (and promotable). `crucible schema --kind
  strategy-spec`, `crucible spec check|templates`, `examples/sma_cross`.
- **`crucible backtest`** and the `crucible_backtest` MCP tool: fetch if missing, quality gates,
  vectorized run (one trial with DSR), buy-and-hold benchmark, seeded shuffled-returns null test,
  optional `--realism-check` (Level 2 event-driven re-run, not a trial), a deterministic
  plain-language summary and a self-contained HTML report. `crucible results`, `crucible config
  show|set-home`; results live in an absolute home folder (`CRUCIBLE_HOME`).
- **MCP server**: async tools whose cancelled or timed-out calls kill the child process
  (`CRUCIBLE_MCP_TIMEOUT`), path arguments resolved to absolute (`CRUCIBLE_WORKDIR`), the missing
  flags exposed, new product tools, the `crucible://guide` resource and the `backtest_a_strategy`
  prompt; `AGENT_GUIDE.md` for agents.
- Data: `--ohlc-repair clamp_rounding` repairs only float-rounding-sized OHLC violations (Yahoo's
  adjusted SPY was refused on a 3e-14 gap). The CLI console is UTF-8 on Windows; the MCP child no
  longer inherits `VIRTUAL_ENV`.
- `yfinance` and `mcp` are core dependencies (their extras remain as aliases).
- `examples/sma_cross` now carries the hand-written vectorized signal and `config_vectorized.yaml`
  from the SMA example branch next to the spec; both agree bar for bar on real SPY data and differ
  only on exact fast == slow ties.
- Docs: README rewritten as a product page; user pages under `docs/guide/`; a contributor hub at
  `docs/contributing/README.md`. No engine, config-hash, artifact or existing golden change.

### Development process and verdict guard
- **Verdict:** `some_evidence` now also requires the realism check to have run and not flagged
  `fragile_to_execution`; a result that clears every other guard without it is `not_conclusive`
  with the blocker `realism_not_checked` (ADR-0068 amendment). Existing `not_conclusive` and
  `no_edge_detected` results are unchanged.
- **Packaging:** `AGENT_GUIDE.md` at the repository root is the only copy; the wheel ships it as
  `crucible/product/AGENT_GUIDE.md`.
- **Tooling:** `python -m tools.check` runs the five gates in order and stops at the first failure;
  an opt-in fast test tier (`-m "not slow"`, `tests/slow_modules.txt`, `python -m tools.slow_report`);
  a test that every `__main__.py` guards its call. `docs/DEPENDENCIES.md` states the `yfinance` and
  `mcp` exceptions to the network-client rule.

### Lucid review decisions (owner delegation of 2026-11-24, ADR-0107 amendment)
- **A `material` + `action: block` compliance rule is a CONDITION, not a clearance.**
  `practical_eligibility` listed only `effect: condition` rules, so Lucid's HFT ban (a material ban
  on `automated`, with no numeric threshold any simulation could test) reported an automated run as
  plainly `eligible` with zero conditions — a clearance the engine had never checked. Each applicable
  material block is now listed as `<rule_id>: <restriction>`, the status becomes
  `eligible_conditional`, and a mechanical pass under it counts as a `conditionally_valid_pass`.
  A `critical` block still wins with no conditions and an `immaterial` block adds none. 175 rulesets
  on `main` change one or both modes' label (Lucid 44 `automated`; Apex 90 `manual`; FTMO 6, FundedNext
  15 and MyFundedFutures 20 in both modes; Topstep none), and no label moves to
  `blocked_by_compliance`. Unit and integration tests are hand-computed
  (`test_a_material_block_conditions_every_execution_mode_it_lists`, `test_a_critical_block_wins_...`,
  `test_a_material_block_conditions_an_automated_run_in_the_summary_and_the_parquet`).
- **The entry-block note is rendered in the rule's own clock.** A session-relative `flat_by` printed
  its reopen in UTC (`until 21:00`) beside a fixed clock's `until 18:00 ET`; it now borrows the
  ruleset's rule-day zone and prints `until 17:00 ET`. Cosmetic, with
  `test_the_entry_block_note_states_the_reopen_in_the_rules_own_clock`.
- **Lucid rulesets (44, re-hashed in place, all still unverified; `RESEARCH.md` gains section 17).**
  The owner's delegated decisions:
  - the max loss stays tested intrabar on equity, now an `owner_decision` (F5), and the profit
    target and the LucidDaily daily profit cap both stay EOD as `provisional_conservative` (F6);
  - "EST" is `America/New_York` with daylight saving, `owner_decision`, with the fixed-UTC-5
    arithmetic in the rationale (F7); LucidDaily's close and reopen come from the firm-wide page
    (F8) and the DLL resets at the 6:00 PM ET reopen (F9), both `owner_decision`, now with the
    reopen sentence as a `supporting_source`;
  - the 84 flat-by-close rules carry the automatic-close and no-failure sentences, and the 26
    daily-loss rules carry the 6 PM ET reopen sentence, as `supporting_sources` (F19, F33);
  - `cross_account_hedging` becomes `immaterial` with `becomes_immaterial_if` (F16);
  - an `inactivity` rule (30 calendar days, executed trades, as for Topstep) is added to both
    phases of all 44 files, sourced to the Inactivity Policy page (F22, previously declared as
    modelled but carried by no file);
  - the 12 LucidPro/LucidDirect payout-consistency rules compare strictly (`<`, from "until your
    largest day is below 40%"), with the sentence as a `supporting_source` and a
    `provisional_conservative` reading; every "or less"/"up to" rule keeps `<=` (F18);
  - the LucidFlex ladder declares that it is keyed on simulated profit and takes the printed,
    inclusive band, with the page's two sentences as `supporting_sources` (F23); `max_payouts: 5`
    is a lifetime count per account (F25); the Direct first-cycle goal stays primary, with the
    missing `$1` scenario recorded (F26); the Flex payout's dollar floor is per day, quoted (F30);
  - the Flex DLL amount stays OPEN, the entry stays `material` and its reason now says the 8
    dll-on files are OPTIMISTIC and must not be confirmed until the amount is sourced (F14);
  - the evaluation and reset prices stay OPEN (F13), the stricter consistency tier and the $600
    25K funded DLL stay primary (F10, F11), `microscalping_ban` stays `material` (F12), the six
    news event types stay enforced with other high-impact releases declared (F15), the `partial`
    estimate stays (F29), the price-limit audit is recorded (F21) and "no expiry" is confirmed as
    a sourced absence (F28);
  - `commissions.evidence` stays `owner_provided` (F17): the official page quotes the same nine
    numbers and section C of the packet checked them against its sha256, and the owner moves the
    label to `official_quote` at confirmation.
  Every file stays `unverified`; `crucible prop confirm` was never run.

### Apex review decisions (owner delegation of 2026-11-23, ADR-0107 amendment)
- **`consistency.comparison` is read.** The evaluator computed `share <= max_day_share` and ignored
  the rule's required `comparison`. `<=` now admits a share equal to the limit and `<` refuses it
  (the Apex payout page's "50% or more"); `>=`/`>` describe no share ceiling and are refused by the
  model by name. A file declaring `<=` behaves exactly as before; only the Apex payout rules move to
  `<`, so a best day at exactly 50.000% of the profit since the last payout blocks the payout.
  Unit test: `test_consistency_comparison_reads_the_declared_boundary`.
- **A promotional FEE.** `promotions` already applies to any numeric rule field; a checkout coupon
  is declared on a `fee`'s `amount_usd` (`multiplier: '0.1'` for 90% off) with the offer window and
  the purchase facts it requires. The base fee stays the list price and an ineligible run records
  why. Covered by `test_a_percentage_discount_applies_to_a_fee_inside_its_window`.
- **Apex rulesets (90, re-hashed in place, all still unverified).** The owner's delegated decisions:
  - the 30% evaluation consistency stays PRIMARY (`<=`), with `absent` as the sensitivity scenario
    `evaluation_consistency#0`, and the measure is best-day profit / total profit
    (`owner_decision`); `max_eval_daily_profit_percent` is not modelled separately (F5, F6, F18);
  - the Tradovate EOD lock's primary reading stays "no lock", with the product record's lock as
    `tradovate_eod_lock#0` (F7);
  - the two intraday lock readings are `owner_decision`, not engine defaults (F8, F9);
  - the profit target's observation frequency is the `unspecified_target_frequency_is_eod`
    `provisional_conservative` assumption while its value stays quoted (F12);
  - `hedging_between_evaluation_accounts` gains `becomes_immaterial_if` (F10);
  - the SAVENOW coupon is declared as a promotion on the evaluation fee (F11);
  - the payout consistency is strict (`<`, F21);
  - `flat_before_session_end` carries the forfeiture sentence and the 6 PM ET rule-day sentence as
    `supporting_sources` (F19), and a position open at 16:59 ET fails the account (F20, unchanged
    declaration, now sourced);
  - sub-minute/HFT, correlated within-account hedging and discretionary news stay `material` (F13-F15),
    the five-pack stays one account at a fifth of the pack price (F16) and the no-activation-fee path
    stays $0 (F17).
  Every file stays `unverified`; `crucible prop confirm` was never run.
- **Apex `RESEARCH.md`** gains section 15 (the review round, every disposition and the reference
  run under the upper-bound cost file), and sections 7, 8, 9 and 12 record the same decisions.

## 0.1.0 - 2026-10-09

First release.

### Engine and accounting
- Deterministic event-driven backtest engine with realism Levels 0-4: instant fills, spread,
  latency, slippage, dynamic spread, square-root impact, per-share commissions, participation caps
  and quote-aware fills (`spread: quoted`).
- Order types: market, limit, stop, stop-limit, trailing, bracket / OCO / OTO, TWAP / VWAP /
  participation; a validated order state machine.
- Ledger-derived portfolio: multi-currency with FX marking, shorts, margin and margin calls, borrow
  cost and margin financing, futures with daily mark-to-market and rolls, dividends (ex-date and
  pay-date), delistings, settlement lag; run-time invariants.
- Risk engine with pre-trade and mark-time limits; portfolio constructors; multi-strategy
  attribution.
- Checkpoint / resume (a resumed run equals the uninterrupted one), a paper runtime and a
  simulated-venue live runtime that reproduce the backtest's orders and fills.

### Data
- Point-in-time Parquet store with manifests and content hashes, `as_of` reads that filter
  `available_at <= as_of`, exchange calendars, a quality battery run before every run.
- Spec-driven importers (OHLCV CSV, Polymarket CSV / Parquet) behind `crucible data build`.
- Data providers behind one `PriceProvider` interface: yfinance (optional extra, adjusted prices,
  unofficial) and Tiingo (free key, raw and adjusted, daily), with typed errors, bounded retry, a
  raw-response cache and `crucible data fetch`. API keys come from the environment or `.env`.

### Validation and research
- Deflated Sharpe, probability of backtest overfitting (CSCV), purged K-fold / CPCV and
  walk-forward splits, Monte Carlo resampling, null tests, factor regression, sensitivity
  surfaces, contamination flagging and a trial registry.
- Vectorized engine (Levels 0-1) with FX and futures multipliers, position episodes, parallel
  trial-counted sweeps, and promotion to the event-driven engine.

### Interfaces
- `crucible` CLI: `run`, `run-vectorized`, `promote`, `optimize`, `validate`, `compare`, `report`,
  `debug`, `schema`, `data build|check|fetch|list`; `--json` on every command and
  `--override PATH=VALUE`.
- MCP server (`crucible-mcp`, optional extra `mcp`) exposing the commands as tools.

### Known limitations
See the README section "Known limitations & future improvements".

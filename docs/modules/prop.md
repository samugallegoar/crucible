# Module `crucible/prop` — prop-firm simulation (ADR-0106, ADR-0107, ADR-0122, ADR-0125, ADR-0126)

## What exists

- **`rules_schema.py`**: the Pydantic v2 rule models of schema version 2, split out from the
  loader so the file stays readable.
  - `Attribution`: `url` (null only for an owner-supplied value), `provided_by` (`owner`),
    `quote`, `snapshot_sha256` (64 hex), `retrieved_at` (UTC), optional `section`, `synthetic` —
    and, for a value that is printed only inside an image, the image block
    `image_snapshot_sha256` (the file's own sha256), `image_path` (relative to the private snapshots
    root: never absolute, never through `..`), `transcription` (the values exactly as printed),
    `transcribed_by` and `transcribed_at` (UTC). All five are present together or absent together.
  - `Assumption {name, rationale, assumption_kind}` and the per-rule `evidence` field:
    `official_quote | owner_provided | assumption | conflict_resolution |
    official_image_transcription`; a rule with `evidence: assumption` must carry its named
    assumption, `official_image_transcription` requires the source's image block, and a source that
    carries one must declare that evidence.
  - `Commissions {status: known|unknown, components: {exchange, clearing, nfa, other each
    {status: included|excluded|unknown, evidence: official_quote|owner_provided|not_stated, text}},
    per_side_usd: {ROOT: Decimal}, platform, evidence, source}`. Unknown is never zero; a sentinel
    (>= 1,000,000 USD) is refused. All four `components` keys are **required, with no default**: an
    `included` or `excluded` component needs a quotation that says so, and `unknown` needs
    `evidence: not_stated` plus a note naming what was checked. A missing key is refused, and so is
    the old `includes_exchange_and_regulatory_fees` flag, by name (ADR-0107 section 8 and its
    2026-11-22 amendment).
  - `Conflict {conflict_id, rule_id, field, selected_value, alternatives [{value, source}],
    selected_source, rationale, applicability_checked: true}`.
  - `Verification` (a fact about a hash, never part of it) and `ResetClock {time, tz}` with **no
    default**: the rule-day boundary is a firm's declaration, not the engine's guess.
  - The typed rules as a discriminated union on `kind`:
    `ProfitTargetRule`, `StaticDrawdownRule`, `TrailingDrawdownRule` (with `TrailingLock`,
    including `on: [hwm, first_payout]` as a list of triggers and `hwm_basis`), `DailyLossRule`
    (amount, percentage, balance tiers, or a ratchet on peak profit), `MaxContractsRule`,
   `ScalingPlanRule` (`steps`, where a step is keyed on `min_profit_usd` - profit since
    the phase's start - or `min_balance_usd` - the absolute balance at the rule-day's close -, the FIRST
    step may omit its threshold and is then the FLOOR rung, and a balance ladder takes its boundary
    from `comparison`: `>=` keeps a balance exactly on a threshold in the upper rung, `>` keeps it in
    the lower one; plus `on_excess: clip|reject`), `FlatByRule` (a fixed clock or
    `minutes_before_session_end`), `MinTradingDaysRule` (with `unit` and a composable
    `DayCountsIf`), `ConsistencyRule` (with `window` and separate `numerator_window` /
    `denominator_window`), `PayoutRule` (the C7b payout vocabulary), `TimeLimitRule`, `FeeRule`
    (evaluation, activation, monthly, reset), `DailyProfitCapRule`,     `InactivityRule`, `ActivityRequirementRule`, `NewsRestrictionRule` (whose
    `effect: contract_cap` takes exactly one of a flat `cap_contracts` weight or a balance-keyed
    `cap_ladder` of `ScalingStep` rungs, read at the rule-day's close for the whole next rule-day
    exactly like a balance-keyed `scaling_plan`; the first rung may be the floor rung) and
    `ComplianceRule`.
    - `ConsistencyRule.window` is the shared window; `numerator_window` (which day is the best:
      `all_time` or `since_last_payout`) and `denominator_window` (which profit it is shared with:
      `all_time`, `since_last_payout` or `current_cycle`, the profit of the payout cycle measured
      from the balance the cycle opened at) override it separately when a firm measures the two
      differently. Its `comparison` is READ: `<=` ("at most 30%") admits a share equal to
      `max_day_share`, `<` ("50% or more") refuses it, and `>=`/`>` describe no share ceiling and
      are refused by name.
    - `ActivityRequirementRule`: `days`, `window`, `unit: calendar_days|trading_days`,
      `qualifies_if {min_trades, min_abs_pnl_usd, min_pnl_usd}`, `observed`, `comparison`,
      `action: fail|close_account`. It is the mirror of `inactivity`: at least N qualifying days in
      EVERY rolling window of M days, tested once the window is full, never a gap since the last
      trade.
  - `Phase`: `phase_id`, `kind` (`evaluation` or `funded`), `starting_balance_usd`, `rules`,
    `pass_conditions`, `fees`. The phase-level `max_calendar_days`/`max_trading_days` fields must be
    empty: the simulation does not enforce them, so a non-null value is refused at load and a phase
    limit is declared as a `time_limit` rule (ADR-0126). A rule that gates the phase must sit in
    `pass_conditions` (`is_pass_condition`; a `consistency` rule whose `applies_to` is `payout`
    stays in `rules`).
  - Every rule carries its `source` and may carry `supporting_sources` (attributions that support
    its basis, timing or units WITHOUT carrying the value, so a page quote never hides in a
    description and the self-check covers it), `assumption` (the one that makes the value itself an
    assumption) and `assumptions` (further NAMED readings the value depends on: the tier boundary, a
    silent case, the excess action). Names are unique per rule and `all_assumptions()` reports them.
- **`ruleset.py`**: `PropRuleset` (`schema_version: 2`; v1 is refused with a migration message),
  the hash lock, the sidecar reader/writer and the loaders.
  - `ruleset_sha256` is the canonical JSON hash of the content **excluding** `verification`, so
    confirming a ruleset never changes its identity.
  - Verification lives in `<file>.verification.yaml` (`VerificationRecord`: hash, status,
    `confirmed_by`, `confirmed_at`, `confirmation_note`, `rules_checked`). A ruleset is `verified`
    only when the sidecar exists, its hash matches, `rules_checked` names every rule and every
    attribution is complete and non-synthetic. An in-file `verification` block is refused unless
    it is `unverified`; a tampered ruleset silently loses its verified status.
  - `load_ruleset(path)` reads one file with its sidecar; `load_registry(dir)` sorts and refuses
    two files with the same `(ruleset_id, version)`.
- **`rules.py`**: one evaluator per rule kind. `breach_price` solves the exact integer price at
  which equity touches a threshold (floor for a long, ceiling for a short); `local_day` /
  `day_instant_ns` place a rule-day from its reset clock (for the legacy `day` fallback and the
  notes). The rule-day itself is keyed by the CME TRADE DATE of the bar's session (ADR-0125):
  every segment of a two-segment holiday is one rule-day, one `DayStats` and one EOD. Each
  evaluator answers `new_day`, `favorable`, `thresholds` (intrabar), `eod` (at the rule-day close)
  and `pass_ok`; `contract_limit`/`on_excess` drive admission; `Payout.decision`/`Payout.apply`
  decide and record a withdrawal (`Payout.apply_cycle` updates shared group cycle state);
  `DailyProfitCap.triggered`/`excess` distinguish the promote boundary from the forfeit excess;
  `DailyProfitCap`, `Inactivity`, `News` and `Compliance` are the C7b evaluators. `build` refuses
  a kind without an evaluator (`not_modeled`, never approximated).
- **`overlay.py`**: `PropAccountOverlay`, the `AccountOverlay` the futures simulator calls inside
  each bar, and its `snapshot()`/`restore()` (ADR-0041). It holds the phase's rules, the rule-day
  state (keyed by CME trade date), the day statistics, the lock, withdrawals, forfeits, the news
  windows, the first trade date and the `Lifecycle`. `nothing_can_happen(...)` is the ADR-0116
  predicate the prop fast path consults before skipping a flat bar: it is false on a closed
  account, a rule-day change, a segment boundary, the session's closing bar, a working
  order/pending target, a target that creates or clears a lock, a roll or a forced-flat clock
  firing (a fixed `flat_by` inside a scheduled halt uses the halt edge as its effective flat
  instant). `failure_rules` is cached at construction. At the close it applies one explicit order
  (ADR-0126): day statistics; loss rules with a hard breach winning over a soft one; activity and
  time limit; daily profit cap; pass; payout; post-forfeit/post-payout threshold tests; then the
  balance-dependent ladders for the next day. A breach is recorded once, at the fill or gap
  instant; `breach_filled` is a fallback no-op after the fill's own post-fill consequence.
- **`lifecycle.py`**: the explicit account state machine (below).
- **`news.py`**: `NewsEvent {event_id, event_type, scheduled_ns, time_known}`, `coverage_covers`,
  `events_in_window` and `unknown_time_gaps`. `time_known` is required: when the source gives the
  release date but not the time, the event never gets an invented window and its whole trade date
  is outside news coverage (reported by `event_id`, never treated as "no news"). Every event whose
  time IS known keeps its window enforced: an unknown-time event gaps only its own date, it never
  disables the timed windows for the attempt. It imports nothing
  from `crucible.data`: the calendar is ingested and documented separately (the
  economic-calendar dataset doc under `docs/data/`).
- **`scenarios.py`**: `scenarios(ruleset) -> list[RulesetScenario]` (the primary plus one per
  conflict alternative, deterministic order) and `scenario(ruleset, id)`.
- **`stress.py`** (C7c, ADR-0110): the stress GRID as data. `StressGrid` (a frozen Pydantic model:
  `cost_multipliers`, `slippage_ticks`, `execution_delay_bars`, `fixed_fee_multipliers`,
  `parameter_neighbourhood {enabled, deltas}` and `joint_worst_corner`), `load_stress_grid(path)`,
  `grid_sha256(grid)`, `grid_cells(grid, parameter_names)` (baseline, one-at-a-time, the joint worst
  corner, then the parameter cells; deterministic order and readable ids), `CellObservation`/
  `CellRunner` (what the experiment layer supplies), `tally(...)` (counts, pass rate, mean cash,
  dominant failure rule, flips against the baseline) and `check_monotonicity(...)`, which raises
  invariant I15 (`crucible/core/invariants.py`) unless the ruleset declares a share-shaped or
  cap-shaped rule. It imports `prop.attempt`, `prop._yaml` and `core.invariants`, never the
  experiment layer.
- **`cuts.py`** (C7d, ADR-0113): the cuts DEFINITIONS as data and the per-cut tally. `PropCuts` (a
  frozen Pydantic model: `min_attempts`, `regime_warmup`, and the `calendar`, `regime`
  (`vol_lookback`: `vol_lookback` daily settlement closes and therefore `vol_lookback - 1`
  settlement-to-settlement log returns), `trend` (`trend_lookback`, `trend_flat_bps`), `session`
  (`rth_open`, `rth_close`, `timezone`) and `roll` (`roll_buckets`) dimensions, each `enabled` by
  default), `load_prop_cuts(path)`, `prop_cuts_sha256(cuts)`, `PropCuts.active_dimensions()` (the
  probability dimensions whose `enabled` flag is true; a disabled dimension, and the session block
  when `session.enabled` is false, is absent from the artifact and the report) and
  `PropCuts.disabled_dimensions()` (the removed dimension names, recorded in the summary/manifest
  and named by the report), the causal labelers `regime_labels`,
  `trend_labels`, `session_label`, `roll_label` (plus `roll_effective_dates`), the
  `CutObservation`/`CutTally`/`tally_cuts` tally (counts, pass rate, dominant failure rule, median
  days to the terminal event, mean cash, the session-of-fails breakdown) and `check_partition(...)`,
  which raises invariant I16 (`crucible/core/invariants.py`) when a dimension's cuts do not sum to
  the pooled counts. It imports `prop.attempt`, `prop._yaml`, `data.cme_sessions` and
  `core.invariants`; it never reads the store and never imports the experiment layer. Every label is
  causal (it depends only on data available at or before the start), and a thin cut reports
  `insufficient` instead of a probability.
- **`null_reference.py`** (C7e, ADR-0114, ADR-0117): the null reference as data. `NullReference`
  (kind, schema version 2, ruleset id/version/hash, window, H, execution mode, payout policy,
  cost-assumption hash, participant-profile hash, data fingerprint, the risk grid, the seeds,
  every cell's pass probability, `null_bar` and the cell that reached it),
  `NullReferenceKeys`/`check_match` (refuses another firm, horizon, mode, cost, profile or data;
  the window must equal the evaluation's effective window exactly), `null_bar_of` (the maximum,
  ties to the first cell), `bracket_ticks`/`usd_amount` (the risk-cell conversion, shared with the
  null probe's config builder), and the deterministic JSON I/O. `load_null_reference` refuses a
  document whose `null_bar` is not the maximum over its cells, whose `null_bar_cell` is no cell or
  does not reach the bar, whose `risks`/`seeds` do not match the cells' distinct values, or whose
  window is malformed or reversed. Schema version 2 is the reference
  measured with the one-entry-per-session probe (ADR-0117); `load_null_reference` refuses a
  version 1 file with a message naming the path, versions and the `crucible futures prop-null`
  rebuild command.
- **`verdict.py`** (C7e, ADR-0114): `prop_verdict(inputs, reference) -> PropVerdict`, a pure
  function. It imports `core.types` (`Flag`, `VERDICT_LEVELS`), `core.stats.percentile_interval`,
  `core.invariants.VerdictMonotonicity` (I17) and `prop.null_reference`; it never imports `product`
  (above it) or the experiment layer. `PropCutObservation` is the one cut field it reads.
- **`report.py`** (C7e, ADR-0114): `prop_report(summary, manifest) -> str` (pure, deterministic) and
  `write_prop_report(evaluation_dir, out=None)`, the fixed order of sections of `prop_report.md`.
- **`promotions.py`**: `resolve_promotions(ruleset, profile) -> (promoted, PromotionOutcome)` and
  `promotion_reason`. A rule may carry `promotions` (a better value for a limited offer: a doubled
  payout cap for an account bought during the offer, or a percentage off a FEE when the offer is a
  checkout coupon), each naming the numeric `field` it replaces (`max_usd`, `max_usd_by_payout[0]`,
  a fee's `amount_usd`), its `value` or `multiplier`, the offer window and the profile facts it
  `requires`. Resolution is
  per RUN: a promotion applies only when every requirement is declared and matches and the
  profile's `purchase_date` falls in `[starts_on, ends_on]` (`ends_on: unknown` never continues
  past the ruleset's `as_of`); anything missing or `unknown` leaves the base value and is reported
  (`promotion <id> not applied: <reason>`). A promoted value never changes the file's hash:
  `simulate_attempt` builds its phases from the promoted copy, computes the fee breakdown from the
  promoted ruleset too (ADR-0121), and cites the original.
- **`costs.py`**: the per-COMPONENT execution cost. `FeeRow {component, per_side_usd,
  record_sha256}`, `ComponentFeeRow {root, fee_type, classification_dimension,
  classification_value, covers, per_side_usd, effective_from, effective_to, charge_name}` (one row
  prices exactly its root, its own classification and its dates; a row that covers several
  components is charged once; an `other` row carries its own `charge_name`),
  `ComponentFeeTable {rows, source_sha256}` (rows for one key may not overlap) and the
  `ComponentFeeSource` Protocol: `lookup(root, when, profile=..., components=[...]) ->
  FeeLookup{priced, gaps}` returns only the components it can price — a component in neither map
  was not asked for, and a component it cannot price is a reported gap with its reason, never a
  zero fee. `store_component_fees(store)` returns the `StoreComponentFees` adapter over the stored
  `exchange_fees_v1` dataset, whose every read goes through
  `crucible.data.exchange_fees.fee_rows_as_of` (per root, per participant profile, per component;
  an owner file that prices ES alone is usable).
  `CostPricing`/`ComponentCharge` are the result: one charge per component (`included`,
  `excluded_priced`, `excluded_unpriced`, `unknown`, `assumption`, and `known`/`unknown` for the
  commission), the charged USD, the gaps, and the cost status `complete | conditional |
  unavailable`. `CostAssumption` + `load_cost_assumption(path)` read the unverified, owner-provided
  YAML file (`name`, `kind`, `description`, `provided_by`, `status: unverified`, `evidence`,
  `amounts` per root) that prices exactly the gaps it names; its SHA-256 is recorded.
  `price_components(...)` is the one function that applies the order: commission, then each
  component by its declared status, then the assumption.
- **`engine.py`** (ADR-0122): the internal engine-selection seam. `EngineChoice` is
  `auto | python | native` (process-level switch and `engine_choice_context`, never a config field
  and never written to an artifact); `EngineResolution`/`resolve_engine(choice, ruleset)` choose
  Python unless the optional `crucible_native` module is installed, its interface version
  matches, it is simulation-ready and its explicit `(kind, field, canonical value)` whitelist
  covers every behavioral variant of every rule in the ruleset (fees and pass conditions
  included); `native` refuses with `ConfigurationError` when it cannot. A native module may declare
  a free numeric/Decimal field as `(kind, field, "*")`; the seam honours the wildcard only for
  numeric/Decimal annotations and refuses `"*"` for enum/string/boolean/structured fields, while
  an undeclared field is still refused. `rule_variants_of` and `rule_variant_fields` are the
  whitelist input, cached per ruleset object; `native_capabilities` reads the module's
  capabilities, caching the optional import once per process; `record_resolution` and
  `last_resolution` expose the decision. The stderr line prints only when the native module is
  installed or the choice is not `auto`, and never in a pool worker (the parent prints once).
  Milestone 1 of ADR-0122 wires the seam while Python still does all the work.
- **`equivalence.py`** (ADR-0122): the proof harness `attempt_differences` /
  `assert_attempts_identical`, comparing every field of `AttemptResult` (nested dataclasses and
  exact `Decimal` representations included) and reporting every differing path. It is the
  comparison gate for the native port and the planted-fault tests.
- **Proof-harness scenario module** (`tests/property/prop_engine_scenarios.py`, with
  `prop_engine_coverage.py` and `prop_engine_mutants.py`): deterministic per-ruleset scenarios
  covering pass/funded/payouts, payout refusals (consistency, buffer, days), locks (soft daily,
  high-water-mark, first payout), limits and their one-tick boundaries (multi-day paths reset the
  daily loss so a shadowed drawdown threshold is reached on its own), news block/flatten/cap,
  scaling up/down, rolls, brackets, short, early close, inactivity, activity, profit cap,
  timeout, censoring and the ADR-0125/0126 synthetic scenarios (holiday rule-day, inactivity
  before fill, calendar limit, forfeit order, payout-group cycle, first-payout anchor, reject
  position, promote cap, post-payout/post-forfeit thresholds, hard-over-soft close, ladders after
  payout, gap withdrawal once, intraday trailing at a fill); the 378-variant coverage table
  (330 covered, 48 allowlisted in three written groups) and the 48-mutant engine suite live there
  with the equivalence matrix.
- **`attempt.py`**: `simulate_attempt(...) -> AttemptResult`, one attempt from one start trade
  date: phases in order, each a fresh `PropAccountOverlay` inside `simulate_futures`; outcome
  `pass`/`fail`/`timeout`/`censored`, `PhaseOutcome` per phase, `min_buffer_usd` with where it
  happened, fees broken out, `payouts` (gross, net and the `exact`/`upper_bound` label),
  `payout_policy`, overlay events, rule coverage, evaluation status, `mechanical_outcome`,
  `estimate_status` + reasons, `practical_eligibility`, `scenario_id`, the applied commissions,
  `cash_estimate_status` + reasons, warnings, ruleset identity and the counterfactual label.
  **Fees (ADR-0121):** `_fees` dispatches on `when` — `at_start` once, `at_pass` once only on a
  pass, `per_month` for every started calendar month on the F14 window, `on_reset` per reset
  bought. Every `per_month` fee is reported in `fees_monthly_usd` whatever its `fee_kind`; the
  other periods follow `fee_kind`, and an unknown `when` or `fee_kind` raises. Fee promotions are
  resolved before this breakdown, so a promoted per_month fee applies every month.
  **Fast path (ADR-0116):** `_AttemptInputs` precomputes the tick-converted bars, schedule
  placement/close, validated targets, contract switches and whole-series spread/slippage tables
  once (per worker through `_CellRunner`, or once per direct call); phases slice those arrays
  into `_simulate_futures_fast`, which skips no-op flat bars via `nothing_can_happen` and stops
  when the overlay closes. `_reference_path()` is the private switch that forces the original
  `_window`/`_slice`/`simulate_futures` path; it is not a config field, and the flag is passed into
  spawn pool workers through the initializer so `max_workers >= 2` honours it too. Results are
  byte-identical (golden, property test and the ADR-0116 identity set).
- **`coverage.py`**: `rule_coverage(ruleset, news_covered=...)`, `attempt_coverage(rows)` (the
  scenario's coverage from what the attempts really modeled: a rule is modeled only when EVERY
  attempt modeled it, and an unmodeled attempt keeps its reason and materiality), `evaluation_status`
  (`complete`, `conditional_on_modeled_rules`, `blocked`), `material_unmodeled`,
  `coverage_warnings` and `counterfactual_application`. A news rule without calendar coverage is
  unmodeled material with the coverage reason in its description.
- **`confirm.py`**: `confirm_ruleset(path, ...)`, the owner's interactive verification: prints
  every rule, conflict and assumption and writes the sidecar only after the owner types the first
  12 hex of the content hash. `confirm_batch(paths, firm=..., root=..., excludes=..., review_only=...)`
  (ADR-0118) confirms several rulesets of one firm in one TTY session: `prepare_batch` selects,
  loads and validates every file before printing, skips and lists already verified rulesets and
  refuses unverifiable ones up front; `build_review_model`/`render_review`/`review_lines` group by
  identity (section, phase_id, rule/pass/fee, rule_id, kind; not_modeled by rule; conflict by id;
  context by field) and render plain text wrapped at 100 columns: numbered per-ruleset list first
  (`#1 id v1 size=...`, full sha256, counts; `#n` is defined at the top and used everywhere else
  compressed as ranges like `#3-10, #15`, `all 26`, `all but #1-2`, `only in #1-2`), then
  conflicts, "Assumptions to accept" (each distinct assumption with rationale and touched
  rules/rulesets), material not_modeled, rules by phase (with a short per-phase starting-balance/
  limits block and flattened dotted fields, shared once and differing values as variants), immaterial
  not_modeled, ruleset context, and a numbered Sources appendix (`[S12]`, each distinct source once).
  Each block prints `source [S12]` (with `-> #1-5` only when the source variant's members differ from
  its block) followed by `quote:` and `url:`; a source repeated within one phase repeats the quote
  but not the URL, which stays in the appendix with hashes and transcription data.
  Null/empty/false-default fields are omitted ("fields not shown are not set"). `batch_digest` hashes the canonical sorted `(ruleset_id, version,
  ruleset_sha256)` list; confirmation prints a short recap, asks for the count and the 12-hex
  digest prefix, reloads every file and refuses any changed content hash before writing one
  ordinary sidecar per ruleset. `--review` prints the same review with no TTY and writes nothing.
  It refuses without a TTY and is never exposed over MCP. **Superseded versions (ADR-0119):**
  `--firm` selects only the latest version of each `ruleset_id` and prints the files it left out
  (`Left out (superseded): ... path -> latest (vN)`); naming a superseded FILE explicitly is
  refused with a message naming the latest file and the `--firm` alternative. `BatchResult.left_out`
  and the CLI JSON report the left-out paths.
- **`index.py`**: `build_index`/`render_index` for `rulesets/prop/INDEX.json`, generated by
  `uv run python -m tools.docgen --write`; a v1 file is listed as `pending_migration`.
- **`_yaml.py`**: `safe_load` through PyYAML's libyaml loader (`CSafeLoader`, falling back to
  `SafeLoader`). Every ruleset is parsed twice per index build, and the pure-Python scanner was
  8.5 s of it, which is also the whole cost of `docgen --check` and `prop list` (ADR-0108). Same
  documents, same values: `tests/unit/test_prop_ruleset.py` pins that the two loaders agree on
  every shipped file.
- **`list.py`**: `list_document`, what `crucible prop list --json` and `crucible_prop_list` print.
  It derives `superseded`/`superseded_by` per `(firm, ruleset_id)` from the versions in the files
  (never written in the YAML; ADR-0119) and exports `file_identity`, `superseded_by_path` and
  `latest_selection`, which `confirm.py` and the evaluation path share.
- **`sources.py`**: the evidence self-check. `verify_sources(ruleset, root)` refuses a citation that
  does not resolve to saved bytes and `check_sources` returns the same as a report (`SourceCheck`
  with counts and every `SourceProblem`). It hashes every file under `root`, so each attribution's
  `snapshot_sha256` must name a page that is there and its `quote` must appear in THAT page's text
  (UTF-8, entities unescaped, whitespace collapsed, tags stripped on the second pass); an image
  transcription must also resolve `image_path` under the root to a file whose sha256 is
  `image_snapshot_sha256`, and its `transcription` is never compared with page text, because the
  values are printed only in the picture. A `synthetic: true` attribution is skipped and counted.
- **`validate.py`**: `validate_ruleset_document` (`crucible prop validate`), the two JSON Schemas,
  and `listing_document`.
- **A superseded evaluation:** `run_prop_evaluation` still runs a file whose higher version exists
  (an account may have been bought under the old rules) and adds a `superseded` block to
  `summary.json` and `manifest.json` ONLY in that case (naming the newer version and file), never
  changing `schema_version` or a current-version artifact's bytes; the CLI prints a `superseded:`
  line and `prop_report.md` labels it. Old summaries stay loadable.

## The account lifecycle (ADR-0107 section 9, ADR-0126)

States: `evaluation`, `funded_active`, `payout_pending`, `funded_locked_until_reset`, `failed`,
`passed_terminal`, `censored`. Every transition is recorded with its time, from, to and cause. The
end-of-day order is fixed (ADR-0126):

1. **Day statistics**: `DayStats.close_balance` is the day's trading balance before this close's
   forfeit or payout.
2. **Loss rules at the close**: every EOD-evaluated failure threshold; a hard breach wins over a
   soft one whatever the declaration order (hard first, then the lower/more adverse threshold,
   then rule id, as the fill path ranks them).
3. **Activity requirement and time limit** (before the pass and the payout).
4. **Daily profit cap**: `promote_phase` at profit meeting or exceeding the cap (its declared
   comparison); `forfeit_excess` only above the cap. A forfeit is removed from the balance before
   the same close's pass and payout read it.
5. **Pass conditions** on the post-forfeit balance.
6. **Payout** on the post-forfeit balance: no trade yet means no payout;
   `first_payout_after_calendar_days` counts from the phase's first trade; a `payout_group` pays at
   most one path per close and any payout of the group resets every path's cycle anchors/base
   (`count` — `max_usd_by_payout` / `max_payouts` — is per path); a payout on a soft-locked day is
   recorded and the account stays `funded_locked_until_reset` until its reset.
7. **Post-close threshold tests**: after a forfeit and after each payout, every loss threshold is
   tested on the new balance at that close's instant; an account left at or below a threshold fails
   there and the payout already taken still counts.
8. **Balance-dependent ladders for the next day**: the balance-keyed `scaling_plan` and
   `news_restriction.cap_ladder` read the post-forfeit/day-balance; `daily_loss` with
   `reference: prior_eod_balance` snapshots the same post-forfeit/post-payout rule-visible balance
   for the next rule-day.

A `promote_phase` action on the LAST phase has no next account to open: the phase outcome is
`pass`, the lifecycle moves to `passed_terminal` and the attempt ends there as a non-failure
terminal outcome (a `daily_profit_cap` that fires flattens a position still open at that close).
A firm whose cap "automatically moves you live" when the ruleset stops at the funded phase is
therefore modelled as a pass of the last phase, never as a fail and never as a continuation.

## Scenarios (ADR-0107 section 7)

A conflict keeps both sources. `scenarios(ruleset)` returns the primary (`scenario_id: primary`,
label `official`) then one full `PropRuleset` per `(conflict, alternative)` with the id
`<conflict_id>#<index>` and label `sensitivity`. A sensitivity scenario is never an official plan
and a result computed from one reports its `scenario_id`.

A sensitivity scenario can only express a CONTRADICTION: a `conflict` names a rule field and two
values, each with its own attribution, and the engine applies the alternative. A reading the source
does not contradict but merely SILENCES (a plan whose funded page says what locks the maximum loss
limit and nothing about what a payout does to it) cannot be a scenario: it is a named
`assumption_kind: provisional_conservative` assumption on the primary rule, and the alternative
reading is recorded in the firm's `RESEARCH.md` instead (ADR-0107, 2026-11-24 amendment; the
FundedNext Rapid Pro and Rapid Daily `threshold_after_payout: lock_on_first_payout` is that case).

## Estimate status and practical eligibility (ADR-0107 section 11)

- `estimate_status` is `unavailable` when a critical rule is unmodeled, or the commissions (or a
  fee the commission excludes) are unknown without a named `cost_assumption`; `partial` when a
  material rule is unmodeled, a news window is uncovered, a payout cap is `unknown`, or the attempt
  trades through an unsourced CME session-calendar window; `conditional` when the ruleset is
  unverified or a cost assumption was used; otherwise `complete`. Every reason is reported. A
  news-coverage reason ("the economic calendar does not cover the attempt period") is listed only
  when a `news_restriction` rule REQUESTED an event type the calendar does not cover: a ruleset with
  no news rule is never gapped, and a `not_modeled` entry whose id mentions news (FTMO's
  discretionary rule) is a conduct note, not a calendar gap.
- **Session-calendar coverage.** A rule measured against the session schedule — a session-relative
  `flat_by`, the rule-day boundary, the end-of-day test — is only as good as that schedule. The CME
  table flags the sessions it could not source (`verified: False`: the 2023 holidays other than
  Labor Day, Christmas and New Year, and MLK 2024, were never archived). An attempt that trades
  through such a window reports it as `session_calendar_gaps` (`"<first>..<last>"`, the window's own
  Chicago days, which is why the 2023-11-24 session is caught: it opens on 2023-11-23), the estimate
  becomes `partial` with the reason `session calendar unsourced <first>..<last>`, and a warning says
  which rules are affected.
- `practical_eligibility` is `blocked_by_compliance` when a critical compliance rule with
  `action: block` applies to the exact `execution_mode` (`automated` or `manual`); the block wins
  over everything, because it says the account may not be traded that way at all. Otherwise, when
  at least one applicable rule states an obligation the SIMULATION cannot prove, it is
  `eligible_conditional` and every condition is listed (sorted, de-duplicated) in the result,
  `summary.json` and `attempts.parquet`. Two declarations state such an obligation:

  - `effect: condition` with its `condition` text (orders only through the firm's API, only from the
    trader's own device, no HFT);
  - a `material` rule with `action: block`, listed as `<rule_id>: <restriction>` (Lucid's HFT ban,
    Apex's high-risk-strategy rule, MFFU's conduct list). A ban the firm does not call critical is
    not a clearance: before ADR-0107's 2026-11-24 amendment the engine reported such a plan as
    plainly `eligible` and listed nothing.

  A mechanically successful attempt under a condition is a CONDITIONALLY valid pass, never a
  practically valid one. With no blocker and no condition it is `eligible`. An `immaterial` block
  contributes no condition. `PracticalEligibility` (`status`, `conditions`, `blocker`) is what
  `practical_eligibility(ruleset, execution_mode)` returns, and `blocks_conditionally` /
  `blocking_condition` are the two pure functions that build the material-block entry.

## The per-bar order (ADR-0106 section 3)

The simulator calls the overlay at fixed points of every bar:

| # | Hook | What happens |
|---|------|--------------|
| 1 | `begin_bar` | the rule-day transition keyed by the CME TRADE DATE of the bar's session (ADR-0125): every segment of one two-segment holiday session is one rule-day; the daily-loss reference resets once per trade date, soft locks lift at the first bar of the new trade date, the scaling plan takes the limit its last close chose, the inactivity gap for trade date D is tested BEFORE any fill of D, and a calendar time limit that expired before this session times the phase out before any fill |
| 2 | `begin_bar` (gap test) | equity at the bar's open with the position carried in; a threshold already crossed liquidates at the open (a hard breach wins over a soft one), stamped at the bar's open |
| 3 | `forced_flat` | the first bar reaching a `flat_by` instant (absolute or session-relative) or a news window that flattens liquidates at its open; no entry until the reopen time. A FIXED clock whose instant lies inside a scheduled halt uses the halt edge (the last bar before the halt) as its effective flat instant, and entries stay blocked until its reopen (ADR-0125); for the session-relative form the reopen IS the session's scheduled close |
| 4 | `admit` | the target the account allows. Each rule that REFUSES the entry is recorded under its own id and reason first (`session_entry_block` for a session-close `flat_by` window, `news_entry_block` for a news window, `entry_blocked` for a lock), then the contract limit and scaling plan by contract weight (`clip` or `reject`). `action: reject` refuses an increase or a flip and keeps the position; a reduction or a close is always allowed. A `resize` is recorded under the size rule only when the SIZE limit changed the size |
| 5 | `favorable` | the bar's favourable extreme in equity terms (high for a long, low for a short) updates the high-water marks **first**; it never uses a price the position did not hold |
| 6 | `breach_prices` | each active threshold's breach price, merged with the touched lot stops, recomputed after every stop |
| 7 | `breach_filled`, `fill` | one breach consequence (hard closes, soft locks); on every fill the day statistics and inactivity, the intraday trailing high-water mark observes the fill price (including a flat exit at the open after a favourable gap), AND each `evaluated: intraday` loss threshold is tested against the POST-fill basis at the fill's own price, flat included: a crossing fails at that instant, stamped at the fill's time, and a position still open is liquidated at that fill's price (ADR-0106 amendment 2026-11-23, ADR-0126) |
| 8 | `end_bar` | the close mark; on the rule-day's last scheduled bar the close runs in ADR-0126 order: day statistics; EOD loss rules (hard before soft whatever the declaration order); activity requirement; time limit; daily profit cap; pass conditions; payout; post-forfeit/post-payout threshold tests; then the balance-dependent ladders for the next day. An EOD breach liquidates **at that close**; a pass with a position open flattens it **at that close** as `phase_flatten`. The time limit is tested **before** the pass conditions, so a firm's own limit ending the phase on the same close wins. **Every pass condition is required, at a point where each can be evaluated** (`crucible.prop.rules.pass_frequency`): a phase carrying an `evaluated: eod` condition can pass ONLY here, on the closed trade date, never on an intraday close, however many frequency-less (`min_trading_days`, `consistency`) or `evaluated: intraday` conditions hold; a phase whose pass conditions are ALL `evaluated: intraday` or frequency-less may pass at every bar's close (its touch counts at the bar's favourable extreme) |
| 9 | `finish` | the end of the data: an unresolved attempt whose data ends inside a rule-day is `censored` |

**Joint pessimism** (`high_before_low_conservative`): the favourable extreme and the adverse touch
are both applied, even when no single path inside the bar produces both. That is an upper bound on
harm, not a claim about the path: it can fail an account a real path would have kept. The bias is
in one direction only, against passing, and it is declared.

**The liquidation model.** A breach is a market liquidation, never a guaranteed fill at the
threshold: the fill pays the bar's open (or close) spread and slippage plus
`liquidation_extra_slippage_ticks` per contract, charged as money, so a fill never leaves the bar's
`[low, high]` (AGENTS.md section 9).

## The rule kinds (schema version 2)

| Kind | Parameters | Semantics |
|---|---|---|
| `profit_target` | `amount_usd`, `basis: balance\|equity`, `evaluated`, `require_flat` | pass: the basis reaches `starting_balance + amount`; `evaluated: eod` is tested only at the rule-day's last scheduled bar (a touch lost by the close does not pass) and holds the whole phase back to that bar, `evaluated: intraday` at every close |
| `static_drawdown` | `amount_usd`, `basis`, `evaluated` (**required**), `comparison` (`<=` only), `action` (`fail` only) | threshold `starting_balance - amount`, never trails |
| `trailing_drawdown` | `amount_usd`, `mode`, `evaluated`, `basis`, `hwm_basis`, `lock {on: [hwm, first_payout], ...}`, `comparison` (`<=` only), `action` (`fail` only) | threshold `hwm - amount`; the lock freezes it at the FIRST trigger that fires. `on` is a LIST: a bare `on: hwm` is refused. `mode: intraday` observes the fill price at every fill (including a flat exit) and the bar's favourable extreme while a position is held; `evaluated: eod` tests at the close only |
| `daily_loss` | `amount_usd` / `pct_of_reference` / `amount_by_balance_tier`, `reference`, `basis`, `evaluated` (`intraday`/`eod`), `comparison` (`<=` only), `action`, `reset {time, tz}` (must equal the ruleset reset) | threshold `reference - amount`; soft locks, hard fails; evaluated intraday tests after every fill and intrabar, eod at the close. `pct_of_peak_profit` and `non_decreasing: true` are refused (ADR-0126) |
| `max_contracts` | `limit` (weighted) or `per_instrument`, `comparison` (`<=`/`>` load, not read), `action: clip\|reject` | admission; `reject` refuses an increase or a flip and keeps the position, reduces/closes are always allowed |
| `scaling_plan` | `steps` (`min_profit_usd` or `min_balance_usd` per rung, the first may omit it = the floor rung), `evaluated` (`eod` only), `basis`, `comparison` (the rung boundary of a balance ladder; profit ladders keep `<=`), `on_excess: clip\|reject` | the limit for the next rule-day, chosen at the close; a balance ladder reads the post-forfeit/post-payout closing BALANCE (absolute tiers, no profit subtraction) |
| `flat_by` | `time`+`tz` **or** `minutes_before_session_end`, `reopen`, `action: auto_liquidate\|fail` | a forced-flat clock; the session-relative form follows the CME early close; a fixed instant inside a scheduled halt is enforced at the last bar before the halt, entries blocked until the reopen (ADR-0125); `reopen` is not allowed on the session-relative form |
| `min_trading_days` | `days`, `unit: trading_days\|winning_days` (`trade_dates`/`calendar_days` refused), `day_counts_if`, `comparison: >=` | pass condition |
| `consistency` | `max_day_share`, `measure`, `applies_to`, `window`, `numerator_window`, `denominator_window`, `comparison` (`<`/`<=`) | the best day's share of total profit, with the two windows declared separately; `<=` admits a share equal to the limit, `<` refuses it. A pass-scoped rule must be `all_time` |
| `payout` | `min_days_since_last`, `min_profitable_days`, `min_traded_days`, `min_day_profit_usd`, `window`, `buffer_usd`, `split`, `min_usd`, `max_usd: number\|unlimited\|unknown`, `max_usd_by_payout`, `max_pct_of_balance`, `max_share_of_withdrawable`, `min_new_profit_share_of_request`, `min_profit_since_last_usd`, `cycle_goal_usd`, `first_payout_after_calendar_days`, `payout_group`, `max_payouts`, `threshold_after_payout`, `set_threshold_to` | a withdrawal from a funded phase at the close; no trade yet means no payout; `first_payout_after_calendar_days` counts from the phase's first trade; group paths share the cycle anchors/base while `count` is per path; `threshold_after_payout: lock_on_first_payout` is shipped and NOT read (the trailing rule's `lock.on: first_payout` drives the lock) |
| `time_limit` | `max_calendar_days` or `max_trading_days`, `comparison: >=` | a phase without a pass times out; day 1 is the start trade date, the last tradeable trade date is `start + C - 1`, timeout at its close or before any fill of the next session when that date has no session (ADR-0125) |
| `fee` | `fee_kind: evaluation\|activation\|reset\|monthly`, `amount_usd`, `when: at_start\|at_pass\|per_month\|on_reset` | attempt cost accounting only; `when` decides timing/frequency, `per_month` fees are reported in `fees_monthly_usd` whatever their `fee_kind` (ADR-0121), and `monthly` must use `per_month` while `reset` must use `on_reset`; `at_pass` is charged when the EVALUATION phases all passed (`evaluations_passed`, the `classify_attempt` rule), not when the last phase did; promotions still apply |
| `daily_profit_cap` | `amount_usd`, `action: forfeit_excess\|promote_phase`, `basis`, `evaluated` (`eod` only), `comparison` (`>=`/`>`) | the per-day profit ceiling; `promote_phase` fires at profit meeting/exceeding the cap, `forfeit_excess` takes only the excess above it |
| `inactivity` | `max_gap`, `unit: calendar_days\|trading_days`, `rolling_window: true`, `observed: eod`, `comparison` (`>=`/`>` load, not read), `action: fail` | a maximum gap between trading days; a `calendar_days` gap counts from the day before the phase's own start before the first trade (ADR-0120), then from the last trade date, while `trading_days` counts rule-days; the gap for trade date D is tested before any fill of D (ADR-0125) |
| `activity_requirement` | `days`, `window`, `unit: calendar_days\|trading_days`, `qualifies_if`, `observed: eod`, `comparison: >=`, `action: fail\|close_account` | at least N qualifying days in every rolling window of M days; a `calendar_days` window of N days holds N trade dates' calendar days ending today |
| `news_restriction` | `event_types`, `instruments`, `pre_minutes`, `post_minutes`, `scope: new_entries\|holding\|all_trading`, `flatten: before_window\|none`, `effect: block\|contract_cap` (**required**, no default), `cap_contracts` (a flat contract WEIGHT, like `max_contracts.limit`) **or** `cap_ladder` (a balance-keyed `ScalingStep` ladder of weights, boundary from `comparison`, first rung may be the floor; **exactly one** when the effect is `contract_cap`, neither for `block`), `action` | a scheduled-event trading window: block the entry or clip the size inside it; a `cap_ladder` rung is chosen from the closing BALANCE for the whole next rule-day (the first rule-day reads the starting balance, a zero/negative balance takes the floor rung, and `>` keeps an exact boundary in the lower rung), exactly like a balance-keyed `scaling_plan` |
| `compliance` | `restriction`, `applies_to_execution: [automated\|manual]`, `materiality`, `action: block\|none`, `effect: condition` with a REQUIRED `condition` text | practical eligibility, never the mechanical account: `action: block` gates it, `effect: condition` lists an obligation the sim cannot prove |

`inactivity` (ADR-0120, ADR-0125): before the phase's first trade a `calendar_days` gap is
measured from the day before that phase's `start_day` (the start day itself is an idle day until
a trade happens); after a trade it is measured from the last trade date, and `trading_days`
counts rule-days as before. The gap for trade date D is tested at the first bar of D before any
fill of D is accepted; the comparison stays `gap > max_gap` (the shipped `>=` declarations are
not read). A funded phase that begins after a pass gets its anchor from its own first bar. The
overlay snapshot stores the last trade date so a resumed account keeps the anchor.

Every rule kind requires `comparison` and `action` (its state transition) explicitly, and none of
`basis`/`hwm_basis`, the threshold, `evaluated`/`mode`/`observed`, `reset`, `comparison` or `action`
has a default: the declaration is the rule, and the C7a implicit forms (`severity`, `consequence`,
`on_excess`, `on_breach`) are gone. `evaluated` is required on every threshold rule because when a
firm tests a threshold is a firm's rule, not the engine's guess; a trailing rule's `mode` (when the
mark moves) and `evaluated` (when the threshold is tested) are separate declarations, and
`hwm_basis` is separate from `basis`. Per-rule `effective_from`/`effective_to` are informational
(a version carries a change), but a rule whose `effective_to` is before the ruleset's `as_of` is
refused: an expired rule cannot sit in a current ruleset.

## Fields shipped rulesets declare that the engine does not read

These values are shipped and MUST keep loading; the engine applies the reading in the right
column. They are not silently different: each is a declared value with no simulation effect beyond
what the row says. (The corresponding unshipped values the engine also does not honour are
refused at load — the next subsection.)

| Rule.field | Shipped values | Engine reading applied |
|---|---|---|
| `inactivity.comparison` | `>=` (166 rules), `>` (142) | `gap > max_gap` for both; a gap equal to `max_gap` survives |
| `inactivity.observed` | `eod` | the gap is tested at the first bar of each trade date (before its fills), not only at the close |
| `max_contracts.comparison` | `<=` (414), `>` (58) | `abs(weighted) > limit` refuses/clips regardless; the exact limit is admitted |
| `flat_by.comparison` | `>=` (654), `<=` (168) | a clock has no threshold; the flat instant and reopen are read from the other fields |
| `activity_requirement.comparison` | `>=` (180) | a window with fewer than `days` qualifying days violates it; equality passes |
| `activity_requirement.observed` | `eod` | checked at every rule-day's close |
| `scaling_plan.comparison` on a profit ladder (`min_profit_usd`) | `<=` (208) | rungs apply at `>=` their profit threshold; the declaration is vestigial (a balance ladder's `>`/`>=` IS read) |
| `payout.comparison` | `>=` (378) | `gross >= min_usd` pays (equality pays); any other comparison is refused |
| `payout.threshold_after_payout: lock_on_first_payout` | 69 rules | not read; the lock is driven by `trailing_drawdown.lock.on` containing `first_payout` (all 69 also declare it) |
| `daily_profit_cap.evaluated` | `eod` (43) | tested at the rule-day's close |
| `daily_profit_cap.comparison` on `forfeit_excess` | `>=` | forfeit takes only the profit strictly above the cap; `promote_phase` DOES read the comparison (`>=` meets, `>` strictly exceeds) |
| `news_restriction.comparison` on `effect: block` and a flat `cap_contracts` | `>=`, `<=` | the window/block/cap is read from `effect`, `scope`, `flatten` and the cap fields; only a `cap_ladder` reads the comparison |
| `news_restriction.action: block_entries` vs `flatten_and_block` | both shipped | both are inert: the entry block and flatten come from `effect`/`scope`/`flatten`/`cap_*`; only `action: fail` additionally fails the account on a flatten |
| `consistency.measure` | `best_day_profit/total_profit` | the only permitted literal |
| `consistency.action` | `block_payout`, `promote_phase` | not read; `applies_to` decides whether the rule gates a pass or a payout |
| `min_trading_days.comparison` | `>=` (95) | `>= days` qualifying days; equality passes |
| `min_trading_days.action` | `promote_phase` | the only permitted literal |
| `time_limit.comparison` | `>=` (184) | the limit expires at the declared day count |
| `time_limit.unit` | `calendar_days` / `trading_days` (184) | validated to match the declared limit; which limit field is set chooses the count |
| `fee.comparison` / `fee.action` | `>=` / `charge` | a fee is charged at its `amount_usd`; the comparison/action are the only permitted literals |
| `compliance.comparison` | `>=` (1572), `<=` (88) | not read; the restriction's `action`, `effect`, `materiality` and `applies_to_execution` drive eligibility |
| `daily_loss.reset` | the ruleset's reset (all 454) | validated to name the same instant as `ruleset.reset`; the rule-day is the CME trade date (a different instant is refused, not ignored) |
| `ruleset.reset` | 18:00 America/New_York / 17:00 America/Chicago | the rule-day boundary is the CME trade date; the clock is validated (whole-minute) and used for rule notes/legacy fallback when no session date exists |
| `_Rule` metadata (`description`, `source`, `evidence`, `assumption(s)`, `supporting_sources`, `effective_from`/`effective_to`) | every rule | provenance/reporting; `effective_to` before `as_of` is refused at load |

## Values refused at load (ADR-0125, ADR-0126)

A schema value the engine does not honour and no shipped file uses is refused with an actionable
message naming the rule, field, value and reason. The refused families are: comparisons on
static/trailing/daily loss other than `<=`, on `profit_target` other than `>=`, on `time_limit`
other than `>=`, on `payout`/`fee` other than `>=`, on `daily_profit_cap` outside `>=`/`>`, on
`min_trading_days`/`activity_requirement` other than `>=`, on `inactivity` outside `>=`/`>`, on
`max_contracts` outside `<=`/`>`, on `flat_by` outside `<=`/`>=`, on `news_restriction` outside
the shipped block/flat pairs; non-`fail` actions on `static_drawdown`/`trailing_drawdown`;
`pct_of_peak_profit` and `non_decreasing: true`; `on_request` anywhere; non-whole-minute reset
seconds; a daily-loss reset different from the ruleset reset (a second clock); non-null
phase-level `max_calendar_days`/`max_trading_days`; `min_trading_days.unit` outside
`trading_days`/`winning_days`; `inactivity.unit` outside `calendar_days`/`trading_days` and
`rolling_window: false`; `scaling_plan.evaluated` other than `eod`, a non-`<=` profit-ladder
comparison, or `min_profit_usd`/`min_balance_usd` mixing (already refused); a session-relative
`flat_by` with a `reopen`; news action/scope/flatten mixes the engine does not implement
(`contract_cap` outside `new_entries`/`none`/`block_entries`, `fail` without
`before_window`/non-`new_entries`, `flatten_and_block` without `before_window`, `block_entries` with
a flatten); and pass-scoped `consistency` with a `since_last_payout`/`current_cycle` window.
`crucible prop validate` prints the refusal for a file that declares one.

## Attempts and payouts

`simulate_attempt(..., payout_policy="max_eligible"|"none", execution_mode="automated"|"manual",
news_events=..., news_coverage=..., exchange_fees=..., cost_assumption=..., resets_purchased=...,
scenario_id=...)` runs the phases in order and records the trader's choice. A payout is a
withdrawal recorded apart from trading P&L: `withdrawable = balance - (base + buffer_usd)`; the
gross is the smallest of the declared caps and `withdrawable`, and a payout happens when it is at
least `min_usd` and every gate holds. No trade yet in the phase means no payout;
`first_payout_after_calendar_days` counts calendar days from the phase's first trade (stored in
the overlay snapshot). `min_new_profit_share_of_request` is one of those caps: a request of X
needs new profit since the last payout of at least `share * X`, so the policy asks for the
largest X that satisfies every term. A `payout_group` pays at most one path per close
(`max_eligible` takes the largest net); any payout of the group resets the cycle anchors and
post-payout base of all its paths, while `count` (the `max_usd_by_payout` rung and `max_payouts`)
is per path. An independent group is untouched. A payout on a soft-locked day is recorded and
keeps the account locked until its reset; after a forfeit or a payout the loss thresholds are
tested on the new balance at that close. `payouts_usd` is the trader's net, `fees` breaks the costs
into evaluation, activation, monthly (per started calendar month from the purchase through the
month of the attempt's terminal event, never a month after it) and reset,
`net_cash_usd` is the payouts minus the total, and `payouts` lists every payout with its gross,
net and `exact`/`upper_bound` label. An `at_pass` fee is charged when the EVALUATION phases all
passed (`evaluations_passed`, shared with `classify_attempt`); a failed later evaluation phase
reports no `days_to_pass`.

The ruleset's commissions replace the run's fee schedule (spread and slippage still come from the
run's cost schedule). Unknown costs are never treated as zero: a component the ruleset leaves
`unknown` (or an `excluded` one no source can price) keeps the run's own value in the charged
schedule as the labelled placeholder, as `commission` already does, while its reported USD stays
`None` and the cost status stays `unavailable` (ADR-0126). `commissions.components` declares,
for each of the four components (`exchange`, `clearing`, `nfa`, `other`), whether the firm's
per-side commission contains it (`included`), excludes it (`excluded`: the amount is added from the
`ComponentFeeSource`, resolved through the run's participant profile) or does not say
(`unknown`). All four keys are REQUIRED and there is no `all_in` shortcut: an `included` or
`excluded` declaration needs a quotation that says so, and `commissions.evidence` records whether
the commission figures themselves are `official_quote` or `owner_provided`. The old
`commissions.includes_exchange_and_regulatory_fees` flag is REFUSED by name, with a message naming
this block.
- **What counts as "a quotation that says so" (MFFU review, F.1-F.5, ADR-0107 amendment of
  2026-11-24).** A firm that publishes ONE all-in number and a group phrase for what it contains
  ("Includes Contract Specifications, Commissions, and Trading Fees") HAS stated inclusion: that
  phrase is the quotation, and the owner decided that "Trading Fees" standardly denotes the exchange
  fee and the NFA assessment, so `exchange` and `nfa` are `included` with the subtitle as their
  `text`. What the phrase does NOT name stays `unknown` (`clearing`, `other` here), never `included`
  by association - the conservative reading, and the same shape Topstep's files carry. The owner
  decision and the resulting arithmetic are recorded in the file's `commissions.source.section`,
  because the schema has no assumption field on a cost component.

Every gap — an `unknown` component, an `excluded` one the dataset cannot price, an unknown
commission — makes `cash_estimate_status` `unavailable`. The only way to a number is a
`cost_assumption` FILE the run passes explicitly (`--cost-assumption`, MCP `cost_assumption`): it
prices exactly the root and components it lists, it may not override a component the ruleset
includes or the dataset already priced, an `unknown` component it prices is ADDED (worse for the
strategy), and the recorded SHA-256 names the file. Because it is a user's statement and not a firm
value, the resulting estimate is `conditional`, never `exact`.

**A gap the file leaves is never a bound.** If ANY gap remains AFTER the assumption file was
applied, `cash_estimate_status` is `unavailable` — never `lower_bound`, never `conditional` — and
its reason names the components still missing (`cost assumption 'upper-bound-v1' does not price
commission, so the net cash is not a number`). A ceiling on some of the components is not a ceiling
on the cost, so a `lower_bound` label there would claim the unpriced component is free (ADR-0107,
2026-11-24 amendment, F6). The four surfaces agree by construction: the attempt rows carry the
label and `cost_gaps`, `summary.json` takes the worst attempt status and reports no mean at all,
and the CLI text prints `net cash: - USD per attempt (unavailable)`; the MCP tool returns that same
`--json` document.

### The kind of a cost assumption: `point_estimate` or `upper_bound`

An assumption file says what its amounts CLAIM (`kind`, REQUIRED since the 2026-11-23
owner-decision amendment of ADR-0107; `docs/GLOSSARY.md`, "Upper-bound cost assumption"):

- `point_estimate` — the owner's best single figure. It names the costs it estimates, so an amount
  that lands on a component the firm already has (an `included` one, one the fee dataset priced, a
  stated commission) is a contradiction and is REFUSED.
- `upper_bound` — an explicit, versioned ceiling (`rulesets/prop/cost_assumptions/upper_bound_v1.yaml`)
  that fills only the GAPS a firm's own sources leave, for a preliminary analysis across every firm.
  It is a table over every root and component, so an amount that lands on a cost the firm already
  has is skipped, never charged and never an error. It never prices an `included` component, never
  one the dataset priced, never a commission the firm states, and its estimate is still
  `conditional` — never `complete`.

An upper-bound run labels the artifact: `cost_bound: upper` in `summary.json` (top level and every
scenario) and in every `attempts.parquet` row, the cash statistic `lower_bound` WHEN the file
priced every remaining gap (the cost is a ceiling, so the net cash can only rise once real costs
arrive; a gap it left keeps the cash `unavailable`), the pass probability's reason
`costs are an upper bound: the probability is pessimistic and any net cash under it is a lower
bound`, and the comparability note *firms with fewer sourced cost components receive more of the
bound, so cross-firm comparisons under it are pessimistic for the less documented firms* (the bound
fills gaps, so a firm that states its costs is charged less of it). The file is hashed like a
ruleset: its `sha256` is in `rulesets/prop/INDEX.json` (an entry of kind `cost_assumption`) and in
the run's `summary.json`, sealed manifest and every attempt row. A change is a NEW version
(`upper_bound_v2.yaml`), never an edit in place once merged.

### The participant profile: classification resolved per component

A fee row does not state a participant type. It states the ONE classification dimension it needs
(`classification_dimension`) and the value it is written for (`classification_value`) — an exchange
row `cme_membership_status = non_member`, the NFA row `nfa_assessment_eligibility = fcm_member`, a
charge the source says is the same for everyone `none`/`all`. A run therefore declares a
**participant profile**: an immutable, flat mapping from dimension name (an identifier matching
`^[a-z][a-z0-9_]*$`, not a fixed enum) to value, in a YAML file
(`crucible.data.exchange_fees.ParticipantProfile`, `load_participant_profile`,
`--participant-profile FILE`, MCP `participant_profile` as an object):

```yaml
cme_membership_status: non_member
nfa_assessment_eligibility: fcm_member
```

Resolution is PER COMPONENT, and it has no default:

- a row whose dimension the profile does not declare, or declares `unknown`, makes that component a
  gap whose reason is `classification <dim> not declared`;
- a row whose stated value differs does not apply;
- `none`/`all` rows apply to every participant and need no profile entry;
- exactly one applicable row prices the component; two are refused as ambiguous; none is a gap.

There is never a fallback to "the only row there is", and the former "an NFA row prices any
participant" pass-through is gone. `other` is the one summing exception: two rows with different
`charge_name`s on one date are two distinct charges and both are added.

The profile is REQUIRED as soon as a component is `excluded`, and optional otherwise (recorded when
given). Its canonical SHA-256 goes in `summary.json`, the sealed manifest and every
`attempts.parquet` row (`participant_profile_sha256`), and it is part of the evaluation id, so two
profiles are two artifacts. Using it makes the estimate `conditional` with the reason
`participant profile declared by the run, not stated by the firm`: a profile is a run's declaration,
never a firm's statement, so it never makes a cost `complete`.

The per-side amounts are resolved at the attempt's `start_trade_date`, and a fee change the table
states inside the attempt's window is reported in `warnings` (one schedule per attempt, never a
silent mid-window change).

`cash_estimate_status` is the label on the money: `exact`, `conditional` (a named cost assumption
was used and it left no gap), `lower_bound` (the run's cost assumption is an `upper_bound` file that
priced every remaining gap: the cost is a ceiling, so every net-cash number is the LEAST it can
be), `upper_bound` (a payout cap the sources do not state: the simulation pays what the other terms
allow, so every payout amount and cash statistic is the MOST it can be) or `unavailable` (a gap
remains after the assumption file, so there is no number); `cash_estimate_reasons` names the gap,
and `estimate_status` is at best `partial` when a cap is unknown. An `unknown` cap is never read as
`unlimited`. `lower_bound` wins over a payout cap's `upper_bound` on the cash statistic because it
applies to every attempt of the run; the per-payout `bound` still says `upper_bound`.

## The attempt sequence (C7b, ADR-0107 section 4)

`crucible.experiments.futures_prop.run_prop_evaluation` is the only caller that runs
`simulate_attempt` in sequence: one attempt per Globex trade date of a futures run's window, over
the run's own prepared bars, targets, rolls and raw per-contract bars, with an analyst horizon H in
TRADING days and one ruleset per scenario (`scenarios="primary"` or every sensitivity scenario of
its conflicts). It classifies each attempt `pass | fail | timeout | horizon | censored`, and a
`censored` attempt is its own class: never a failure, never a pass. `classify_attempt` reads the
EVALUATION phases only, so a funded phase's own breach or timeout is a descriptive fact about a
start whose evaluation passed, not a different outcome class.

The flat-window half of a session-relative `flat_by` is enforced by the overlay and, since C7b,
in BOTH directions: a position is liquidated at the bar that reaches the flat instant
(`forced_flat`) and no entry is admitted from that instant until the session's scheduled close
(`_flat_window`), which is what `flat_by.reopen` defaults to for the session-relative form. A firm
that states its own reopen clock keeps it (the C7a form). Hand test:
`tests/unit/test_prop_flat_by_entry_block.py` on the sourced 2024-11-29 early close (18:15 UTC).

`simulate_attempt` reports `days_to_pass_trading` / `days_to_pass_calendar` from the attempt's OWN
first bar (the phase's bars are numbered from zero inside the simulation, so the offset is added
before the day counts and the pass date are read), and `PhaseOutcome.first_bar`/`last_bar` are in the
attempt's coordinates. `PhaseOutcome.trading_days` counts the trade dates the phase actually lived
through, from its first bar to the bar of its terminal event (a first-session failure reports 1,
never the horizon's H). Hand test: `tests/integration/test_prop_pass_frequency.py`, the 06-05
assertions of `tests/integration/test_futures_prop.py` and
`tests/integration/test_prop_attempt_accounting.py`.

## The stress grid (C7c, ADR-0110)

A prop evaluation answers for ONE configuration. `crucible futures prop --stress GRID` replays the
SAME start dates under a grid of worse assumptions and reports, per cell, what changed. The grid is
a file (`examples/futures/prop_stress_grid.yaml`); nothing is hardcoded in the engine.

| Axis | What it multiplies / moves | Default |
|---|---|---|
| `cost_multipliers` | the PER-SIDE money the attempt pays: the ruleset's commission plus the components charged on top (`CostSchedule.fees_per_side`). Spread and slippage TICKS are not touched (the slippage axis stresses those), and fixed fees are not touched | `1, 1.25, 1.5, 2` |
| `slippage_ticks` | whole ticks added AGAINST every market fill (entries, exits, stops, liquidations, phase flattens), after the fill model. A moved price that would leave the bar's `[low, high]` is clipped to the extreme and counted (`extra_slippage_clipped`); roll legs are exempt (their price is the raw contract's) | `0, 1, 2` |
| `execution_delay_bars` | extra bars a decided target waits before it may fill, at the LATER bar's open. Needs `fill: next_eligible_bar_open`; a waiting order is re-armed only when the decision changes | `0, 1` |
| `fixed_fee_multipliers` | the attempt's evaluation, activation, monthly and reset fees. It moves the CASH statistic only, never the pass path (fixed fees are not inside the simulated account's equity) | `1` (off) |
| `parameter_neighbourhood` | each numeric `strategy.params` entry, `-10%` and `+10%` one at a time, re-preparing the signal (a new candidate, hence a new config hash). An integer that rounds back to its value is refused | off |

The cells are the baseline, every non-baseline axis value one at a time, the joint worst corner
(worst cost, worst slippage, worst delay) when `joint_worst_corner`, then the parameter cells in name
order -- never the full product. Every cell replays the baseline's start dates with the baseline's
bootstrap seed and block length (common random numbers), so a difference between cells is the
stress. A cell inherits the baseline's labels: its probability is always
`conditional_pass_probability`, and its cash label is the baseline's (an `upper_bound` cost file
stays `cost_bound: upper`). When the baseline's cash status is `unavailable`, every cell carries
`mean_net_cash_usd = null`, `mean_net_cash_change_usd = null` and the baseline's unavailable cash
interval: no number travels beside an unavailable status. The derived values -- the change from the
baseline, the per-axis change,
the worst corner and the flip counts (`to_fail`, the ones that make a number an artefact, and
`to_pass`) -- are descriptive: a cell carries no threshold and no verdict of its own. The verdict
is C7e's, computed from the BASELINE against a null bar (next section), never from one cell.

A parameter cell is a different candidate, so it is recorded in the shared C6 trial registry
(`mode = prop_stress_parameter`) and counts toward `unique_candidate_count`/`total_trials`, never
toward `submission_count`. A cost, slippage, delay or fixed-fee cell records no trial. Invariant I15
refuses a costlier cell that turns a `fail` into a `pass`; a ruleset declaring `consistency`,
`payout`, `daily_profit_cap`, `scaling_plan`, `inactivity` or `activity_requirement` is excluded and
its rule ids are listed instead. The artifact gains `prop_stress.parquet` (one row per scenario,
cell and start) and a `stress` block in `summary.json`; WITHOUT a grid the artifact, the manifest and
the evaluation id are exactly C7b's.

## The verdict and the null bar (C7e, ADR-0114)

A pass probability is only meaningful against what a zero-edge strategy gets under the same rules.
`crucible futures prop-null` measures that once: the null probe (ADR-0111) is run as a full
evaluation for every risk fraction of a grid (default `0.0025, 0.005, 0.01`) x N seeds (default 20,
seeds 1..N), and `null_bar` is the MAXIMUM pass probability over those cells -- the best result a
coin flip reached at any risk size. It is deliberately conservative: no risk matching, no quantile.
The artifact (`prop_null_reference.json`, schema version 2 since ADR-0117) records every match key
-- ruleset id and content hash, window, H, execution mode, payout policy, cost-assumption hash,
participant-profile hash and a data fingerprint (SHA-256 over the evaluation's sorted
`role: content_hash` pairs) -- and `check_match` refuses any other evaluation. The probe behind it
has exactly one entry per trade-date session (ADR-0117): a version 1 reference was measured while
the probe re-entered in the evening session, is refused at load, and must be rebuilt with
`crucible futures prop-null`. The window must match the evaluation's effective window
EXACTLY -- the first attempt start and the last trade date the data holds, not the requested window
when the data is narrower. A wider or narrower window is refused: a sub-window's own null maximum
is not provably below a full-window maximum, so the wider bar is not a conservative bound (ADR-0114,
amended 2026-12-08). The reference costs about 60 evaluations (~70 s each on one machine)
per firm file and window, and is reused by every strategy on it.

`crucible.prop.verdict.prop_verdict(inputs, reference)` is the pure judgement:
`some_evidence | not_conclusive | no_edge_detected`, the text, the blockers, the flags and every
number it compared. The compared interval is the summary's OWN bootstrap resample at
`1 - 0.05 / max(1, effective_trials)` (effective trials from C6; the registry's total is the
conservative stand-in), so the multiple-testing widening costs no second bootstrap.

| Level | When |
|---|---|
| `no_edge_detected` | the adjusted interval's UPPER bound is at or below `null_bar` |
| `some_evidence` | no blocker fires AND the adjusted LOWER bound is above `null_bar` |
| `not_conclusive` | anything else, including every blocker |

Blockers (each caps the level at `not_conclusive`): `null_not_assessed`, `ruleset_unverified`,
`material_rule_unmodeled` (material or critical, whether declared in `not_modeled` or found
through an attempt's coverage, e.g. a news rule whose period the calendar does not cover),
`blocked_by_compliance` / `eligibility_unknown`,
`few_independent_attempts` (< 30), `very_short_sample` (window < 1 year; 1..2 years is the
`short_sample` flag), `not_above_null` (adjusted lower bound at or below the bar, or no interval),
`stress_not_assessed` / `fragile_to_stress` (worst-corner point at or below the bar),
`cuts_not_assessed` / `uneven_across_years` (a calendar-year cut with an upper bound at or below the
bar; `cuts_assessed` requires the calendar_year dimension to be really tallied, so disabling the
calendar cut fires `cuts_not_assessed`), `estimate_not_conditional` (`estimate_status` worse than
`conditional`). An evaluation on an
unverified ruleset is therefore always `not_conclusive`: C7's binding is visible, not implied. The
verdict's window is the evaluation's EFFECTIVE window (the first attempt start through the last
trade date the data holds, the same dates the null-reference match keys record), never the
requested window when the data is narrower. Its length is measured once as inclusive calendar days
in calendar-year arithmetic: exactly one calendar year is `1.0` (not below one), two are `2.0`,
one day less is below the boundary, and 29 February clamps its anniversary to 28 February. Which
rulesets are verified is in `rulesets/prop/INDEX.json` (ADR-0107 section 2).
Flags (never blocking): `counterfactual_rules`, `cost_upper_bound`, `cash_unavailable`,
`cash_lower_bound`, `eligible_conditional`, `regime_uneven`, `regime_not_assessed`,
`fails_concentrated_eth`, `session_not_assessed`, `stress_flips`, `short_sample`. The wording
never says a strategy passes, works or is recommended. The `*_not_assessed` flags fire when the
regime or session cut is disabled or absent while the cuts are assessed, so an absent caveat never
reads as a clean result.
Invariant I17 refuses a level that rises when a blocker is added.

`summary.json` always carries the `verdict` block (schema version 2; the field is additive -- no
other key changed, but the bytes and the seal do, so the golden was re-pinned with its reason).
Without `--null-reference` the verdict is `not_conclusive` with `null_not_assessed`.
`crucible futures prop-report DIR` renders `prop_report.md` from the artifact: the verdict, the
probability against the bar (raw and adjusted), the labels, the stress table, the cuts and the
session of fails (omitted when the cuts file disables the session cut), the cash per attempt and
the provenance. Disabled cut dimensions are named explicitly (`Not assessed (disabled in the cuts
file): ...`) in the report and in the summary's `disabled_dimensions`, so a missing regime or
session caveat is not read as a clean result. A cut interval prints its artifact status verbatim
(`available`, `unavailable` or `insufficient`) with its reason, and an unavailable cash status
never renders a number. It holds no new number and is deterministic.

## Interfaces

- `crucible.execution.interfaces.AccountOverlay` (Protocol) with `AccountMarks`, `BreachPrice`,
  `OverlayAction` and `OverlayEvent`; implemented by `PropAccountOverlay`.
- `simulate_futures(..., account=..., liquidation_extra_slippage_ticks=...,
  initial_blocked_target=..., extra_slippage_ticks=..., signal_delay_bars=...)` in
  `crucible/execution/futures_sim.py` is the only execution-layer coupling. The last two are the
  C7c stress axes and are 0 by default, so the simulation is byte-for-byte what it always was; a
  run reports the clips in `FuturesSimResult.extra_slippage_clipped`. `simulate_attempt` takes
  `cost_multiplier`, `fixed_fee_multiplier`, `adverse_slippage_ticks` and `execution_delay_bars`
  and records them (with `slippage_clipped_fills`) on the `AttemptResult`.
- `simulate_attempt` takes a `Sequence[NewsEvent]` and a `Sequence[(start_ns, end_ns)]` coverage
  record; it imports the calendar dataset only through those values. A news rule whose declared
  event types the calendar does not carry is `not_modeled` for that attempt (material, reported by
  rule and by type in `warnings`), while every window the calendar does carry stays enforced.
- `crucible.prop.costs.ComponentFeeSource` (Protocol) with `ComponentFeeTable`/`ComponentFeeRow`
  and `StoreComponentFees`: the per-root, per-side amounts of the components a commission charges
  on top of itself. `simulate_attempt(fee_source=..., profile=...)` takes one;
  `store_component_fees(store)` is the adapter over the stored `exchange_fees_v1` dataset.
  `crucible.data.exchange_fees` owns the row contract itself: `ParticipantProfile`,
  `load_participant_profile`, `FeeLookup`, `resolve_component_rows` (the one resolution rule, used
  by both the stored table and an in-code `ComponentFeeTable`) and `fee_rows_as_of`.
- `crucible.prop.costs.ComponentFeeSource`'s stored implementation takes the dataset NAME
  (`store_component_fees(store, dataset="exchange_fees_v1")`, `StoreComponentFees(dataset=None)`),
  so a consumer that pinned a version reads that version and the content hash it cites is the table
  it priced with.
- `crucible.prop.verdict.prop_verdict(inputs, reference) -> PropVerdict` and
  `crucible.prop.null_reference`: `NullReference` (the document), `load_null_reference`,
  `write_null_reference`, `check_match`, `null_bar_of`, `bracket_ticks` (the one risk-cell
  conversion, shared with the example's `null_probe_config`). `crucible.prop.report.prop_report`
  renders the markdown.
- Entry points: `crucible prop validate [--snapshots-root DIR]|list|confirm`, `crucible futures prop`
  (the evaluation, `--stress GRID` for a grid, `--null-reference FILE` for the verdict),
  `crucible futures prop-null` (measure a reference) and `crucible futures prop-report DIR`;
  `crucible schema --kind prop-ruleset|prop-attempt|prop-evaluation|prop-stress|prop-null-reference`;
  the MCP tools `crucible_prop_validate`, `crucible_prop_list`, `crucible_prop_schema`,
  `crucible_futures_prop`, `crucible_futures_prop_null` and `crucible_prop_report` (never
  `confirm`). `--snapshots-root` runs `crucible.prop.sources` over the
  file: every quote is looked for in the page its own hash names and every image transcription's file
  is hashed, so the report says `N attribution(s), M image(s), 0 synthetic` and refuses a mismatch.

## Extension points

- A new rule kind is a new model in `rules_schema.py`, a new evaluator in `rules.py`, its branch in
  `build`, and a schema version. A firm rule that fits no kind goes into `not_modeled` with a
  materiality and, when an audit could change that materiality, a `becomes_immaterial_if` text: the
  declared materiality stands until the audit shows the condition holds (on an immaterial entry the
  same field states what would make it bind).
- A different account type (a firm whose semantics differ structurally, not just numerically)
  implements `AccountOverlay` and is passed as `account=` to `simulate_futures`.
- New firm rulesets are data, not code: add versioned YAML under a ruleset registry and point
  `load_registry` at it (never a value in Python). `tools.docgen --write` refreshes INDEX.json.

## Performance (ADR-0112)

The attempt sequence is the expensive part of a prop evaluation: one run of 253 overlapping starts
over ES 2024 replays the per-bar overlay loop ~7.7 M times, and the two rule-day functions
`local_day` / `day_instant_ns` are the hottest single call (they convert the same bar instants to a
rule day on every bar). Two output-neutral changes make it fast:

- `run_prop_evaluation(max_workers=...)` computes the independent attempts in a spawn process pool
  and merges them in start-date order, never completion order, so the artifact is byte-identical for
  every worker count. `None` (the default) uses every core once there are at least 64 attempts and
  runs in-process otherwise; `1` is the in-process reference; `N >= 2` always spawns `N` workers.
  The same pool replays every non-parameter stress cell; a parameter cell re-prepares the signal and
  stays sequential (it is a different candidate, recorded as a C6 trial).
- `crucible.prop.rules.local_day` and `day_instant_ns` are pure functions and carry a bounded
  `lru_cache`, so the repeated conversions of the same bar instants become dict lookups;
  `clear_rule_day_cache()` drops both caches.

The golden test (`tests/golden/test_prop_evaluation_golden.py`) pins the byte-identical artifacts,
and a worker-count test pins `max_workers=1` against `max_workers=2`.

## Many rulesets on one run (ADR-0123)

`run_prop_evaluations(config, *, ruleset_paths, ...)` evaluates N rulesets with the same run
configuration in one call without a second runner: `_SharedRun` does the run preparation once
(`import_prepared_run`, the session calendar and evaluation plan, the auxiliary calendar coverage,
the cost assumption, content hashes, run basis/id, cost schedule and execution policy, the slim
attempt frames and the shared `_AttemptInputs` context), and one `_AttemptPoolSession` reuses ONE
spawn process pool across every ruleset and non-parameter stress cell. Each ruleset writes a small
`_RulesetPoolInputs` bundle (its scenarios, its news rows/coverage and its `needs_fees` flag) that a
worker loads on its first task; the worker keeps the shared context and swaps only the runners (and
clears the context's `rule_day_arrays` cache when the ruleset changes, so it does not grow with the
number of reset clocks). `max_workers=1` runs in-process on the parent's one shared context.

Every ruleset still passes every check `run_prop_evaluation` makes (root, scenarios, H against the
phase limits, required participant profile, fee table when needed, null-reference match, the
artifact-directory overwrite guard) and still writes its own sealed `PRP-<16 hex>/` artifact with
the same id and bytes as the single call (only the seal's `created_at` is a clock; a stress grid,
cuts definition and null reference apply to every ruleset). A refused ruleset is caught per
ruleset into `PropEvaluationOutcome(status="refused")` with the stable error code, type, message
and location; the other rulesets still run and seal. `PropEvaluationBatchResult.document()` is the
batch JSON document (`kind: "prop_evaluation_batch"`, one entry per ruleset in input order, `ok`
false and a top-level `error.code = "rulesets_refused"` when any was refused). The CLI
`crucible futures prop --ruleset FILE [FILE ...]` prints one summary for a single ruleset (unchanged)
and the batch document/text for several, exiting non-zero when any ruleset was refused; MCP
`crucible_futures_prop` accepts `ruleset` as one path or a list. No `schema_version`, artifact
shape, ruleset hash or golden fixture changed.

Only ruleset-independent work is shared, and only when it is provably safe: the sibling identity
scan for superseded files is read once per directory, the cuts daily closes once, and the
effective-trial count once inside a batch ONLY when no stress parameter cell can record a C6 trial
(that trial changes later verdicts in the same family, so a parameter neighbourhood recomputes the
count per ruleset exactly as separate calls would). `crucible futures prop-null` reuses the
preparation across the risk cells of one seed: cells are grouped by a preparation key (the config
outside `execution` and `run`), prepared one group at a time after the same vault guard, and placed
back in the caller's order in the reference document. It still runs one full evaluation (and one
pool) per cell, because each risk is a different execution policy.

## Known gaps

- The native C++ engine (ADR-0122) is milestone 1 only: `crucible_native` is an optional skeleton
  with an interface probe and no rule simulation; `auto` therefore resolves to Python and
  `native` refuses. Milestone 2 ports the rules under an explicit kind/field/value whitelist
  (numeric/Decimal fields may be `"*"`), and milestone 3 adds threading and measurements. The
  optional native CI workflow is planned in ADR-0122 but not switched on.
- The 9 mffu-studio rulesets trade only micro roots and cannot be evaluated on their own root
  specs yet; the proof harness uses an ES-derived synthetic micro spec for them.
- The stress axes are one-at-a-time plus the joint corner, not the full product: a grid cannot ask
  for "1.5x cost AND 2 ticks" unless the worst corner happens to be exactly that, and a delay is
  never combined with a cost except in the corner. A full cross would multiply the run's cost for
  information the one-at-a-time table already shows.
- The cost axis multiplies only the money cost (`fees_per_side`); the run's `spread_ticks` and
  `slippage_ticks` are stressed by the slippage axis alone, so a grid cannot scale the spread.
- The null bar is a point maximum over the reference's cells, not an interval around it: a strategy
  whose adjusted upper bound sits a hair above the bar reads `not_conclusive`, never
  `no_edge_detected`, even when every other guard fails. That asymmetry is deliberate.
- The window must match the effective window exactly (ADR-0114 amendment 2026-12-08): a reference
  measured on a wider window is refused, because a sub-window's own null maximum is not provably
  below the wider window's maximum.
- The verdict reads C6's effective trials only when the family has sealed candidates with daily
  series; otherwise it falls back to the registry's total (never smaller), which widens the interval
  more than C6 would.
- The fixed-fee axis moves `net_cash_usd` and the fee columns, never the pass path: a firm's fixed
  fees are paid outside the simulated account's equity, so no attempt outcome can depend on them.
- The parameter neighbourhood moves `strategy.params` only. A spec strategy carries its literals in
  the spec (no params), so it has no parameter cell and the artifact says so; a DSL expression whose
  parameters live in its own declaration (`$n:int[10,240]=60`) is not moved until the run binds it
  in `strategy.params`.
- A batch's stress parameter-neighbourhood cells still re-prepare each variant signal once per
  ruleset (the variant is the same candidate across rulesets, but the prepared copy is local to one
  evaluation so the process holds one baseline preparation plus the variants of one grid); sharing
  those variants across rulesets would keep several prepared copies alive, against the one-copy
  memory rule.
- The contract limit is enforced at admission and on every candidate target; it is not re-checked
  as an invariant after a fill that must reduce exposure (a stop or a liquidation only reduces).
- The per-side fee schedule is resolved once, at the attempt's `start_trade_date`, against one
  participant profile: a fee change inside a long attempt is reported in `warnings` but the start
  date's row is charged throughout (a per-date schedule would need the simulator to price each fill
  on its own date), and a row of another classification value never prices it.
- The profile is a single run-level declaration, so an attempt cannot be priced as one class for
  the exchange fee and another for the NFA assessment; a firm whose clearing chain splits the
  classes would need a per-component profile (not built).
- A promotion's `requires` are string comparisons on the profile: a fact the profile states in
  another spelling (`yes` for `'true'`) does not match, so the base value stands and the reason is
  recorded. That is the conservative direction, not a normalisation step. There is also no ORDER or
  RANGE operator: `requires` cannot say "the third purchase onwards" or "ordinal <= 2", because the
  value is compared for equality with the string the profile declares. A firm's ladder is therefore
  written as one promotion per ordinal the engine can name (a two-tier "first 2 purchases" is two
  promotions, on `purchase_ordinal: '1'` and `'2'`), and a tier above the last named ordinal stays
  unpromoted — the list price, which is the conservative direction for net cash
  (`rulesets/prop/fundednext/RESEARCH.md`, section 0.4).
- A static threshold (`static_drawdown`) has no post-payout reset or lock: a file that wants one
  has to express it as a locked `trailing_drawdown` (ADR-0107, amendment of 2026-11-23, section 3).
- A row that covers several components is charged once, under the first component in report order:
  the amount is one cell the owner reported, and splitting it across the components it covers
  would be a number no source states.
- A `flat_by` relative to a session end trusts the CME session table, and that table's unsourced
  windows are reported as a coverage gap rather than repaired: 2023-11-24 still closes at the 16:00
  Chicago regime close because the 2023 Thanksgiving schedule was never archived (see the
  session-calendar paragraph above). The sourced 2024 instance (2024-11-29, 12:15 Chicago) is the
  hand test, and a firm rule that assumes the 2023 early close stays `not_modeled` for that date.
- The upper-bound file (`rulesets/prop/cost_assumptions/upper_bound_v1.yaml`) is a PRELIMINARY
  stand-in, not a cost: its exchange margin, its clearing and its `other` amounts are the owner's
  bounds, and a firm whose components are all sourced is charged none of it while a firm with no
  sourced component is charged all of it — which is why the run carries the comparability note. It
  prices no commission, so a firm whose per-side commission the sources do not state still reports
  `commission` as a gap (the file is not a substitute for a commission).
- An `activity_requirement` window is judged on the overlay's COMPLETE rule-days: a window is never
  judged on the rule-day in progress, it is judged at that day's close.
- `crucible prop list` and the generated `rulesets/prop/INDEX.json` report a v2 file that does not
  validate yet (a declaration this engine now requires is missing) as `pending_migration`, without
  a hash, so both keep working while the firm files catch up. `crucible prop validate <file>` is the
  command that refuses, and its message names the missing field.
- With several contract limits (`max_contracts`, `scaling_plan` and a `news_restriction`
  `cap_ladder`/`cap_contracts` inside its window), the smallest limit applies and a rejection in
  any of them wins over a clip.
- A `news_restriction.cap_ladder` rung is read at the rule-day's close from the BALANCE
  (realized plus commissions, minus withdrawals/forfeits), never equity or the intraday balance:
  it applies to the whole next rule-day and never rises inside one. Its boundary is the rule's
  `comparison` and it shares the `ScalingStep` rung reader with a balance-keyed `scaling_plan`;
  the absent optional field is kept out of the canonical content hash (ADR-0119), so every
  ruleset that does not declare it keeps its previous `ruleset_sha256`.
- A `scaling_plan` ladder keyed on `min_profit_usd` keeps the reading it has always had: the rung
  applies at `>=` its threshold and its `comparison` is a vestigial required declaration (every
  shipped profit ladder declares `<=` and the engine has never read it). Only a BALANCE ladder
  (`min_balance_usd`) takes its boundary from that field, and it refuses `<=` / `<` by name. Making
  the profit form honour it would silently change 112 shipped rulesets, so it is declared here
  instead: `>` on a balance ladder is the boundary-in-the-lower-rung reading, `>=` the upper one.
  A firm whose ladder is keyed on PROFIT (LucidFlex: "based on the simulated profits in your
  account", printed as `$0-$999`, `$1,000-$1,999`, ...) has no separate basis to declare: `basis`
  is `balance`/`equity` only, the steps declare `min_profit_usd`, and the profit ladder reads the
  closing balance MINUS the starting balance. That is exactly equivalent while a phase takes no
  deposit and a payout only lowers the balance (which is what makes a tier fall after a payout), so
  no number is approximated; the band is inclusive on its lower end, so `>=` is the printed reading.
- The entry-block note names the instant in the rule's own clock: a fixed clock uses its `tz`, and
  a session-relative clock (which has none, the instant comes from the CME calendar) borrows the
  ruleset's rule-day zone (`reset.tz`), so the two rules of one session never print two different
  reopen times. Cosmetic, and on the artifact's event `note` only.
- The tier a scaling plan reads at a close is the BALANCE AFTER that close's forfeit and payout
  (realized plus commissions, minus withdrawals and forfeited excess), never equity: an open
  position that has doubled the account moves no tier until it is closed and the close is marked,
  which is the pessimistic direction (a firm grows the size on the balance, and the balance is what
  the next session's books carry).
- A fixed `flat_by` inside a scheduled halt is enforced at the last bar before the halt and keeps
  entries blocked until the rule's reopen; the CME routine halt schedule is known in advance, so
  this is causal. A fixed `flat_by` outside the session (before its open or after its close) keeps
  the ordinary clock reading.
- The rule-day is the CME trade date (ADR-0125): a shipped ruleset whose reset clock does not
  match its session open would have that clock only validated/used for notes, not as a boundary;
  the shipped resets are 17:00 Chicago / 18:00 New York, which are the session opens.
- The default rule-day key for a direct `PropAccountOverlay` without trade dates (unit tests) is
  the reset clock's local day; `simulate_attempt` always passes the session trade dates.
- A payout is a withdrawal in the overlay's accounting: the simulator's own balance column is the
  trading ledger and does not show it. A `daily_profit_cap` forfeit is the same kind of adjustment.
- `max_payouts` stops further payouts but does not conclude the account: 30 shipped FundedNext
  rulesets state that after the last reward the account is closed ("Concluded"), which needs a
  declared field and new ruleset versions; the engine keeps trading after the last payout (the
  payout itself is capped, and the later breach/survival outcome class is the known gap).
- A session-relative `flat_by` reads the bar's scheduled session close, not a per-instrument
  holiday table; the CME calendar is the source, and an off-schedule bar has no flat instant.
- The session-relative `flat_by`'s entry block ends at the scheduled session close (the reopen
  the overlay uses when a firm states no clock), so an account cannot re-enter in the minutes
  between the firm's flat time and the close. A firm that states `reopen` keeps its own clock.
- The news calendar is ingested separately (the economic-calendar dataset doc under `docs/data/`); an uncovered period makes
  the news rule `not_modeled` and the estimate `partial`, never "no news".
- The attempt statistics (the overlapping-attempt bootstrap, censoring as a class) live in
  `crucible.experiments.futures_prop` (below), and the verdict is `verdict.py`'s (C7e, ADR-0114):
  `attempt.py` reports one attempt's mechanics, estimate status and practical eligibility.

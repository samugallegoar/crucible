# ADR-0122: An optional native C++20 prop simulation engine, with Python as the reference

- **Status**: proposed
- **Date**: 2027-01-01
- **Depends on**: ADR-0003 (no native code in the core), ADR-0106 (prop rule engine), ADR-0107
  (attempt statistics), ADR-0112 (parallel prop attempts), ADR-0116 (prop fast path), ADR-0123
  (shared preparation and pool), ADR-0125 (trade-date rule-day), ADR-0126 (close order and payouts)
- **Amends**: ADR-0003 (an optional C++ distribution is added outside the core; Python remains
  the reference)

## Context

On 2027-01-01 the owner decided to port the prop evaluation's simulation loop to C++ while keeping
the Python engine as the reference, with no GPU for now. The port is three milestones: this ADR
and a skeleton (milestone 1), the rules (milestone 2), then threading and measurements
(milestone 3). Nothing is ported yet.

The measured size of the problem (ES 2024, `es_sma_cross`, Topstep 50K v2, H = 20, 253 attempts,
one worker, warm) is 13.7 s in total: 8.5 s in `_simulate_attempts`, 3.4 s in
`import_prepared_run` and 1.8 s in the rest, over about 128,000 visited bars. A GPU is not
justified at that size, and neither is a whole-engine port: the prop simulation is a small,
deterministic, sequential state machine whose inputs are already prepared once as integer arrays
(ADR-0116). The cost is Python per-bar object overhead, not arithmetic or data loading.

Two constraints frame the design:

- **Correctness over speed** (AGENTS.md section 1). The Python engine is the reference; any
  difference between the engines is a bug in the native one, never a tolerance. Artifacts must
  stay byte-identical and no golden fixture or ruleset may move.
- **Modest hardware.** The engine must run well on machines with few cores and little RAM. The
  thread count follows the existing `max_workers` knob (the default is the cores available, and
  `1` must work); results never depend on it; every thread reads ONE shared read-only copy of the
  prepared arrays instead of each process holding its own copy. No assumption of AVX2 or any
  other optional CPU extension, and no fast-math.

## Decision

### 1. Optional, never core

The native engine is a separate distribution in `native/` (`crucible-native`, scikit-build-core
and nanobind, C++20). It is **not** in `[project].dependencies` and `crucible` installs and works
without it and without a compiler. The Python seam imports the extension module dynamically
(`importlib.import_module("crucible_native")`), so the layering test never sees a runtime import
of an undeclared package. AGENTS.md section 9 stays as it is: no native dependency in the core,
and any hot path sits behind an existing interface and stays optional.

The interface has an explicit `NATIVE_INTERFACE_VERSION` (currently `1`) and declares its
capabilities: `interface_version()`, `simulation_ready()`, `supported_rule_variants()`, the
explicit `(rule kind, field, canonical value)` whitelist. The optional import is cached once per
process (`_import_native_module` is `lru_cache(maxsize=1)`), so a missing module is not retried on
every attempt; tests can clear the cache. The extension is built against Python >= 3.12 with only
standard C++20: no SIMD intrinsics, no compiler
extensions, no platform calls, no floating point in the simulation arithmetic. MSVC gets
`/fp:strict`, GCC and Clang get `-fno-fast-math -ffp-contract=off`. Money and ticks are 64-bit
integers; every addition, subtraction and multiplication that can overflow checks and refuses
rather than wraps. (The milestone-1 probe's FNV-1a checksum is the one deliberate modular
operation; it is not simulation arithmetic.)

### 2. Python is the reference; any difference is a native bug

The same inputs must produce byte-identical artifacts. A comparison harness
(`crucible/prop/equivalence.py`) walks every field of `AttemptResult`, including nested dataclasses
and exact `Decimal` representations (`as_tuple()`, not numeric equality), and reports every
differing path. Milestones 2 and 3 compare the Python fast path against the native engine with it;
the current tests compare the fast path against the reference path and prove the harness catches a
planted difference in a price, an event order, a payout and a fee.

### 3. Internal engine choice and observability

The selection is an **internal process-level switch**, not a config field:
`crucible.prop.engine` has `auto | python | native` (default `auto`), with
`engine_choice_context()` for tests and debugging. `auto` selects native only when the module is
installed, its interface version matches, `simulation_ready()` is true and its supported-variant
whitelist covers every `(kind, field, canonical value)` triple of every rule in the ruleset
(phases, pass conditions and fees). Otherwise Python runs, and the returned `EngineResolution`
names the reason. `native` refuses with an actionable `ConfigurationError` whenever it cannot run
the attempt. `resolve_engine(choice, ruleset)` receives the whole ruleset, not only its kinds: a
new rule kind, a new field or a new value of an existing field is `unsupported` **before**
simulation, so a newly added Python rule field or value can never be silently ignored.

The choice travels into spawn pool workers exactly like the reference-path switch: the pool
initializer receives `(path, fast_path, engine_choice)` and calls `set_engine_choice` in the
worker, tested in `tests/unit/test_prop_fast_path_switch.py`. The shared-preparation path of
ADR-0123 captures the choice in `_AttemptPoolSession`, passes it to its pool initializer and
applies it to its in-process (`max_workers=1`) path with `engine_choice_context`, with tests for
both paths.

Because the choice is not in a config model, it cannot enter a config hash, and it is not written
into any artifact byte. Visibility is out of band: `last_resolution()` returns the
`EngineResolution` (`engine`, `choice`, `reason`, capabilities, unsupported variants) of the most
recent attempt in the calling process (unchanged, even in workers). `record_resolution` writes one
human-readable line to stderr only when the native module is installed or the choice is not
`auto`, once per distinct decision per process: a default user without the wheel sees nothing new,
and a spawn pool worker never prints it because the worker initializer disables announcements (the
parent prints once). Explicit `python`/`native` always announces. Library callers and tests call
`resolve_engine` or read `last_resolution`; the CLI/MCP option waits for milestone 3 because
another agent is changing the CLI and `futures_prop.py` in parallel. Nothing here touches
`config.yaml`, `manifest.json`, `summary.json`, `attempts.parquet`, the evaluation id or the
config hash.

### 4. The boundary: one call per batch of attempts, one shared read-only layout

Python prepares once per run (or per worker through `_CellRunner`) the validated integer bar/target
arrays, schedule placement, session closes, rule-day arrays, cost tables and roll execution
(ADR-0116). The native boundary takes that **one read-only copy** and a batch of attempt descriptors
(start/stop offsets, horizon window, phase list and their integer rule descriptors), simulates all
attempts of the batch and returns one native result per attempt in task order. Python then builds
the full `AttemptResult` (coverage, estimate status, fees, commissions, cash labels, warnings,
identity) exactly as today.

The crossing cost does not decide the boundary: at ~34 ms per attempt (8.5 s / 253), the few
microseconds of a nanobind call per attempt would be under 2 ms over the whole run. The **batch**
boundary wins for the hardware and threading constraint: milestone 3 can run the attempts on
native threads that share the one read-only prepared layout (no per-worker process copy, no GIL
across the loop), with the thread count following `max_workers`, and merge results in input order
so the thread count can never change an artifact. A single call per attempt would force Python to
own the worker pool and hold the GIL at every attempt boundary, and would defeat the shared-memory
goal for the few-core/low-RAM target. Milestone 2 may expose the inner per-attempt routine for
testing and equivalence, but the production entry point is one batch call per attempt sequence (per
evaluation cell). Milestone 1 only wires the seam and the layout probe; Python still does all the
work.

The internal choice `native` is refused in milestone 1 (`simulation_ready() == False`): the
skeleton compiles, installs and checksums the real per-phase array layout, and does not pretend to
simulate.

### 5. Threading and memory (milestone 3 design, stated now)

- The thread count follows the existing `max_workers`: default `os.cpu_count()` when attempts are
  parallelised, `1` is a serial path that must always work, and every result is merged in
  start order. No result depends on the number of threads or their schedule.
- All threads share ONE read-only copy of the prepared arrays. Each attempt owns only its own
  book, overlay state and result buffer; there is no shared mutable state. Per-thread scratch is
  bounded by one attempt's bars and state, not by the whole series.
- No AVX2 or other extension is assumed; no compiler flags select an instruction set. The build is
  ordinary portable C++20 with strict floating-point flags.
- The Python object model remains the single writer of artifacts; native returns plain integer
  records that Python converts through the existing code path, so determinism and artifact order
  stay where they are today.

### 6. Rule whitelist

The native capability whitelist is a set of `(kind, field, canonical value)` triples. Milestone 2
implements the variants that shipped rulesets use and refuses every other field value before
simulating; it must never approximate an unknown value. `rule_variants_of(ruleset)` produces
every behavioral triple (metadata such as sources, descriptions, assumptions and promotions is
excluded) and caches the result per ruleset object, so per-attempt selection does not rebuild it;
`clear_rule_variant_cache()` exists for tests. `resolve_engine` subtracts the declared whitelist
and returns the complete unsupported tuple, falling back under `auto` or raising under `native`.
`rule_variants_of` includes `compliance` and `fee` fields too: compliance is not read by the loop,
but keeping it in the whitelist prevents a future compliance rule from being silently ignored.

A fixed literal value per amount would make every user-written ruleset with another amount
unsupported, so a native module may declare a free numeric field as `(kind, field, "*")`. The seam
honours `"*"` only when the Pydantic field annotation is numeric or `Decimal` (Optional/Annotated
numeric included); it refuses `"*"` for an enum/`Literal`, string, boolean, mixed union or
structured field (naming the field in the error under `native`, or falling back with the reason
under `auto`). A wildcard covers any canonical value of that numeric field; an undeclared field or
kind is still refused. The shipped rulesets declare 17 rule kinds (374 files, 7,245 rule
occurrences and 378 distinct behavioral variants); see the inventory table below.

### 7. Proof harness: what it proved before and what it proves now

The first milestone-1 harness ran one random bar path per shipped ruleset and planted its payout
and event-order faults with `dataclasses.replace` on a finished result. That was not an engine
test: on the shipped-ruleset case every sampled attempt failed early (94 of 94 on every fourth
file; no pass, funded phase, payout, timeout, inactivity or news event), so a native engine with a
wrong payout rule would have been green. The review's blocking finding was correct.

The harness now builds deterministic, seeded scenarios **from each ruleset's own fields** and runs
all 374 shipped rulesets through a matrix that drives: pass then funded phase; funded failure;
two payouts (all 374 rulesets pay twice; the alternate payout path of the `labs` payout group is
driven separately); payout refused by consistency, buffer and day counts; soft daily lock with
`entry_blocked`, unlock and re-entry; high-water-mark and first-payout locks; one-tick boundary
breach/safe cases for every hard failure rule; profit-target exact/missed/over boundaries and
synthetic one-micro-dollar boundaries; roll; gap-at-open and intrabar breach; bracket stop/target
in one bar; short; early close; news block, flatten and contract-cap with real events on the
matching root; scaling up and down with two resize events; inactivity; activity; profit cap;
timeout; forced flat; and account censoring; every field of `AttemptResult` is compared with
`attempt_differences`.

The matrix was updated for ADR-0125/ADR-0126 (merged with PR #66): a synthetic scenario set
(`adr_scenarios`, 18 cases) derives from the ADR text the two-segment holiday rule-day,
inactivity before a fill (breach and gap-7 safe), the `start + C - 1` calendar timeout, forfeit
before the same close's pass/payout and the post-forfeit threshold test, payout-group shared
cycle, first-payout anchor at the first trade, reject keeping the position, promote at the exact
cap (below/exact/above), post-payout threshold failure with the payout counted, hard-over-soft
close breach, ladders read after payout, one withdrawal in the gap test, and intraday trailing
HWM at a flat-gap exit fill. The 380 hard failure rules now each have a breach and safe scenario
that hit **that** rule one tick either side; the 180 previously shadowed drawdown rows use a
multi-day path that loses less than every daily-loss limit on each prior trade date, so the daily
limit resets and the target threshold is reached on its own (all 760 scenarios are asserted to
breach their own rule on the breach side and not fail on the safe side).

| Rule kind | Variants | Covered | Allowlisted | Effect observed |
|---|---:|---:|---:|---|
| `activity_requirement` | 1 | 1 | 0 | `close_account` / `breach` |
| `compliance` | 26 | 0 | 26 | metadata only (not in the bar loop) |
| `consistency` | 11 | 11 | 0 | pass refused / payout refused by consistency |
| `daily_loss` | 24 | 24 | 0 | soft lock+unlock+blocked entry / `breach` |
| `daily_profit_cap` | 7 | 7 | 0 | `forfeit_excess` / `promote_phase` |
| `fee` | 97 | 81 | 16 | charged in the fee bucket; zero amount charges zero |
| `flat_by` | 5 | 5 | 0 | `forced_flat` / `session_entry_block` / `breach` |
| `inactivity` | 4 | 4 | 0 | `breach` at the exceeded gap |
| `max_contracts` | 21 | 21 | 0 | `resize` (clip/reject; reject keeps position) |
| `min_trading_days` | 3 | 3 | 0 | evaluation pass |
| `news_restriction` | 11 | 11 | 0 | `news_entry_block` / `news_flatten` / `resize` |
| `payout` | 73 | 67 | 6 | two payouts, refusal by buffer and days, alternate path, caps |
| `profit_target` | 15 | 15 | 0 | evaluation pass and boundary outcomes |
| `scaling_plan` | 14 | 14 | 0 | resize up and down (clip/reject) |
| `static_drawdown` | 4 | 4 | 0 | `breach` |
| `time_limit` | 2 | 2 | 0 | `timeout` |
| `trailing_drawdown` | 60 | 60 | 0 | `breach`, lock by high-water mark, lock by first payout |
| **Total** | **378** | **330** | **48** | |

The three allowlist reasons (every row is printed by `build_coverage_rows` and the test fails on
any other uncovered row):

1. `compliance` (26 variants): execution-mode eligibility metadata; the bar loop never reads it
   (it stays in the whitelist so a future compliance rule cannot be ignored).
2. `fee when=on_reset` (16 variants): a reset fee needs a purchased reset; this harness runs one
   attempt with no reset.
3. `payout` day gate no stricter than the consistency minimum (6 variants): no path can satisfy
   consistency while failing a gate whose count is not larger than the consistency minimum.

The seven `fee when=at_pass` variants are now covered: ADR-0126 charges an at-pass fee when the
evaluation phases pass (`evaluations_passed`), so the evaluation-pass scenarios observe that fee
bucket instead of allowlisting it.

The one-tick/micro-dollar boundaries are exercised for real, not inferred: a synthetic ES ruleset
with $4 round-trip commission hits the exact profit target, static/daily failure thresholds, payout
minimum and split rounding with four-tick moves, and its targets/thresholds are perturbed by one
tick and by one micro-dollar on each side; the order-tie scenario has a hard and soft threshold at
the same equity. The 9 mffu-studio rulesets have only micro roots (`MES`, `MNQ`, `MYM`, `M2K`);
their own contract specs do not exist in this repository (a separate matter), so the harness
evaluates them with an ES-derived synthetic micro spec and records that limitation.

Mutation testing is in the engine, not in the result: 49 single-behaviour mutations of the Python
engine (`tests/property/prop_engine_mutants.py`, all in `MUTANTS`) are applied one at a time and
the harness must produce a non-empty field difference for every one. They cover profit-target and
drawdown comparison strictness, breach-price floor direction, daily-loss amount/hard/soft, trailing
high-water-mark update, lock offset, first-payout and HWM lock, trailing threshold, contract-limit
weight/action, overlay clip-vs-reject, scaling step/threshold/update/action, payout second
disable/split rounding/buffer/minimum/profit floor/cycle goal/day counter/profitable days/rounding,
consistency `<` vs `<=`, news window edge, flat clock edge, inactivity `>` vs `>=`, time limit one
day late, profit cap, per-side fee, monthly fee, soft-before-hard breach ordering, and the
ADR-0125/0126 behaviours: rule-day split at a holiday halt, inactivity after the fill, pass/payout
reading pre-forfeit balance, payout group not reset, first payout counted from phase start, reject
closing the position, promote only above the cap, no threshold test after a payout, soft close
breach over hard, ladders read before payout, and the gap test subtracting the withdrawal twice.
All 49 are caught.

Times on this Windows machine (single process, warm, measured during the final review run): the
non-slow property file is 14.8 s total (the seven-ruleset scenario selection call 3.2 s, the
micro-dollar/one-tick boundaries 0.2 s and the ADR-0125/0126 scenario expectations 0.2 s, plus
fixture/setup); the full 374-ruleset fast-vs-reference scenario matrix is marked
`@pytest.mark.slow`; the 378-variant coverage table is ~1 min 25 s and marked
`@pytest.mark.slow`; the 49-mutant run over the selected scenarios is ~34 s and marked
`@pytest.mark.slow`. The normal tier runs only the small selection, ADR synthetic expectations and
micro boundaries; the full matrix, coverage and mutations run in the full suite (and are the gates
milestone 2 will point at the native engine). `tools.check` (all six gates, full suite) took 505 s
with `crucible-native` installed and 498 s without it in the final two runs.

The double subtraction of a withdrawal in the gap test was a bug (PR #66/ADR-0126 fixed it in
`PropAccountOverlay._breach_prices`); the old cushion in `pass_and_payouts` was removed, the
payout-day threshold sizing now checks the payout day's start balance per ADR-0126, and a mutant
that subtracts the withdrawal a second time in `_gap_breach` is caught by the synthetic
held-position scenario. The nine mffu-studio rulesets remain the only spec caveat (synthetic
ES-derived micro spec). The old 180-row shadowing caveat is closed by the multi-day scenarios.

## Inventory (milestone 1 design note, deliverable A)

This inventory is the contract milestone 2 ports. Values are exact integers after Python's
preparation; time zones, session calendars and news windows are resolved only in Python.

### A.1 Inputs the loop reads

**Run-level prepared arrays (one read-only copy, `_AttemptInputs`):**

| Input | Python type | Unit / meaning | Native representation |
|---|---|---|---|
| `times` | `NDArray[int64]` | UTC ns, bar close (`event_time`) | `int64[n]` |
| `open_ticks`, `high_ticks`, `low_ticks`, `close_ticks` | `NDArray[int64]` | price in `spec.tick_size` ticks | `int64[n]` |
| `trades` | `NDArray[bool]` | bar on schedule and contract traded | `bool[n]` |
| `close_ns` | `NDArray[int64]` | scheduled session close UTC ns, 0 off schedule | `int64[n]` |
| `segment_boundary` | `NDArray[bool]` | last bar of a session segment (early close/halt) | `bool[n]` |
| `held` | `list[str]` | contract symbol per bar | interned `int32[n]` (only needed for fill rows; `AttemptResult` consumes kinds and clip count) |
| `targets` (`decided`) | `NDArray[int64]` | signed whole contracts decided at each bar's close | `int64[n]` |
| `switches` | `tuple[int]` | contract switch bar indices | `int64[m]` with roll table |
| `spread_open`, `slip_open`, `spread_close`, `slip_close` | `NDArray[int64]` | micro-dollars per contract per side per bar | `int64[n]` each |
| `close`, session placement | Python `SessionCalendar` + `assign_bars` | trade date, session close, segments | precomputed int64/bool arrays; calendar never crosses |
| `rule_days` | `NDArray[int64]` | CME trade-date `YYYYMMDD` of each bar's session, computed in Python from the session calendar (ADR-0125); reset clocks are validated declarations, not rule-day boundaries | `int64[n]` |
| `trade_day_ordinal` | `NDArray[int64]` | CME trade-date ordinal per bar; the rule-day key and the calendar-day/inactivity/activity/time-limit/payout anchor | `int32/int64[n]` |
| `eligible_idx`, `eligible_days`, `dates`, `session_by_ordinal` | Python lists/arrays | window lookup and touched-session reports | Python only; window becomes `(first, last)` int64 |
| `bar_ns`, `tick_micro` | `int64` | ns per bar (`policy.bar_seconds * 1e9`), micro-dollars per tick | `int64` scalars |
| `fees_per_side` | `int64` | micro-dollars per contract per side | `int64` scalar |
| `rolls` | resolved `_Roll` list | roll switch bar, executed old/new ticks, reference/execution times, mode, contract ids, metadata | integer roll arrays after Python's `_populate_rolls`/`_hold_old_contract`; raw frames never cross |

**Policy and attempt inputs:**

| Input | Python type | Unit / meaning | Native representation |
|---|---|---|---|
| `policy.fill` | literal | `next_eligible_bar_open` / `signal_bar_close` | enum `int8` |
| `policy.stop_ticks`, `target_ticks` | `int \| None` | whole ticks | `int64` with `-1` = none |
| `policy.target_fill_through_ticks` | `int` | ticks | `int64` |
| `policy.reentry` | literal | `require_signal_reset` / `allow_immediate` | enum `int8` |
| `policy.roll_execution`, `strict` | literal / bool | roll execution already resolved by Python | metadata / enum only |
| `policy.bar_seconds` | `int` | seconds | `int64` |
| stress axes | `int`/`Decimal` | `liquidation_extra_slippage_ticks`, `adverse_slippage_ticks`, `execution_delay_bars` | `int64` each; cost/fixed-fee multipliers applied Python-side before the loop |
| `initial_blocked_target` | `int \| None` | re-entry block from a previous phase | bool + `int64` |
| `starting_balance_usd` | `Decimal` | USD, at most 6 decimals | `int64` micro-dollars |
| `payout_policy` | literal | `max_eligible` / `none` | enum `int8` |
| `resets_purchased` | `int` | fee accounting only (Python) | not needed in loop |
| `root`, `instruments` weights | `str`, `Decimal` | news instrument filtering, contract weight | Python resolves news per rule and passes rational weight per rule/phase; root string not needed by arithmetic |
| `news_events`, `news_coverage`, `news_covered` | `Sequence[NewsEvent]`, coverage | event id/type, UTC ns, `time_known`, covered ranges | Python resolves per rule into sorted `(start_ns, end_ns, event_id_index)` `int64` arrays; coverage/unmodeled flags decide whether windows are enforced |
| `news_rule` fields | typed model | event types, instruments, pre/post minutes, scope, flatten, effect, cap, cap ladder | integer descriptor + per-rule window arrays |
| rule/phase descriptors | typed Pydantic models | all rule fields (see A.5) | explicit integer structs; whitelist checks every kind and field |
| `execution_mode` | literal | practical eligibility only | Python only |
| `scenario_id`, ruleset identity, fee/commission inputs | strings/Decimals | output reporting and fee breakdown | Python only (never read by the bar loop) |

**Per-phase and per-rule values:** each phase's `phase_id`, `kind` (`evaluation|funded`),
`starting_balance_usd`, `max_calendar_days`/`max_trading_days`, `rules`, `pass_conditions`, `fees`;
each phase gets `session_close_ns` slice, `start_day` ordinal, `news_covered`, `payout_policy`,
`root` weight. Fees are computed outside the simulation loop (`_fees`); `fee`, `compliance` and
`not_modeled` metadata do not change the simulated path but are still in the whitelist so a new
rule kind cannot be ignored silently.

### A.2 Outputs and event order

**Fills:** the simulator appends fills in bar and hook order with kinds `signal`, `stop`, `target`,
`roll_close`, `roll_open`, `liquidation`, `forced_flat`, `phase_flatten`. The attempt consumes the
fill-kind sequence (specifically whether `"phase_flatten"` appears, for the next phase's
`blocked_target`) and `slippage_clipped_fills`; the native result must preserve the minimum
`(kinds in order, clipped count)` and should preserve the full sequence for debugging. Fill rows
themselves are not in `AttemptResult`.

**Overlay events** (`OverlayEvent {kind, bar, time_ns, rule_id, requested, allowed, note}`),
append-only in simulation order:

1. `begin_bar`: new rule-day resets (no event unless `unlock`), inactivity failure (`breach` at the
   open), gap breach (`lock` or `breach`).
2. `forced_flat`: `forced_flat` event on auto-liquidation, or `close_account`/`breach` on
   consequence `fail`; then `news_flatten` for a holding/all-trading window.
3. `admit`: entry blockers sorted by `(rule_id, kind)`, each one event (`entry_blocked`,
   `session_entry_block`, `news_entry_block`), then one `resize` under the limiting rule only when
   the size limit changed the size.
4. Every `fill` hook: no direct event; post-fill intraday threshold crossing records `lock` or
   `breach` at the fill's own timestamp; pending liquidation follows as a liquidation fill.
5. `walk`/brackets: stop fills, recomputed breach prices, liquidation consequence (`lock` or
   `breach`).
6. `end_bar` at a rule-day end (ADR-0126 order): day statistics; loss thresholds (`lock`/`breach`
   at close, hard before soft, more-adverse threshold then rule id); activity violation
   (`close_account` then `breach`); time limit (`timeout`); daily profit cap (`promote_phase` at
   `>=` or `forfeit_excess`); pass (`pass`); payout (`payout`, after lifecycle transitions); then
   threshold tests again after a forfeit or each payout at that close's timestamp; then
   balance-dependent ladders for the next rule-day read the post-forfeit/post-payout balance.
7. `finish`: `censored` when the data ended inside a rule-day.

**Attempt outputs:** `AttemptResult` carries `outcome`, `phase_outcomes` (per phase: `phase_id`,
`kind`, `outcome`, `breached_rule`, `breach_time_ns`, `first_bar`, `last_bar`, `trading_days`),
`breached_rule`, `breach_time_ns`, `days_to_pass_trading`, `days_to_pass_calendar`,
`min_buffer_usd`, `min_buffer_bar`, `min_buffer_time_ns`, `min_buffer_rule`, `fees_usd`, `fees`,
`commissions`, `payouts_usd`, `payouts` (`PayoutRecord {time_ns, gross_usd, net_usd, rule_id,
bound}`), `payout_policy`, `payout_modeled`, `net_cash_usd`, `cash_estimate_status`,
`cash_estimate_reasons`, `cost_bound`, `overlay_events`, `rule_coverage`, `evaluation_status`,
`material_unmodeled`, `mechanical_outcome`, `estimate_status`, `estimate_reasons`,
`practical_eligibility`, `practical_eligibility_conditions`, `scenario_id`, `news_covered`,
`news_coverage_gaps`, `session_calendar_gaps`, `warnings`, ruleset identity fields
(`ruleset_id`, `version`, `ruleset_sha256`, `verification_status`, `unverified_ruleset`,
`ruleset_as_of`, `effective_from`, `effective_to`), `start_trade_date`,
`data_first_trade_date`, `data_last_trade_date`, `counterfactual_application`,
`promotions_applied`, `semantics`, `liquidation_assumptions`, stress inputs
(`cost_multiplier`, `fixed_fee_multiplier`, `adverse_slippage_ticks`, `execution_delay_bars`) and
`slippage_clipped_fills`. Python computes coverage, fees, commissions, estimate status, cash
labels, warnings and identity from the native mechanical result; the native result supplies the
mechanical outcome, phase outcomes, breach/buffer, overlay events, payouts (micro-dollars and
bounds), fill kinds and clipped count.

### A.3 State

**Simulator (`_State`/`_Run`):** FIFO `_Book` lots `(qty int, entry ticks int, stop/target int or
none)`; `pending: int|None`, `pending_raw: int`, `pending_from: int`, `in_force_raw: int`,
`blocked: int|None`; `balance: int64` micro-dollars; `capital: int64`; `extra_slippage_clipped:
int`; fills list (native summary). `_Run` config fields: frame, costs table, policy, `tick_micro`,
`bar_ns`, `liquidation_extra_slippage_ticks`, `extra_slippage_ticks`, `signal_delay_bars`,
account.

**Overlay (`PropAccountOverlay`):** `payout_policy`; `ruleset`/`phase` identity; `root`,
`tick_micro`, `session_close_ns`, `start_balance`, `weight`; `events`; `outcome`
(`running|pass|fail|timeout|censored`); `breached_rule`; `breach_time_ns`;
`pending_liquidation` (`BreachPrice|None`); `min_buffer` `(delta_micro, bar, time_ns, rule_id)`;
`days` and `closed_days` maps `day int -> DayStats(trades int, start_balance int64, close_balance
int64)`; `locked_by`; `passed_at`; `flat_done` map rule id -> day; `withdrawn` int64 micro;
`payouts` list `(time_ns, gross_micro, net_micro, rule_id)`; `payout_bounds` (`exact|upper_bound`);
`trading_days` int; `forfeited` int64 micro; `news_events`, `news_covered`, `news_flattened` set;
`lifecycle` state/transitions; `_start_day`, `_first_trade_date` (first trade date ordinal, the
ADR-0126 first-payout anchor), `_bar`, `_last_marks`, `_trade_date_ordinals` and
`session_segments` (CME trade-date and halt/segment boundary data from Python), reset clock
(`reset_time`, `reset_tz`), `day` int, `_started`; evaluator lists (`rules`, `pass_conditions`, `limiters`,
`time_limits`, `flat_rules`, `daily`, `payouts_rules`, `payout_consistency`, `caps`, `inactivity`,
`activity`, `news`, pass-frequency split, cached failure rules).

**Per-evaluator mutable state:** TrailingDrawdown `hwm`, `locked`, `first_payout`;
DailyLoss `reference`, `prior_close`, `amount`, `peak_profit`, `last_amount`; ScalingPlan `limit`,
`next_limit` (rational/integer weight); Payout `base`, `count`, `last_payout_day`,
`last_payout_trading_day`, `last_payout_balance`; Consistency `last_payout_day`,
`cycle_open_balance`; Inactivity `last_trade_day`, `last_trade_date` (ordinal), `start_anchor`,
`days_since_trade`; TimeLimit `start_day`, `trading_days`; News `cap_active`, `limit`,
`next_limit`; ActivityRequirement `days` map, `start_day`; MinTradingDays/Consistency share the
closed-days map.

**Caches / Python-only state:** `local_day`/`day_instant_ns` bounded LRU caches (ADR-0112);
`_AttemptInputs.rule_day_arrays`; Python rule-day cache is cleared by tests. Checkpoint snapshots
(`snapshot()`/`restore()`) contain the overlay/evaluator mutable state above; a native attempt is
stateless across calls and does not change checkpoint serialization in milestone 1.

### A.4 Decimal, float, datetime, time zone, string and dict conversions

**Money (Decimal) -> exact `int64` micro-dollars (`micro`, refuse > 6 decimals, refuse overflow):**
all rule money fields (`amount_usd`, `buffer_usd`, `min_usd`, `max_usd`,
`min_day_profit_usd`, `min_profit_since_last_usd`, `cycle_goal_usd`, `min_abs_pnl_usd`,
`min_pnl_usd`, tier amounts, `set_threshold_to` amounts, `starting_balance_usd`), fee amounts,
commission/fee schedules, `tick_micro`, code cost tables (`spread_open/slip_*` after `_cost_tables`
rounding half spread with `_micro`), and stress multipliers. Already converted before the loop;
the native simulation only adds/subtracts/multiplies micro-dollars and refuses overflow.

**Ratios / shares / weights (Decimal) -> exact rational integers `(num, den)`** with checked wide
integer arithmetic and the same rounding as Python's `Decimal` calls:
`contract_weight` and weighted contract limits; `max_day_share` (`consistency`: compare
`best_day * den <= num * total`, `<=` vs `<`); `pct_of_reference` and `pct_of_peak_profit`
(`ROUND_HALF_UP` of `value * pct / 100`); `max_pct_of_balance`, `max_share_of_withdrawable`
(`ROUND_HALF_UP`); `min_new_profit_share_of_request` (`ROUND_FLOOR` of `profit / share`);
`split` (`ROUND_HALF_UP` of `gross * split`); `allowed_contracts(limit, weight)` (`ROUND_FLOOR`
of `limit / weight`); balance/profit ladder rungs and cap ladders; comparisons of weighted size
against limits. Python's Decimal context (28 significant digits) must be reproduced by the exact
rational formulas and checked against every shipped value in milestone 2. `non_decreasing` is a
bool.

**Floats:** bar prices/tick sizes are floats only in Python's `_ticks` conversion (grid check
`1e-6`, then `int64` ticks); `FuturesContractSpec.tick_value` and costs are Decimal converted in
Python; `_Roll.delay_minutes` is output metadata, not an `AttemptResult` field. The native loop
uses no float arithmetic; strict FP flags are still set for portability and future-proofing.

**Dates, times and time zones (resolved in Python, never C++):** `start_trade_date`/window/`dates`
-> `(first, last)` offsets and per-bar `trade_day_ordinal`; the CME trade date of each bar's
session (ADR-0125) -> precomputed `rule_days[n]` `YYYYMMDD` and `trade_day_ordinal[n]` (the rule-day
boundary; a two-segment holiday session is one trade date) and `segment_boundary` for its halt/early
close; `DailyLoss.reset`/ruleset `reset {time, tz}` are whole-minute declarations that must match
and are not used to label the rule-day; `flat_by` fixed `time/tz`/`reopen` -> per-rule per-bar
`flat_ns`/`reopen_ns` int64 arrays via `local_day`/`day_instant_ns`, with a fixed instant inside a
scheduled halt resolved to the preceding segment end (ADR-0125); session-relative `flat_by` ->
`close_ns - minutes*60e9` and
reopen `close_ns`; `_trade_date` (CME trade date, ADR-0125) -> precomputed ordinal; `_check_time_limit`,
`first_payout_after_calendar_days`, `inactivity` calendar days, `activity_requirement` calendar
windows -> integer ordinals/differences; `flat_by`/calendar session boundaries -> `close_ns`,
`segment_boundary`; news windows -> sorted `(start_ns, end_ns, event_id_index)` arrays after
`pre_minutes`/`post_minutes` and `time_known`/coverage filtering; the entry-block note's zoned
`HH:MM` label is either preformatted in Python or formatted there from a structured event. The
native loop only compares int64 ns / `YYYYMMDD` / ordinals.

**Strings, dicts, sets:** rule ids -> interned `rule_index` ints (events, breach, min_buffer,
payouts carry indices; Python reconstructs strings and note texts). Event kinds -> enum ints.
`note` texts -> structured reason codes/fields (event id index, rule index, reopen instant,
micro amounts) so Python formats the exact byte-identical note without time zones in C++. News
`event_id` -> interned event index; `payout_group` -> interned group id; `lock.on` -> bitmask;
`set_threshold_to` parsed in Python to level kind + micro amount; `threshold_after_payout` ->
enum; `held` contract symbols -> interned ids; `phase_id`, `scenario_id`, ruleset identity,
sources/attributions/assumptions/conflicts/coverage metadata stay in Python. Dicts `days`/
`closed_days` -> day-keyed integer maps (`day -> {trades, start, close}`); `flat_done` ->
per-flat-rule int array; `news_flattened` -> set of integer `(rule_index, event_index)` pairs;
`event_types`/`instruments` filtering and `local_day` caches are Python-side. The native result
returns integer/enum records; Python maps them to the typed `OverlayEvent`/`PayoutRecord` strings.

### A.5 Rule kinds and shipped-ruleset counts

All 374 shipped YAML rulesets (v1/v2/v3, 7,245 rule occurrences including fees, pass conditions
and compliance) were loaded on 2027-01-01. Every kind below is in the schema and the whitelist;
the counts are how many rulesets declare at least one rule of the kind.

| Kind | Rulesets | Occurrences | Fields (excluding common identity/evidence/effective/source/promotions) |
|---|---:|---:|---|
| `activity_requirement` | 180 | 180 | `days`, `window`, `unit`, `qualifies_if`, `observed`, `comparison`, `action` |
| `compliance` | 374 | 1,660 | `restriction`, `applies_to_execution`, `materiality`, `comparison`, `action`, `effect`, `condition` |
| `consistency` | 354 | 477 | `max_day_share`, `measure`, `applies_to`, `window`, `numerator_window`, `denominator_window`, `comparison`, `action` |
| `daily_loss` | 283 | 454 | `amount_usd` \| `pct_of_reference` \| `amount_by_balance_tier` \| `pct_of_peak_profit`, `non_decreasing`, `reference`, `basis`, `evaluated`, `comparison`, `action`, `reset {time,tz}` |
| `daily_profit_cap` | 43 | 43 | `amount_usd`, `basis`, `evaluated`, `comparison`, `action` |
| `fee` | 330 | 536 | `fee_kind`, `amount_usd`, `when`, `comparison`, `action` |
| `flat_by` | 374 | 822 | `time`+`tz` or `minutes_before_session_end`, `reopen`, `comparison`, `action` |
| `inactivity` | 194 | 308 | `max_gap`, `unit`, `rolling_window`, `observed`, `comparison`, `action` |
| `max_contracts` | 374 | 472 | `limit` or `per_instrument`, `comparison`, `action` |
| `min_trading_days` | 95 | 95 | `days`, `unit`, `day_counts_if`, `comparison`, `action` |
| `news_restriction` | 100 | 274 | `event_types`, `instruments`, `pre_minutes`, `post_minutes`, `scope`, `flatten`, `effect`, `cap_contracts` \| `cap_ladder`, `comparison`, `action` |
| `payout` | 374 | 378 | `min_days_since_last`, `min_profitable_days`, `min_traded_days`, `min_day_profit_usd`, `window`, `buffer_usd`, `split`, `min_usd`, `max_usd`, `max_usd_by_payout`, `max_pct_of_balance`, `max_share_of_withdrawable`, `min_new_profit_share_of_request`, `min_profit_since_last_usd`, `cycle_goal_usd`, `first_payout_after_calendar_days`, `payout_group`, `max_payouts`, `comparison`, `action`, `threshold_after_payout`, `set_threshold_to` |
| `profit_target` | 364 | 364 | `amount_usd`, `basis`, `evaluated`, `comparison`, `action`, `require_flat` |
| `scaling_plan` | 262 | 262 | `steps [{min_profit_usd, min_balance_usd, max_contracts}]`, `evaluated`, `basis`, `comparison`, `action` |
| `static_drawdown` | 11 | 20 | `amount_usd`, `basis`, `evaluated`, `comparison`, `action` |
| `time_limit` | 184 | 184 | `max_calendar_days` or `max_trading_days`, `unit`, `comparison`, `action` |
| `trailing_drawdown` | 363 | 716 | `amount_usd`, `mode`, `evaluated`, `basis`, `hwm_basis`, `comparison`, `action`, `lock {on, at_balance_usd\|at_offset_usd, locked_threshold_usd\|locked_offset_usd}` |

Shipped value variants observed: `daily_loss` uses equity/intraday/soft-lock or fail/day-start
balance/amount in the files (the schema also supports percentage, tiers, peak-profit ratchet,
prior-EOD balance, balance basis and EOD evaluation); `static_drawdown` uses
equity/intraday/fail/amount in the files; `trailing_drawdown` uses equity basis/intraday
evaluation/fail/amount, mode intraday or eod and hwm_basis balance or equity; `flat_by` uses fixed
time and session-relative forms, both auto-liquidation and fail; `payout` uses
`unchanged`/`lock_on_first_payout` in the files (the schema also has `reset_to_start`,
`trail_from_new_balance`, `set_threshold`); `max_contracts` is clip or reject; `scaling_plan`
has profit and balance ladders; `news_restriction` has block and contract_cap, new_entries and
all_trading; `consistency` uses `<=` and `<`, all_time/since_last_payout/current_cycle windows;
`daily_profit_cap` forfeits or promotes; `time_limit`/`activity_requirement` shipped files use
calendar days; `compliance` is metadata for practical eligibility, not a mechanical rule. The
native whitelist must cover every schema field, not only the variants the current files happen to
use, or refuse the attempt before simulating.

### A.6 Memory measurement and estimate

Measured on this machine on 2027-01-01 with the present Python process pool (ES 2024
`es_sma_cross`, Topstep 50K v2, H = 20, manual, `upper_bound_v1`, 243 starts, temporary
`CRUCIBLE_HOME`, store read-only; RSS sampled every 20 ms across the process tree):

| Present design | Processes | Peak sum of RSS | Parent peak | Worker peaks |
|---|---:|---:|---:|---|
| `max_workers=1` (in-process) | 1 | 2.13 GB | 2.12 GB | — |
| `max_workers=4` (spawn pool) | 1 parent + 4 workers | 2.62 GB | 2.25 GB | 0.48–0.50 GB each |

The sum of RSS double-counts shared runtime pages; the useful comparison is the growth with
workers: each extra worker holds its own unpickled copy of the prepared arrays (~0.5 GB in this
run) and the parent holds the original (~2.1 GB including the 307 MB ES continuous series and the
rest of the run preparation). **Proposed design estimate:** one native process, one read-only copy
of the prepared arrays, threads share it, per-thread state is one attempt's small state/result
buffer (kilobytes, 253 result records well under 1 MB), so the process-tree peak should be about
the single-process base plus thread stacks and native result buffers: approximately **2.1–2.3 GB**
for this run with 4 threads, versus 2.62 GB today, and it will not multiply with the thread count.
Milestone 3 must measure the actual peak; if it exceeds that range, the cause is a native copy of
an input array, which is a bug.

### A.7 CI plan (written, not switched on)

- **No change to present jobs.** `checks`, the sharded `tests` matrix, `shard-union` and
  `clean-install` do not build or install `crucible-native`; they stay within their budgets.
  Tests that exercise the native probe use `pytest.importorskip("crucible_native")`, so the
  current jobs remain green without a compiler.
- **A separate optional workflow** (`.github/workflows/native.yml`) is **switched on in
  milestone 2, not required at first**. It triggers on every change under `native/**`, the native
  seam (`crucible/prop/engine.py`, `crucible/prop/equivalence.py`, `crucible/prop/attempt.py`) and
  `workflow_dispatch`. It builds and smoke-tests wheels on:
  - `windows-latest` (MSVC Build Tools 2022, `cl` through CMake/vswhere/VS generator);
  - `ubuntu-latest` (GCC, standard C++20);
  - `macos-latest` (Clang arm64) only by `workflow_dispatch`, because GitHub has had no free
    macOS machines; the workflow definition still names it so a self-hosted or future runner can
    use it without changes. A x86-64 macOS job is optional.
  Each job: `uv build --wheel native`, install the wheel into a fresh `uv` venv, then
  `uv run pytest -q tests/unit/test_native_probe.py tests/unit/test_prop_engine_selection.py`
  and the engine-equivalence property test on synthetic bars. `scikit-build-core` injects CMake
  and Ninja from PyPI into its isolated build environment (`nanobind` is the only extra build
  requirement), so no system packages are installed and nothing is downloaded into the repo.
- **No slow-down of existing jobs:** the native build is xdist-free, wheel-only, one job per OS
  with a 5-minute timeout, run in parallel only on native-touching changes; cached `uv` environment
  optional. Publishing/manylinux tags are a later decision (milestone 3) and not part of this
  workflow plan. The root `uv.lock` is untouched.
- **Optional local check:** `uv build --wheel native` then install the wheel and run
  `tools.check`; the suite must be green both with and without the module installed.
- **Nine mffu-studio rulesets on their own roots.** They trade only micro roots
  (`MES`, `MNQ`, `MYM`, `M2K`), for which this repository has no contract specs yet. Adding micro
  contract specs is a separate matter, explicitly out of this milestone; the harness evaluates
  them with its ES-derived synthetic micro spec and records that limitation instead of pretending
  they were evaluated on their own contract specs.

## Alternatives considered

- **Numba.** Gated by ADR-0003 and still gated here. It constrains the code to nopython Python
  objects, JITs on first use (bad for short-lived CLI runs and Windows), and does not give the
  explicit integer/overflow/interface boundary or deterministic C++ portability. Numba remains a
  possible optional route for a different hot path, not this port.
- **Rust/PyO3.** A good systems language with strong safety, but the owner chose C++20 with the
  MSVC/GCC/Clang toolchain already required here; Rust adds a second toolchain and Cargo vendoring
  to CI and to the Windows build-tools story. The Python-facing seam would be the same; the
  decision is reversible behind it if needed.
- **Port the whole engine or the evaluation runner.** Not justified: `import_prepared_run` is
  3.4 s of 13.7 s and is data/Polars work, not the loop; artifact assembly, statistics, cost
  resolution and rulesets are Python infrastructure and keep their tests. Port only the sequential
  per-bar simulation behind the seam.
- **A GPU kernel.** The measured workload is ~128k visited bars and 253 attempts (8.5 s in
  Python, likely milliseconds of arithmetic). Data transfer, kernel launch, divergent per-bar
  state machines and a GPU requirement would cost more than the problem and make the reference
  harder to prove; explicitly out of scope now.
- **One native call per attempt.** Crossing cost is negligible at this size (under 2 ms for 253
  attempts), so it is defensible for the first port, but it forces Python to own the worker pool
  and prevents the shared-read-only-memory threaded design required for few-core/low-RAM
  machines. Rejected in favour of the batch call.
- **Threads from day one.** Milestone 1 does not port rules and milestone 3 measures threading;
  adding threads before the rule port would multiply the debugging surface of identical results.
  The batch boundary and read-only layout are fixed now so milestone 3 can add threads without a
  redesign.
- **A tolerance-based comparison.** Rejected: Python is the reference and artifacts are byte
  identical; any numeric difference is a bug.

## Consequences

- Milestone 1 adds only the optional distribution, the typed selection seam and the equivalence
  harness; `simulate_attempt` still runs Python (with installed or absent native module), all
  artifacts and goldens are unchanged, and `auto` resolves to Python because the skeleton declares
  `simulation_ready() == False`.
- Milestone 2 ports the variants shipped rulesets use under an explicit kind+field+value whitelist
  (with numeric/Decimal fields optionally declared `"*"`) and refuses every other field value; an
  unsupported variant makes the attempt unsupported before simulation and falls back to Python
  under `auto` or refuses under `native`. The scenario matrix, the 378-variant coverage table
  (with its three written allowlist reasons) and the 49-mutant engine-fault suite are the
  acceptance gate; any surviving mutant means a missing scenario.
- Milestone 3 adds native threads with `max_workers` (default cores, 1 works), one shared read-only
  array copy, deterministic start-order merging and memory measurements; the ADR's estimate is
  replaced by observed peaks.
- The native module is optional; a machine without a compiler still installs and runs Crucible
  and all tests (probe tests skip). The milestone-2 native CI workflow (Linux and Windows on every
  native change; macOS only by `workflow_dispatch`) is the guard against bit-rot, missing wheels
  and silent rule drift.
- Risks to watch: exact `Decimal` ratio/rounding semantics across Python and C++; 64-bit overflow
  in money/ticks (refused, never wrapped); ABI/interface version mismatch (refused); determinism
  under threads (merge order and no shared mutable state); time zones/calendars/news windows
  leaking into C++ (forbidden; precomputed integers only); string/note byte identity (structured
  events formatted in Python); build reproducibility and wheel platform tags; and an agent
  accidentally promoting the native module into core dependencies (forbidden by AGENTS.md §9 and
  the dependency test).

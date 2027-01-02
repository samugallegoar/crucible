# ADR-0126: Order of the close, payouts, forfeits and post-payout threshold tests

- **Status**: accepted
- **Date**: 2027-01-01
- **Amends**: ADR-0107 section 9 (the end-of-day order), ADR-0121 (at-pass fee definition),
  ADR-0119 (balance-keyed ladders read at the close)

## Context

The end-of-day block built its close-time state ad hoc. It snapshotted the balance-keyed scaling
and news-cap ladders before the close's payout, reused the pre-forfeit marks for the pass and
payout, paid a withdrawal on a soft-locked day and then transitioned the lifecycle back to
`funded_active` (so the next rule-day's unlock raised a no-op-transition `ValueError`), never
re-tested the loss thresholds after a payout or forfeit, ranked simultaneous end-of-day breaches
by declaration order only, anchored `first_payout_after_calendar_days` at the phase start instead
of the first trade, missed the exact-cap boundary of `daily_profit_cap: promote_phase`, and did
not share payout-group cycle state across its paths.

## Decision

**1. One order for the close.** Every completed rule-day's end-of-day block applies the steps in
this order, each reading the state the previous step left:

1. **Day statistics**: `DayStats.close_balance` is the day's trading balance before this close's
   forfeit or payout (so day P&L windows count trading profit, not the withdrawal).
2. **Loss rules at the close**: every EOD-evaluated failure threshold is collected; when several
   breach together a hard breach wins over a soft one whatever the declaration order (the same
   hard-first, then more-adverse-threshold, then rule-id ranking the fill path uses). A breach
   ends the close here.
3. **Activity requirement and time limit**: as before, both before the pass and the payout.
4. **Daily profit cap**: `promote_phase` fires when the profit MEETS OR EXCEEDS the cap
   (`comparison: >=`; `>` requires strictly more); `forfeit_excess` takes only the excess above
   the cap (the declared `comparison` never makes it take the exact-cap profit). A forfeit is
   added to the `forfeited` adjustment at once and the balance the rules see drops.
5. **Pass conditions** (evaluation phases): read the post-forfeit balance.
6. **Payout**: the eligible payout(s) of the close, computed on the post-forfeit balance. No trade
   yet in the phase means NO payout. `first_payout_after_calendar_days` counts calendar days from
   the phase's first trade date (stored in the overlay snapshot), not from the phase start; the
   gate is `calendar_days >= declared` for the first payout. `payout_group` paths share their
   cycle state: any payout of a group updates `last_payout_day`, `last_payout_trading_day`,
   `last_payout_balance` and the post-payout `base` of every path in that group; `count` is PER
   PATH (it indexes `max_usd_by_payout` and is checked against `max_payouts`, which are each
   path's own ladder/counter) and increments only for the path that paid. An independent group is
   untouched. A payout on a soft-locked day is recorded with `payout_pending` and returns the
   lifecycle to `funded_locked_until_reset` (the account stays locked until its reset; the next
   rule-day unlock tolerates the state). Groups are evaluated in declaration order on the balance
   after earlier groups' payouts of the same close.
7. **Post-close threshold tests**: after a forfeit and after each payout, every loss threshold is
   tested again on the new balance at that close's instant (the close's timestamp), with the same
   hard-first ranking. An account left at or below its threshold fails there; the payout already
   taken still counts (the withdrawal is not reversed).
8. **Balance-dependent ladders for the next day**: the balance-keyed `scaling_plan` ladder and the
   `news_restriction.cap_ladder` read the closing balance AFTER this close's forfeit and payout.
   `daily_loss.reference: prior_eod_balance` also snapshots that post-forfeit/post-payout
   rule-visible balance for the next rule-day.

**2. At-pass fees use the evaluation-passed definition.** `evaluations_passed` (in
`crucible.prop.attempt`) says the EVALUATION phases all passed, falling back to all phases for a
funded-only file — the same rule `classify_attempt` uses. `simulate_attempt` uses it for the
`at_pass` fee charge and the `days_to_pass_*` gate (an attempt that failed a later evaluation
phase reports no days to pass; a passed evaluation followed by a funded failure still reports the
evaluation's days). Fee promotions are resolved before the fee breakdown, so a promoted
`at_pass` amount applies.

**3. A breach is recorded once, at its instant.** The consequence recorder is idempotent: a
terminal failure is never overwritten by a later soft consequence, a soft rule that is already
locked appends no second lock, and simultaneous/intrabar fills are ranked hard-first exactly like
the close. `breach_time_ns` is the fill's own time for a fill-triggered breach, the bar's open for
a gap breach and the close's timestamp for an end-of-day breach; never the bar's close for a fill
or gap. The liquidation fill's own post-fill test records the consequence; `breach_filled` is a
fallback that is a no-op when a consequence was already recorded.

**4. The remaining reporting/cost fixes.**

- `intraday` trailing high-water marks observe the fill price at every fill (including a flat exit
  at the open after a favourable gap) using the post-fill balance and position, and never a price
  the position did not hold (a flat bar's high is not used).
- `action: reject` refuses an increase or a flip and keeps the position; a reduction or a close is
  always allowed even above the limit. It never liquidates because of the refusal.
- An unknown cost component keeps the run's own value in the charged schedule as the labelled
  placeholder (as the commission already did); the gap status stays `unavailable` and the
  component's reported USD stays `None`. It is never overwritten with zero.
- The per-side fee-change warning is produced for the dataset-backed `StoreComponentFees` as well
  as an in-code `ComponentFeeTable`.
- Values the schema accepts but the engine does not honour are refused at load with an actionable
  error (comparisons on drawdown/daily loss/profit target/time limit and the other unhonoured
  fields listed in `docs/modules/prop.md`). Shipped-but-inert declarations (for example
  `inactivity: >=`, `max_contracts: >`, `payout.threshold_after_payout: lock_on_first_payout`, a
  profit-ladder `comparison: <=`) still load and are listed there with the reading applied.

## Alternatives considered

- **Cap `withdrawable` so a payout cannot take the balance below a locked threshold.** Rejected as
  a ruleset decision the engine must not invent: 35 shipped funded phases declare `buffer_usd: 0`
  with a locked offset of 100; the conservative reading is to pay per the terms and then fail the
  account at that close when the post-withdrawal balance is at or below the threshold.
- **Reset `count` for every group path on a group payout.** Rejected: `max_usd_by_payout` is a
  per-path ladder (each path's first/second payout rung) and `max_payouts` caps one path's
  payments; only the cycle windows/anchors/base are shared, as the rule text says "Any Payout
  resets your ... count" for the winning-day window.
- **Anchor the first-payout calendar wait at the phase start.** Rejected: the firm texts say
  "after your first trade"; with no trade there is no payout.
- **Retroactively cancel a payout whose withdrawal breaches a threshold.** Rejected: the
  withdrawal happened at the close; the account fails after it and the payout counts.
- **Refuse payouts while soft-locked instead of keeping the lock.** Rejected: the ruleset terms
  allow the withdrawal; keeping the lock until the reset preserves both.

## Consequences

- Shipped results can move for payout groups, first-payout waits, forfeit days, the exact cap
  boundary, post-payout/post-forfeit threshold failures, at-pass fees, costs and the rejected
  order path. No ruleset YAML, hash or verification sidecar changes; no artifact
  `schema_version` changes. Ruleset files whose results can move are listed in the PR body and
  `CHANGELOG.md`.
- `AttemptResult` outcome fields are unchanged; only the fee `passed` flag and the days-to-pass
  gate use the shared evaluation-passed rule.
- New tests: `tests/integration/test_prop_close_order.py` (B1-B8),
  `tests/integration/test_prop_limits_fees.py` (C1-C5, C7),
  `tests/integration/test_prop_participant_profile.py` (dataset-backed fee-change warning),
  `tests/unit/test_prop_refused_values.py` (D), and
  `tests/property/test_prop_engine_properties.py`.

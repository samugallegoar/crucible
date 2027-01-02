# ADR-0120: Calendar-day inactivity counts from the phase start before the first trade

- **Status**: accepted
- **Date**: 2026-12-31

## Context

`crucible.prop.rules.Inactivity.on_new_day` measured a `calendar_days` gap from the last trade date
after a trade, but before the first trade of a phase it fell back to `days_since_trade`, which
counts **rule-days** (trading bars), not calendar days. That is optimistic whenever a phase starts
with idle sessions: with a start on Monday 2024-01-08 and no trades, `max_gap: 7` failed on
2024-01-17 (9 calendar days) instead of 2024-01-15, and `max_gap: 30` failed on 2024-02-19 (42
calendar days) instead of 2024-02-07. The firm pages count calendar days from the purchase or
phase start and treat the start day itself as an idle day until a trade is placed (FundedNext's
"the inactivity day count begins" on the purchase day; the Direct 7-day rule; Topstep's 30-day
inactivity close).

## Decision

`Inactivity` receives the phase's own `start_day` when the overlay builds the evaluators (the first
bar's trade date of that phase; a funded phase that begins after a pass therefore gets the first
bar of the funded phase, not the evaluation's start).

- Before the first trade of a phase, a `calendar_days` gap is `trade_date - (start_day - 1 day)`:
  the anchor is the day before the phase's start date because the start day itself is an idle day
  until a trade happens. Started on Monday with `max_gap: 7`, the next Monday is gap 8 and the
  account fails there; with `max_gap: 30`, the 31st idle calendar day is the failure day.
- After a trade, the gap remains `trade_date - last_trade_date`; `note_trade` resets it as before.
- `trading_days` count rule-days and is unchanged.
- The overlay snapshot stores `last_trade_date` as an ordinal so a restored account keeps the
  post-trade anchor; the phase start anchor is rebuilt from the same `start_day` handed to the
  restored overlay (like `TimeLimit` and `ActivityRequirement`).

No rule schema field, ruleset content, or ruleset hash changes. This is a bugfix to an existing
evaluator.

## Alternatives considered

- **Anchor at `start_day` itself (gap 0 on the start day).** Rejected: the pages count the start day
  as the first idle day when no trade is placed by its cutoff, so `max_gap: 7` must fail on the
  Monday after a Monday purchase, not one day later.
- **Keep the rule-day count as a conservative reading.** Rejected: it is optimistic, not
  conservative (an idle account failed only 9 calendar days after its start under a 7-day limit and
  42 under a 30-day limit), and it contradicted the calendar-day wording of the pages.
- **Special-case the first phase in the overlay.** Rejected: the rule belongs to the evaluator; the
  funded phase must receive the same rule from its own `start_day`, and the snapshot must round-trip
  it.

## Consequences

- Attempts with a long idle start (no trade for more than the rule's calendar gap from the phase
  start) can fail earlier, or where they previously survived. Attempts that trade within the limit
  are unaffected: after the first trade the anchor is the trade date, and any run that trades within
  the limit (such as the null probe with one entry per session) has the same outcome. No golden
  fixture changes.
- `tests/integration/test_prop_inactivity.py` pins the 7- and 30-day no-trade cases, a Wednesday
  start, Good Friday, the last-allowed-day trade and the day-after failure, the funded phase's own
  anchor, snapshot/restore, the unchanged trading-days count, and fast/reference path identity
  (ADR-0116). It also proves over all start weekdays that `max_gap: 7` fails a complete
  Monday-Friday idle week by the start of the next Monday's rule-day at the latest.

## Amended by ADR-0125 (2027-01-01)

The anchor rule stands. The gap for a trade date is now tested on the real CME clock at the first
bar of that trade date, before any fill of it is accepted, using the session's CME trade date as
the date convention (ADR-0125). The comparison stays `gap > max_gap`.

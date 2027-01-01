# ADR-0125: The rule-day is the CME trade date; inactivity, activity windows, calendar limits and halt-edge flat-by

- **Status**: accepted
- **Date**: 2027-01-01
- **Amends**: ADR-0106 section 3 (the rule-day transition), ADR-0107 section 8 (day units),
  ADR-0120 (calendar-day inactivity anchor), ADR-0115/ADR-0119 (session schedule usage)

## Context

The engine labelled a rule-day by applying a daily-loss or ruleset reset clock to the bar's open
instant (`local_day(open, reset_time, reset_tz)`). On a CME trade date exercised by a holiday
schedule with two segments (for example Labor Day 2024-09-03, segments Sep 1 17:00-Sep 2 12:00 and
Sep 2 17:00-Sep 3 16:00 Chicago), the 12:00-17:00 halt split one session into two engine labels:
the first segment's `DayStats` was never closed, `trading_days` counted one trade date twice, and
the daily loss reset between the segments. The close is the final scheduled close of the session,
so only the second segment reached the end-of-day block.

The same label mismatch affected every date consumer. Inactivity checked a calendar gap on the
label's calendar day (the evening before the trade date) while a fill recorded the open's calendar
date, so a fill on trade date D could reset the clock before the gap for D was tested. The
`activity_requirement` calendar window ended on the session-start label (one calendar day behind
the trade date), so it covered only `window - 1` sessions. `time_limit.max_calendar_days` counted
the start date as day 0 and fired only at the next rule-day's close, one full session after the
firm's stated expiry. A fixed `flat_by` instant inside a scheduled halt was enforced only at the
17:00 bar after the halt, where the same bar's admission also allowed a re-entry.

## Decision

**1. One rule-day is one CME trade date.** The overlay receives the trade date of every bar's
session from the session calendar (the trade date already used by the attempt window) and keys
every rule-day state by that date: `DayStats`, `closed_days`, `trading_days`, `local_day`-derived
rule-day keys, fills, inactivity, activity windows, consistency, payouts, time limits and the
end-of-day test. A holiday or early-close session with two segments is ONE rule-day: one
`DayStats`, one trading day, one close, and the daily loss does not reset between its segments.
The reset clock remains a declaration: a `ResetClock` must be whole-minute (seconds are refused),
each `daily_loss.reset` must name the same instant as the ruleset reset (a second daily-loss clock
is refused), and the engine's rule-day boundary is the CME session's trade date. The choice not to
reset the daily loss between the two segments of one trade date is the conservative reading
(worse for the trader); the alternative (reset at the 17:00 halt end) would give the account a
second daily loss budget on the same trade date.

**2. The inactivity gap is tested before any fill of the trade date.** On the first bar of trade
date D the overlay opens D's rule-day and runs `Inactivity.on_new_day(D, D)` before admission and
before any fill. With the anchor of ADR-0120 (day before the phase's first trade date), start
Wednesday 2024-01-10, `max_gap 7`, a first trade on trade date 2024-01-17 is gap 8 and fails at D's
first bar, before the fill is accepted; a first trade on 2024-01-16 (gap 7) survives. The
comparison stays `gap > max_gap`; the shipped `comparison: >=` declarations are kept loadable and
are documented as not read (the engine applies `>`). A trade on D records D as the last trade date,
not the local calendar date of the bar's open.

**3. An `activity_requirement` calendar window contains N trade dates' calendar days.** The keys
of the closed days are trade dates, so a calendar window of `window` days ending today holds the
trade dates whose calendar dates fall in `[today - (window - 1), today]`; with `days 2`, `window 3`
and qualifying days Jan 8 and Jan 9, a close on Jan 10 holds 2 qualifying days (holds) and a close
on Jan 11 holds only Jan 9 (closes). The window is still judged on complete rule-days only.

**4. A calendar `time_limit` has day 1 = the start trade date.** The last tradeable trade date is
`start_day + max_calendar_days - 1`; the phase times out at its close, or, when that date has no
session, before any fill of the next session. The horizon check requires the horizon's trade dates
to reach the first trade date at or after `start_day + max_calendar_days - 1`. A trading-day limit
is unchanged (the N-th rule-day close).

**5. A fixed `flat_by` inside a scheduled halt is enforced at the last bar before the halt.** When
the fixed clock instant falls outside every segment of the session but between two segments, the
effective flat instant is the end of the preceding segment; the last pre-halt bar is forced flat
(its open) and admission is blocked until the rule's reopen. The schedule is known in advance, so
this is causal. The same effective instant is used by `nothing_can_happen` (the pre-halt bar is
also a segment boundary). Session-relative `flat_by` rules are unchanged.

## Alternatives considered

- **Keep the reset-clock label and merge labels inside one session.** Rejected: it would leave
  every date consumer (inactivity, activity window, payouts, fills) on two conventions and still
  need per-consumer fixes.
- **Reset daily loss at the 17:00 halt end on a two-segment trade date.** Rejected as the
  optimistic reading: the firm states one daily limit per day, and the session belongs to one
  trade date.
- **Keep the calendar time limit at the close of `start + C`.** Rejected: the shipped texts state
  the expiry at the end of day C (day 1 = the start date), and the engine fired one session late.
- **Leave a halt-interior fixed flat_by to the first post-halt bar.** Rejected: the 17:00 bar's
  same-open admission allowed an immediate re-entry after the liquidation; being flat before the
  halt is the conservative, schedule-known reading. (The alternative could be argued either way;
  the chosen reading is the one worse for the trader and is flagged here.)
- **Refuse all holiday two-segment sessions instead of modelling them.** Rejected: the CME
  schedule is data, the account must be simulated on it, and a refusal would drop whole months.

## Consequences

- One rule-day per CME trade date, one `DayStats` and one EOD per session, including holidays;
  the first segment's trades, P&L and closed days count.
- Attempts over holiday sessions, with calendar activity windows, or with calendar time limits
  can change outcome class and date; the inactivity gap can fail before a fill on the breach trade
  date. The ruleset files, content hashes and verification sidecars are unchanged.
- The horizon check in `crucible.experiments.futures_prop` matches the last tradeable trade date.
- Tests: `tests/integration/test_prop_trade_date_rule_day.py` (holiday one rule-day and no daily
  loss reset, inactivity before the fill on the real CME clock, activity calendar window, calendar
  time-limit close and pre-session expiry, horizon check, no fill after expiry); the halt-edge
  `flat_by` tests in `tests/integration/test_prop_limits_fees.py` and
  `tests/unit/test_prop_skip_bar.py`.

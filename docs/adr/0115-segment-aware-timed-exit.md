# ADR-0115: The timed exit resolves against the CME session's segments

- **Status**: accepted
- **Date**: 2026-12-08
- **Depends on**: ADR-0091 (the CME session calendar), ADR-0094 (the futures signal bridge),
  ADR-0111 (the null probe that exposed the defect)

## Context

`session.exit_at` is an `HH:MM` Chicago clock: the position is flat from the first bar ending at or
after it, and nothing is opened afterwards. The instant was resolved with
`trade_date_instant`, which maps a clock time to a calendar day from the REGIME's evening open
(17:00: at or after it, the evening before the trade date; earlier, the trade date). That mapping
is right for a regular weekday session and wrong whenever the session opens a day early.

Presidents Day 2024 is the case. Trade date 2024-02-20 opens Sunday 2024-02-18 17:00, halts Monday
2024-02-19 12:00-17:00 (the holiday), reopens Monday 17:00 and closes Tuesday 16:00. It has two
segments. `trade_date_instant("11:55")` returned Tuesday 11:55, so the Monday-morning bars were not
flat and a position opened at 10:00 New York crossed the 12:00 halt and stayed open into the next
rule day. The null probe carried +1,591.80 USD across it.

The defect is not the probe's: every futures run with a timed exit holds the same position across
an early close or a halt that precedes the exit clock.

## Decision

1. **Resolve the clock against the session, not the trade date's calendar day.** A new
   `session_instant(session, clock)` returns the first occurrence of the wall clock at or after
   `session.open_ns` (the session's own segments are already in `TradeDateSession.segments`). On a
   normal session this equals `trade_date_instant`; on a session that opens a day early it lands on
   the first calendar day the session actually covers. `trade_date_instant` stays for the entry
   window (below).

2. **Inside a segment, flatten exactly as before.** When the instant falls in a segment before the
   start of that segment's final scheduled bar, `force_flat` starts at the first bar ending at or
   after it; the target is 0 at that bar's close and the fill is at the next bar's open.

3. **Never cross a close or halt that comes before the instant.** Every segment that closes at or
   before the instant — and the segment containing the instant when it falls in that segment's
   final bar — is flattened by its close: the decision is taken at its penultimate scheduled bar
   (or at the last observed bar before it when that bar is missing), and the fill lands at the
   final scheduled bar's open, inside the segment. Segment ends are the only halts the masks know;
   later segments are unaffected. An instant in a halt or after the session's final close therefore
   selects the last segment that closes at or before it.

4. **One exit per trade date.** As before, `force_flat` persists to the end of the trade date, so
   no entry is admitted after the resolved exit instant. On a trade date spanning two New York
   dates (a Monday holiday), the exit applies once, at the first segment occurrence; the rest of
   the trade date is flat. This is the conservative reading: it never holds a position across a
   halt, and it does not invent a per-segment re-entry rule the contract does not have.

5. **Normal sessions are byte-identical.** The regular 2021+ regime has no break, so a session
   without an early close or halt has one segment and the first occurrence is the old instant. The
   change is visible only on override sessions (early close and/or halt) and on the pre-2021
   sessions with the daily maintenance break, where an instant inside or after the break now
   flattens before it. No golden fixture changed.

## Alternatives considered

- **Keep the trade-date clock and clamp only instants after the session's close.** That fixes the
  single-segment early close (`15:00` on a 12:15 close) but not the early-open session: the Monday
  morning is misresolved by a whole day, and the halt is invisible to the trade-date clock.
- **Resolve every calendar occurrence and allow re-entry after a halt.** It would preserve the
  probe's second New York-date trade on a Monday holiday, but it needs a new "flat only until the
  halt" mask, changes the existing "no entry after the exit instant" contract, and changes every
  pre-2021 session with the daily break. Not the smallest correct change.
- **Use `flat_by_close` on holiday sessions instead of a clock.** It reads the schedule, refuses a
  missing final bar, and gives the right timing, but it is a different rule: it ignores the
  strategy's own exit clock and would close positions much later than the clock asked.
- **Detect the close from the observed bars.** A data-defined schedule is lookahead and was refused
  by ADR-0091; the schedule is published in advance and a missing bar is a data gap, never evidence
  of a closure.

## Consequences

- The masks at a bar depend only on the session table and the bars up to it; the prefix property is
  pinned in `tests/lookahead/test_futures_exit_at_prefix.py`.
- The property test in `tests/unit/test_cme_sessions.py` checks, on normal, holiday, early-close and
  pre-2021 sessions, that no bar after the resolved instant is open and that every segment closing
  before it is flat from its penultimate bar.
- **2024 ES impact (real calendar).** Six sessions have two segments: Presidents Day 2024-02-20,
  Memorial Day 2024-05-28, Juneteenth 2024-06-20, Independence Day 2024-07-05, Labor Day 2024-09-03
  and Thanksgiving 2024-11-29 (which also closes at 12:15). Three trade dates close early with one
  segment: 2024-07-03 and 2024-12-24 at 12:15, plus 2024-11-29. For the probe's 11:55 clock the
  resolved instant moves on exactly the six two-segment dates, from the trade-date morning to the
  previous day's morning: 2/20 Tue->Mon, 5/28 Tue->Mon, 6/20 Thu->Wed, 7/5 Fri->Thu, 9/3 Tue->Mon,
  11/29 Fri->Thu. Runs of those dates before this change are produced by buggy code.
- **Known gap.** If a segment's final scheduled bar is missing from the data, the fill lands at the
  next observed bar's open, which is after the halt; the schedule cannot manufacture a bar. This is
  the existing `exit_at` behavior and `missing_final` still describes only the session's final bar;
  a strict refusal for intermediate segment ends is future work.
- The vectorized/product `session.exit_at` (`crucible/strategy_spec/compile.py`) is per-bar local
  minutes on an equity calendar of one-day sessions; it has no multi-day trade date and is
  unchanged. `entry_window` is also unchanged: its trade-date-clock window is narrower, never
  wider, on an early-open session.

# ADR-0128: The prop verdict's window is the effective window, measured in calendar years

- **Status**: accepted
- **Date**: 2027-01-01
- **Amends**: ADR-0114 (the verdict's window input and how its length is measured)

## Context

ADR-0114 says `very_short_sample` fires when the window is "below 1 year" and `short_sample`
flags a window "between 1 and 2 years", but ADR-0114 does not define the unit, and the first
implementation measured `(end - start).days / 365.25` on the evaluation's REQUESTED dates.

Two problems followed. First, the requested window is not the window the evaluation ran: when the
data is narrower than the request, the attempts and the null-reference match keys cover the
EFFECTIVE window (the first attempt start through the last trade date the data holds, ADR-0114
amendment 2026-12-08), while the verdict measured the request. A request crossing one year with
only a few weeks of data therefore hid a `very_short_sample` blocker (better for the trader).
Second, the 365.25-day divisor with exclusive endpoints made a full calendar year `365 / 365.25 =
0.9993 < 1` and two calendar years `730 / 365.25 = 1.9986 < 2`, adding a blocker or flag at the
exact boundary the rule says should clear.

## Decision

1. **The verdict's window is the effective window.** `futures_prop._verdict_inputs` passes the same
   start and end dates as `match_keys`: `plan.start_dates[0]` and `plan.trade_dates[-1]`.
   `summary.json["window"]` still records the requested start/end and `last_trade_date`; only the
   verdict's measurement uses the effective dates.
2. **One length definition, inclusive and calendar-year aware.** The window `[start, end]`
   includes both endpoints. A calendar year is the anniversary arithmetic: the day before
   `start`'s next-year anniversary is exactly one year after `start`. Formally, with
   `end_exclusive = end + 1 day` and `anniversary(y) = start + y calendar years` (29 February
   clamps to 28 February in a non-leap year): let `k` be the largest integer with
   `anniversary(k) <= end_exclusive`; when `end_exclusive == anniversary(k)` the length is `k.0`,
   otherwise `k + (end_exclusive - anniversary(k)).days / (anniversary(k+1) - anniversary(k)).days`.
   No tolerance is added.
3. **The thresholds are unchanged:** `window_years < 1` is `very_short_sample` (blocker);
   `1 <= window_years < 2` is `short_sample` (flag). Under this definition a full calendar year
   (leap or not) is `1.0` and two are `2.0`; one day less is below the boundary
   (`365/366` for the leap year 2024, `364/365` for 2023, `1 + 364/365` one day short of two
   years from 2022-01-03).

## Alternatives considered

- **Keep `(end - start).days / 365.25`.** Rejected: it makes the stated boundary wrong (a full
  year is below one), and the `.25` leap correction is a tolerance the rule must not need.
- **Inclusive days divided by 365.** Rejected: one day less than a leap calendar year is 365
  inclusive days, which reads `1.0` and would not fire `very_short_sample`; a leap year and a
  non-leap year would get different lengths for the same "one calendar year".
- **Inclusive days divided by the length of the window's first calendar year.** Rejected: it has
  the same whole-year problem at the two-year boundary and depends on which leap year the start
  falls in; anniversary arithmetic is the definition a reader states by hand.
- **Measure the requested window as a conservative proxy.** Rejected: the attempts, the data and
  the null-reference match keys all speak of the effective window; measuring a different window in
  the verdict makes the blocker contradict the sample it describes.

## Consequences

- `summary.json["verdict"]["compared"]["window_years"]` changes for every evaluation (the inclusive
  calendar-year value), and the golden fixture's `summary_sha256`/`manifest_sha256` are re-pinned
  for that reason (the `attempts_sha256`, `stress_sha256` and `evaluation_id` are unchanged).
- A request wider than the data now reports the effective window's length: a short data span inside
  a long request can now fire `very_short_sample` (worse for the trader, and the conservative
  direction). Existing published verdicts whose request crossed a year boundary and whose data was
  shorter may move from `short_sample`/no flag to `very_short_sample` (a blocker, lowering the level
  or keeping it `not_conclusive`); exact-calendar-year windows lose the spurious
  `very_short_sample` blocker or `short_sample` flag.
- One definition (`verdict._years`) serves both thresholds; boundary tests cover exact one and two
  years, one day less, leap and non-leap years, and a 29 February start.

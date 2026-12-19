# ADR-0117: The null probe enters exactly once per trade-date session

- **Status**: accepted
- **Date**: 2026-12-18
- **Amends**: ADR-0111 (the probe's score window; the one-entry promise itself is unchanged)
- **Depends on**: ADR-0091 (CME Globex trade-date sessions), ADR-0093 (brackets and re-entry),
  ADR-0114 (the null reference and its schema), ADR-0115 (segment-aware timed exit)

## Context

ADR-0111 promises ONE trade per trade-date session: entry on the bar closing at `10:00`
America/New_York, flat by `session.exit_at` (`11:55` Chicago in the shipped cell), "the next
session starts flat". The probe's score, however, stayed nonzero from `10:00` New York until
midnight New York (`tod >= entry_time` on the New York calendar date). A CME Globex trade-date
session opens at `17:00` Chicago the calendar day before its trade date — `18:00` New York, on the
SAME New York date as the morning entry — so the evening session of the next trade date saw a
nonzero target and the simulator opened a second trade there.

Measured on ES 2024 (seed 1, the shipped cell): **253 morning entries plus 199 evening entries**
(17:01 Chicago, the first scheduled bar of the next trade date's evening session, on every
Sunday-Thursday evening whose New York date had a 10:00 entry bar; the Sunday evening itself has
no 10:00 bar and scored 0). 199 trade dates carried two entries. The evening trades ended at the
1R bracket or at the midnight New York signal reset — never at 11:55 Chicago. The prop matrix and
the C7e null reference (`crucible/prop/null_reference.py`, `crucible futures prop-null`) replay
these targets, so every null pass probability and null bar built so far used ~1.8 trades per day
instead of one. The extra trades add costs and lower the null pass probability, which LOWERS the
C7e null bar: anti-conservative for the verdict (AGENTS.md §1.4).

The engine is not at fault. `session.exit_at` is documented (ADR-0091, ADR-0115, the `execution`
module page, `FuturesSessionPolicy`) as a per-trade-date rule: it blocks entries on the entry's own
trade date after the resolved instant, and the next trade date — whose session opens the evening
before — starts with its own masks. `reentry: require_signal_reset` only refuses to re-enter while
the decided target is unchanged after a bracket exit; the evening bar belongs to a new trade date
and the forced-flat target of the day was 0, so a nonzero score there is a fresh target change.
Engine behaviour matches its documentation and was not changed (that would alter every futures
strategy).

## Decision

1. **Fix the probe, not the engine.** `examples/null_probe/futures_signal.py` places every bar in
   its CME trade-date session with the published calendar (`cme_sessions.assign_bars`, ADR-0091)
   of the run's `root` (the signal's `root` param, default `ES`; an unknown root is refused by
   name). `null_probe_config` writes `root` into `strategy.params` when the configured root is not
   the default ES and omits it for ES, so existing ES configs and results stay byte-identical. A
   bar ending at or before a session's close (and strictly after its segment's open) belongs to
   that trade-date session; an off-schedule print belongs to none and never scores. The bar length
   is not a signal parameter: 60 seconds places every scheduled bar of any grid, because a
   scheduled bar ends inside its segment.
2. **One entry per eligible trade-date session.** A trade-date session is eligible when it holds a
   bar closing at `entry_time` in America/New_York (default `10:00`). Its entry is the FIRST such
   bar in the session. On a Monday-holiday split session, which spans two New York dates and has a
   10:00 bar on each, the first (the holiday-morning bar of the first segment) is the entry and the
   session is held through its close; the second segment cannot start a second trade. A session
   with no bar closing at that clock has no entry, and a later bar never stands in for it.
3. **Score window is the entry's trade-date session.** The score is the entry's direction from the
   entry bar through the session's close, and 0 outside that session — including the whole evening
   session of the next trade date, whose bars open on the previous New York date. On an early-close
   day the next session that opens that same evening (e.g. trade date 2024-07-05 opens the evening
   of 2024-07-03) scores 0 until its own first 10:00 bar. Inside the session the score is constant,
   so a bracket exit cannot re-enter it (`reentry: require_signal_reset` sees no target change) and
   the `session.exit_at` mask still flattens the trade before a halt or early close (ADR-0115).
4. **The direction draw is unchanged.** `direction_for(seed, date)` is still
   `numpy.random.default_rng([seed, date.toordinal()])`, and the date passed is still the New York
   date of the entry bar (for a normal session the trade date itself; on a split holiday session
   the first segment's Monday/Thursday date, as before). Only which bars carry the score and when
   it returns to 0 changed.
5. **A null reference measured by the old probe is refused.** The null-reference document's
   `schema_version` is bumped from 1 to 2 (the artifact changes meaning: its cells and `null_bar`
   are measurements, and version 1 files are measurements of the buggy probe). `load_null_reference`
   refuses a version 1 (or any non-current) file with an actionable `ConfigurationError` naming the
   path, the version found and required, the reason, and the fix: rebuild with
   `crucible futures prop-null` on the same config, ruleset, window, horizon, mode and costs. Every
   earlier null pass probability and null bar is invalid; rebuilding is the only migration.
6. **Classification (docs/COMPATIBILITY.md §6):** a bugfix that changes results — the old output
   broke the stated one-entry-per-session rule (ADR-0111). No engine code, config field, default
   or run artifact schema changed; the null-reference document bumps its own
   `schema_version` from 1 to 2. The prop-evaluation golden fixture's `null_probe_manual` case is
   byte-identical: its synthetic bars have no evening session (their last bar closes at 16:00
   Chicago), so the fix moves no golden result.

## Alternatives considered

- **Change the engine's `require_signal_reset` or make `exit_at` block the next trade date.**
  Rejected: the engine already behaves as ADR-0091/ADR-0093/ADR-0115 and the `execution` module
  page document, and the change would alter every futures strategy. The defect is the probe's
  claim that "the next session starts flat" while its score ignores the trade-date session.
- **Stop the score at a fixed New York clock (e.g. `tod < 18:00`).** Simpler, and right for the
  2012+ ES regime, but hard-codes the current opening clock (the pre-2012-11-19 regime opened at
  15:30 Chicago and closed at 15:15) and does not express the actual session; a calendar-derived
  session is the rule the engine already uses and is exact on holidays and early closes.
- **Keep one row per New York date and let the engine's `exit_at` mask block the second half.**
  Rejected: it leaves a nonzero target in the next trade date's session (the engine only masks the
  probe's own trade date), and a run without a flat clock or with another exit time would still
  re-enter; the probe's own promise must not depend on the run's flat clock.
- **Key the direction on the CME trade date of the session instead of the entry bar's New York
  date.** That would change the direction drawn on a split holiday session and contradicts the
  unchanged-draw requirement; the date of the entry bar is unchanged from the old probe's first
  entry.

## Consequences

- **Every earlier null pass probability and null bar is invalid.** All `prop_null_reference.json`
  files must be rebuilt with `crucible futures prop-null`; version 1 files are refused at load.
  Results of null-probe runs and prop evaluations made before this change were produced by buggy
  code (the extra evening trades also flowed into `attempts.parquet` and the attempt cash).
- **ES 2024 (seed 1, shipped cell):** 253 morning entries + 199 evening entries (452) before;
  253 morning entries + 0 evening entries after, one per trade date session, all at 09:00 Chicago
  (10:00 New York). The artifact id of the shipped run moves (`ART-fc4358dac5394022` ->
  `ART-bd020269809fea8c`); the experiment id (`FUT-89d1de24297b9b44`) is unchanged.
- **One null-probe prop evaluation (Topstep 50K, risk 0.005, horizon 60, manual,
  `upper_bound_v1`, ES 2024, seed 1)** keeps pass probability 0.0, failure share 227/253
  (89.7 %) and timeout share 0/253 on both sides (all attempts fail at the maximum loss limit or
  are censored); the 251/253 per-attempt `min_buffer_usd` values move because the extra evening
  trades are gone. The C7e null bar itself, which is the measured maximum over a risk x seed grid,
  must be re-measured and is no longer comparable with any stored reference.
- Tests: `tests/unit/test_null_probe.py` gains the reproduction (one entry per trade-date session
  across a Sunday open, the Presidents Day split session and the 2024-07-03/05 early close and
  re-open) and boundary cases for each; `tests/integration/test_null_probe_run.py` adds a bracket
  target exit followed by a rebound and the evening session of the next trade date, proving a
  bracket exit and the evening open never re-enter; `tests/unit/test_prop_verdict.py` refuses a
  version 1 reference with the rebuild message. The lookahead harness
  `tests/lookahead/test_null_probe_poisoned_future.py` still passes (the probe reads only clocks
  and the published calendar, never a price).
- The probe holds no state, so it remains off the resume-equivalence and live-parity matrices.
- A future probe with a different entry clock or a different hold is a new decision: the session
  window is now the unit the probe promises one trade per.

"""The rule-day is the CME trade date; inactivity, activity windows and calendar limits (ADR-0125).

Hand-computed cases from the rule text:

- A document with two segments (Labor Day 2024-09-03) is ONE rule-day: one ``DayStats``, one
  trading day, one end-of-day, and the daily loss does not reset between its segments. With a
  $1,000 daily loss on a $50,000 day-start reference: a first-segment close at 49,500.00 (-500)
  and a second-segment close at 48,800.00 (-1,200 from the day's start) FAILS at the session
  close; a split rule-day would reset the reference to 49,500.00 (threshold 48,500.00) and
  survive.
- Inactivity: start Wednesday 2024-01-10 with ``max_gap`` 7 (anchor Tuesday 2024-01-09). A first
  trade on trade date 2024-01-17 (gap 8) is refused before the fill; 2024-01-16 (gap 7) survives.
- Activity requirement: days 2, window 3 calendar days, min_pnl 50 on trade dates Jan 8 (+100),
  Jan 9 (+100), Jan 10 (+10), Jan 11 (+10): the window ending Jan 10 holds Jan 8-10 and has 2
  qualifying days (holds); the window ending Jan 11 holds Jan 9-11 and has 1 (closes Jan 11).
- Time limit: start 2024-06-12, ``max_calendar_days`` 3: day 1 is Jun 12, the last tradeable
  trade date is Jun 14, and the phase times out at its close. With 4 days the last tradeable
  date is Jun 15 (Saturday, no session), so the phase times out before any fill of the next
  session, Monday Jun 17.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl
import pytest

from crucible.core.errors import ConfigurationError
from crucible.data.cme_session_table import cme_session_table
from crucible.data.cme_sessions import SessionCalendar
from crucible.data.contracts import ROLL_SCHEMA
from crucible.data.futures_specs import futures_spec
from crucible.execution.futures_sim import CostSchedule, simulate_futures
from crucible.execution.interfaces import AccountMarks
from crucible.experiments.futures_prop import (
    _EvaluationPlan,
    _nth_trade_date,
    _refuse_horizon,
)
from crucible.prop.attempt import simulate_attempt
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.ruleset import Attribution, PropRuleset

NS = 1_000_000_000
MINUTE = 60 * NS
HOUR = 3600 * NS
CHI = ZoneInfo("America/Chicago")
CALENDAR = SessionCalendar(cme_session_table(), "ES")
BALANCE = 50_000_000_000


def _source() -> Attribution:
    return Attribution(
        url="https://example.invalid/synthetic-rules",
        quote="Synthetic rule value invented for a test, not a real firm's rule",
        snapshot_sha256="0" * 64,
        retrieved_at=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
        synthetic=True,
    )


def _ruleset(rules: list[dict[str, object]]) -> PropRuleset:
    source = _source().model_dump(mode="json")
    return PropRuleset.model_validate(
        {
            "schema_version": 2,
            "ruleset_id": "synthetic-trade-date-rule-day",
            "version": 1,
            "firm": "SyntheticFirm A",
            "program": "Synthetic Evaluation",
            "account_size_usd": "50000",
            "as_of": "2024-01-01",
            "effective_from": "2024-01-01",
            "instruments": [{"root": "ES", "contract_weight": "1"}],
            "reset": {"time": "17:00:00", "tz": "America/Chicago"},
            "commissions": {
                "status": "known",
                "components": {
                    name: {
                        "status": "included",
                        "evidence": "official_quote",
                        "text": "SYNTHETIC TEST VALUE",
                    }
                    for name in ("exchange", "clearing", "nfa", "other")
                },
                "per_side_usd": {"ES": "2.00"},
                "platform": None,
                "source": source,
            },
            "phases": [
                {
                    "phase_id": "evaluation",
                    "kind": "evaluation",
                    "starting_balance_usd": "50000",
                    "rules": [
                        {**rule, "source": source, "evidence": "official_quote"} for rule in rules
                    ],
                    "pass_conditions": [],
                    "fees": [],
                }
            ],
        }
    )


def _chicago(day: dt.date, hour: int, minute: int = 0) -> int:
    return int(dt.datetime.combine(day, dt.time(hour, minute), tzinfo=CHI).timestamp()) * NS


def _marks(
    bar: int,
    open_ns: int,
    close_ns: int,
    balance: int,
    *,
    position: int = 0,
    ticks: int = 20_000,
) -> AccountMarks:
    return AccountMarks(
        bar=bar,
        open_time_ns=open_ns,
        close_time_ns=close_ns,
        open_ticks=ticks,
        high_ticks=ticks,
        low_ticks=ticks,
        close_ticks=ticks,
        position=position,
        balance_micro=balance,
        cost_basis_ticks=ticks,
        tick_micro=12_500_000,
    )


def _overlay(
    ruleset: PropRuleset,
    *,
    start_day: dt.date,
    session_close_ns: list[int],
    trade_dates: list[dt.date],
    segments: dict[int, tuple[tuple[int, int], ...]] | None = None,
) -> PropAccountOverlay:
    return PropAccountOverlay(
        ruleset=ruleset,
        phase=ruleset.phases[0],
        root="ES",
        tick_micro=12_500_000,
        session_close_ns=np.asarray(session_close_ns, dtype=np.int64),
        start_day=start_day,
        trade_date_ordinals=[day.toordinal() for day in trade_dates],
        session_segments=segments,
    )


def test_a_two_segment_holiday_session_is_one_rule_day_and_does_not_reset_the_daily_loss() -> None:
    """Labor Day 2024-09-03 has segments Sep 1 17:00-Sep 2 12:00 and Sep 2 17:00-Sep 3 16:00 CT.

    One $1,000 daily loss from a $50,000 day-start reference: first segment closes at 49,500.00
    (-500), second at 48,800.00 (-1,200 from the day's start) -> fail at the session close. A
    split rule-day would reset the reference to 49,500.00 (threshold 48,500.00) and survive.
    """
    tuesday = dt.date(2024, 9, 3)
    session = CALENDAR.session(tuesday)
    assert len(session.segments) == 2
    ruleset = _ruleset(
        [
            {
                "kind": "daily_loss",
                "rule_id": "daily",
                "amount_usd": "1000",
                "reference": "day_start_balance",
                "basis": "equity",
                "evaluated": "eod",
                "comparison": "<=",
                "action": "fail",
                "reset": {"time": "17:00:00", "tz": "America/Chicago"},
            }
        ]
    )
    # b0 first segment open; b1 first segment close (12:00 CT); b2 second segment open (17:00 CT);
    # b3 second segment close (16:00 CT on Sep 3)
    times = [
        (_chicago(dt.date(2024, 9, 1), 17, 0), _chicago(dt.date(2024, 9, 1), 18, 0)),
        (_chicago(dt.date(2024, 9, 2), 11, 59), session.segments[0][1]),
        (session.segments[1][0], _chicago(dt.date(2024, 9, 2), 17, 1)),
        (session.segments[1][1] - MINUTE, session.segments[1][1]),
    ]
    balances = [BALANCE, BALANCE - 500_000_000, BALANCE - 500_000_000, BALANCE - 1_200_000_000]
    overlay = _overlay(
        ruleset,
        start_day=tuesday,
        session_close_ns=[session.close_ns] * 4,
        trade_dates=[tuesday] * 4,
        segments={tuesday.toordinal(): session.segments},
    )
    for bar, (open_ns, close_ns) in enumerate(times):
        marks = _marks(bar, int(open_ns), int(close_ns), balances[bar])
        overlay.begin_bar(bar, marks)
        if bar in (0, 2):
            overlay.fill(bar, marks, 1, 20_000, "signal", int(close_ns))
        overlay.end_bar(bar, marks)
    assert overlay.outcome == "fail"
    assert overlay.breached_rule == "daily"
    assert overlay.trading_days == 1
    assert list(overlay.closed_days) == [2024 * 10_000 + 9 * 100 + 3]
    assert overlay.closed_days[20240903].trades == 2
    assert 20240901 not in overlay.days
    assert 20240902 not in overlay.days


def test_inactivity_gap_is_measured_on_the_trade_date_clock() -> None:
    """Start Wed 2024-01-10, max_gap 7, anchor Tue 2024-01-09.

    Trade date 2024-01-17 is gap 8: the account fails at the first bar of that trade date
    (2024-01-16 17:00 Chicago) before any fill of 2024-01-17 is accepted.
    """
    ruleset = _ruleset(
        [
            {
                "kind": "inactivity",
                "rule_id": "idle",
                "max_gap": 7,
                "unit": "calendar_days",
                "observed": "eod",
                "comparison": ">=",
                "action": "fail",
            }
        ]
    )
    start = dt.date(2024, 1, 10)
    days = [dt.date(2024, 1, 10), dt.date(2024, 1, 16), dt.date(2024, 1, 17)]
    closes: list[int] = []
    trade_dates: list[dt.date] = []
    for day in days:
        session = CALENDAR.session(day)
        # two bars per session: the first bar at the session open, the second at 10:00 Chicago
        closes.extend([session.close_ns, session.close_ns])
        trade_dates.extend([day, day])
    overlay = _overlay(
        ruleset,
        start_day=start,
        session_close_ns=closes,
        trade_dates=trade_dates,
    )
    # Jan 10 (gap 1 from anchor Jan 9) and Jan 16 (gap 7) survive; a fill on Jan 16 is accepted.
    for bar, day in enumerate(days[:2]):
        session = CALENDAR.session(day)
        for k, (open_ns, close_ns) in enumerate(
            [
                (session.segments[0][0], session.segments[0][0] + MINUTE),
                (_chicago(day, 10, 0), _chicago(day, 10, 1)),
            ]
        ):
            index = bar * 2 + k
            marks = _marks(index, open_ns, close_ns, BALANCE)
            overlay.begin_bar(index, marks)
            if day == dt.date(2024, 1, 16) and k == 1:
                overlay.fill(index, marks, 1, 20_000, "signal", int(close_ns))
            overlay.end_bar(index, marks)
    assert overlay.outcome == "running"
    assert overlay.inactivity[0].last_trade_date == dt.date(2024, 1, 16)

    # After the Jan 16 trade the next day (Jan 17, gap 1) is allowed.
    session = CALENDAR.session(dt.date(2024, 1, 17))
    for k, (open_ns, close_ns) in enumerate(
        [
            (session.segments[0][0], session.segments[0][0] + MINUTE),
            (_chicago(dt.date(2024, 1, 17), 10, 0), _chicago(dt.date(2024, 1, 17), 10, 1)),
        ]
    ):
        index = 4 + k
        marks = _marks(index, open_ns, close_ns, BALANCE)
        overlay.begin_bar(index, marks)
        overlay.end_bar(index, marks)
    assert overlay.outcome == "running"
    assert overlay.inactivity[0].last_trade_date == dt.date(2024, 1, 16)


def test_inactivity_after_a_trade_is_tested_before_the_fill_on_the_gap_breach_date() -> None:
    """A trade on 2024-01-10 (gap 1) followed by a trade on 2024-01-18 (gap 8 > 7): the gap is
    measured on the trade date of the first bar (2024-01-17 17:00 Chicago), before any fill of
    2024-01-18, so the account is already failed when the 10:00 fill would occur.
    """
    ruleset = _ruleset(
        [
            {
                "kind": "inactivity",
                "rule_id": "idle",
                "max_gap": 7,
                "unit": "calendar_days",
                "observed": "eod",
                "comparison": ">=",
                "action": "fail",
            }
        ]
    )
    start = dt.date(2024, 1, 10)
    trade_day = dt.date(2024, 1, 18)
    session_10 = CALENDAR.session(start)
    session_18 = CALENDAR.session(trade_day)
    closes = [session_10.close_ns, session_10.close_ns, session_18.close_ns, session_18.close_ns]
    overlay = _overlay(
        ruleset,
        start_day=start,
        session_close_ns=closes,
        trade_dates=[start, start, trade_day, trade_day],
    )
    bar0 = _marks(0, session_10.segments[0][0], session_10.segments[0][0] + MINUTE, BALANCE)
    overlay.begin_bar(0, bar0)
    ten = _marks(0, _chicago(start, 10, 0), _chicago(start, 10, 1), BALANCE)
    overlay.fill(0, ten, 1, 20_000, "signal", int(ten.close_time_ns))
    assert overlay.outcome == "running"
    assert overlay.inactivity[0].last_trade_date == start

    first = _marks(2, session_18.segments[0][0], session_18.segments[0][0] + MINUTE, BALANCE)
    overlay.begin_bar(2, first)
    assert overlay.outcome == "fail"
    # the 10:00 fill on 2024-01-18 is never accepted
    late = _marks(3, _chicago(trade_day, 10, 0), _chicago(trade_day, 10, 1), BALANCE)
    overlay.fill(3, late, 1, 20_000, "signal", int(late.close_time_ns))
    assert overlay.inactivity[0].last_trade_date == start


def test_inactivity_first_trade_on_trade_date_2024_01_17_fails_before_the_fill() -> None:
    """No earlier trade: the anchor is 2024-01-09, so 2024-01-17 is gap 8 and fails at its open."""
    ruleset = _ruleset(
        [
            {
                "kind": "inactivity",
                "rule_id": "idle",
                "max_gap": 7,
                "unit": "calendar_days",
                "observed": "eod",
                "comparison": ">=",
                "action": "fail",
            }
        ]
    )
    start = dt.date(2024, 1, 10)
    day = dt.date(2024, 1, 17)
    session = CALENDAR.session(day)
    overlay = _overlay(
        ruleset,
        start_day=start,
        session_close_ns=[session.close_ns, session.close_ns],
        trade_dates=[day, day],
    )
    first = _marks(0, session.segments[0][0], session.segments[0][0] + MINUTE, BALANCE)
    overlay.begin_bar(0, first)
    ten = _marks(1, _chicago(day, 10, 0), _chicago(day, 10, 1), BALANCE)
    overlay.fill(1, ten, 1, 20_000, "signal", int(ten.close_time_ns))
    assert overlay.outcome == "fail"
    assert overlay.breached_rule == "idle"
    assert overlay.inactivity[0].last_trade_date is None


def _activity_ruleset() -> PropRuleset:
    return _ruleset(
        [
            {
                "kind": "activity_requirement",
                "rule_id": "active",
                "days": 2,
                "window": 3,
                "unit": "calendar_days",
                "qualifies_if": {"min_pnl_usd": "50"},
                "observed": "eod",
                "comparison": ">=",
                "action": "close_account",
            }
        ]
    )


def test_activity_requirement_calendar_window_holds_until_the_next_trade_date() -> None:
    """Trade dates Jan 8 (+100), Jan 9 (+100), Jan 10 (+10), Jan 11 (+10).

    Window ending Jan 10 = [Jan 8, Jan 9, Jan 10] -> 2 qualifying (holds). Window ending Jan 11 =
    [Jan 9, Jan 10, Jan 11] -> 1 (closes on Jan 11).
    """
    days = [dt.date(2024, 1, 8), dt.date(2024, 1, 9), dt.date(2024, 1, 10), dt.date(2024, 1, 11)]
    pnls = [100_000_000, 100_000_000, 10_000_000, 10_000_000]
    balance = BALANCE
    closes: list[int] = []
    trade_dates: list[dt.date] = []
    for day in days:
        open_ns = _chicago(day, 15, 0)
        close_ns = _chicago(day, 15, 1)
        closes.append(close_ns)
        trade_dates.append(day)
    overlay = _overlay(
        _activity_ruleset(),
        start_day=days[0],
        session_close_ns=closes,
        trade_dates=trade_dates,
    )
    for bar, (day, pnl) in enumerate(zip(days, pnls, strict=True)):
        open_ns = _chicago(day, 15, 0)
        close_ns = _chicago(day, 15, 1)
        start_balance = balance
        balance += pnl
        start_marks = _marks(bar, open_ns, open_ns + MINUTE, start_balance)
        close_marks = _marks(bar, open_ns, close_ns, balance)
        overlay.begin_bar(bar, start_marks)
        overlay.end_bar(bar, close_marks)
        if bar < 2:
            assert overlay.outcome == "running"
        else:
            assert overlay.outcome == "fail" if bar == 3 else "running"
    assert overlay.outcome == "fail"
    assert overlay.breached_rule == "active"


def _session_bars(days: list[dt.date]) -> tuple[pl.DataFrame, list[dt.date], list[int]]:
    """Three one-hour-inside bars per day: 09:01, 09:02 and the closing bar at 16:00 Chicago."""
    rows: list[dict[str, object]] = []
    dates: list[dt.date] = []
    closes: list[int] = []
    for day in days:
        session = CALENDAR.session(day)
        stamps = [_chicago(day, 9, 1), _chicago(day, 9, 2), session.close_ns]
        for stamp in stamps:
            rows.append(
                {
                    "event_time": stamp,
                    "open": 5000.0,
                    "high": 5000.0,
                    "low": 5000.0,
                    "close": 5000.0,
                    "contract": "ESH4",
                }
            )
            dates.append(day)
            closes.append(session.close_ns)
    return pl.DataFrame(rows), dates, closes


def _time_limit_ruleset(calendar_days: int) -> PropRuleset:
    return _ruleset(
        [
            {
                "kind": "time_limit",
                "rule_id": "limit",
                "max_calendar_days": calendar_days,
                "unit": "calendar_days",
                "comparison": ">=",
                "action": "timeout",
            }
        ]
    )


def _bars_schema(frame: pl.DataFrame) -> pl.DataFrame:
    return frame.select(["event_time", "open", "high", "low", "close", "contract"])


def _attempt_time_limit(days: list[dt.date], calendar_days: int, targets: list[int]):
    bars, dates, closes = _session_bars(days)
    target_frame = pl.DataFrame(
        {"event_time": bars["event_time"], "target": pl.Series(targets, dtype=pl.Int64)}
    )
    return (
        simulate_attempt(
            bars=bars,
            targets=target_frame,
            rolls=pl.DataFrame(schema=ROLL_SCHEMA),
            spec=futures_spec("ES"),
            costs=CostSchedule(commission=Decimal("2.00")),
            ruleset=_time_limit_ruleset(calendar_days),
            start_trade_date=days[0],
            max_horizon_days=30,
            calendar=CALENDAR,
            execution_mode="manual",
        ),
        bars,
        dates,
        closes,
    )


def test_calendar_time_limit_times_out_at_the_close_of_the_last_tradeable_date() -> None:
    """Start Wed 2024-06-12, C = 3: day 1 Jun 12, day 3 Jun 14, timeout at Jun 14's close."""
    days = [dt.date(2024, 6, 12), dt.date(2024, 6, 13), dt.date(2024, 6, 14), dt.date(2024, 6, 17)]
    result, _bars, _dates, _closes = _attempt_time_limit(days, 3, [0] * (3 * len(days)))
    assert result.outcome == "timeout"
    # the closing bar of the third date is index 8 (0-based, 3 bars per date)
    timeouts = [e.bar for e in result.overlay_events if e.kind == "timeout"]
    assert timeouts == [8]


def test_calendar_time_limit_with_no_session_times_out_before_the_next_session() -> None:
    """Start Wed 2024-06-12, C = 4: day 4 is Sat Jun 15 (no session); the next session is Mon
    Jun 17 and the phase times out before any fill of it, so the terminal bar is Jun 17's FIRST bar.
    """
    days = [dt.date(2024, 6, 12), dt.date(2024, 6, 13), dt.date(2024, 6, 14), dt.date(2024, 6, 17)]
    # a target decided at Jun 14's close would fill at Jun 17's open if the phase stayed open
    targets = [0] * (3 * len(days))
    targets[8] = 1
    result, _bars, _dates, _closes = _attempt_time_limit(days, 4, targets)
    assert result.outcome == "timeout"
    timeouts = [e.bar for e in result.overlay_events if e.kind == "timeout"]
    assert timeouts == [9]  # Jun 17's first bar


def test_the_horizon_check_uses_the_last_tradeable_trade_date_start_plus_c_minus_one() -> None:
    """Start 2024-06-12, C = 3: last tradeable date is Jun 14; H = 3 reaches it, H = 2 does not.

    With C = 4 the last date is Sat Jun 15 (no session), so the expiry is at Jun 17's open and the
    horizon must reach Jun 17 (H = 4), not Jun 14 (H = 3).
    """
    start = dt.date(2024, 6, 12)

    def plan(horizon: int) -> _EvaluationPlan:
        end = _nth_trade_date(CALENDAR, start, horizon)
        return _EvaluationPlan(
            trade_dates=(start,),
            start_dates=(start,),
            horizon_end={start: end},
            calendar_days={start: horizon - 1},
        )

    _refuse_horizon(_time_limit_ruleset(3), plan(3), 3, CALENDAR)
    with pytest.raises(ConfigurationError, match="reached on 2024-06-14"):
        _refuse_horizon(_time_limit_ruleset(3), plan(2), 2, CALENDAR)

    _refuse_horizon(_time_limit_ruleset(4), plan(4), 4, CALENDAR)
    with pytest.raises(ConfigurationError, match="reached on 2024-06-17"):
        _refuse_horizon(_time_limit_ruleset(4), plan(3), 3, CALENDAR)


def test_a_pending_fill_on_the_expired_session_never_happens() -> None:
    """The same C = 4 case through the simulator: the target decided on Jun 14 would fill at
    Jun 17's open, but the phase expires at begin_bar of Jun 17 first, so there is no fill.
    """
    days = [dt.date(2024, 6, 12), dt.date(2024, 6, 13), dt.date(2024, 6, 14), dt.date(2024, 6, 17)]
    bars, dates, closes = _session_bars(days)
    targets = [0] * len(bars)
    targets[8] = 1  # decided at the close of Jun 14 (bar index 8)
    ruleset = _time_limit_ruleset(4)
    overlay = _overlay(
        ruleset,
        start_day=days[0],
        session_close_ns=closes,
        trade_dates=dates,
    )
    target_frame = pl.DataFrame(
        {"event_time": bars["event_time"], "target": pl.Series(targets, dtype=pl.Int64)}
    )
    result = simulate_futures(
        bars=bars,
        targets=target_frame,
        rolls=pl.DataFrame(schema=ROLL_SCHEMA),
        spec=futures_spec("ES"),
        costs=CostSchedule(commission=Decimal("2.00")),
        initial_capital=Decimal("50000"),
        account=overlay,
    )
    assert overlay.outcome == "timeout"
    assert result.fills.height == 0

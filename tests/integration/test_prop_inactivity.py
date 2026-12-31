"""Calendar-day inactivity counts from the day before the phase's own start (ADR-0107).

Hand-computed cases (synthetic weeks; holidays are calendar days, not skipped bars):

- Started Monday 2024-01-08 with ``max_gap 7`` and no trades: the start day itself is an idle day,
  so the anchor is Sunday 2024-01-07; Monday 2024-01-15 is gap 8 and the account fails there.
- Started Monday 2024-01-08 with ``max_gap 30``: the 31st idle calendar day is Wednesday
  2024-02-07 (anchor 2024-01-07 + 31 days), and the account fails there.
- Started Wednesday 2024-01-10 with ``max_gap 7``: anchor Tuesday 2024-01-09; Wednesday
  2024-01-17 is gap 8 and fails.
- Started Thursday 2024-03-28 (before Good Friday) with ``max_gap 4``: anchor Wednesday
  2024-03-27; the next trading bar is Monday 2024-04-01, gap 5, so it fails there.
- Started Wednesday 2024-01-10 with ``max_gap 7``: Tuesday 2024-01-16 is the last allowed first
  trade day (gap 7) and survives; a first trade one day later (2024-01-17, gap 8) fails before it.
"""

from __future__ import annotations

import datetime as dt
import pathlib
from decimal import Decimal

import numpy as np
import polars as pl
import yaml

from crucible.data.cme_session_table import cme_session_table
from crucible.data.cme_sessions import SessionCalendar
from crucible.data.contracts import ROLL_SCHEMA
from crucible.data.futures_specs import futures_spec
from crucible.execution.futures_sim import CostSchedule, ExecutionPolicy
from crucible.execution.interfaces import AccountMarks
from crucible.prop.attempt import _reference_path, simulate_attempt
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.ruleset import Attribution, PropRuleset

NS = 1_000_000_000
MINUTE = 60 * NS
CALENDAR = SessionCalendar(cme_session_table(), "ES")
FIXTURES = pathlib.Path(__file__).resolve().parent.parent / "fixtures" / "prop"
BALANCE = 50_000_000_000


def _source() -> Attribution:
    return Attribution(
        url="https://example.invalid/synthetic-rules",
        quote="Synthetic rule value invented for a test, not a real firm's rule",
        snapshot_sha256="0" * 64,
        retrieved_at=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
        synthetic=True,
    )


def _inactivity_rule(rule_id: str, max_gap: int, unit: str = "calendar_days") -> dict[str, object]:
    return {
        "kind": "inactivity",
        "rule_id": rule_id,
        "max_gap": max_gap,
        "unit": unit,
        "observed": "eod",
        "comparison": ">=",
        "action": "fail",
        "source": _source().model_dump(mode="json"),
        "evidence": "official_quote",
    }


def _ruleset(max_gap: int, *, unit: str = "calendar_days") -> PropRuleset:
    source = _source().model_dump(mode="json")
    return PropRuleset.model_validate(
        {
            "schema_version": 2,
            "ruleset_id": "synthetic-inactivity",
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
                    "rules": [_inactivity_rule("idle", max_gap, unit)],
                    "pass_conditions": [],
                    "fees": [],
                }
            ],
        }
    )


def _overlay(ruleset: PropRuleset, start_day: dt.date) -> PropAccountOverlay:
    return PropAccountOverlay(
        ruleset=ruleset,
        phase=ruleset.phases[0],
        root="ES",
        tick_micro=12_500_000,
        session_close_ns=np.zeros(40, dtype=np.int64),
        start_day=start_day,
    )


def _marks(bar: int, day: dt.date) -> AccountMarks:
    open_ns = int(dt.datetime.combine(day, dt.time(15, 1), tzinfo=dt.UTC).timestamp()) * NS
    return AccountMarks(
        bar=bar,
        open_time_ns=open_ns,
        close_time_ns=open_ns + MINUTE,
        open_ticks=20_000,
        high_ticks=20_000,
        low_ticks=20_000,
        close_ticks=20_000,
        position=0,
        balance_micro=BALANCE,
        cost_basis_ticks=0,
        tick_micro=12_500_000,
    )


def _weekdays(start: dt.date, end: dt.date, *, skip: set[dt.date] | None = None) -> list[dt.date]:
    days: list[dt.date] = []
    day = start
    while day <= end:
        if day.weekday() < 5 and (skip is None or day not in skip):
            days.append(day)
        day += dt.timedelta(days=1)
    return days


def _drive(
    overlay: PropAccountOverlay,
    days: list[dt.date],
    *,
    trade_on: dt.date | None = None,
) -> dt.date | None:
    """Drive one bar per day; return the date of a failure, or None."""
    for bar, day in enumerate(days):
        sheet = _marks(bar, day)
        action = overlay.begin_bar(bar, sheet)
        if overlay.closed:
            return day
        if trade_on is not None and day == trade_on:
            overlay.fill(bar, sheet, 1, 20_000, "signal", int(sheet.open_time_ns))
        ignore = overlay.end_bar(bar, sheet)
        assert action is None
        assert ignore is None
        if overlay.closed:
            return day
    return None


def test_max_gap_7_with_no_trade_fails_on_the_next_monday_after_a_monday_start() -> None:
    overlay = _overlay(_ruleset(7), dt.date(2024, 1, 8))
    days = _weekdays(dt.date(2024, 1, 8), dt.date(2024, 1, 17))
    failed_on = _drive(overlay, days)
    assert failed_on == dt.date(2024, 1, 15)  # gap 8 from the 2024-01-07 anchor
    assert overlay.outcome == "fail"
    assert overlay.breached_rule == "idle"


def test_max_gap_30_with_no_trade_fails_on_the_31st_idle_calendar_day() -> None:
    overlay = _overlay(_ruleset(30), dt.date(2024, 1, 8))
    days = _weekdays(dt.date(2024, 1, 8), dt.date(2024, 2, 20))
    failed_on = _drive(overlay, days)
    assert failed_on == dt.date(2024, 2, 7)  # 2024-01-07 anchor + 31 calendar days
    assert overlay.outcome == "fail"
    assert overlay.breached_rule == "idle"


def test_a_wednesday_start_fails_on_the_wednesday_eight_days_later() -> None:
    overlay = _overlay(_ruleset(7), dt.date(2024, 1, 10))
    days = _weekdays(dt.date(2024, 1, 10), dt.date(2024, 1, 23))
    failed_on = _drive(overlay, days)
    assert failed_on == dt.date(2024, 1, 17)  # anchor 2024-01-09, gap 8
    assert overlay.outcome == "fail"


def test_a_start_before_good_friday_counts_the_holiday_days() -> None:
    # Good Friday 2024-03-29 and the weekend have no bars; Thursday 2024-03-28 starts the phase
    # with anchor Wednesday 2024-03-27, so Monday 2024-04-01 is gap 5 > max_gap 4.
    overlay = _overlay(_ruleset(4), dt.date(2024, 3, 28))
    days = [dt.date(2024, 3, 28), dt.date(2024, 4, 1)]
    assert CALENDAR.is_trade_date(dt.date(2024, 3, 29)) is False
    failed_on = _drive(overlay, days)
    assert failed_on == dt.date(2024, 4, 1)
    assert overlay.outcome == "fail"
    assert overlay.breached_rule == "idle"


def test_first_trade_on_the_last_allowed_day_survives_and_one_day_later_fails() -> None:
    days = _weekdays(dt.date(2024, 1, 10), dt.date(2024, 1, 23))
    last_allowed = _overlay(_ruleset(7), dt.date(2024, 1, 10))
    assert _drive(last_allowed, days, trade_on=dt.date(2024, 1, 16)) is None
    assert last_allowed.outcome == "running"
    assert last_allowed.inactivity[0].last_trade_date == dt.date(2024, 1, 16)

    one_day_later = _overlay(_ruleset(7), dt.date(2024, 1, 10))
    failed_on = _drive(one_day_later, days, trade_on=dt.date(2024, 1, 17))
    assert failed_on == dt.date(2024, 1, 17)
    assert one_day_later.outcome == "fail"
    assert one_day_later.breached_rule == "idle"
    assert one_day_later.inactivity[0].last_trade_date is None


def test_every_start_weekday_fails_by_the_monday_after_a_complete_idle_week() -> None:
    for offset in range(7):
        start = dt.date(2024, 1, 8) + dt.timedelta(days=offset)
        if start.weekday() == 0:
            week_start = start
        else:
            week_start = start + dt.timedelta(days=7 - start.weekday())
        next_monday = week_start + dt.timedelta(days=7)
        days = _weekdays(start, next_monday)
        overlay = _overlay(_ruleset(7), start)
        failed_on = _drive(overlay, days)
        assert failed_on is not None, start
        assert failed_on <= next_monday, (start, failed_on, next_monday)
        assert overlay.outcome == "fail"
        assert overlay.breached_rule == "idle"
    # Monday start: the failure is exactly on the next Monday's rule-day (gap 8 from Sunday).
    monday = dt.date(2024, 1, 8)
    overlay = _overlay(_ruleset(7), monday)
    assert _drive(overlay, _weekdays(monday, monday + dt.timedelta(days=7))) == (
        monday + dt.timedelta(days=7)
    )


def test_snapshot_restore_preserves_the_phase_start_anchor_and_the_last_trade_date() -> None:
    start = dt.date(2024, 1, 10)
    days = _weekdays(start, dt.date(2024, 1, 23))
    original = _overlay(_ruleset(7), start)
    clone = _overlay(_ruleset(7), start)
    # No trade yet: the snapshot at 2024-01-10 must preserve the 2024-01-09 start anchor.
    assert _drive(original, days[:1]) is None
    state = original.snapshot()
    clone.restore(state)
    assert clone.snapshot() == state
    assert _drive(original, days[1:]) == dt.date(2024, 1, 17)
    assert _drive(clone, days[1:]) == dt.date(2024, 1, 17)
    assert original.snapshot() == clone.snapshot()

    # A trade on the first day sets last_trade_date; restoring it keeps the later failure at
    # 2024-01-18 (gap 8 from 2024-01-10), not earlier.
    traded = _overlay(_ruleset(7), start)
    restored = _overlay(_ruleset(7), start)
    assert _drive(traded, days[:1], trade_on=start) is None
    state = traded.snapshot()
    restored.restore(state)
    assert restored.snapshot() == state
    assert _drive(traded, days[1:]) == dt.date(2024, 1, 18)
    assert _drive(restored, days[1:]) == dt.date(2024, 1, 18)
    assert traded.snapshot() == restored.snapshot()


def test_trading_days_counting_is_unchanged() -> None:
    start = dt.date(2024, 1, 8)
    days = _weekdays(start, dt.date(2024, 1, 30))
    overlay = _overlay(_ruleset(5, unit="trading_days"), start)
    failed_on = _drive(overlay, days)
    assert failed_on == days[5]  # 6th trading-day bar: gap 6 > max_gap 5
    assert overlay.outcome == "fail"


def _two_phase_ruleset(max_gap: int) -> PropRuleset:
    raw = yaml.safe_load((FIXTURES / "synthetic_e_two_phases.yaml").read_text(encoding="utf-8"))
    raw["phases"][0]["pass_conditions"][0]["amount_usd"] = "0"
    raw["phases"][1]["rules"] = [_inactivity_rule("funded_idle", max_gap)]
    return PropRuleset.model_validate(raw)


def _session_bars(days: list[dt.date]) -> tuple[pl.DataFrame, pl.DataFrame]:
    rows: list[dict[str, object]] = []
    for day in days:
        ends = CALENDAR.session(day).bar_ends(60)
        # One bar at the session close (the trade date's daytime bar and the EOD marker).
        rows.append(
            {
                "event_time": ends[-1],
                "open": 5000.0,
                "high": 5000.0,
                "low": 5000.0,
                "close": 5000.0,
                "contract": "ESH4",
            }
        )
    bars = pl.DataFrame(rows)
    targets = pl.DataFrame(
        {"event_time": bars["event_time"], "target": pl.Series([0] * bars.height, dtype=pl.Int64)}
    )
    return bars, targets


def test_the_funded_phase_counts_from_its_own_start_after_a_pass() -> None:
    # Evaluation passes at the 2024-06-03 close; the funded phase starts 2024-06-04. Its anchor
    # is 2024-06-03, so the first session on/after 2024-06-11 (gap 8) fails there; measuring from
    # the evaluation start (anchor 2024-06-02) would fail a day earlier, on 2024-06-10.
    ruleset = _two_phase_ruleset(7)
    days = [dt.date(2024, 6, 3) + dt.timedelta(days=offset) for offset in range(10)]
    trading_days = [day for day in days if CALENDAR.is_trade_date(day)]
    bars, targets = _session_bars(trading_days)
    result = simulate_attempt(
        bars=bars,
        targets=targets,
        rolls=pl.DataFrame(schema=ROLL_SCHEMA),
        spec=futures_spec("ES"),
        costs=CostSchedule(commission=Decimal("2.00")),
        ruleset=ruleset,
        start_trade_date=dt.date(2024, 6, 3),
        max_horizon_days=12,
        calendar=CALENDAR,
        execution_mode="manual",
    )
    assert [(p.phase_id, p.outcome) for p in result.phase_outcomes] == [
        ("evaluation", "pass"),
        ("funded", "fail"),
    ]
    assert result.breached_rule == "funded_idle"
    failed_on = dt.datetime.fromtimestamp(
        result.breach_time_ns / 1_000_000_000 if result.breach_time_ns is not None else 0, dt.UTC
    ).date()
    assert failed_on == dt.date(2024, 6, 11)


def test_fast_and_reference_paths_agree_when_inactivity_fails_after_an_idle_start() -> None:
    ruleset = _ruleset(7)
    days = [
        dt.date(2024, 6, 3) + dt.timedelta(days=offset)
        for offset in range(10)
        if CALENDAR.is_trade_date(dt.date(2024, 6, 3) + dt.timedelta(days=offset))
    ]
    bars, targets = _session_bars(days)
    common: dict[str, object] = {
        "bars": bars,
        "targets": targets,
        "rolls": pl.DataFrame(schema=ROLL_SCHEMA),
        "spec": futures_spec("ES"),
        "costs": CostSchedule(commission=Decimal("2.00")),
        "ruleset": ruleset,
        "start_trade_date": dt.date(2024, 6, 3),
        "max_horizon_days": 12,
        "calendar": CALENDAR,
        "execution_mode": "manual",
        "policy": ExecutionPolicy(bar_seconds=3600),
    }
    fast = simulate_attempt(**common)  # type: ignore[arg-type]
    with _reference_path():
        reference = simulate_attempt(**common)  # type: ignore[arg-type]
    assert fast == reference
    assert fast.outcome == "fail"
    assert fast.breached_rule == "idle"
    assert fast.breach_time_ns is not None
    failed_on = dt.datetime.fromtimestamp(fast.breach_time_ns / 1_000_000_000, dt.UTC).date()
    assert failed_on == dt.date(2024, 6, 10)

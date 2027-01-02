"""Property tests over shipped rulesets and random synthetic paths.

Four identities the engine must hold on every run:

1. ``net_cash_usd == payouts_usd - fees.total_usd`` (and ``payouts_usd`` is the sum of the net
   payout records) on random synthetic paths for shipped rulesets.
2. No payout decision exceeds the balance the account allows: ``gross <= balance - (base + buffer)``
   and ``gross <= balance`` for every shipped payout rule.
3. A refused order never changes the position: ``action: reject`` refuses an increase or a flip,
   while a reduction or a close is always allowed.
4. A two-segment holiday session is ONE rule-day: one ``DayStats``, one trading day, and its trades
   in both segments are counted in that one day.

Hypothesis is derandomized and the examples stay small.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

import polars as pl
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from crucible.data.cme_session_table import cme_session_table
from crucible.data.cme_sessions import SessionCalendar
from crucible.data.contracts import ROLL_SCHEMA
from crucible.data.futures_specs import futures_spec
from crucible.execution.futures_sim import CostSchedule
from crucible.execution.interfaces import AccountMarks
from crucible.prop import rules as rl
from crucible.prop.attempt import simulate_attempt
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.ruleset import PropRuleset, load_ruleset

CALENDAR = SessionCalendar(cme_session_table(), "ES")
ES = futures_spec("ES")
TICK_MICRO = 12_500_000
ROOT = Path(__file__).resolve().parents[2]
NS = 1_000_000_000
MIN = 60 * NS
DAYS = (dt.date(2024, 6, 12), dt.date(2024, 6, 13))
SETTINGS = settings(
    max_examples=12,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)


def _chicago(day: dt.date, hour: int, minute: int) -> int:
    from zoneinfo import ZoneInfo

    return (
        int(
            dt.datetime.combine(
                day, dt.time(hour, minute), tzinfo=ZoneInfo("America/Chicago")
            ).timestamp()
        )
        * NS
    )


def _bars_path(days: Sequence[dt.date]) -> tuple[list[int], list[str]]:
    stamps: list[int] = []
    labels: list[str] = []
    for day in days:
        session = CALENDAR.session(day)
        for stamp in (_chicago(day, 9, 1), _chicago(day, 9, 2), session.close_ns):
            stamps.append(stamp)
            labels.append("ESM4")
    return stamps, labels


@pytest.fixture(scope="module")
def shipped_rulesets() -> tuple[PropRuleset, ...]:
    paths = sorted(
        path
        for path in (ROOT / "rulesets" / "prop").rglob("*.yaml")
        if ".verification" not in path.name and "cost_assumptions" not in path.parts
    )
    return tuple(load_ruleset(path) for path in paths)


@pytest.fixture(scope="module")
def attempt_rulesets(shipped_rulesets: tuple[PropRuleset, ...]) -> tuple[PropRuleset, ...]:
    """Shipped rulesets that can be attempted on an ES synthetic path without a run profile."""
    return tuple(
        ruleset
        for ruleset in shipped_rulesets
        if any(instrument.root == "ES" for instrument in ruleset.instruments)
        and ruleset.commissions.per_side("ES") is not None
        and not ruleset.commissions.excluded_components
    )


@pytest.fixture(scope="module")
def payout_rules() -> tuple[tuple[object, int], ...]:
    out: list[tuple[object, int]] = []
    paths = sorted(
        path
        for path in (ROOT / "rulesets" / "prop").rglob("*.yaml")
        if ".verification" not in path.name and "cost_assumptions" not in path.parts
    )
    for path in paths:
        ruleset = load_ruleset(path)
        for phase in ruleset.phases:
            start = int(phase.starting_balance_usd * 1_000_000)
            for rule in (*phase.rules, *phase.pass_conditions):
                if rule.kind == "payout":
                    out.append((rule, start))
    return tuple(out)


@pytest.fixture(scope="module")
def reject_rulesets(shipped_rulesets: tuple[PropRuleset, ...]) -> tuple[PropRuleset, ...]:
    out: list[PropRuleset] = []
    for ruleset in shipped_rulesets:
        if not any(instrument.root == "ES" for instrument in ruleset.instruments):
            continue
        for phase in ruleset.phases:
            if any(
                rule.kind in ("max_contracts", "scaling_plan") and rule.action == "reject"
                for rule in phase.rules
            ):
                out.append(ruleset)
                break
    return tuple(out)


@st.composite
def _random_path(draw: st.DrawFn) -> tuple[pl.DataFrame, pl.DataFrame]:
    stamps, labels = _bars_path(DAYS)
    prices = [draw(st.integers(min_value=4_600 * 4, max_value=5_000 * 4)) / 4 for _ in stamps]
    targets = [draw(st.integers(min_value=-2, max_value=2)) for _ in stamps]
    bars = pl.DataFrame(
        {
            "event_time": stamps,
            "open": prices,
            "high": prices,
            "low": prices,
            "close": prices,
            "contract": labels,
        }
    )
    target_frame = pl.DataFrame(
        {"event_time": stamps, "target": pl.Series(targets, dtype=pl.Int64)}
    )
    return bars, target_frame


@SETTINGS
@given(data=st.data())
def test_net_cash_is_payouts_minus_fees_on_shipped_rulesets(
    attempt_rulesets: tuple[PropRuleset, ...],
    data: st.DataObject,
) -> None:
    ruleset = data.draw(st.sampled_from(attempt_rulesets))
    bars, targets = data.draw(_random_path())
    result = simulate_attempt(
        bars=bars,
        targets=targets,
        rolls=pl.DataFrame(schema=ROLL_SCHEMA),
        spec=ES,
        costs=CostSchedule(commission=Decimal("2.00")),
        ruleset=ruleset,
        start_trade_date=DAYS[0],
        max_horizon_days=10,
        calendar=CALENDAR,
        execution_mode="manual",
    )
    assert result.payouts_usd == sum((record.net_usd for record in result.payouts), Decimal(0))
    assert result.net_cash_usd == result.payouts_usd - result.fees.total_usd


@SETTINGS
@given(
    choice=st.data(),
    balance=st.integers(min_value=0, max_value=100_000 * 1_000_000),
)
def test_no_payout_is_larger_than_the_balance_allows(
    payout_rules: tuple[tuple[object, int], ...],
    choice: st.DataObject,
    balance: int,
) -> None:
    if not payout_rules:
        pytest.skip("no shipped payout rules")
    rule, start = choice.draw(st.sampled_from(payout_rules))
    evaluator = rl.Payout(rule, start, Decimal(1))  # type: ignore[arg-type]
    day = rl.DayStats(balance)
    day.trades = 1
    day.close_balance = balance + 10_000_000_000
    marks = AccountMarks(
        bar=0,
        open_time_ns=0,
        close_time_ns=0,
        open_ticks=20_000,
        high_ticks=20_000,
        low_ticks=20_000,
        close_ticks=20_000,
        position=0,
        balance_micro=balance,
        cost_basis_ticks=0,
        tick_micro=TICK_MICRO,
    )
    decision = evaluator.decision(
        marks,
        {20240108: day},
        trading_days=1000,
        calendar_days=1000,
        consistency_holds=True,
    )
    if decision is None:
        return
    buffer = rl.micro(evaluator.rule.buffer_usd, "buffer_usd")
    withdrawable = balance - (evaluator.base + buffer)
    assert 0 < decision.gross <= max(0, withdrawable)
    assert decision.gross <= balance
    assert 0 <= decision.net <= decision.gross


@SETTINGS
@given(
    rule_index=st.integers(min_value=0, max_value=10_000),
    position=st.integers(min_value=-10, max_value=10),
    requested=st.integers(min_value=-12, max_value=12),
)
def test_a_refused_order_never_changes_the_position(
    reject_rulesets: tuple[PropRuleset, ...],
    rule_index: int,
    position: int,
    requested: int,
) -> None:
    if not reject_rulesets:
        pytest.skip("no shipped reject-limited ruleset")
    ruleset = reject_rulesets[rule_index % len(reject_rulesets)]
    phase = next(
        phase
        for phase in ruleset.phases
        if any(
            rule.kind in ("max_contracts", "scaling_plan") and rule.action == "reject"
            for rule in phase.rules
        )
    )
    overlay = PropAccountOverlay(
        ruleset=ruleset,
        phase=phase,
        root="ES",
        tick_micro=TICK_MICRO,
        session_close_ns=[0],
        start_day=dt.date(2024, 1, 8),
        payout_policy="none",
    )
    assert overlay._on_excess() == "reject"
    marks = AccountMarks(
        bar=0,
        open_time_ns=0,
        close_time_ns=0,
        open_ticks=20_000,
        high_ticks=20_000,
        low_ticks=20_000,
        close_ticks=20_000,
        position=position,
        balance_micro=50_000_000_000,
        cost_basis_ticks=position * 20_000,
        tick_micro=TICK_MICRO,
    )
    allowed = overlay.admit(0, marks, requested)
    reduction = abs(requested) <= abs(position) and requested * position >= 0
    if reduction:
        assert allowed == requested
        return
    limit = overlay._contract_limit()
    assert limit is not None
    if abs(Decimal(requested)) * overlay.weight > limit:
        assert allowed == position


@SETTINGS
@given(
    holiday_index=st.integers(min_value=0, max_value=10),
    trade_split=st.tuples(st.integers(0, 5), st.integers(0, 5)),
)
def test_a_two_segment_holiday_session_is_one_rule_day(
    shipped_rulesets: tuple[PropRuleset, ...],
    holiday_index: int,
    trade_split: tuple[int, int],
) -> None:
    holidays = [
        day
        for day in (dt.date(2024, 9, 3), dt.date(2024, 11, 29), dt.date(2025, 9, 2))
        if len(CALENDAR.session(day).segments) == 2
    ]
    holiday = holidays[holiday_index % len(holidays)]
    session = CALENDAR.session(holiday)
    ruleset = next(r for r in shipped_rulesets if r.ruleset_id == "apex-eod-100k-5pack")
    phase = ruleset.phases[0]
    start = rl.micro(phase.starting_balance_usd, "starting_balance")
    overlay = PropAccountOverlay(
        ruleset=ruleset,
        phase=phase,
        root="ES",
        tick_micro=TICK_MICRO,
        session_close_ns=[session.close_ns, session.close_ns],
        start_day=holiday,
        payout_policy="none",
        trade_date_ordinals=[holiday.toordinal(), holiday.toordinal()],
        session_segments={holiday.toordinal(): session.segments},
    )

    def marks(bar: int, open_ns: int, close_ns: int) -> AccountMarks:
        return AccountMarks(
            bar=bar,
            open_time_ns=open_ns,
            close_time_ns=close_ns,
            open_ticks=20_000,
            high_ticks=20_000,
            low_ticks=20_000,
            close_ticks=20_000,
            position=0,
            balance_micro=start,
            cost_basis_ticks=0,
            tick_micro=TICK_MICRO,
        )

    first = marks(0, session.segments[0][0], session.segments[0][1])
    assert overlay.begin_bar(0, first) is None
    for _ in range(trade_split[0]):
        overlay.fill(0, first, 1, 20_000, "signal", int(first.close_time_ns))
    overlay.end_bar(0, first)
    second = marks(1, session.segments[1][0], session.segments[1][1])
    if not overlay.closed:
        assert overlay.begin_bar(1, second) is None
        for _ in range(trade_split[1]):
            overlay.fill(1, second, 1, 20_000, "signal", int(second.close_time_ns))
        overlay.end_bar(1, second)
    assert overlay.trading_days == 1
    assert set(overlay.days) == {holiday.year * 10_000 + holiday.month * 100 + holiday.day}
    assert sum(stats.trades for stats in overlay.days.values()) == sum(trade_split)

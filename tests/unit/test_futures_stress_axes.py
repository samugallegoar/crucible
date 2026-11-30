"""The two C7c execution axes at the simulator level: adverse slippage and signal delay (ADR-0110).

``extra_slippage_ticks`` moves every market fill against the trader AFTER the fill model and clips
the moved price to the bar's ``[low, high]``, counting the clips (AGENTS.md §9: a fill never leaves
its bar). ``signal_delay_bars`` makes a decided target wait that many extra bars and then fill at
the LATER bar's open, never at the bar it would have filled in without the delay. Both default to 0,
so the simulation without them is the one ADR-0090 describes.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import polars as pl
import pytest

from crucible.core.errors import ConfigurationError
from crucible.data.contracts import ROLL_SCHEMA
from crucible.data.futures_specs import futures_spec
from crucible.execution.futures_sim import CostSchedule, ExecutionPolicy, simulate_futures

ES = futures_spec("ES")
COSTS = CostSchedule(commission=Decimal("2.00"), spread_ticks=Decimal(0), slippage_ticks=Decimal(1))
_NS = 1_000_000_000
_MIN = 60 * _NS
_T0 = int(dt.datetime(2024, 1, 8, 15, 1, tzinfo=dt.UTC).timestamp()) * _NS

FLAT_ENTRY = [
    (5000.00, 5000.00, 5000.00, 5000.00),  # bar 0: the decision bar (no room above the open)
    (5000.00, 5000.00, 4990.00, 4995.00),  # bar 1: +2 ticks would leave the bar -> clipped
    (5001.00, 5002.00, 5000.00, 5001.00),  # bar 2
    (5002.00, 5003.00, 5001.00, 5002.00),  # bar 3
]
ROOMY_ENTRY = [
    (5000.00, 5000.00, 5000.00, 5000.00),
    (5000.00, 5010.00, 4990.00, 5005.00),  # bar 1: +2 ticks (5000.50) stays inside
    (5001.00, 5002.00, 5000.00, 5001.00),
    (5002.00, 5003.00, 5001.00, 5002.00),
]
TARGETS = [1, 1, 1, 1]


def _frames(rows: list[tuple[float, float, float, float]]) -> tuple[pl.DataFrame, pl.DataFrame]:
    bars = pl.DataFrame(
        {
            "event_time": [_T0 + i * _MIN for i in range(len(rows))],
            "open": [row[0] for row in rows],
            "high": [row[1] for row in rows],
            "low": [row[2] for row in rows],
            "close": [row[3] for row in rows],
            "contract": ["ESH4"] * len(rows),
        }
    )
    targets = pl.DataFrame(
        {"event_time": bars["event_time"], "target": pl.Series(TARGETS, dtype=pl.Int64)}
    )
    return bars, targets


def _simulate(
    rows: list[tuple[float, float, float, float]],
    *,
    extra_slippage_ticks: int = 0,
    signal_delay_bars: int = 0,
    policy: ExecutionPolicy | None = None,
):
    bars, targets = _frames(rows)
    return simulate_futures(
        bars=bars,
        targets=targets,
        rolls=pl.DataFrame(schema=ROLL_SCHEMA),
        spec=ES,
        costs=COSTS,
        initial_capital=Decimal("50000"),
        policy=policy,
        extra_slippage_ticks=extra_slippage_ticks,
        signal_delay_bars=signal_delay_bars,
    )


def test_without_the_stress_axes_nothing_changes():
    """The defaults are inert: one fill, at the next bar's open, with no clip recorded."""
    result = _simulate(ROOMY_ENTRY)
    assert result.fills.height == 1
    assert result.fills["price"].to_list() == [5000.0]
    assert result.extra_slippage_clipped == 0


def test_adverse_slippage_moves_the_fill_against_the_trader_and_stays_inside_the_bar():
    """+2 ticks on a long entry: the fill is 5000.50 and the bar's low/high still contain it."""
    result = _simulate(ROOMY_ENTRY, extra_slippage_ticks=2)
    assert result.fills["price"].to_list() == [5000.5]
    assert result.extra_slippage_clipped == 0
    _open, high, low, _close = ROOMY_ENTRY[1]
    assert low <= result.fills["price"].to_list()[0] <= high


def test_a_slip_that_would_leave_the_bar_is_clipped_to_the_extreme_and_counted():
    """A flat-top bar has no room for +2 ticks: the fill stays at the high, the clip is counted."""
    result = _simulate(FLAT_ENTRY, extra_slippage_ticks=2)
    assert result.fills["price"].to_list() == [5000.0]  # clipped back to the open == high
    assert result.extra_slippage_clipped == 1
    _open, high, _low, _close = FLAT_ENTRY[1]
    assert result.fills["price"].to_list()[0] == pytest.approx(high)


def test_the_delay_fills_at_the_later_bars_open_not_at_the_one_it_would_have_used():
    """No delay: 5000.00 (bar 1's open). One bar of delay: 5001.00 (bar 2's open)."""
    prompt = _simulate(ROOMY_ENTRY)
    delayed = _simulate(ROOMY_ENTRY, signal_delay_bars=1)
    assert prompt.fills["price"].to_list() == [5000.0]  # bar 1's open
    assert delayed.fills["price"].to_list() == [5001.0]  # bar 2's open
    # the fill's event_time is the bar it landed in (bar 2's close)
    assert delayed.fills["event_time"].to_list()[0] == _T0 + 2 * _MIN


def test_a_delay_is_not_re_armed_by_every_bar_the_order_waits():
    """A constant signal places ONE delayed order: it fills once, not never (the starvation bug)."""
    delayed = _simulate(ROOMY_ENTRY, signal_delay_bars=1)
    assert delayed.fills.height == 1
    assert delayed.fills["kind"].to_list() == ["signal"]


def test_a_negative_or_impossible_axis_is_refused_by_name():
    with pytest.raises(ConfigurationError, match="extra_slippage_ticks must be >= 0"):
        _simulate(ROOMY_ENTRY, extra_slippage_ticks=-1)
    with pytest.raises(ConfigurationError, match="signal_delay_bars must be >= 0"):
        _simulate(ROOMY_ENTRY, signal_delay_bars=-1)
    with pytest.raises(ConfigurationError, match="needs fill = 'next_eligible_bar_open'"):
        _simulate(
            ROOMY_ENTRY,
            signal_delay_bars=1,
            policy=ExecutionPolicy(fill="signal_bar_close"),
        )

"""The null probe: a seeded coin flip with no edge, and the 1R bracket its run cell carries.

What is pinned here (AGENTS.md §7: unit + property tests for behaviour):

- the direction is a pure function of ``(seed, trade date)``: identical under repetition, unchanged
  by the window start, and roughly half long over many dates (a binomial bound, ``derandomize`` in
  CI);
- the bracket ticks are the hand-computed ones for 25K/50K/150K at 0.25/0.5/1 %, and a bracket
  below one tick is refused by name;
- exactly one entry per eligible session, none on a session that lacks the entry bar, and the
  shipped ``examples/futures/null_probe.yaml`` is the cell ``null_probe_config`` writes.
"""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from crucible.core.errors import ConfigurationError
from crucible.experiments.futures_config import load_futures_config, parse_futures_config
from examples.null_probe.futures_signal import (
    bracket_ticks,
    direction_for,
    null_probe_config,
    null_probe_signal,
    probe_entries,
)

NY = ZoneInfo("America/New_York")
NS = 1_000_000_000
DAY = 86_400 * NS
EXAMPLE = Path("examples/futures/null_probe.yaml")


def ny_stamp(day: dt.date, hour: int, minute: int) -> int:
    """UTC ns of an ``America/New_York`` wall clock (the probe's own clock zone)."""
    local = dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=NY)
    return int(local.astimezone(dt.UTC).timestamp()) * NS


def frame(days: list[dt.date], clocks: list[tuple[int, int]]) -> pl.DataFrame:
    """A one-contract bar frame: every listed clock on every listed date, prices irrelevant."""
    stamps = [ny_stamp(day, hour, minute) for day in days for hour, minute in clocks]
    return pl.DataFrame(
        {
            "symbol": ["ES"] * len(stamps),
            "event_time": stamps,
            "open": [5000.0] * len(stamps),
            "high": [5000.0] * len(stamps),
            "low": [5000.0] * len(stamps),
            "close": [5000.0] * len(stamps),
            "contract": ["ESH2024"] * len(stamps),
        }
    )


def scores(bars: pl.DataFrame, **params: object) -> dict[int, int]:
    result = null_probe_signal(bars.lazy(), params).collect()
    return dict(zip(result["ts"].to_list(), result["score"].to_list(), strict=True))


# ------------------------------------------------------------------ the direction


def test_the_direction_repeats_for_the_same_seed_and_date() -> None:
    day = dt.date(2024, 3, 5)
    assert {direction_for(7, day) for _ in range(5)} == {direction_for(7, day)}
    assert direction_for(7, day) in (-1, 1)


def test_a_different_seed_draws_a_different_sequence() -> None:
    days = [dt.date(2024, 1, 1) + dt.timedelta(days=index) for index in range(40)]
    one = [direction_for(1, day) for day in days]
    two = [direction_for(2, day) for day in days]
    assert one != two


def test_a_different_window_start_keeps_the_direction_of_a_shared_date() -> None:
    """The draw depends on the date, not on how many bars the run read before it."""
    shared = [dt.date(2024, 3, 5), dt.date(2024, 3, 6), dt.date(2024, 3, 7)]
    clocks = [(9, 58), (9, 59), (10, 0), (10, 1), (16, 0)]
    early = scores(frame([dt.date(2024, 1, 2), *shared], clocks), seed=3)
    late = scores(frame(shared, clocks), seed=3)
    for day in shared:
        entry = ny_stamp(day, 10, 0)
        assert early[entry] == late[entry] == direction_for(3, day)


@given(seed=st.integers(min_value=0, max_value=2**32 - 1))
@settings(max_examples=25)
def test_about_half_of_many_dates_are_long(seed: int) -> None:
    """A property with a binomial bound: the split sits inside four standard deviations.

    The exact two-sided binomial tail of the count is checked too, so a failure names how unlikely
    the run of draws actually is. ``conftest`` derandomizes under CI.
    """
    n = 400
    start = dt.date(2015, 1, 1)
    dates = [start + dt.timedelta(days=index) for index in range(n)]
    longs = sum(1 for day in dates if direction_for(seed, day) > 0)
    deviation = abs(longs - n / 2)
    tail = sum(math.comb(n, index) for index in range(max(longs, n - longs), n + 1)) / 2**n
    p_value = min(1.0, 2 * tail)
    assert deviation <= 4 * math.sqrt(n) / 2, f"{longs}/{n} long, p={p_value:.3g}"
    assert p_value >= 1e-6, f"{longs}/{n} long is a {p_value:.3g} binomial tail"


def test_a_bad_seed_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="seed"):
        direction_for(-1, dt.date(2024, 3, 5))
    with pytest.raises(ConfigurationError, match="seed"):
        direction_for(True, dt.date(2024, 3, 5))  # type: ignore[arg-type]


# ------------------------------------------------------------------ the bracket


@pytest.mark.parametrize(
    ("size", "fraction", "ticks"),
    [
        ("25000", "0.0025", 5),
        ("25000", "0.005", 10),
        ("25000", "0.01", 20),
        ("50000", "0.0025", 10),
        ("50000", "0.005", 20),
        ("50000", "0.01", 40),
        ("150000", "0.0025", 30),
        ("150000", "0.005", 60),
        ("150000", "0.01", 120),
    ],
)
def test_bracket_ticks_match_the_hand_computation(size: str, fraction: str, ticks: int) -> None:
    """ES pays 12.50 USD per tick, so 1R = size x fraction / 12.50, hand-computed here."""
    assert Decimal(size) * Decimal(fraction) / Decimal("12.50") == ticks
    computed = bracket_ticks(risk_fraction=fraction, account_size_usd=size, tick_value_usd="12.50")
    assert computed == ticks


def test_a_bracket_below_one_tick_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="0 ticks"):
        bracket_ticks(risk_fraction="0.0025", account_size_usd="1000", tick_value_usd="12.50")


def test_half_a_tick_rounds_up() -> None:
    # 0.0025 x 25,000 = 62.50 USD = 5 ticks exactly; 0.0027 x 25,000 = 67.50 = 5.4 -> 5;
    # 0.0028 x 25,000 = 70.00 = 5.6 -> 6, and 68.75 (5.5 ticks) rounds up to 6.
    for fraction, ticks in (("0.0028", 6), ("0.00275", 6)):
        assert (
            bracket_ticks(risk_fraction=fraction, account_size_usd="25000", tick_value_usd="12.50")
            == ticks
        )


# ------------------------------------------------------------------ one entry per session


def test_one_entry_per_eligible_session_and_none_where_the_bar_is_missing() -> None:
    days = [dt.date(2024, 3, 5), dt.date(2024, 3, 6), dt.date(2024, 3, 7)]
    clocks = [(9, 58), (9, 59), (10, 0), (10, 1), (11, 0), (16, 0)]
    result = scores(frame(days, clocks), seed=5)
    entries = [ny_stamp(day, 10, 0) for day in days]
    # exactly one 0 -> +/-1 transition per session, at its entry bar, and never a second one
    transitions = 0
    for day in days:
        day_scores = [result[ny_stamp(day, *clock)] for clock in clocks]
        assert day_scores[:2] == [0, 0]
        assert day_scores[2] == direction_for(5, day)
        assert day_scores[3:] == [day_scores[2]] * 3
        for previous, current in zip([0, *day_scores[:-1]], day_scores, strict=True):
            transitions += int(previous == 0 and current != 0)
    assert transitions == len(days)

    missing = scores(frame(days, [(9, 58), (9, 59), (10, 1), (11, 0), (16, 0)]), seed=5)
    assert set(missing.values()) == {0}
    default = scores(frame(days, clocks), seed=5)
    assert all(default[entry] in (-1, 1) for entry in entries)


def test_probe_entries_are_one_row_per_session_in_date_order() -> None:
    days = [dt.date(2024, 3, 7), dt.date(2024, 3, 5), dt.date(2024, 3, 6)]
    entries = probe_entries(
        frame(days, [(10, 0), (11, 0)]).lazy(), seed=2, entry_time=dt.time(10, 0)
    )
    assert entries["day"].to_list() == sorted(days)
    assert entries["direction"].to_list() == [direction_for(2, day) for day in sorted(days)]


def test_a_custom_entry_clock_moves_the_bar_not_the_direction() -> None:
    days = [dt.date(2024, 3, 5)]
    bars = frame(days, [(10, 0), (14, 30), (14, 31)])
    default = scores(bars, seed=4)
    custom = scores(bars, seed=4, entry_time="14:30")
    assert default[ny_stamp(days[0], 10, 0)] == direction_for(4, days[0])
    assert custom[ny_stamp(days[0], 10, 0)] == 0
    assert custom[ny_stamp(days[0], 14, 30)] == direction_for(4, days[0])


def test_an_unknown_parameter_is_refused() -> None:
    bars = frame([dt.date(2024, 3, 5)], [(10, 0)])
    with pytest.raises(ConfigurationError, match="entrytime"):
        null_probe_signal(bars.lazy(), {"entrytime": "10:00"})


# ------------------------------------------------------------------ the shipped example


def test_the_shipped_example_is_the_cell_the_builder_writes() -> None:
    """No literals to trust: the example IS ``null_probe_config`` for one risk cell."""
    expected = parse_futures_config(
        null_probe_config(
            risk_fraction="0.005",
            account_size_usd="50000",
            commission_usd="2.00",
            start=dt.date(2024, 1, 2),
            end=dt.date(2024, 12, 31),
            seed=1,
            name="null-probe-50k-rf0.005",
        )
    )
    assert load_futures_config(EXAMPLE) == expected
    assert expected.execution.stop_ticks == expected.execution.target_ticks == 20
    assert expected.session.exit_at == "11:55"
    assert expected.session.allow_unverified_sessions is True
    assert expected.strategy.params == {"seed": 1, "entry_time": "10:00"}


def test_the_builder_refuses_a_zero_commission() -> None:
    with pytest.raises(ConfigurationError, match="commission"):
        null_probe_config(
            risk_fraction="0.005",
            account_size_usd="50000",
            commission_usd="0",
            start=dt.date(2024, 1, 2),
            end=dt.date(2024, 1, 31),
        )

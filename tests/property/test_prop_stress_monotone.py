"""Property: a cost increase never turns an attempt-level failure into a pass (C7c, invariant I15).

The model is the identity itself. For a ruleset whose pass and fail depend only on equity-threshold
rules, the attempt's equity at every mark is ``capital - cost + pnl``: multiplying the cost lowers
every mark by the same non-negative amount, so

- a failure (some mark at or below the drawdown floor) stays a failure;
- a pass (some mark at or above the target, with no earlier failure) cannot appear where it was not.

Hypothesis draws the path, the two thresholds and the multiplier, computes both classes with the
documented order (a failure found before the target ends the attempt) and asserts the identity. A
second test feeds the check a fabricated inversion to prove it RAISES rather than returning a bool.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from crucible.core.errors import InvariantViolation
from crucible.prop.stress import (
    CellObservation,
    StressGrid,
    check_monotonicity,
    excluded_rule_ids,
    grid_cells,
)

CAPITAL = Decimal(50_000)
TICK_VALUE = Decimal(50)
START = dt.date(2024, 6, 3)


def _outcome(path: list[int], *, target: int, drawdown: int, cost: Decimal) -> str:
    """The attempt's class on a path of tick moves, under one per-side cost.

    ``path[i]`` is the cumulative price move in ticks at mark ``i``; the equity at that mark is
    ``capital - cost + path[i] * tick_value``. Walking the marks in order, a mark at or below the
    drawdown floor is a ``fail`` and a mark at or above the target is a ``pass``; reaching
    neither is a ``horizon``. The order matters: the identity is about the path, not the extremes.
    """
    floor = CAPITAL - drawdown
    goal = CAPITAL + target
    for move in path:
        equity = CAPITAL - cost + Decimal(move) * TICK_VALUE
        if equity <= floor:
            return "fail"
        if equity >= goal:
            return "pass"
    return "horizon"


@given(
    path=st.lists(st.integers(min_value=-80, max_value=80), min_size=1, max_size=12),
    target=st.integers(min_value=1, max_value=80),
    drawdown=st.integers(min_value=1, max_value=80),
    multiplier=st.sampled_from([Decimal("1.25"), Decimal("1.5"), Decimal("2")]),
    base_cost=st.sampled_from([Decimal(0), Decimal(2), Decimal(50)]),
)
@settings(max_examples=200, deadline=None)
def test_a_cost_multiplier_never_turns_a_failure_into_a_pass(
    path: list[int], target: int, drawdown: int, multiplier: Decimal, base_cost: Decimal
) -> None:
    baseline = _outcome(path, target=target, drawdown=drawdown, cost=base_cost)
    stressed = _outcome(path, target=target, drawdown=drawdown, cost=base_cost * multiplier)
    assert not (baseline == "fail" and stressed == "pass"), (path, target, drawdown)


@given(
    path=st.lists(st.integers(min_value=-80, max_value=80), min_size=1, max_size=12),
    target=st.integers(min_value=1, max_value=80),
    drawdown=st.integers(min_value=1, max_value=80),
    ticks=st.integers(min_value=1, max_value=8),
)
@settings(max_examples=200, deadline=None)
def test_adverse_slippage_never_turns_a_failure_into_a_pass(
    path: list[int], target: int, drawdown: int, ticks: int
) -> None:
    """A fill slipped ``ticks`` against the trader lowers every later mark by that many ticks."""
    baseline = _outcome(path, target=target, drawdown=drawdown, cost=Decimal(0))
    slipped = _outcome(
        [move - ticks for move in path],
        target=target,
        drawdown=drawdown,
        cost=Decimal(0),
    )
    assert not (baseline == "fail" and slipped == "pass"), (path, target, drawdown, ticks)


def _observation(outcome: str) -> CellObservation:
    return CellObservation(
        start=START,
        outcome=outcome,
        complete=True,
        breached_rule="loss_limit" if outcome == "fail" else None,
        net_cash_usd=Decimal(0),
    )


def test_the_check_raises_on_a_fabricated_inversion_and_names_the_attempt() -> None:
    """The identity is code: a fail that becomes a pass raises with the cell and the start."""
    cell = grid_cells(StressGrid(name="inversion", slippage_ticks=[0, 1]))[1]
    with pytest.raises(InvariantViolation) as raised:
        check_monotonicity(
            {START: _observation("fail")},
            [(cell, {START: _observation("pass")})],
            excluded_rules=[],
        )
    message = str(raised.value)
    assert "I15.cost_stress_monotonicity" in message
    assert START.isoformat() in message
    assert cell.cell_id in message


def test_a_monotone_sequence_passes_the_check_and_counts_its_pairs() -> None:
    cells = grid_cells(StressGrid(name="monotone", cost_multipliers=["1", "2"]))[1:]
    observations = [(cell, {START: _observation("fail")}) for cell in cells]
    baseline = {START: _observation("fail")}
    checked = [cell for cell, _ in observations if cell.costs_at_least_baseline]
    assert len(checked) == 3  # cost=2 and the two slippage cells; the delay and the corner do not
    assert check_monotonicity(baseline, observations, excluded_rules=[]) == len(checked)


def test_a_share_shaped_rule_takes_the_ruleset_out_of_the_check() -> None:
    assert excluded_rule_ids([("share", "consistency")]) == ("share",)
    cell = grid_cells(StressGrid(name="share", cost_multipliers=["1", "2"]))[1]
    assert (
        check_monotonicity(
            {START: _observation("fail")},
            [(cell, {START: _observation("pass")})],
            excluded_rules=["share"],
        )
        == 0
    )

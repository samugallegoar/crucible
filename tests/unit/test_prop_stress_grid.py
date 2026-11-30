"""The C7c stress grid as data: its defaults, its refusals and the cells it implies (ADR-0110).

The grid is a file, so these tests are about the file: every axis must carry its baseline value,
the default grid is the note's, a cell id is stable and readable, and the parameter neighbourhood
is off unless the reader asks for it. Nothing here simulates an attempt; the grid's effect on an
attempt is ``tests/integration/test_prop_stress.py``.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from crucible.core.errors import ConfigurationError
from crucible.prop.stress import (
    BASELINE_CELL_ID,
    NON_MONOTONE_RULE_KINDS,
    ParameterNeighbourhood,
    StressGrid,
    excluded_rule_ids,
    grid_cells,
    grid_sha256,
    load_stress_grid,
)

EXAMPLE = Path("examples/futures/prop_stress_grid.yaml")


def test_the_default_grid_is_the_notes_default_and_is_off_by_default_where_it_says():
    """cost {1, 1.25, 1.5, 2}x, slippage {0,1,2} ticks, delay {0,1} bars, fees 1x, params off."""
    grid = StressGrid(name="defaults")
    assert grid.costs == (Decimal(1), Decimal("1.25"), Decimal("1.5"), Decimal(2))
    assert grid.slippage_ticks == [0, 1, 2]
    assert grid.execution_delay_bars == [0, 1]
    assert grid.fixed_fees == (Decimal(1),)
    assert grid.parameter_neighbourhood.enabled is False
    assert grid.joint_worst_corner is True


def test_the_example_grid_loads_and_equals_the_defaults():
    """The shipped example is the default grid, so the docs and the engine cannot drift."""
    loaded = load_stress_grid(EXAMPLE)
    assert loaded.as_document() == StressGrid(name="retail-futures-default").as_document()
    assert len(grid_sha256(loaded)) == 64


def test_the_cells_are_baseline_then_one_axis_at_a_time_then_the_joint_worst_corner():
    """Order and ids are part of the artifact: a reader's table matches the file it re-runs."""
    grid = StressGrid(name="cells")
    cells = grid_cells(grid)
    assert [cell.cell_id for cell in cells] == [
        BASELINE_CELL_ID,
        "cost=1.25",
        "cost=1.5",
        "cost=2",
        "slippage=1",
        "slippage=2",
        "delay=1",
        "worst_corner:cost=2,slippage=2,delay=1",
    ]
    assert cells[0].is_baseline
    assert [cell.axis for cell in cells] == [
        "baseline",
        "cost",
        "cost",
        "cost",
        "slippage",
        "slippage",
        "delay",
        "worst_corner",
    ]
    # a cell that raises the cost or the slippage on the same path is what invariant I15 checks
    assert [cell.costs_at_least_baseline for cell in cells] == [
        False,
        True,
        True,
        True,
        True,
        True,
        False,  # the delay moves the fill to another bar: a different path
        False,  # the corner includes the delay
    ]


def test_the_worst_corner_is_omitted_when_every_axis_is_at_its_baseline():
    grid = StressGrid(
        name="flat", cost_multipliers=["1"], slippage_ticks=[0], execution_delay_bars=[0]
    )
    assert [cell.cell_id for cell in grid_cells(grid)] == [BASELINE_CELL_ID]


def test_the_parameter_neighbourhood_is_off_unless_it_is_enabled():
    grid = StressGrid(name="params-off")
    assert grid_cells(grid, ["lookback"]) == tuple(
        cell for cell in grid_cells(grid) if cell.parameter is None
    )
    enabled = StressGrid(
        name="params-on", parameter_neighbourhood=ParameterNeighbourhood(enabled=True)
    )
    parameter_cells = [cell for cell in grid_cells(enabled, ["lookback", "n"]) if cell.parameter]
    assert [cell.cell_id for cell in parameter_cells] == [
        "parameter:lookback:m10pct",
        "parameter:lookback:10pct",
        "parameter:n:m10pct",
        "parameter:n:10pct",
    ]
    assert [cell.parameter_delta for cell in parameter_cells] == [
        Decimal("-0.10"),
        Decimal("0.10"),
        Decimal("-0.10"),
        Decimal("0.10"),
    ]
    assert all(cell.axis == "parameter" for cell in parameter_cells)
    assert all(not cell.costs_at_least_baseline for cell in parameter_cells)


def test_an_axis_without_its_baseline_is_refused_by_name():
    with pytest.raises(ConfigurationError, match=r"cost_multipliers = .* does not contain 1"):
        StressGrid(name="no-baseline", cost_multipliers=["1.25", "2"])
    with pytest.raises(ConfigurationError, match=r"slippage_ticks = .* must contain 0"):
        StressGrid(name="no-baseline", slippage_ticks=[1, 2])
    with pytest.raises(ConfigurationError, match=r"execution_delay_bars = .* must contain 0"):
        StressGrid(name="no-baseline", execution_delay_bars=[1])
    with pytest.raises(ConfigurationError, match=r"fixed_fee_multipliers = .* does not contain 1"):
        StressGrid(name="no-baseline", fixed_fee_multipliers=["2"])


def test_a_free_or_negative_axis_is_refused():
    with pytest.raises(ConfigurationError, match="must be > 0"):
        StressGrid(name="free", cost_multipliers=["1", "0"])
    with pytest.raises(ConfigurationError, match="must be > 0"):
        StressGrid(name="free", fixed_fee_multipliers=["1", "-2"])


def test_a_repeated_axis_value_is_refused():
    with pytest.raises(ConfigurationError, match="repeats a value"):
        StressGrid(name="twice", cost_multipliers=["1", "1.5", "1.5"])
    with pytest.raises(ConfigurationError, match="must contain 0"):
        StressGrid(name="twice", slippage_ticks=[0, 1, 1])


def test_a_parameter_delta_of_minus_one_hundred_percent_is_refused():
    with pytest.raises(ConfigurationError, match="move of -100%"):
        ParameterNeighbourhood(enabled=True, deltas=["-1", "0"])
    with pytest.raises(ConfigurationError, match="has no 0"):
        ParameterNeighbourhood(enabled=True, deltas=["-0.10", "0.10"])
    with pytest.raises(ConfigurationError, match="deltas is empty"):
        ParameterNeighbourhood(enabled=True, deltas=[])


def test_the_hash_covers_the_axes_and_only_the_axes():
    base = StressGrid(name="hash")
    assert grid_sha256(base) == grid_sha256(StressGrid(name="hash"))
    assert grid_sha256(base) != grid_sha256(StressGrid(name="hash", slippage_ticks=[0, 1, 2, 3]))
    assert grid_sha256(base) != grid_sha256(StressGrid(name="another"))


def test_an_unknown_schema_version_is_refused_by_name(tmp_path: Path):
    path = tmp_path / "grid.yaml"
    path.write_text("kind: prop_stress_grid\nschema_version: 99\nname: future\n", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="declares schema_version 99"):
        load_stress_grid(path)


def test_the_share_shaped_rule_kinds_are_the_excluded_ones_and_static_caps_are_not():
    assert "consistency" in NON_MONOTONE_RULE_KINDS
    assert "payout" in NON_MONOTONE_RULE_KINDS
    assert "max_contracts" not in NON_MONOTONE_RULE_KINDS
    assert excluded_rule_ids(
        [("loss_limit", "static_drawdown"), ("share", "consistency"), ("cap", "payout")]
    ) == ("cap", "share")
    assert excluded_rule_ids([("loss_limit", "static_drawdown")]) == ()

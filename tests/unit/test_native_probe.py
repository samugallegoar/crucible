"""The optional native skeleton (ADR-0122): interface version and the phase-layout probe."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

import numpy as np
import polars as pl
import pytest

from crucible.data.cme_session_table import cme_session_table
from crucible.data.cme_sessions import SessionCalendar
from crucible.data.contracts import ROLL_SCHEMA
from crucible.data.futures_specs import futures_spec
from crucible.execution.futures_sim import CostSchedule, ExecutionPolicy
from crucible.prop.attempt import _build_attempt_inputs
from crucible.prop.engine import NATIVE_INTERFACE_VERSION

native = pytest.importorskip("crucible_native")

CALENDAR = SessionCalendar(cme_session_table(), "ES")
ES = futures_spec("ES")
COSTS = CostSchedule(commission=Decimal("2.00"), spread_ticks=Decimal(0), slippage_ticks=Decimal(0))
DAY = dt.date(2024, 6, 3)
NS = 1_000_000_000
MINUTE = 60 * NS
TICK = 0.25


def _fnv_i64(hash_value: int, value: int) -> int:
    bits = value & 0xFFFFFFFFFFFFFFFF
    for shift in range(0, 64, 8):
        hash_value ^= (bits >> shift) & 0xFF
        hash_value = (hash_value * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return hash_value


def _fnv_bool(hash_value: int, value: bool) -> int:
    hash_value ^= 1 if value else 0
    return (hash_value * 1099511628211) & 0xFFFFFFFFFFFFFFFF


def _case() -> tuple[pl.DataFrame, pl.DataFrame, ExecutionPolicy]:
    session = CALENDAR.sessions(DAY, DAY)[0]
    opened = session.segments[0][0]
    closed = session.segments[-1][1]
    stamps = [opened + 1 * MINUTE, opened + 2 * MINUTE, closed]
    rows = [
        (19_990, 20_000, 20_000, 20_000),
        (19_995, 20_010, 19_996, 20_008),
        (19_999, 20_012, 20_001, 20_005),
    ]
    bars = pl.DataFrame(
        {
            "event_time": stamps,
            "open": [row[0] * TICK for row in rows],
            "high": [row[1] * TICK for row in rows],
            "low": [row[2] * TICK for row in rows],
            "close": [row[3] * TICK for row in rows],
            "contract": ["ESH2024"] * len(rows),
            "on_schedule": [True] * len(rows),
        },
        schema={
            "event_time": pl.Int64(),
            "open": pl.Float64(),
            "high": pl.Float64(),
            "low": pl.Float64(),
            "close": pl.Float64(),
            "contract": pl.String(),
            "on_schedule": pl.Boolean(),
        },
    )
    targets = pl.DataFrame(
        {
            "event_time": pl.Series(stamps, dtype=pl.Int64),
            "target": pl.Series([0, 1, -1], dtype=pl.Int64),
        }
    )
    policy = ExecutionPolicy(stop_ticks=16, target_ticks=32)
    return bars, targets, policy


def _inputs() -> tuple[Any, int, ExecutionPolicy]:
    bars, targets, policy = _case()
    inputs = _build_attempt_inputs(
        bars=bars,
        targets=targets,
        rolls=pl.DataFrame(schema=ROLL_SCHEMA),
        raw=None,
        calendar=CALENDAR,
        spec=ES,
        costs=COSTS,
        policy=policy,
    )
    return inputs, bars.height, policy


def _phase_arrays(inputs: Any, n: int) -> dict[str, np.ndarray]:
    rule_days = inputs.rule_days(dt.time(17, 0), "America/Chicago")[:n]
    return {
        "times": inputs.times[:n],
        "open_ticks": inputs.open_ticks[:n],
        "high_ticks": inputs.high_ticks[:n],
        "low_ticks": inputs.low_ticks[:n],
        "close_ticks": inputs.close_ticks[:n],
        "trades": inputs.trades[:n],
        "decided": inputs.targets[:n],
        "close_ns": inputs.close_ns[:n],
        "segment_boundary": inputs.segment_boundary[:n],
        "rule_days": rule_days,
        "spread_open": inputs.spread_open[:n],
        "slip_open": inputs.slip_open[:n],
        "spread_close": inputs.spread_close[:n],
        "slip_close": inputs.slip_close[:n],
    }


def _checksum(
    arrays: dict[str, np.ndarray],
    rolls: dict[str, np.ndarray],
    scalars: tuple[int, ...],
    flags: tuple[bool, ...],
) -> int:
    hash_value = 14695981039346656037
    for name in ("times", "open_ticks", "high_ticks", "low_ticks", "close_ticks"):
        for value in arrays[name].tolist():
            hash_value = _fnv_i64(hash_value, int(value))
    for value in arrays["trades"].tolist():
        hash_value = _fnv_bool(hash_value, bool(value))
    for name in ("decided", "close_ns"):
        for value in arrays[name].tolist():
            hash_value = _fnv_i64(hash_value, int(value))
    for value in arrays["segment_boundary"].tolist():
        hash_value = _fnv_bool(hash_value, bool(value))
    for name in ("rule_days", "spread_open", "slip_open", "spread_close", "slip_close"):
        for value in arrays[name].tolist():
            hash_value = _fnv_i64(hash_value, int(value))
    for name in (
        "roll_index",
        "roll_old_ticks",
        "roll_new_ticks",
        "roll_reference_time",
        "roll_mode",
    ):
        for value in rolls[name].tolist():
            hash_value = _fnv_i64(hash_value, int(value))
    for scalar in scalars:
        hash_value = _fnv_i64(hash_value, scalar)
    for flag in flags:
        hash_value = _fnv_bool(hash_value, flag)
    return hash_value


def _probe_kwargs(
    arrays: dict[str, np.ndarray], rolls: dict[str, np.ndarray], policy: ExecutionPolicy
) -> dict[str, Any]:
    return {
        **arrays,
        **rolls,
        "fees_per_side": 2_000_000,
        "tick_micro": 12_500_000,
        "bar_ns": policy.bar_seconds * NS,
        "capital_micro": 50_000_000_000,
        "stop_ticks": -1 if policy.stop_ticks is None else policy.stop_ticks,
        "target_ticks": -1 if policy.target_ticks is None else policy.target_ticks,
        "target_fill_through_ticks": policy.target_fill_through_ticks,
        "fill_at_close": policy.fill == "signal_bar_close",
        "require_signal_reset": policy.reentry == "require_signal_reset",
        "liquidation_extra_slippage_ticks": 0,
        "extra_slippage_ticks": 0,
        "signal_delay_bars": 0,
        "has_initial_blocked_target": False,
        "initial_blocked_target": 0,
    }


def test_interface_version_and_capabilities() -> None:
    assert native.interface_version() == NATIVE_INTERFACE_VERSION
    assert native.simulation_ready() is False
    assert native.supported_rule_variants() == []


def test_probe_accepts_the_real_phase_arrays_and_checksums_them() -> None:
    inputs, n, policy = _inputs()
    arrays = _phase_arrays(inputs, n)
    empty = np.zeros(0, dtype=np.int64)
    rolls = {
        "roll_index": empty,
        "roll_old_ticks": empty,
        "roll_new_ticks": empty,
        "roll_reference_time": empty,
        "roll_mode": empty,
    }
    kwargs = _probe_kwargs(arrays, rolls, policy)
    result = native.probe_phase(**kwargs)
    assert result.n_bars == n
    assert result.tradable_bars == int(arrays["trades"].sum())
    assert result.roll_count == 0
    assert result.first_time_ns == int(arrays["times"][0])
    assert result.last_time_ns == int(arrays["times"][-1])
    scalars = (
        2_000_000,
        12_500_000,
        policy.bar_seconds * NS,
        50_000_000_000,
        16,
        32,
        policy.target_fill_through_ticks,
        0,
        0,
        0,
        0,
    )
    expected = _checksum(arrays, rolls, scalars, (False, True, False))
    assert result.checksum == expected


def test_probe_checksums_the_roll_arrays_and_scalars_in_order() -> None:
    inputs, n, policy = _inputs()
    arrays = _phase_arrays(inputs, n)
    rolls = {
        "roll_index": np.array([1], dtype=np.int64),
        "roll_old_ticks": np.array([19_999], dtype=np.int64),
        "roll_new_ticks": np.array([20_001], dtype=np.int64),
        "roll_reference_time": np.array([123], dtype=np.int64),
        "roll_mode": np.array([1], dtype=np.int64),
    }
    kwargs = _probe_kwargs(arrays, rolls, policy)
    kwargs.update(
        fill_at_close=True,
        require_signal_reset=False,
        liquidation_extra_slippage_ticks=3,
        extra_slippage_ticks=4,
        signal_delay_bars=5,
        has_initial_blocked_target=True,
        initial_blocked_target=7,
    )
    result = native.probe_phase(**kwargs)
    scalars = (
        2_000_000,
        12_500_000,
        policy.bar_seconds * NS,
        50_000_000_000,
        16,
        32,
        1,
        3,
        4,
        5,
        7,
    )
    expected = _checksum(arrays, rolls, scalars, (True, False, True))
    assert result.roll_count == 1
    assert result.checksum == expected


def test_probe_refuses_mismatched_lengths_and_empty_phases() -> None:
    inputs, n, policy = _inputs()
    arrays = _phase_arrays(inputs, n)
    empty = np.zeros(0, dtype=np.int64)
    rolls = {
        "roll_index": empty,
        "roll_old_ticks": empty,
        "roll_new_ticks": empty,
        "roll_reference_time": empty,
        "roll_mode": empty,
    }
    kwargs = _probe_kwargs(arrays, rolls, policy)
    kwargs["open_ticks"] = kwargs["open_ticks"][:-1]
    with pytest.raises(ValueError, match="open_ticks"):
        native.probe_phase(**kwargs)
    kwargs = _probe_kwargs(arrays, rolls, policy)
    for name in (
        "times",
        "open_ticks",
        "high_ticks",
        "low_ticks",
        "close_ticks",
        "trades",
        "decided",
        "close_ns",
        "segment_boundary",
        "rule_days",
        "spread_open",
        "slip_open",
        "spread_close",
        "slip_close",
    ):
        kwargs[name] = kwargs[name][:0]
    with pytest.raises(ValueError, match="at least one bar"):
        native.probe_phase(**kwargs)

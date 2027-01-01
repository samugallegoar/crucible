"""Completed futures round trips: FIFO over fills with roll legs excluded (ADR-0124).

Every case is hand-worked: the fills are listed and the expected count is written in the test.
Roll legs (``roll_close``/``roll_open``) are not trades: a position carried through a roll stays
the same lot, so an exit after a roll completes one round trip, not two.
"""

from __future__ import annotations

import polars as pl
import pytest

from crucible.core.errors import DataQualityError
from crucible.experiments.futures_artifacts import count_round_trips, sealed_round_trips


def _fills(rows: list[tuple[str, int]]) -> pl.DataFrame:
    """Minimal fills: the two columns the count reads, in fill order."""
    return pl.DataFrame(
        {
            "kind": pl.Series([kind for kind, _ in rows], dtype=pl.String),
            "quantity": pl.Series([qty for _, qty in rows], dtype=pl.Int64),
        }
    )


def test_one_long_entry_and_exit_is_one_completed_round_trip() -> None:
    assert count_round_trips(_fills([("signal", 1), ("signal", -1)])) == 1


def test_one_short_entry_and_exit_is_one_completed_round_trip() -> None:
    assert count_round_trips(_fills([("signal", -2), ("stop", 2)])) == 1


def test_a_partial_exit_completes_one_round_trip_and_the_rest_completes_another() -> None:
    partial = _fills([("signal", 2), ("target", -1)])
    assert count_round_trips(partial) == 1
    complete = _fills([("signal", 2), ("target", -1), ("stop", -1)])
    assert count_round_trips(complete) == 2


def test_a_reversal_through_zero_completes_the_old_side_and_then_the_new_side() -> None:
    # buy 1, sell 3 (closes the long and opens a short of 2), buy 2 (closes the short)
    assert count_round_trips(_fills([("signal", 1), ("signal", -3), ("signal", 2)])) == 2


def test_a_position_carried_through_a_roll_is_one_round_trip_not_two() -> None:
    carried = _fills(
        [
            ("signal", 1),
            ("roll_close", -1),
            ("roll_open", 1),
            ("signal", -1),
        ]
    )
    assert count_round_trips(carried) == 1
    # roll legs with nothing else are not trades at all
    assert count_round_trips(_fills([("roll_close", -1), ("roll_open", 1)])) == 0


def test_a_position_still_open_at_the_end_is_not_completed() -> None:
    assert count_round_trips(_fills([("signal", 1), ("signal", -1), ("signal", 1)])) == 1


def test_two_entry_lots_closed_by_one_exit_are_two_fifo_round_trips() -> None:
    assert count_round_trips(_fills([("signal", 1), ("signal", 1), ("signal", -2)])) == 2


def test_fills_without_a_kind_or_quantity_are_refused() -> None:
    with pytest.raises(DataQualityError, match="kind"):
        count_round_trips(pl.DataFrame({"kind": pl.Series(["signal"], dtype=pl.String)}))


def test_sealed_round_trips_reads_fills_and_refuses_a_missing_or_bad_file(tmp_path: object) -> None:
    from pathlib import Path

    root = Path(str(tmp_path))
    missing_value, missing_reason = sealed_round_trips(root)
    assert missing_value is None
    assert "fills.parquet" in str(missing_reason)
    good = root / "good"
    good.mkdir()
    _fills([("signal", 1), ("signal", -1)]).write_parquet(good / "fills.parquet")
    assert sealed_round_trips(good) == (1, None)
    bad = root / "bad"
    bad.mkdir()
    pl.DataFrame({"kind": pl.Series(["signal"], dtype=pl.String)}).write_parquet(
        bad / "fills.parquet"
    )
    value, reason = sealed_round_trips(bad)
    assert value is None
    assert reason is not None
    assert "kind" in reason

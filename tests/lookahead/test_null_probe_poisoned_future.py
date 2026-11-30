"""Poisoned-future harness for the null probe (AGENTS.md §7, §9; ADR-0094).

The probe's direction reads no market data: it is drawn from ``(seed, trade date)`` and its entry
is placed by the bar's clock. Two guarantees are pinned, at the value level:

- poisoning every bar after a cutoff with absurd prices leaves the decided targets at or before the
  cutoff unchanged (the session masks and the bridge see nothing from the future);
- poisoning EVERY price on the series leaves every target unchanged too, because no price ever
  enters the decision. A canary signal that does read prices diverges under the same poison, so the
  poison has teeth and the first guarantee is not vacuous.

The bars sit on a real ES Globex session (2024-03-05, 08:31 .. 13:20 Chicago, one minute), inside
one scheduled segment, and include the bar that closes at 10:00 America/New_York (09:00 Chicago),
which is the probe's entry clock.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl
import pytest

from crucible.data.calendars import chicago_wall_to_utc_ns
from crucible.data.contracts import CONTINUOUS_BAR_SCHEMA
from crucible.experiments.futures_signals import (
    DatasetRef,
    FuturesSessionPolicy,
    futures_targets,
)
from examples.null_probe.futures_signal import null_probe_signal

pytestmark = pytest.mark.lookahead

BARS = 290
CUTOFF = 120
MINUTE = 60 * 1_000_000_000
EXEC_REF = DatasetRef("es_1m_cont_v3", "a" * 64, "raw", "none")
SIG_REF = DatasetRef("es_1m_cont_ratio_v3", "b" * 64, "adjusted", "ratio")
PARAMS = {"seed": 11, "entry_time": "10:00"}


def utc(wall: str) -> int:
    return chicago_wall_to_utc_ns([dt.datetime.fromisoformat(wall)])[0]


def bar_times() -> list[int]:
    """End-labelled minutes from 08:31 to 13:20 Chicago (a bar is labelled by its end)."""
    start = dt.datetime.fromisoformat("2024-03-05T08:31:00")
    return [utc((start + dt.timedelta(minutes=index)).isoformat()) for index in range(BARS)]


def series(values: np.ndarray) -> pl.DataFrame:
    times = bar_times()
    return pl.DataFrame(
        {
            "symbol": ["ES"] * BARS,
            "event_time": times,
            "available_at": times,
            "open": values,
            "high": values * 1.0005,
            "low": values * 0.9995,
            "close": values,
            "volume": [100.0] * BARS,
            "contract": ["ESH2024"] * BARS,
        },
        schema=CONTINUOUS_BAR_SCHEMA,
    )


def closes(seed: int = 3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return 4400.0 * np.cumprod(1.0 + rng.normal(0.0, 0.0004, BARS))


def targets(
    value: np.ndarray,
    signal: object,
    params: dict[str, object],
    signal_input: str = "ratio_adjusted",
) -> list[int]:
    frame = series(value)
    decided = futures_targets(
        root="ES",
        execution_bars=frame,
        signal_bars=frame,
        execution_ref=EXEC_REF,
        signal_ref=EXEC_REF if signal_input == "unadjusted" else SIG_REF,
        strategy=signal,  # type: ignore[arg-type]
        contracts=None,
        signal_input="unadjusted" if signal_input == "unadjusted" else "ratio_adjusted",
        session=FuturesSessionPolicy(),
        params=params,
        bar_seconds=60,
    )
    return decided.targets["target"].to_list()


class PriceLevel:
    """A canary that reads a price LEVEL: long while the close is above 4400 points."""

    scale_invariant = False

    def __call__(self, bars: pl.LazyFrame, params: dict[str, object]) -> pl.LazyFrame:
        del params
        return bars.select(
            pl.col("event_time").alias("ts"),
            (pl.col("close") > 4400.0).cast(pl.Int64).alias("score"),
        )


def poisoned(value: np.ndarray, start: int) -> np.ndarray:
    out = value.copy()
    out[start:] *= 1_000_000.0
    return out


def test_poisoning_the_future_leaves_the_targets_up_to_the_cutoff_unchanged() -> None:
    clean = closes()
    dirty = poisoned(clean, CUTOFF)
    assert (
        targets(clean, null_probe_signal, PARAMS)[:CUTOFF]
        == targets(dirty, null_probe_signal, PARAMS)[:CUTOFF]
    )
    # the entry (a target change from 0) is at the bar that closes at 10:00 New York
    decided = targets(clean, null_probe_signal, PARAMS)
    entries = [
        index
        for index, value in enumerate(decided)
        if index and value != 0 and decided[index - 1] == 0
    ]
    assert entries == [bar_times().index(utc("2024-03-05T09:00"))]
    assert decided[entries[0]] == decided[-1] != 0


def test_no_price_enters_the_decision_so_poisoning_everything_changes_nothing() -> None:
    clean = closes()
    assert targets(clean, null_probe_signal, PARAMS) == targets(
        poisoned(clean, 0), null_probe_signal, PARAMS
    )


def test_the_poison_has_teeth() -> None:
    clean = closes()
    clean_targets = targets(clean, PriceLevel(), {}, signal_input="unadjusted")
    dirty_targets = targets(poisoned(clean, 0), PriceLevel(), {}, signal_input="unadjusted")
    assert clean_targets != dirty_targets

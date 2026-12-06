"""The causal-regime labels of the C7d cuts never look ahead (ADR-0113).

A volatility-regime label at a start date must depend only on settlement closes at or before the
day BEFORE that start: the labeler's expanding tercile reads the close of the date before the
start, never the start's own close. Altering the closes at or after a date ``d`` must therefore
leave every label at ``d`` and earlier unchanged — the lookahead harness's own definition of
causality, exercised on a synthetic close series (no store, no wall clock).
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl

from crucible.prop.cuts import regime_labels, trend_labels


def _closes(rng: np.random.Generator, n: int, start: dt.date) -> pl.DataFrame:
    prices = np.exp(np.cumsum(rng.normal(0.0, 0.01, size=n)))
    return pl.DataFrame(
        {
            "trade_date": [start + dt.timedelta(days=7 * i) for i in range(n)],
            "close": prices,
        }
    )


def _altered_after(closes: pl.DataFrame, day: dt.date) -> pl.DataFrame:
    return closes.with_columns(
        pl.when(pl.col("trade_date") >= day)
        .then(pl.col("close") * 100.0)
        .otherwise(pl.col("close"))
        .alias("close")
    )


def test_the_regime_label_is_unchanged_when_later_closes_are_altered():
    rng = np.random.default_rng(7)
    closes = _closes(rng, 120, dt.date(2024, 1, 2))
    day = closes["trade_date"][60]
    before = regime_labels(closes, vol_lookback=20, regime_warmup=60)
    after = regime_labels(_altered_after(closes, day), vol_lookback=20, regime_warmup=60)
    for date, label in before.items():
        if date <= day:
            assert after[date] == label, (
                f"regime label at {date} changed when later bars were altered"
            )


def test_the_trend_label_is_unchanged_when_later_closes_are_altered():
    rng = np.random.default_rng(11)
    closes = _closes(rng, 120, dt.date(2024, 1, 2))
    day = closes["trade_date"][60]
    before = trend_labels(closes, trend_lookback=20, trend_flat_bps=10.0, regime_warmup=60)
    after = trend_labels(
        _altered_after(closes, day), trend_lookback=20, trend_flat_bps=10.0, regime_warmup=60
    )
    for date, label in before.items():
        if date <= day:
            assert after[date] == label, (
                f"trend label at {date} changed when later bars were altered"
            )

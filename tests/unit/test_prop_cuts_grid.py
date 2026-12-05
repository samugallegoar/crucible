"""The C7d cuts as data: the labelers, the tally and the partition identity (ADR-0113).

The labelers are pure functions over daily settlement closes, a breach instant and a rolls frame;
the tally aggregates labelled observations into per-cut counts, pass rates, dominant failure rules,
median days and mean cash. Everything here is hand-computed on synthetic inputs: nothing reads the
store or the CME session table except the roll label's calendar, which is the real ES calendar.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import polars as pl
import pytest

from crucible.core.errors import InvariantViolation
from crucible.core.invariants import CutPartitionIdentity
from crucible.data.continuous import calendar_for
from crucible.prop.cuts import (
    ALL_DIMENSIONS,
    CutObservation,
    check_partition,
    load_prop_cuts,
    regime_labels,
    roll_effective_dates,
    roll_label,
    session_label,
    tally_cuts,
    trend_labels,
)

EXAMPLE = __import__("pathlib").Path("examples/futures/prop_cuts.yaml")


def _closes(prices: list[float], start: dt.date = dt.date(2024, 1, 2)) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "trade_date": [start + dt.timedelta(days=7 * i) for i in range(len(prices))],
            "close": prices,
        }
    )


def _obs(
    start: dt.date,
    outcome: str,
    *,
    complete: bool = True,
    rule: str | None = None,
    breach: int | None = None,
    days: int | None = None,
    cash: str = "0",
    labels: dict[str, str] | None = None,
) -> CutObservation:
    return CutObservation(
        start=start,
        outcome=outcome,
        complete=complete,
        breached_rule=rule,
        breach_time_ns=breach,
        terminal_trade_date=None if days is None else start + dt.timedelta(days=days),
        days_to_terminal=days,
        net_cash_usd=Decimal(cash),
        labels=labels or {},
    )


# ---------------------------------------------------------------------------------------------
# the file and the tercile


def test_the_example_cuts_file_loads_and_matches_the_defaults():
    cuts = load_prop_cuts(EXAMPLE)
    assert cuts.kind == "prop_cuts"
    assert cuts.min_attempts == 20
    assert cuts.regime_warmup == 60
    assert cuts.regime.vol_lookback == 20
    assert cuts.trend.trend_lookback == 20
    assert cuts.roll.roll_buckets == (5, 20)
    assert cuts.session.rth_open == "08:30"
    assert cuts.session.timezone == "America/Chicago"


def test_a_roll_bucket_list_that_is_not_ascending_is_refused(tmp_path):
    import yaml

    path = tmp_path / "cuts.yaml"
    path.write_text(
        yaml.safe_dump(
            {"kind": "prop_cuts", "schema_version": 1, "roll": {"roll_buckets": [20, 5]}}
        ),
        encoding="utf-8",
    )
    with pytest.raises(Exception, match="ascending"):
        load_prop_cuts(path)


def test_the_expanding_tercile_is_hand_computed():
    """A decreasing-volatility path: after the warmup every value is the new minimum -> ``low``."""
    prices = [100.0, 150.0, 200.0, 240.0, 270.0, 290.0, 300.0, 305.0, 308.0, 310.0]
    closes = _closes(prices)
    labels = regime_labels(closes, vol_lookback=2, regime_warmup=2)
    dates = closes["trade_date"].to_list()
    expected = ["warmup", "warmup", "warmup", "warmup", "low", "low", "low", "low", "low", "low"]
    assert [labels[day] for day in dates] == expected


def test_the_volatility_regime_warmup_and_terciles_are_hand_computed():
    """A volatile start, then a calm stretch: the calm values are ``low`` against the history."""
    prices = [100.0, 150.0, 200.0, 250.0, 300.0, 301.0, 302.0, 303.0, 304.0, 305.0, 306.0, 307.0]
    closes = _closes(prices)
    labels = regime_labels(closes, vol_lookback=2, regime_warmup=3)
    dates = closes["trade_date"].to_list()
    # k < 2 -> warmup; k in [2, 4) -> history shorter than 3 -> warmup
    assert labels[dates[0]] == "warmup"
    assert labels[dates[1]] == "warmup"
    assert labels[dates[2]] == "warmup"
    assert labels[dates[3]] == "warmup"
    # k=4: history = [vol(2), vol(3)] has 2 values < 3 -> warmup
    assert labels[dates[4]] == "warmup"
    # k=5 onward the history includes the high early vols, so the calm value is below all of them
    assert labels[dates[5]] == "low"
    assert labels[dates[6]] == "low"
    assert labels[dates[-1]] == "low"


def test_the_trend_regime_is_hand_computed():
    """up/down/flat on the sign of the lookback log return, with the same warmup floor."""
    prices = [100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 105.01, 105.02, 105.03, 104.9, 104.8]
    closes = _closes(prices)
    labels = trend_labels(closes, trend_lookback=2, trend_flat_bps=10.0, regime_warmup=2)
    dates = closes["trade_date"].to_list()
    assert labels[dates[0]] == "warmup"
    assert labels[dates[1]] == "warmup"
    assert labels[dates[2]] == "warmup"  # history_count 0 < 2
    assert labels[dates[3]] == "warmup"  # history_count 1 < 2
    # k=4: history_count 2; ret = ln(104/102) > 0 -> up
    assert labels[dates[4]] == "up"
    # k=6: ret = ln(105.01/104) small but >= 10bps? ln(105.01/104) ~ 0.0096 -> up
    assert labels[dates[6]] == "up"
    # k=9: ret = ln(105.03/105.01) ~ 1.9bps < 10bps -> flat
    assert labels[dates[9]] == "flat"
    # k=10: ret = ln(104.9/105.02) ~ -11bps -> down
    assert labels[dates[10]] == "down"


def test_the_session_label_is_handled_across_a_dst_change():
    """The RTH window is a Chicago wall-clock window: the same UTC instant moves across DST."""

    def ns(utc: dt.datetime) -> int:
        return int(utc.timestamp()) * 1_000_000_000

    rth = {"rth_open": "08:30", "rth_close": "15:00", "timezone": "America/Chicago"}
    # 2024-07-01 (CDT, UTC-5): 14:30 Chicago = 19:30 UTC, inside RTH
    assert session_label(ns(dt.datetime(2024, 7, 1, 19, 30, tzinfo=dt.UTC)), **rth) == "rth"
    # 2024-07-01: 15:30 Chicago = 20:30 UTC, after RTH
    assert session_label(ns(dt.datetime(2024, 7, 1, 20, 30, tzinfo=dt.UTC)), **rth) == "eth"
    # 2024-01-15 (CST, UTC-6): 14:30 Chicago = 20:30 UTC, inside RTH
    assert session_label(ns(dt.datetime(2024, 1, 15, 20, 30, tzinfo=dt.UTC)), **rth) == "rth"
    # 2024-01-15: 03:00 Chicago = 09:00 UTC, before RTH
    assert session_label(ns(dt.datetime(2024, 1, 15, 9, 0, tzinfo=dt.UTC)), **rth) == "eth"
    # a non-fail (no breach instant) is n/a
    assert session_label(None, **rth) == "n/a"


def test_the_roll_labels_on_a_synthetic_rolls_frame():
    calendar = calendar_for("ES")
    rolls = pl.DataFrame(
        {
            "effective_trade_date": ["2024-06-05", "2024-06-05", "2024-09-20"],
            "event_time": [0, 0, 0],
        }
    )
    assert roll_effective_dates(rolls) == (dt.date(2024, 6, 5), dt.date(2024, 9, 20))
    effective = roll_effective_dates(rolls)
    spans, bucket = roll_label(
        effective, dt.date(2024, 6, 3), dt.date(2024, 6, 6), calendar, (5, 20)
    )
    assert spans == "spans_roll"
    assert bucket == "0-5"  # 2 trade dates (06-03, 06-04) to the 06-05 roll
    spans, bucket = roll_label(effective, dt.date(2024, 6, 6), None, calendar, (5, 20))
    assert spans == "no_roll"  # censored: no terminal
    assert bucket == ">20"  # no next roll at or after the start


# ---------------------------------------------------------------------------------------------
# the tally and the partition identity


def _full_labels(**overrides: str) -> dict[str, str]:
    base = {
        "calendar_year": "2024",
        "calendar_quarter": "2024Q2",
        "regime": "low",
        "trend": "up",
        "session": "n/a",
        "roll_spans": "no_roll",
        "roll_days": ">20",
    }
    base.update(overrides)
    return base


def _tally_observations() -> list[CutObservation]:
    return [
        _obs(dt.date(2024, 6, 3), "pass", days=3, labels=_full_labels()),
        _obs(dt.date(2024, 6, 4), "fail", rule="dd", days=1, labels=_full_labels(session="rth")),
        _obs(dt.date(2024, 6, 5), "fail", rule="dd", days=2, labels=_full_labels(session="eth")),
        _obs(dt.date(2024, 6, 6), "horizon", days=5, labels=_full_labels()),
        _obs(dt.date(2024, 6, 7), "censored", complete=False, labels=_full_labels()),
    ]


def test_the_tally_counts_and_pass_probability_of_one_cut():
    observations = _tally_observations()
    tally = tally_cuts(observations, dimensions=["calendar_year", "regime"])
    by_year = [entry for entry in tally.tallies if entry.dimension == "calendar_year"]
    assert len(by_year) == 1
    year = by_year[0]
    assert year.label == "2024"
    assert year.starts == 5
    assert year.complete_starts == 4  # the censored start is incomplete
    assert year.passes == 1
    assert year.counts == {"pass": 1, "fail": 2, "timeout": 0, "horizon": 1, "censored": 1}
    assert year.pass_probability == pytest.approx(0.25)
    assert year.dominant_failure_rule == "dd"
    assert year.median_days_to_terminal == pytest.approx(2.5)


def test_the_session_of_fails_is_counted_by_session_and_rule():
    observations = _tally_observations()
    tally = tally_cuts(observations, dimensions=["session"])
    session = tally.session
    assert session.rth == 1
    assert session.eth == 1
    assert session.non_fails == 3
    assert session.by_rule == (("eth", "dd", 1), ("rth", "dd", 1))


def test_the_partition_identity_holds_and_rejects_a_loss():
    observations = _tally_observations()
    tally = tally_cuts(observations, dimensions=ALL_DIMENSIONS)
    pooled = {"pass": 1, "fail": 2, "timeout": 0, "horizon": 1, "censored": 1}
    check_partition(tally.tallies, pooled=pooled, dimensions=ALL_DIMENSIONS)  # does not raise
    # a cut that loses an attempt breaks the identity, by name and by dimension
    broken = [
        entry
        for entry in tally.tallies
        if not (entry.dimension == "calendar_year" and entry.label == "2024")
    ]
    with pytest.raises(InvariantViolation, match="calendar_year"):
        check_partition(broken, pooled=pooled, dimensions=ALL_DIMENSIONS)


def test_the_partition_invariant_is_registered_and_named():
    assert CutPartitionIdentity().name == "I16.prop_cut_partition"

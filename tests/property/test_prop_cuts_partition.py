"""The C7d partition identity (I16): the per-cut counts sum to the pooled counts (ADR-0113).

Every attempt carries exactly one label per dimension, so the cuts are a partition of the baseline's
attempts: for every dimension, summing each outcome's count over the dimension's labels must equal
the pooled count of that outcome. This property checks the identity on random labelled attempt
sequences — any labelling, any mix of outcomes — and that ``check_partition`` refuses a tally that
lost a label.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from crucible.prop.cuts import (
    ALL_DIMENSIONS,
    CutObservation,
    check_partition,
    tally_cuts,
)

OUTCOMES = ("pass", "fail", "timeout", "horizon", "censored")

_LABELS = {
    "calendar_year": ("2024", "2025"),
    "calendar_quarter": ("2024Q1", "2024Q2"),
    "regime": ("low", "mid", "high"),
    "trend": ("up", "down", "flat"),
    "session": ("rth", "eth", "n/a"),
    "roll_spans": ("spans_roll", "no_roll"),
    "roll_days": ("0-5", "6-20", ">20"),
}

_label = st.sampled_from


@st.composite
def attempts(draw):
    return [
        CutObservation(
            start=dt.date(2024, 6, 3) + dt.timedelta(days=i),
            outcome=draw(st.sampled_from(OUTCOMES)),
            complete=draw(st.booleans()),
            breached_rule=draw(st.sampled_from(["dd", "dll", None])),
            breach_time_ns=draw(st.integers(min_value=0, max_value=10**12)),
            terminal_trade_date=None,
            days_to_terminal=draw(st.integers(min_value=0, max_value=60)),
            net_cash_usd=Decimal(draw(st.integers(min_value=-100, max_value=100))),
            labels={dimension: draw(_label(_LABELS[dimension])) for dimension in ALL_DIMENSIONS},
        )
        for i in range(draw(st.integers(min_value=1, max_value=40)))
    ]


@given(attempts())
def test_the_per_cut_counts_sum_to_the_pooled_counts(observations):
    pooled: dict[str, int] = dict.fromkeys(OUTCOMES, 0)
    for row in observations:
        pooled[row.outcome] += 1
    tally = tally_cuts(observations, dimensions=ALL_DIMENSIONS)
    check_partition(tally.tallies, pooled=pooled, dimensions=ALL_DIMENSIONS)  # does not raise
    for dimension in ALL_DIMENSIONS:
        summed: dict[str, int] = dict.fromkeys(OUTCOMES, 0)
        for entry in tally.tallies:
            if entry.dimension == dimension:
                for outcome in OUTCOMES:
                    summed[outcome] += entry.counts[outcome]
        assert summed == pooled, f"dimension {dimension} did not partition the pooled counts"

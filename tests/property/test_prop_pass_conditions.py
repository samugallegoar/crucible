"""Property: a phase never passes while any of its pass conditions fails at the pass instant.

ADR-0106 section 3 step 8 and ADR-0107 section 9: the pass test is the conjunction of every pass
condition, read at a point where each of them can be evaluated. A defect that required only the
``evaluated: intraday`` bucket let a phase with an ``evaluated: eod`` target pass on any intraday
close once its frequency-less conditions (``min_trading_days``, ``consistency``) held.

The ruleset is the synthetic fixture with an EOD target, a two-day minimum and a consistency share,
driven directly over random rule-day balances. For every pass recorded, the test re-reads each pass
condition at that bar's own marks; one failure refutes the invariant.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from crucible.execution.interfaces import AccountMarks
from crucible.prop import rules as rl
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.ruleset import load_ruleset

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "prop"
NS = 1_000_000_000
MINUTE = 60 * NS
HOUR = 60 * MINUTE
TICK = 12_500_000
CHICAGO = ZoneInfo("America/Chicago")
BARS_PER_DAY = 2
FIRST_OPEN_NS = int(dt.datetime(2024, 1, 8, 12, 0, tzinfo=CHICAGO).timestamp()) * NS
DAY_NS = 24 * HOUR
RULESET = load_ruleset(FIXTURES / "synthetic_f_pass_conditions.yaml")

SETTINGS = settings(
    max_examples=20,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)


@st.composite
def _rule_days(draw: st.DrawFn) -> tuple[list[int], list[int]]:
    """3-5 rule-days: a close increment in cents, and the part the intraday bar gives back.

    The increments reach the fixture's $500 target in a few days and keep the first day's share of
    the profit under the fixture's 0.8 consistency ceiling often enough for the early-pass shape
    to appear in a small example budget.
    """
    days = draw(st.integers(min_value=3, max_value=5))
    increments = [draw(st.integers(min_value=0, max_value=20_000)) for _ in range(days)]
    give_backs = [
        draw(st.integers(min_value=0, max_value=increment)) if increment else 0
        for increment in increments
    ]
    return increments, give_backs


@SETTINGS
@given(rule_days=_rule_days())
def test_a_pass_implies_every_pass_condition_holds_at_that_bar(
    rule_days: tuple[list[int], list[int]],
) -> None:
    increments, give_back = rule_days
    days = len(increments)
    # the day's close adds its increment; the intraday bar gives part of it back, so the phase is
    # often still short of its $500 target on the first bar of a rule-day
    closes = [5_000_000]
    for increment in increments:
        closes.append(closes[-1] + increment)
    intraday = [closes[day] - give_back[day] for day in range(days)]
    bars = days * BARS_PER_DAY
    session_close = np.zeros(bars, dtype=np.int64)
    for day in range(days):
        session_close[day * BARS_PER_DAY + BARS_PER_DAY - 1] = (
            FIRST_OPEN_NS + day * DAY_NS + BARS_PER_DAY * HOUR
        )
    overlay = PropAccountOverlay(
        ruleset=RULESET,
        phase=RULESET.phases[0],
        root="ES",
        tick_micro=TICK,
        session_close_ns=session_close,
        start_day=dt.date(2024, 1, 7),
    )
    marks_at: dict[int, AccountMarks] = {}
    for day in range(days):
        for slot in range(BARS_PER_DAY):
            index = day * BARS_PER_DAY + slot
            open_ns = FIRST_OPEN_NS + day * DAY_NS + slot * HOUR
            close_ns = open_ns + 30 * MINUTE
            if session_close[index] != 0:
                close_ns = int(session_close[index])
            cents = closes[day + 1] if slot else intraday[day]
            marks = AccountMarks(
                bar=index,
                open_time_ns=open_ns,
                close_time_ns=close_ns,
                open_ticks=20_000,
                high_ticks=20_000,
                low_ticks=20_000,
                close_ticks=20_000,
                position=0,
                balance_micro=cents * 10_000,  # one cent is 10,000 micro-dollars
                cost_basis_ticks=0,
                tick_micro=TICK,
            )
            marks_at[index] = marks
            overlay.begin_bar(index, marks)
            if slot == 0:
                overlay.fill(index, marks, 1, 20_000, "entry", open_ns)
            overlay.end_bar(index, marks)

    for event in overlay.events:
        if event.kind != "pass":
            continue
        marks = marks_at[event.bar]
        failing = [
            evaluator.rule_id
            for evaluator in overlay.pass_conditions
            if not evaluator.pass_ok(marks)
        ]
        assert failing == [], f"attempt passed at bar {event.bar} while {failing} failed"
        # an ``evaluated: eod`` target is present, so only the rule-day's last bar may pass
        assert event.bar % BARS_PER_DAY == BARS_PER_DAY - 1


def test_the_fixture_is_the_shape_that_used_to_pass_early() -> None:
    """Guard the property's premise: an EOD target and an intraday (frequency-less) minimum."""
    frequencies = [rl.pass_frequency(rule) for rule in RULESET.phases[0].pass_conditions]
    assert frequencies.count("eod") == 1
    assert frequencies.count("intraday") >= 1
    assert Decimal(RULESET.phases[0].pass_conditions[0].amount_usd) > 0

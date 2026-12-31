"""A balance-dependent news contract cap in the overlay and through both ADR-0116 paths.

The rule is the $50K XFA Tier 1 micro table: a floor rung of 1 micro (0.1 weight) and a 3-micro
rung above $2,000 (0.3 weight), with ``comparison: '>'`` so $2,000.00 exactly stays in the lower
rung. The micro's weight is 0.1, so a 0.3 cap admits 3 MES contracts and a 0.1 cap admits 1.
Every expected number is arithmetic written in the test.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import numpy as np
import polars as pl

from crucible.data.cme_session_table import cme_session_table
from crucible.data.cme_sessions import SessionCalendar
from crucible.data.contracts import ROLL_SCHEMA
from crucible.data.futures_specs import FuturesContractSpec
from crucible.execution.futures_sim import CostSchedule, ExecutionPolicy
from crucible.execution.interfaces import AccountMarks
from crucible.prop import attempt as attempt_module
from crucible.prop.attempt import _reference_path, simulate_attempt
from crucible.prop.news import NewsEvent
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.rules_schema import ScalingStep
from crucible.prop.ruleset import Attribution, PropRuleset

TICK = 12_500_000
_NS = 1_000_000_000
_MIN = 60 * _NS
CALENDAR = SessionCalendar(cme_session_table(), "ES")
MES = FuturesContractSpec(
    "MES", Decimal("0.25"), Decimal("5"), "USD", "CME", "synthetic test spec", dt.date(2020, 1, 1)
)
COSTS = CostSchedule(commission=Decimal("2.00"))
SOURCE = Attribution(
    url="https://example.invalid/synthetic-rules",
    quote="Synthetic rule value invented for a test, not a real firm's rule",
    snapshot_sha256="0" * 64,
    retrieved_at=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
    synthetic=True,
)
COMPONENTS = {
    name: {"status": "included", "evidence": "official_quote", "text": "SYNTHETIC TEST VALUE"}
    for name in ("exchange", "clearing", "nfa", "other")
}
LADDER = (
    ScalingStep(max_contracts=Decimal("0.1")),
    ScalingStep(min_balance_usd=Decimal("2000"), max_contracts=Decimal("0.3")),
)


def _ruleset(*, instruments: list[dict[str, str]], starting_balance: str) -> PropRuleset:
    source = SOURCE.model_dump(mode="json")
    rule = {
        "kind": "news_restriction",
        "rule_id": "tier1_news_micro_contract_caps",
        "event_types": ["FOMC"],
        "instruments": [item["root"] for item in instruments],
        "pre_minutes": 5,
        "post_minutes": 5,
        "scope": "new_entries",
        "flatten": "none",
        "effect": "contract_cap",
        "cap_ladder": [step.model_dump(mode="json") for step in LADDER],
        "comparison": ">",
        "action": "block_entries",
        "source": source,
        "evidence": "official_quote",
    }
    return PropRuleset.model_validate(
        {
            "schema_version": 2,
            "ruleset_id": "synthetic-news-ladder",
            "version": 1,
            "firm": "SyntheticFirm A",
            "program": "Synthetic Funded",
            "account_size_usd": "50000",
            "as_of": "2024-01-01",
            "effective_from": "2024-01-01",
            "instruments": instruments,
            "reset": {"time": "17:00:00", "tz": "America/Chicago"},
            "commissions": {
                "status": "known",
                "components": COMPONENTS,
                "per_side_usd": {item["root"]: "0.61" for item in instruments},
                "platform": None,
                "source": source,
            },
            "conflicts": [],
            "phases": [
                {
                    "phase_id": "funded",
                    "kind": "funded",
                    "starting_balance_usd": starting_balance,
                    "rules": [rule],
                    "pass_conditions": [],
                    "fees": [],
                }
            ],
        }
    )


def _marks(balance: str, *, open_ns: int, close_ns: int, bar: int = 0) -> AccountMarks:
    return AccountMarks(
        bar=bar,
        open_time_ns=open_ns,
        close_time_ns=close_ns,
        open_ticks=5000,
        high_ticks=5000,
        low_ticks=5000,
        close_ticks=5000,
        position=0,
        balance_micro=int(Decimal(balance) * 1_000_000),
        cost_basis_ticks=0,
        tick_micro=TICK,
    )


# Timestamps: day 1 bar sits in rule-day 2024-01-08 (18:00 CT), day 2 bar in rule-day 2024-01-09.
_DAY1_OPEN = int(dt.datetime(2024, 1, 9, 0, 0, tzinfo=dt.UTC).timestamp()) * _NS
_DAY1_CLOSE = _DAY1_OPEN + _MIN
_DAY2_OPEN = int(dt.datetime(2024, 1, 10, 0, 0, tzinfo=dt.UTC).timestamp()) * _NS
_DAY2_CLOSE = _DAY2_OPEN + _MIN
_EVENT1 = _DAY1_OPEN + 30 * _NS  # inside the hour bar's 10-minute window
_EVENT2 = _DAY2_OPEN + 30 * _NS


def _news_overlay(starting_balance: str) -> PropAccountOverlay:
    ruleset = _ruleset(
        instruments=[{"root": "MES", "contract_weight": "0.1"}],
        starting_balance=starting_balance,
    )
    events = (
        NewsEvent("cpi-1", "FOMC", _EVENT1, time_known=True),
        NewsEvent("cpi-2", "FOMC", _EVENT2, time_known=True),
    )
    return PropAccountOverlay(
        ruleset=ruleset,
        phase=ruleset.phases[0],
        root="MES",
        tick_micro=1_250_000,
        session_close_ns=np.asarray([_DAY1_CLOSE, _DAY2_CLOSE], dtype=np.int64),
        start_day=dt.date(2024, 1, 8),
        news_events=events,
        news_covered=True,
    )


def test_micros_share_the_weight_and_the_cap_rises_only_at_the_next_rule_day() -> None:
    """Start at $0 (floor 0.1 -> 1 micro); close day 1 at $2,500 (0.3 -> 3 micros on day 2)."""
    overlay = _news_overlay("0")
    day1 = _marks("0", open_ns=_DAY1_OPEN, close_ns=_DAY1_CLOSE, bar=0)
    assert overlay.begin_bar(0, day1) is None
    # inside the Tier 1 window a request for 5 micros is clipped to the floor rung: 1
    assert overlay.admit(0, day1, 5) == 1
    resize = [record for record in overlay.events if record.kind == "resize"]
    assert [(record.requested, record.allowed) for record in resize] == [(5, 1)]
    # day 1 closes at $2,500: the close chooses the 3-micro rung for the WHOLE next rule-day
    close = _marks("2500", open_ns=_DAY1_OPEN, close_ns=_DAY1_CLOSE, bar=0)
    overlay.end_bar(0, close)

    day2 = _marks("2500", open_ns=_DAY2_OPEN, close_ns=_DAY2_CLOSE, bar=0)
    assert overlay.begin_bar(1, day2) is None
    # 0.3 cap / 0.1 weight = 3 contracts (three micros sharing the 0.1 weight)
    assert overlay.admit(1, day2, 5) == 3
    resizes = [record for record in overlay.events if record.kind == "resize"]
    assert [(record.requested, record.allowed) for record in resizes] == [(5, 1), (5, 3)]


def test_the_cap_does_not_rise_inside_the_day_when_the_balance_rises() -> None:
    """On day 2 the balance jumps to $3,000 inside the day; the 0.3 cap holds until day 3."""
    overlay = _news_overlay("2500")
    day2 = _marks("2500", open_ns=_DAY2_OPEN, close_ns=_DAY2_CLOSE, bar=0)
    assert overlay.begin_bar(0, day2) is None
    assert overlay.admit(0, day2, 5) == 3
    # a mid-day balance jump is only read when the rule-day closes
    rich = _marks("3000", open_ns=_DAY2_OPEN, close_ns=_DAY2_CLOSE, bar=0)
    # before the close the rung is still the starting balance's rung ($2,500 -> 0.3)
    assert overlay.admit(0, rich, 5) == 3
    overlay.end_bar(0, rich)
    assert overlay.admit(0, rich, 5) == 3


def test_snapshot_restore_preserves_the_ladder_limit_and_next_limit() -> None:
    """A snapshot taken after the close restores the chosen next rung for the next rule-day."""
    overlay = _news_overlay("0")
    day1 = _marks("0", open_ns=_DAY1_OPEN, close_ns=_DAY1_CLOSE, bar=0)
    assert overlay.begin_bar(0, day1) is None
    assert overlay.admit(0, day1, 5) == 1
    overlay.end_bar(0, _marks("2500", open_ns=_DAY1_OPEN, close_ns=_DAY1_CLOSE, bar=0))
    state = overlay.snapshot()

    clone = _news_overlay("0")
    clone.restore(state)
    assert clone.snapshot() == state
    evaluator = next(rule for rule in clone.rules if rule.kind == "news_restriction")
    assert evaluator.limit == Decimal("0.1")  # type: ignore[attr-defined]
    assert evaluator.next_limit == Decimal("0.3")  # type: ignore[attr-defined]
    day2 = _marks("2500", open_ns=_DAY2_OPEN, close_ns=_DAY2_CLOSE, bar=0)
    assert clone.begin_bar(1, day2) is None
    assert clone.admit(1, day2, 5) == 3


def _bars_day(day: dt.date, prices: list[float]) -> pl.DataFrame:
    ends = CALENDAR.session(day).bar_ends(3600)
    assert len(ends) == len(prices)
    return pl.DataFrame(
        {
            "event_time": list(ends),
            "open": prices,
            "high": prices,
            "low": prices,
            "close": prices,
            "contract": ["ESM4"] * len(prices),
        }
    )


def test_fast_and_reference_paths_match_on_the_news_cap_ladder() -> None:
    """ADR-0116: the fast path, the direct context path and the reference path are identical."""
    day1 = dt.date(2024, 6, 3)
    day2 = dt.date(2024, 6, 4)
    bars = pl.concat(
        [
            _bars_day(day1, [5000.0] * 21 + [5120.0, 5120.0]),
            _bars_day(day2, [5120.0] * 23),
        ]
    )
    # day 1 enters at bar 1 (clipped to the floor rung: 1 micro), exits at bar 21 (+$600 on one
    # MES micro: 120 points x $5, so the balance clears $2,000); day 2 enters again and is clipped
    # to the 3-micro rung
    targets = pl.DataFrame(
        {
            "event_time": bars["event_time"],
            "target": pl.Series([5] * 20 + [0] * 3 + [5] * 23, dtype=pl.Int64),
        }
    )
    # one Tier 1 event inside each day's entry bar (day-1 bar 1, day-2 bar 1 = bar 24 overall)
    event1 = int(bars["event_time"][1]) - 30 * _NS
    event2 = int(bars["event_time"][24]) - 30 * _NS
    events = (
        NewsEvent("fomc-1", "FOMC", event1, time_known=True),
        NewsEvent("fomc-2", "FOMC", event2, time_known=True),
    )
    ruleset = _ruleset(
        instruments=[{"root": "MES", "contract_weight": "0.1"}], starting_balance="1500"
    )
    common: dict[str, object] = {
        "bars": bars,
        "targets": targets,
        "rolls": pl.DataFrame(schema=ROLL_SCHEMA),
        "spec": MES,
        "costs": COSTS,
        "ruleset": ruleset,
        "start_trade_date": day1,
        "max_horizon_days": 2,
        "calendar": CALENDAR,
        "execution_mode": "manual",
        "policy": ExecutionPolicy(bar_seconds=3600),
        "news_events": events,
        "news_coverage": ((0, 2**62),),
    }
    fast = simulate_attempt(**common)  # type: ignore[arg-type]
    direct = simulate_attempt(**common)  # type: ignore[arg-type]
    assert attempt_module._fast_path_enabled() is True
    with _reference_path():
        reference = simulate_attempt(**common)  # type: ignore[arg-type]
    assert fast == reference
    assert direct == reference
    # the rule actually clipped: day-1 rung 1 (floor, starting $1,500), day-2 rung 3 (the close
    # cleared $2,000). The 10-minute event window overlaps two hourly bars, so each day resizes
    # twice, with the same rung both times.
    resizes = [
        (event.requested, event.allowed) for event in fast.overlay_events if event.kind == "resize"
    ]
    assert resizes == [(5, 1), (5, 1), (5, 3), (5, 3)]

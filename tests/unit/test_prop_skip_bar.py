"""Unit tests for ``PropAccountOverlay.nothing_can_happen`` (ADR-0116).

The fast path skips a flat bar only when every rule and simulator state the bar could touch is
unchanged. These hand-computed cases pin the edge boundaries the predicate must never skip: a
rule-day change, an early-close or halt segment boundary (ADR-0115), an order working while flat
and a forced-flat clock that is due.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

import numpy as np

from crucible.data.cme_session_table import cme_session_table
from crucible.data.cme_sessions import SessionCalendar
from crucible.execution.interfaces import AccountMarks
from crucible.prop import rules as rl
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.ruleset import Attribution, PropRuleset

NS = 1_000_000_000
MINUTE = 60 * NS
TICK_MICRO = 12_500_000
CHICAGO = ZoneInfo("America/Chicago")
CALENDAR = SessionCalendar(cme_session_table(), "ES")


def _source() -> dict[str, object]:
    return Attribution(
        url="https://example.invalid/synthetic-rules",
        quote="Synthetic rule value invented for a test, not a real firm's rule",
        snapshot_sha256="0" * 64,
        retrieved_at=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
        synthetic=True,
    ).model_dump(mode="json")


def _ruleset(rules: list[dict[str, object]] | None = None) -> PropRuleset:
    source = _source()
    rules = rules or []
    for rule in rules:
        rule.setdefault("source", source)
        rule.setdefault("evidence", "official_quote")
    return PropRuleset.model_validate(
        {
            "schema_version": 2,
            "ruleset_id": "synthetic-skip-bar",
            "version": 1,
            "firm": "SyntheticFirm A",
            "program": "Synthetic Evaluation",
            "account_size_usd": "50000",
            "as_of": "2024-01-01",
            "effective_from": "2024-01-01",
            "instruments": [{"root": "ES", "contract_weight": "1"}],
            "reset": {"time": "17:00:00", "tz": "America/Chicago"},
            "commissions": {
                "status": "known",
                "components": {
                    name: {
                        "status": "included",
                        "evidence": "official_quote",
                        "text": "SYNTHETIC TEST VALUE",
                    }
                    for name in ("exchange", "clearing", "nfa", "other")
                },
                "per_side_usd": {"ES": "2.00"},
                "platform": None,
                "source": source,
            },
            "conflicts": [],
            "not_modeled": [],
            "phases": [
                {
                    "phase_id": "evaluation",
                    "kind": "evaluation",
                    "starting_balance_usd": "50000",
                    "rules": rules,
                    "pass_conditions": [],
                    "fees": [],
                }
            ],
        }
    )


def _chicago(day: dt.date, hour: int, minute: int) -> int:
    stamp = dt.datetime.combine(day, dt.time(hour, minute), tzinfo=CHICAGO)
    return int(stamp.timestamp()) * NS


def _marks(open_ns: int, close_ns: int, *, bar: int = 0) -> AccountMarks:
    return AccountMarks(
        bar=bar,
        open_time_ns=open_ns,
        close_time_ns=close_ns,
        open_ticks=20_000,
        high_ticks=20_000,
        low_ticks=20_000,
        close_ticks=20_000,
        position=0,
        balance_micro=rl.micro(Decimal("50000")),
        cost_basis_ticks=0,
        tick_micro=TICK_MICRO,
    )


def _started_overlay(
    rules: list[dict[str, object]] | None,
    session_close_ns: list[int],
    *,
    begin_open_ns: int,
    begin_close_ns: int,
    start_day: dt.date,
) -> PropAccountOverlay:
    ruleset = _ruleset(rules)
    overlay = PropAccountOverlay(
        ruleset=ruleset,
        phase=ruleset.phases[0],
        root="ES",
        tick_micro=TICK_MICRO,
        session_close_ns=np.asarray(session_close_ns, dtype=np.int64),
        start_day=start_day,
    )
    overlay.begin_bar(0, _marks(begin_open_ns, begin_close_ns))
    return overlay


def _rule_day(open_ns: int) -> int:
    return rl.local_day(open_ns, dt.time(17, 0), "America/Chicago")


def test_a_flat_bar_inside_a_rule_day_is_a_noop() -> None:
    day = dt.date(2024, 6, 3)
    open_ns, close_ns = _chicago(day, 10, 0), _chicago(day, 10, 1)
    session_close = _chicago(day, 16, 0)
    overlay = _started_overlay(
        None,
        [session_close, session_close],
        begin_open_ns=open_ns - MINUTE,
        begin_close_ns=open_ns,
        start_day=day,
    )
    assert overlay.nothing_can_happen(
        1,
        open_ns,
        close_ns,
        rule_day=_rule_day(open_ns),
        segment_boundary=False,
        position=0,
        has_pending_order=False,
        blocked=None,
        decided=0,
        has_roll=False,
    )


def test_a_rule_day_boundary_is_never_skipped() -> None:
    day = dt.date(2024, 6, 3)
    open_ns, close_ns = _chicago(day, 16, 0), _chicago(day, 16, 1)
    overlay = _started_overlay(
        None,
        [0, 0],
        begin_open_ns=_chicago(day, 10, 0),
        begin_close_ns=_chicago(day, 10, 1),
        start_day=day,
    )
    next_rule_day = rl.local_day(_chicago(day, 17, 0), dt.time(17, 0), "America/Chicago")
    assert next_rule_day != overlay.day
    assert not overlay.nothing_can_happen(
        1,
        open_ns,
        close_ns,
        rule_day=next_rule_day,
        segment_boundary=False,
        position=0,
        has_pending_order=False,
        blocked=None,
        decided=0,
        has_roll=False,
    )


def test_an_order_working_while_flat_is_never_skipped() -> None:
    day = dt.date(2024, 6, 3)
    open_ns, close_ns = _chicago(day, 10, 0), _chicago(day, 10, 1)
    overlay = _started_overlay(
        None,
        [0, 0],
        begin_open_ns=open_ns - MINUTE,
        begin_close_ns=open_ns,
        start_day=day,
    )
    common = {
        "open_time_ns": open_ns,
        "close_time_ns": close_ns,
        "rule_day": _rule_day(open_ns),
        "segment_boundary": False,
        "position": 0,
        "has_roll": False,
    }
    assert not overlay.nothing_can_happen(
        1, has_pending_order=True, blocked=None, decided=0, **common
    )
    # a strategy target on a flat, unlocked account is a new order: never a no-op
    assert not overlay.nothing_can_happen(
        1, has_pending_order=False, blocked=None, decided=1, **common
    )
    # a locked account whose decided target still equals the lock does nothing
    assert overlay.nothing_can_happen(1, has_pending_order=False, blocked=1, decided=1, **common)
    # a different target clears the lock: a state change, never skipped
    assert not overlay.nothing_can_happen(
        1, has_pending_order=False, blocked=1, decided=0, **common
    )


def test_an_early_close_segment_boundary_is_never_skipped() -> None:
    day = dt.date(2024, 7, 3)  # early close at 12:15 Chicago, one segment
    session = CALENDAR.sessions(day, day)[0]
    assert len(session.segments) == 1
    assert session.close_ns == _chicago(day, 12, 15)
    close_ns = session.close_ns
    open_ns = close_ns - MINUTE
    overlay = _started_overlay(
        None,
        [close_ns],
        begin_open_ns=open_ns - MINUTE,
        begin_close_ns=open_ns,
        start_day=day,
    )
    # the bar ending at the early close is the rule-day's last bar: EOD rules must run
    assert not overlay.nothing_can_happen(
        0,
        open_ns,
        close_ns,
        rule_day=_rule_day(open_ns),
        segment_boundary=True,
        position=0,
        has_pending_order=False,
        blocked=None,
        decided=0,
        has_roll=False,
    )


def test_a_halt_segment_boundary_is_never_skipped() -> None:
    day = dt.date(2024, 2, 20)  # Presidents Day: morning segment ends at the holiday halt
    session = CALENDAR.sessions(day, day)[0]
    assert len(session.segments) == 2
    halt_ns = session.segments[0][1]
    open_ns = halt_ns - MINUTE
    overlay = _started_overlay(
        None,
        [session.close_ns],
        begin_open_ns=halt_ns - 2 * MINUTE,
        begin_close_ns=open_ns,
        start_day=day,
    )
    common = {
        "open_time_ns": open_ns,
        "close_time_ns": halt_ns,
        "rule_day": _rule_day(open_ns),
        "position": 0,
        "has_pending_order": False,
        "blocked": None,
        "decided": 0,
        "has_roll": False,
    }
    assert not overlay.nothing_can_happen(0, segment_boundary=True, **common)


def test_a_fixed_flat_by_at_a_holiday_halt_edge_is_never_skipped() -> None:
    """The 15:10 CT fixed clock falls inside the 12:00-17:00 Labor Day halt (ADR-0125).

    The rule's effective flat instant is the 12:00 halt edge, so the last bar before the halt
    (11:59-12:00) is not a no-op until the rule has fired; after it fires (``flat_done`` set for
    the day) a flat, unchanged bar may be skipped again.
    """
    day = dt.date(2024, 9, 3)
    session = CALENDAR.session(day)
    halt_edge = session.segments[0][1]
    rule = {
        "kind": "flat_by",
        "rule_id": "flat_1510",
        "time": "15:10:00",
        "tz": "America/Chicago",
        "reopen": "17:00:00",
        "comparison": ">=",
        "action": "auto_liquidate",
    }
    ruleset = _ruleset([rule])
    overlay = PropAccountOverlay(
        ruleset=ruleset,
        phase=ruleset.phases[0],
        root="ES",
        tick_micro=TICK_MICRO,
        session_close_ns=np.asarray([session.close_ns], dtype=np.int64),
        start_day=day,
        trade_date_ordinals=np.asarray([day.toordinal()], dtype=np.int64),
        session_segments={day.toordinal(): session.segments},
    )
    open_ns, close_ns = halt_edge - MINUTE, halt_edge
    overlay.begin_bar(0, _marks(open_ns, close_ns))
    common = {
        "open_time_ns": open_ns,
        "close_time_ns": close_ns,
        "rule_day": overlay.day,
        "segment_boundary": False,
        "position": 0,
        "has_pending_order": False,
        "blocked": None,
        "decided": 0,
        "has_roll": False,
    }
    assert not overlay.nothing_can_happen(0, **common)
    overlay.flat_done["flat_1510"] = rl.local_day(open_ns, dt.time(0, 0), "America/Chicago")
    assert overlay.nothing_can_happen(0, **common)


def test_a_pending_flat_by_clock_is_never_skipped() -> None:
    day = dt.date(2024, 6, 3)
    rule = {
        "kind": "flat_by",
        "rule_id": "flat_clock",
        "time": "15:10:00",
        "tz": "America/Chicago",
        "comparison": ">=",
        "action": "auto_liquidate",
    }
    open_ns, close_ns = _chicago(day, 15, 9), _chicago(day, 15, 10)
    overlay = _started_overlay(
        [rule],
        [0, 0],
        begin_open_ns=_chicago(day, 9, 0),
        begin_close_ns=_chicago(day, 9, 1),
        start_day=day,
    )
    common = {
        "open_time_ns": open_ns,
        "close_time_ns": close_ns,
        "rule_day": _rule_day(open_ns),
        "segment_boundary": False,
        "position": 0,
        "has_pending_order": False,
        "blocked": None,
        "decided": 0,
        "has_roll": False,
    }
    assert not overlay.nothing_can_happen(1, **common)
    day_key = rl.local_day(open_ns, dt.time(0, 0), "America/Chicago")
    overlay.flat_done["flat_clock"] = day_key
    assert overlay.nothing_can_happen(1, **common)


def test_a_session_relative_flat_by_clock_is_never_skipped() -> None:
    day = dt.date(2024, 6, 3)
    rule = {
        "kind": "flat_by",
        "rule_id": "flat_close",
        "minutes_before_session_end": 60,
        "comparison": ">=",
        "action": "fail",
    }
    session_close = _chicago(day, 16, 0)
    close_ns = session_close - 60 * MINUTE
    open_ns = close_ns - MINUTE
    overlay = _started_overlay(
        [rule],
        [session_close, session_close],
        begin_open_ns=_chicago(day, 9, 0),
        begin_close_ns=_chicago(day, 9, 1),
        start_day=day,
    )
    assert not overlay.nothing_can_happen(
        1,
        open_ns,
        close_ns,
        rule_day=_rule_day(open_ns),
        segment_boundary=False,
        position=0,
        has_pending_order=False,
        blocked=None,
        decided=0,
        has_roll=False,
    )

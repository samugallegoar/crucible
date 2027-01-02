"""Drawdown, limits, fees and reporting fixes (ADR-0125/ADR-0126), hand-computed.

Cases:

- C1: a flat exit at the open after a favourable gap realises equity into the intraday trailing
  high-water mark; the bar's high after the exit is not a price the flat position held.
- C2: ``action: reject`` refuses an increase or a flip and keeps the position; reductions and
  closes are allowed.
- C3: a fixed ``flat_by`` instant inside a scheduled halt flattens at the last bar before the halt
  and blocks entries until the reopen.
- C4: an ``at_pass`` fee is charged when the EVALUATION passed (not when the last phase did), and
  a fee promotion still applies.
- C5: an attempt that fails a later evaluation phase reports no days_to_pass.
- C7: one breach is recorded once, a soft consequence never replaces a hard failure, and
  ``breach_time_ns`` is the fill or gap instant.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl

from crucible.data.cme_session_table import cme_session_table
from crucible.data.cme_sessions import SessionCalendar
from crucible.data.contracts import ROLL_SCHEMA
from crucible.data.exchange_fees import ParticipantProfile
from crucible.data.futures_specs import futures_spec
from crucible.execution.futures_sim import CostSchedule, simulate_futures
from crucible.execution.interfaces import AccountMarks
from crucible.prop.attempt import simulate_attempt
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.ruleset import Attribution, PropRuleset

NS = 1_000_000_000
MIN = 60 * NS
TICK = 12_500_000
CALENDAR = SessionCalendar(cme_session_table(), "ES")
CHI = ZoneInfo("America/Chicago")


def _source() -> dict[str, object]:
    return Attribution(
        url="https://example.invalid/synthetic-rules",
        quote="Synthetic rule value invented for a test, not a real firm's rule",
        snapshot_sha256="0" * 64,
        retrieved_at=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
        synthetic=True,
    ).model_dump(mode="json")


def _rule(rule: dict[str, object]) -> dict[str, object]:
    return {"source": _source(), "evidence": "official_quote", **rule}


def _ruleset(
    rules: list[dict[str, object]],
    *,
    pass_conditions: list[dict[str, object]] | None = None,
    starting: str = "50000",
    kind: str = "evaluation",
    fees: list[dict[str, object]] | None = None,
) -> PropRuleset:
    source = _source()
    return PropRuleset.model_validate(
        {
            "schema_version": 2,
            "ruleset_id": "synthetic-limits-fees",
            "version": 1,
            "firm": "SyntheticFirm A",
            "program": "Synthetic Evaluation",
            "account_size_usd": starting,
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
            "phases": [
                {
                    "phase_id": "phase",
                    "kind": kind,
                    "starting_balance_usd": starting,
                    "rules": [_rule(rule) for rule in rules],
                    "pass_conditions": [_rule(rule) for rule in (pass_conditions or [])],
                    "fees": [_rule(rule) for rule in (fees or [])],
                }
            ],
        }
    )


def _chicago(day: dt.date, hour: int, minute: int = 0) -> int:
    return int(dt.datetime.combine(day, dt.time(hour, minute), tzinfo=CHI).timestamp()) * NS


def _marks(
    bar: int,
    balance: int,
    *,
    open_ns: int = 0,
    close_ns: int = 0,
    position: int = 0,
    open_ticks: int = 20_000,
    high_ticks: int = 20_000,
    low_ticks: int = 20_000,
    close_ticks: int = 20_000,
    cost_basis_ticks: int = 0,
) -> AccountMarks:
    return AccountMarks(
        bar=bar,
        open_time_ns=open_ns,
        close_time_ns=close_ns,
        open_ticks=open_ticks,
        high_ticks=high_ticks,
        low_ticks=low_ticks,
        close_ticks=close_ticks,
        position=position,
        balance_micro=balance,
        cost_basis_ticks=cost_basis_ticks,
        tick_micro=TICK,
    )


def _overlay(
    ruleset: PropRuleset,
    *,
    bars: int = 1,
    close_ns: list[int] | None = None,
    trade_dates: list[dt.date] | None = None,
    start_day: dt.date = dt.date(2024, 1, 8),
    segments: dict[int, tuple[tuple[int, int], ...]] | None = None,
    payout_policy: str = "none",
) -> PropAccountOverlay:
    return PropAccountOverlay(
        ruleset=ruleset,
        phase=ruleset.phases[0],
        root="ES",
        tick_micro=TICK,
        session_close_ns=np.asarray(close_ns or [0] * bars, dtype=np.int64),
        start_day=start_day,
        payout_policy=payout_policy,
        trade_date_ordinals=(
            None if trade_dates is None else [day.toordinal() for day in trade_dates]
        ),
        session_segments=segments,
    )


def _session_bars(days: list[dt.date]) -> pl.DataFrame:
    """Three bars per session: 09:01, 09:02 and the closing bar at 16:00 Chicago."""
    rows: list[dict[str, object]] = []
    for day in days:
        session = CALENDAR.session(day)
        for stamp in (_chicago(day, 9, 1), _chicago(day, 9, 2), session.close_ns):
            rows.append(
                {
                    "event_time": stamp,
                    "open": 4800.0,
                    "high": 4800.0,
                    "low": 4800.0,
                    "close": 4800.0,
                    "contract": "ESM4",
                }
            )
    return pl.DataFrame(rows)


def _attempt(
    ruleset: PropRuleset,
    days: list[dt.date],
    *,
    profile: ParticipantProfile | None = None,
):
    bars = _session_bars(days)
    targets = pl.DataFrame(
        {"event_time": bars["event_time"], "target": pl.Series([0] * bars.height, dtype=pl.Int64)}
    )
    return simulate_attempt(
        bars=bars,
        targets=targets,
        rolls=pl.DataFrame(schema=ROLL_SCHEMA),
        spec=futures_spec("ES"),
        costs=CostSchedule(commission=Decimal("2.00")),
        ruleset=ruleset,
        start_trade_date=days[0],
        max_horizon_days=30,
        calendar=CALENDAR,
        execution_mode="manual",
        profile=profile,
    )


def _fractal_bars(prices: list[tuple[float, float, float, float]]) -> pl.DataFrame:
    start = int(dt.datetime(2024, 6, 12, 15, 0, tzinfo=dt.UTC).timestamp()) * NS
    return pl.DataFrame(
        {
            "event_time": [start + i * MIN for i in range(len(prices))],
            "open": [float(row[0]) for row in prices],
            "high": [float(row[1]) for row in prices],
            "low": [float(row[2]) for row in prices],
            "close": [float(row[3]) for row in prices],
            "contract": ["ESH4"] * len(prices),
        }
    )


# --------------------------------------------------------------------------------- C1


def test_intraday_trailing_hwm_counts_the_equity_realised_at_the_exit_fill() -> None:
    """ES, 1 contract, tick $12.50, commission $2.00, 1-tick spread + 1-tick slippage.

    Per side cost = 2.00 + (0.5 + 1) * 12.50 = 20.75.
    Entry at 5,000.00: balance 49,979.25, hwm 50,000.00.
    Exit at bar 2 open 5,020.00: +20 x 50 = +1,000, less 20.75 -> balance 50,958.50; the flat
    exit realises 50,958.50 into the intraday hwm (bar 2's 5,100 high is not a price the flat
    account held). Threshold = 50,958.50 - 2,500 = 48,458.50.
    Re-entry at 5,020.00 costs 20.75 -> balance 50,937.75; bar 3 low 4,970.25 gives equity
    50,937.75 - 49.75 x 50 = 48,450.25 <= 48,458.50 -> fail at that low (breach price 4,970.25).
    Without the realised hwm the threshold would be 48,437.75 and the engine would stay running.
    """
    ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "trailing_drawdown",
                    "rule_id": "trail",
                    "amount_usd": "2500",
                    "mode": "intraday",
                    "evaluated": "intraday",
                    "basis": "equity",
                    "hwm_basis": "equity",
                    "comparison": "<=",
                    "action": "fail",
                }
            )
        ]
    )
    bars = _fractal_bars(
        [
            (5000, 5000, 5000, 5000),
            (5000, 5000, 5000, 5000),
            (5020, 5100, 5020, 5020),
            (5020, 5020, 4970.25, 5000),
        ]
    )
    targets = pl.DataFrame(
        {"event_time": bars["event_time"], "target": pl.Series([1, 0, 1, 1], dtype=pl.Int64)}
    )
    overlay = _overlay(ruleset, bars=4, payout_policy="none")
    result = simulate_futures(
        bars=bars,
        targets=targets,
        rolls=pl.DataFrame(schema=ROLL_SCHEMA),
        spec=futures_spec("ES"),
        costs=CostSchedule(commission=Decimal("2.00")),
        initial_capital=Decimal("50000"),
        account=overlay,
    )
    assert overlay.outcome == "fail"
    assert overlay.breached_rule == "trail"
    assert [
        (row["kind"], row["quantity"], row["price"])
        for row in result.fills.select(["kind", "quantity", "price"]).iter_rows(named=True)
    ] == [
        ("signal", 1, Decimal("5000.000000")),
        ("signal", -1, Decimal("5020.000000")),
        ("signal", 1, Decimal("5020.000000")),
        ("liquidation", -1, Decimal("4970.250000")),
    ]


# --------------------------------------------------------------------------------- C2


def test_action_reject_refuses_an_increase_or_flip_and_allows_reductions() -> None:
    """Limit 1, ``action: reject``, position 3: 2 (reduction) is allowed, 4 (increase) and -2
    (flip) keep 3, and 0 (close) is allowed."""
    ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "max_contracts",
                    "rule_id": "size",
                    "limit": "1",
                    "comparison": "<=",
                    "action": "reject",
                }
            )
        ]
    )
    close_ns = 1_704_758_460 * NS
    overlay = _overlay(ruleset, close_ns=[close_ns])
    book = _marks(0, 50_000_000_000, open_ns=close_ns - MIN, close_ns=close_ns, position=3)
    assert overlay.admit(0, book, 2) == 2  # reduction allowed even above the limit
    assert overlay.admit(0, book, 4) == 3  # increase refused, position kept
    assert overlay.admit(0, book, -2) == 3  # flip refused, position kept
    assert overlay.admit(0, book, 0) == 0  # close allowed


def test_a_rejected_order_never_liquidates_the_open_position_in_the_simulator() -> None:
    """Open 1 at 5,000, request 3 (limit 2, reject): no fill at the 5,100 bar."""
    ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "max_contracts",
                    "rule_id": "size",
                    "limit": "2",
                    "comparison": "<=",
                    "action": "reject",
                }
            )
        ]
    )
    bars = _fractal_bars(
        [
            (5000, 5000, 5000, 5000),
            (5000, 5000, 5000, 5000),
            (5100, 5100, 5100, 5100),
            (5200, 5200, 5200, 5200),
        ]
    )
    targets = pl.DataFrame(
        {"event_time": bars["event_time"], "target": pl.Series([1, 3, 3, 3], dtype=pl.Int64)}
    )
    overlay = _overlay(ruleset, bars=4, payout_policy="none")
    result = simulate_futures(
        bars=bars,
        targets=targets,
        rolls=pl.DataFrame(schema=ROLL_SCHEMA),
        spec=futures_spec("ES"),
        costs=CostSchedule(commission=Decimal("2.00")),
        initial_capital=Decimal("50000"),
        account=overlay,
    )
    assert result.fills["quantity"].to_list() == [1]
    assert result.bars["position"].to_list() == [0, 1, 1, 1]


# --------------------------------------------------------------------------------- C3


def test_a_fixed_flat_by_inside_a_holiday_halt_flattens_before_the_halt() -> None:
    """Labor Day 2024-09-03 segments: Sep 1 17:00-Sep 2 12:00 and Sep 2 17:00-Sep 3 16:00 CT.

    The 15:10 CT flat instant is inside the 12:00-17:00 halt, so the last bar before the halt
    (11:59-12:00) is forced flat and no entry is admitted until the 17:00 reopen.
    """
    tuesday = dt.date(2024, 9, 3)
    session = CALENDAR.session(tuesday)
    first_end = session.segments[0][1]
    second_start = session.segments[1][0]
    ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "flat_by",
                    "rule_id": "flat_1510",
                    "time": "15:10:00",
                    "tz": "America/Chicago",
                    "reopen": "17:00:00",
                    "comparison": ">=",
                    "action": "auto_liquidate",
                }
            )
        ]
    )
    overlay = _overlay(
        ruleset,
        bars=3,
        close_ns=[session.close_ns] * 3,
        trade_dates=[tuesday] * 3,
        start_day=tuesday,
        segments={tuesday.toordinal(): session.segments},
    )
    b0 = _marks(
        0, 50_000_000_000, open_ns=first_end - 2 * MIN, close_ns=first_end - MIN, position=1
    )
    assert overlay.begin_bar(0, b0) is None
    assert overlay.forced_flat(0, b0) is None  # the earlier bar is not yet the halt edge
    b1 = _marks(1, 50_000_000_000, open_ns=first_end - MIN, close_ns=first_end, position=1)
    assert overlay.begin_bar(1, b1) is None
    action = overlay.forced_flat(1, b1)
    assert action is not None
    assert action.kind == "liquidate"
    flat = _marks(1, 50_000_000_000, open_ns=first_end - MIN, close_ns=first_end)
    assert overlay.admit(1, flat, 1) == 0  # blocked from the halt edge to the reopen

    b2 = _marks(2, 50_000_000_000, open_ns=second_start, close_ns=second_start + MIN)
    assert overlay.begin_bar(2, b2) is None
    assert overlay.forced_flat(2, b2) is None  # already flat done for the day
    assert overlay.admit(2, b2, 1) == 1  # the 17:00 open is the reopen


# --------------------------------------------------------------------------------- C4/C5


def _two_phase_ruleset(*, promotion: bool = False) -> PropRuleset:
    source = _source()
    activation: dict[str, object] = {
        "kind": "fee",
        "rule_id": "activation",
        "fee_kind": "activation",
        "amount_usd": "99",
        "when": "at_pass",
        "comparison": ">=",
        "action": "charge",
    }
    if promotion:
        activation["promotions"] = [
            {
                "id": "half_activation",
                "field": "amount_usd",
                "value": "59",
                "starts_on": "2024-01-01",
                "ends_on": "2024-12-31",
                "purchase_on_or_after": "2024-01-01",
                "requires": {"account_purchase": "new"},
                "source": _source(),
            }
        ]
    return PropRuleset.model_validate(
        {
            "schema_version": 2,
            "ruleset_id": "synthetic-two-phase-fees",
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
            "phases": [
                {
                    "phase_id": "evaluation",
                    "kind": "evaluation",
                    "starting_balance_usd": "50000",
                    "rules": [],
                    "pass_conditions": [
                        _rule(
                            {
                                "kind": "profit_target",
                                "rule_id": "target",
                                "amount_usd": "0",
                                "basis": "balance",
                                "evaluated": "eod",
                                "comparison": ">=",
                                "action": "promote_phase",
                            }
                        )
                    ],
                    "fees": [
                        _rule(
                            {
                                "kind": "fee",
                                "rule_id": "eval_fee",
                                "fee_kind": "evaluation",
                                "amount_usd": "10",
                                "when": "at_start",
                                "comparison": ">=",
                                "action": "charge",
                            }
                        )
                    ],
                },
                {
                    "phase_id": "funded",
                    "kind": "funded",
                    "starting_balance_usd": "50000",
                    "rules": [
                        _rule(
                            {
                                "kind": "static_drawdown",
                                "rule_id": "max_loss",
                                "amount_usd": "500",
                                "basis": "equity",
                                "evaluated": "intraday",
                                "comparison": "<=",
                                "action": "fail",
                            }
                        )
                    ],
                    "pass_conditions": [],
                    "fees": [_rule(activation)],
                },
            ],
        }
    )


def test_at_pass_fee_charged_when_evaluation_passed_even_if_funded_is_censored() -> None:
    """The evaluation target 0 passes at the first close; the funded phase then censors at the
    data end. Activation 99 at_pass + evaluation 10 at_start = 109 total; the promoted fee is 59."""
    days = [dt.date(2024, 6, 12), dt.date(2024, 6, 13)]
    result = _attempt(_two_phase_ruleset(), days)
    assert [phase.outcome for phase in result.phase_outcomes] == ["pass", "censored"]
    assert result.outcome == "censored"
    assert result.fees.evaluation_usd == Decimal("10")
    assert result.fees.activation_usd == Decimal("99")
    assert result.fees.total_usd == Decimal("109")

    profile = ParticipantProfile.from_mapping(
        {"account_purchase": "new", "purchase_date": "2024-06-12"}
    )
    promoted = _attempt(_two_phase_ruleset(promotion=True), days, profile=profile)
    assert promoted.fees.activation_usd == Decimal("59")
    assert promoted.fees.total_usd == Decimal("69")


def test_an_attempt_that_fails_a_later_evaluation_phase_reports_no_days_to_pass() -> None:
    """Evaluation 1 passes at the first close; evaluation 2 fails at the second close.

    A zero static drawdown at 50,000 fails at the 50,000 close (50,000 <= 50,000); the attempt
    needs no trading days and reports no days_to_pass.
    """
    source = _source()
    ruleset = PropRuleset.model_validate(
        {
            "schema_version": 2,
            "ruleset_id": "synthetic-two-evaluations",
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
            "phases": [
                {
                    "phase_id": "evaluation_1",
                    "kind": "evaluation",
                    "starting_balance_usd": "50000",
                    "rules": [],
                    "pass_conditions": [
                        _rule(
                            {
                                "kind": "profit_target",
                                "rule_id": "target",
                                "amount_usd": "0",
                                "basis": "balance",
                                "evaluated": "eod",
                                "comparison": ">=",
                                "action": "promote_phase",
                            }
                        )
                    ],
                    "fees": [],
                },
                {
                    "phase_id": "evaluation_2",
                    "kind": "evaluation",
                    "starting_balance_usd": "50000",
                    "rules": [
                        _rule(
                            {
                                "kind": "static_drawdown",
                                "rule_id": "zero_dd",
                                "amount_usd": "0",
                                "basis": "balance",
                                "evaluated": "eod",
                                "comparison": "<=",
                                "action": "fail",
                            }
                        )
                    ],
                    "pass_conditions": [],
                    "fees": [],
                },
            ],
        }
    )
    result = _attempt(ruleset, [dt.date(2024, 6, 12), dt.date(2024, 6, 13)])
    assert [(phase.phase_id, phase.outcome) for phase in result.phase_outcomes] == [
        ("evaluation_1", "pass"),
        ("evaluation_2", "fail"),
    ]
    assert result.outcome == "fail"
    assert result.days_to_pass_trading is None
    assert result.days_to_pass_calendar is None


# --------------------------------------------------------------------------------- C7


def test_one_soft_breach_records_one_lock_and_the_gap_time_is_the_open() -> None:
    """A soft DLL at 49,000 is crossed at the fill's instant; the liquidation re-test and the
    simulator's ``breach_filled`` add no second lock. A gap breach is stamped at the bar's open,
    not its close."""
    ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "daily_loss",
                    "rule_id": "dll",
                    "amount_usd": "1000",
                    "reference": "day_start_balance",
                    "basis": "equity",
                    "evaluated": "intraday",
                    "comparison": "<=",
                    "action": "soft_lock_until_reset",
                    "reset": {"time": "17:00:00", "tz": "America/Chicago"},
                }
            )
        ]
    )
    close_ns = 1_704_758_460 * NS
    open_ns = close_ns - MIN
    fill_ns = open_ns + 123
    overlay = _overlay(ruleset, close_ns=[close_ns], payout_policy="none")
    opening = _marks(0, 50_000_000_000, open_ns=open_ns, close_ns=close_ns)
    assert overlay.begin_bar(0, opening) is None
    # long 1 at basis 20,000 ticks (5,000.00); at 19,000 ticks with tick value 1.00 equity is 49,000
    breached = _marks(
        0,
        50_000_000_000,
        open_ns=open_ns,
        close_ns=close_ns,
        position=1,
        cost_basis_ticks=20_000,
    )
    overlay.fill(0, breached, 1, 19_000, "liquidation", fill_ns)
    assert overlay.locked_by == "dll"
    assert overlay.breach_time_ns == fill_ns
    # the liquidation fill re-tests the same threshold: no duplicate lock
    liquidated = _marks(0, 49_000_000_000, open_ns=open_ns, close_ns=close_ns)
    overlay.fill(0, liquidated, -1, 19_000, "liquidation", fill_ns + 1)
    overlay.breach_filled(0, liquidated, 19_000, "dll", False)
    assert [e.kind for e in overlay.events if e.kind == "lock"] == ["lock"]

    # gap breach: the account carries a long into a bar that opens below the 49,500 threshold
    gap_ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "static_drawdown",
                    "rule_id": "max_loss",
                    "amount_usd": "500",
                    "basis": "equity",
                    "evaluated": "intraday",
                    "comparison": "<=",
                    "action": "fail",
                }
            )
        ]
    )
    gap = _overlay(gap_ruleset, close_ns=[close_ns], payout_policy="none")
    gap_open = 1_704_758_400 * NS
    gap_close = gap_open + MIN
    book = _marks(
        0,
        49_979_250_000,
        open_ns=gap_open,
        close_ns=gap_close,
        position=1,
        open_ticks=19_920,
        high_ticks=19_920,
        low_ticks=19_920,
        close_ticks=19_920,
        cost_basis_ticks=20_000,
    )
    assert gap.begin_bar(0, book) is not None
    assert gap.outcome == "fail"
    assert gap.breach_time_ns == gap_open


def test_a_soft_consequence_never_replaces_a_hard_failure_at_the_same_fill() -> None:
    """Soft DLL 1,000 (threshold 49,000) declared before hard static 1,005 (threshold 48,995):
    the liquidation fill leaves balance 48,971.00 <= 48,995, so the hard static rule wins and no
    lock is recorded."""
    ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "daily_loss",
                    "rule_id": "daily",
                    "amount_usd": "1000",
                    "reference": "day_start_balance",
                    "basis": "equity",
                    "evaluated": "intraday",
                    "comparison": "<=",
                    "action": "soft_lock_until_reset",
                    "reset": {"time": "17:00:00", "tz": "America/Chicago"},
                }
            ),
            _rule(
                {
                    "kind": "static_drawdown",
                    "rule_id": "static",
                    "amount_usd": "1005",
                    "basis": "equity",
                    "evaluated": "intraday",
                    "comparison": "<=",
                    "action": "fail",
                }
            ),
        ]
    )
    close_ns = 1_704_758_460 * NS
    open_ns = close_ns - MIN
    overlay = _overlay(ruleset, close_ns=[close_ns], payout_policy="none")
    opening = _marks(0, 50_000_000_000, open_ns=open_ns, close_ns=close_ns)
    assert overlay.begin_bar(0, opening) is None
    fill_ns = open_ns + 7
    liquidated = _marks(0, 48_971_000_000, open_ns=open_ns, close_ns=close_ns)
    overlay.fill(0, liquidated, -1, 19_921, "liquidation", fill_ns)
    overlay.breach_filled(0, liquidated, 19_921, "daily", False)
    assert overlay.outcome == "fail"
    assert overlay.breached_rule == "static"
    assert overlay.breach_time_ns == fill_ns
    assert not [event for event in overlay.events if event.kind == "lock"]
    assert [event.rule_id for event in overlay.events if event.kind == "breach"] == ["static"]

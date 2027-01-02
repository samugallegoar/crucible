"""Property (ADR-0116): the prop fast path and the reference path produce identical attempts.

Random synthetic bars on the real CME session calendar, random sparse entry schedules and random
rulesets drawn from the built-in rule types are simulated through both paths: the fast shared
context and the bar-by-bar reference path (``_reference_path()``). Every field of the
``AttemptResult`` -- outcomes, phases, events, payouts, buffer, coverage and cash labels -- must be
identical. Hypothesis is derandomized and the examples stay small so the suite stays fast.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import polars as pl
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from crucible.data.cme_session_table import cme_session_table
from crucible.data.cme_sessions import SessionCalendar
from crucible.data.contracts import ROLL_SCHEMA
from crucible.data.futures_specs import futures_spec
from crucible.execution.futures_sim import CostSchedule, ExecutionPolicy
from crucible.prop.attempt import (
    _build_attempt_inputs,
    _reference_path,
    simulate_attempt,
)
from crucible.prop.ruleset import Attribution, PropRuleset

CALENDAR = SessionCalendar(cme_session_table(), "ES")
ES = futures_spec("ES")
COSTS = CostSchedule(commission=Decimal("2.00"), spread_ticks=Decimal(0), slippage_ticks=Decimal(0))
DAYS = (dt.date(2024, 6, 3), dt.date(2024, 6, 4), dt.date(2024, 6, 5))
NS = 1_000_000_000
MINUTE = 60 * NS
TICK = 0.25
SETTINGS = settings(
    max_examples=25,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)


def _source() -> dict[str, object]:
    return Attribution(
        url="https://example.invalid/synthetic-rules",
        quote="Synthetic rule value invented for a test, not a real firm's rule",
        snapshot_sha256="0" * 64,
        retrieved_at=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
        synthetic=True,
    ).model_dump(mode="json")


def _rule(kind: dict[str, object]) -> dict[str, object]:
    return {"source": _source(), "evidence": "official_quote", **kind}


@st.composite
def _ruleset_document(draw: st.DrawFn) -> dict[str, object]:
    """A valid single-phase ruleset drawn from the built-in rule types."""
    rules: list[dict[str, object]] = []
    failure = draw(st.sampled_from(["static_drawdown", "trailing_drawdown", "daily_loss"]))
    basis = draw(st.sampled_from(["equity", "balance"]))
    evaluated = draw(st.sampled_from(["intraday", "eod"]))
    # drawdowns are hard-fail only; a daily loss may also softly lock until its reset
    action = (
        "fail"
        if failure != "daily_loss"
        else draw(st.sampled_from(["fail", "soft_lock_until_reset"]))
    )
    amount = draw(st.sampled_from(["100", "250", "500", "1000"]))
    if failure == "static_drawdown":
        rules.append(
            _rule(
                {
                    "kind": "static_drawdown",
                    "rule_id": "max_loss",
                    "amount_usd": amount,
                    "basis": basis,
                    "evaluated": evaluated,
                    "comparison": "<=",
                    "action": action,
                }
            )
        )
    elif failure == "trailing_drawdown":
        lock: dict[str, object] | None = None
        if draw(st.booleans()):
            lock = {
                "on": ["hwm"],
                "at_balance_usd": draw(st.sampled_from(["50000", "50100", "50200"])),
                "locked_threshold_usd": "50000",
            }
        rules.append(
            _rule(
                {
                    "kind": "trailing_drawdown",
                    "rule_id": "trail",
                    "amount_usd": amount,
                    "mode": draw(st.sampled_from(["intraday", "eod"])),
                    "evaluated": evaluated,
                    "basis": basis,
                    "hwm_basis": draw(st.sampled_from(["equity", "balance"])),
                    "comparison": "<=",
                    "action": action,
                    "lock": lock,
                }
            )
        )
    else:
        rules.append(
            _rule(
                {
                    "kind": "daily_loss",
                    "rule_id": "dll",
                    "amount_usd": amount,
                    "reference": draw(
                        st.sampled_from(
                            ["day_start_balance", "day_start_equity", "prior_eod_balance"]
                        )
                    ),
                    "basis": basis,
                    "evaluated": evaluated,
                    "comparison": "<=",
                    "action": draw(st.sampled_from(["fail", "soft_lock_until_reset"])),
                    "reset": {"time": "17:00:00", "tz": "America/Chicago"},
                }
            )
        )
    if draw(st.booleans()):
        if draw(st.booleans()):
            flat_by: dict[str, object] = {
                "kind": "flat_by",
                "rule_id": "flat_clock",
                "time": draw(st.sampled_from(["10:30:00", "13:00:00", "15:00:00"])),
                "tz": "America/Chicago",
            }
        else:
            flat_by = {
                "kind": "flat_by",
                "rule_id": "flat_clock",
                "minutes_before_session_end": draw(st.sampled_from([30, 120, 240])),
            }
        rules.append(
            _rule(
                {
                    **flat_by,
                    "comparison": ">=",
                    "action": draw(st.sampled_from(["auto_liquidate", "fail"])),
                }
            )
        )
    if draw(st.booleans()):
        rules.append(
            _rule(
                {
                    "kind": "max_contracts",
                    "rule_id": "max_size",
                    "per_instrument": draw(st.sampled_from([1, 2])),
                    "comparison": "<=",
                    "action": draw(st.sampled_from(["clip", "reject"])),
                }
            )
        )
    if draw(st.booleans()):
        rules.append(
            _rule(
                {
                    "kind": "daily_profit_cap",
                    "rule_id": "profit_cap",
                    "amount_usd": draw(st.sampled_from(["100", "400"])),
                    "basis": basis,
                    "evaluated": "eod",
                    "comparison": ">=",
                    "action": draw(st.sampled_from(["forfeit_excess", "promote_phase"])),
                }
            )
        )
    if draw(st.booleans()):
        rules.append(
            _rule(
                {
                    "kind": "time_limit",
                    "rule_id": "limit",
                    "max_trading_days": draw(st.sampled_from([1, 2, 3])),
                    "unit": "trading_days",
                    "comparison": ">=",
                    "action": "timeout",
                }
            )
        )
    pass_conditions: list[dict[str, object]] = []
    if draw(st.booleans()):
        pass_conditions.append(
            _rule(
                {
                    "kind": "profit_target",
                    "rule_id": "target",
                    "amount_usd": draw(st.sampled_from(["100", "300", "800"])),
                    "basis": basis,
                    "evaluated": draw(st.sampled_from(["intraday", "eod"])),
                    "comparison": ">=",
                    "action": "promote_phase",
                    "require_flat": draw(st.booleans()),
                }
            )
        )
    if draw(st.booleans()):
        pass_conditions.append(
            _rule(
                {
                    "kind": "min_trading_days",
                    "rule_id": "min_days",
                    "days": draw(st.sampled_from([1, 2])),
                    "unit": draw(st.sampled_from(["trading_days", "winning_days"])),
                    "day_counts_if": draw(
                        st.sampled_from([{"min_trades": 1}, {"min_abs_pnl_usd": "10"}])
                    ),
                    "comparison": ">=",
                    "action": "promote_phase",
                }
            )
        )
    if draw(st.booleans()):
        pass_conditions.append(
            _rule(
                {
                    "kind": "consistency",
                    "rule_id": "consistency",
                    "max_day_share": draw(st.sampled_from(["0.5", "0.8"])),
                    "measure": "best_day_profit/total_profit",
                    "applies_to": "pass",
                    "window": "all_time",
                    "comparison": "<=",
                    "action": "promote_phase",
                }
            )
        )
    source = _source()
    return {
        "schema_version": 2,
        "ruleset_id": "synthetic-prop-fast-path",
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
                "pass_conditions": pass_conditions,
                "fees": [],
            }
        ],
    }


@st.composite
def _case(draw: st.DrawFn) -> tuple[pl.DataFrame, pl.DataFrame, PropRuleset, int, ExecutionPolicy]:
    days = DAYS[: draw(st.integers(min_value=2, max_value=len(DAYS)))]
    stamps: list[int] = []
    rows: list[tuple[int, int, int, int, bool]] = []
    for day in days:
        session = CALENDAR.sessions(day, day)[0]
        opened = session.segments[0][0]
        closed = session.segments[-1][1]
        minutes = sorted(draw(st.lists(st.integers(1, 90), min_size=1, max_size=3, unique=True)))
        day_stamps = [opened + minute * MINUTE for minute in minutes]
        if draw(st.booleans()):
            day_stamps.append(closed)
        for stamp in sorted(set(day_stamps)):
            low = draw(st.integers(19_000, 21_000))
            high = low + draw(st.integers(0, 30))
            open_ = draw(st.integers(low, high + 1))
            close = draw(st.integers(low, high + 1))
            on_schedule = draw(st.booleans()) if draw(st.booleans()) else True
            stamps.append(stamp)
            rows.append((low, high, open_, close, on_schedule))
    targets = [draw(st.sampled_from([0, 0, 0, 0, 1, -1])) for _ in rows]
    bars = pl.DataFrame(
        {
            "event_time": stamps,
            "open": [row[2] * TICK for row in rows],
            "high": [row[1] * TICK for row in rows],
            "low": [row[0] * TICK for row in rows],
            "close": [row[3] * TICK for row in rows],
            "contract": ["ESH2024"] * len(rows),
            "on_schedule": [row[4] for row in rows],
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
    decided = pl.DataFrame(
        {
            "event_time": pl.Series(stamps, dtype=pl.Int64),
            "target": pl.Series(targets, dtype=pl.Int64),
        }
    )
    ruleset = PropRuleset.model_validate(draw(_ruleset_document()))
    horizon = draw(st.integers(min_value=2, max_value=4))
    policy = ExecutionPolicy(
        stop_ticks=draw(st.sampled_from([None, 4, 8])),
        target_ticks=draw(st.sampled_from([None, 4, 8])),
    )
    return bars, decided, ruleset, horizon, policy


@SETTINGS
@given(case=_case())
def test_fast_and_reference_attempts_are_identical(
    case: tuple[pl.DataFrame, pl.DataFrame, PropRuleset, int, ExecutionPolicy],
) -> None:
    bars, decided, ruleset, horizon, policy = case
    rolls = pl.DataFrame(schema=ROLL_SCHEMA)
    context = _build_attempt_inputs(
        bars=bars,
        targets=decided,
        rolls=rolls,
        raw=None,
        calendar=CALENDAR,
        spec=ES,
        costs=COSTS,
        policy=policy,
    )
    common: dict[str, object] = {
        "bars": bars,
        "targets": decided,
        "rolls": rolls,
        "spec": ES,
        "costs": COSTS,
        "ruleset": ruleset,
        "start_trade_date": DAYS[0],
        "max_horizon_days": horizon,
        "calendar": CALENDAR,
        "raw": None,
        "policy": policy,
        "payout_policy": "max_eligible",
        "execution_mode": "manual",
    }
    fast = simulate_attempt(**common, _context=context)  # type: ignore[arg-type]
    direct = simulate_attempt(**common)  # type: ignore[arg-type]
    with _reference_path():
        reference = simulate_attempt(**common)  # type: ignore[arg-type]
    assert fast == reference
    assert direct == reference

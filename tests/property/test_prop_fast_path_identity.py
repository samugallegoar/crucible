"""The engine-equivalence proof harness for prop attempts (ADR-0116, ADR-0122).

Random synthetic bars on the real CME session calendar, random sparse entry schedules and random
rulesets drawn from the built-in rule types are simulated through both paths: the fast shared
context and the bar-by-bar reference path (``_reference_path()``). Every field of the
``AttemptResult`` -- outcomes, phases, events, payouts, buffer, coverage and cash labels -- is
compared field by field through ``crucible.prop.equivalence``. The same harness runs over every
shipped ruleset, and four planted faults (a price, an event order, a payout and a fee) prove that
a difference is caught rather than tolerated. Hypothesis is derandomized and the examples stay
small so the suite stays fast.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from crucible.data.cme_session_table import cme_session_table
from crucible.data.cme_sessions import SessionCalendar
from crucible.data.contracts import ROLL_SCHEMA
from crucible.data.exchange_fees import ParticipantProfile
from crucible.data.futures_specs import FuturesContractSpec, futures_spec
from crucible.execution.futures_sim import CostSchedule, ExecutionPolicy
from crucible.prop.attempt import (
    AttemptResult,
    PayoutRecord,
    _build_attempt_inputs,
    _reference_path,
    simulate_attempt,
)
from crucible.prop.equivalence import assert_attempts_identical, attempt_differences
from crucible.prop.ruleset import Attribution, PropRuleset, load_ruleset

CALENDAR = SessionCalendar(cme_session_table(), "ES")
ES = futures_spec("ES")
COSTS = CostSchedule(commission=Decimal("2.00"), spread_ticks=Decimal(0), slippage_ticks=Decimal(0))
DAYS = (dt.date(2024, 6, 3), dt.date(2024, 6, 4), dt.date(2024, 6, 5))
RULE_DAYS = (
    dt.date(2024, 6, 3),
    dt.date(2024, 6, 4),
    dt.date(2024, 6, 5),
    dt.date(2024, 6, 6),
    dt.date(2024, 6, 7),
    dt.date(2024, 6, 10),
    dt.date(2024, 6, 11),
    dt.date(2024, 6, 12),
)
RULESET_ROOT = Path(__file__).resolve().parents[2] / "rulesets" / "prop"
PROFILE = ParticipantProfile.from_mapping(
    {
        "cme_membership_status": "non_member",
        "nfa_assessment_eligibility": "fcm_member",
    }
)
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
    action = draw(st.sampled_from(["fail", "soft_lock_until_reset"]))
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
                    "comparison": "<=",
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
    return _base_document(rules, pass_conditions)


def _base_document(
    rules: list[dict[str, object]],
    pass_conditions: list[dict[str, object]],
    *,
    fees: list[dict[str, object]] | None = None,
    phases: list[dict[str, object]] | None = None,
    per_side: str = "2.00",
) -> dict[str, object]:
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
            "per_side_usd": {"ES": per_side},
            "platform": None,
            "source": source,
        },
        "conflicts": [],
        "not_modeled": [],
        "phases": phases
        if phases is not None
        else [
            {
                "phase_id": "evaluation",
                "kind": "evaluation",
                "starting_balance_usd": "50000",
                "rules": rules,
                "pass_conditions": pass_conditions,
                "fees": fees or [],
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
    assert_attempts_identical(reference, fast, label="fast context vs reference")
    assert_attempts_identical(reference, direct, label="direct fast vs reference")


def _attempt(
    bars: pl.DataFrame,
    decided: pl.DataFrame,
    ruleset: PropRuleset,
    *,
    horizon: int,
    policy: ExecutionPolicy | None = None,
    context: object | None = None,
    profile: ParticipantProfile | None = None,
    spec: FuturesContractSpec | None = None,
) -> AttemptResult:
    rolls = pl.DataFrame(schema=ROLL_SCHEMA)
    kwargs: dict[str, object] = {
        "bars": bars,
        "targets": decided,
        "rolls": rolls,
        "spec": spec or ES,
        "costs": COSTS,
        "ruleset": ruleset,
        "start_trade_date": DAYS[0],
        "max_horizon_days": horizon,
        "calendar": CALENDAR,
        "raw": None,
        "policy": policy or ExecutionPolicy(),
        "payout_policy": "max_eligible",
        "execution_mode": "manual",
        "profile": profile,
    }
    if context is not None:
        kwargs["_context"] = context
    return simulate_attempt(**kwargs)  # type: ignore[arg-type]


def _bars_and_targets(
    day: dt.date,
    rows: list[tuple[int, int, int, int]],
    targets: list[int],
) -> tuple[pl.DataFrame, pl.DataFrame]:
    session = CALENDAR.sessions(day, day)[0]
    opened = session.segments[0][0]
    stamps = [opened + (index + 1) * MINUTE for index in range(len(rows))]
    bars = pl.DataFrame(
        {
            "event_time": stamps,
            "open": [row[2] * TICK for row in rows],
            "high": [row[1] * TICK for row in rows],
            "low": [row[0] * TICK for row in rows],
            "close": [row[3] * TICK for row in rows],
            "contract": ["ESH2024"] * len(rows),
            "on_schedule": [True] * len(rows),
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
    return bars, decided


def _one_phase_ruleset(
    rules: list[dict[str, object]],
    *,
    pass_conditions: list[dict[str, object]] | None = None,
    fees: list[dict[str, object]] | None = None,
) -> PropRuleset:
    return PropRuleset.model_validate(_base_document(rules, pass_conditions or [], fees=fees or []))


def _random_synthetic_case(
    seed: int,
) -> tuple[pl.DataFrame, pl.DataFrame, ExecutionPolicy]:
    rng = np.random.default_rng(seed)
    stamps: list[int] = []
    rows: list[tuple[int, int, int, int, bool]] = []
    mid = 20_000
    for day in RULE_DAYS:
        session = CALENDAR.sessions(day, day)[0]
        opened = session.segments[0][0]
        closed = session.segments[-1][1]
        offsets = sorted(
            int(value) for value in rng.choice(np.arange(1, 700), size=4, replace=False)
        )
        for offset in offsets:
            mid = int(np.clip(mid + int(rng.integers(-40, 50)), 19_000, 21_000))
            spread = int(rng.integers(0, 25))
            low = mid - spread
            high = mid + spread
            open_ = int(rng.integers(low, high + 1))
            close = int(rng.integers(low, high + 1))
            stamps.append(opened + offset * MINUTE)
            rows.append((low, high, open_, close, bool(rng.random() > 0.05)))
        mid = int(np.clip(mid + int(rng.integers(-40, 50)), 19_000, 21_000))
        low = mid - 5
        high = mid + 5
        stamps.append(closed)
        rows.append((low, high, mid, mid, True))
    targets = [int(value) for value in rng.choice([0, 0, 0, 0, 1, -1, 1, -1, 2, -2], len(rows))]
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
    return bars, decided, ExecutionPolicy(stop_ticks=16, target_ticks=32)


@pytest.fixture(scope="module")
def shipped_rulesets() -> list[PropRuleset]:
    paths = sorted(
        path
        for path in RULESET_ROOT.rglob("*.yaml")
        if not path.name.endswith(".verification.yaml") and "cost_assumptions" not in path.parts
    )
    assert paths, f"no shipped rulesets found under {RULESET_ROOT}"
    return [load_ruleset(path) for path in paths]


def test_fast_and_reference_agree_on_every_shipped_ruleset(
    shipped_rulesets: list[PropRuleset],
) -> None:
    bars, decided, policy = _random_synthetic_case(20270101)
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
    for ruleset in shipped_rulesets:
        roots = sorted(instrument.root for instrument in ruleset.instruments)
        root = "ES" if "ES" in roots else roots[0]
        spec = ES if root == "ES" else replace(ES, root=root, point_value=ES.point_value / 10)
        use_context = context if root == "ES" else None
        fast = _attempt(
            bars,
            decided,
            ruleset,
            horizon=14,
            policy=policy,
            context=use_context,
            profile=PROFILE,
            spec=spec,
        )
        with _reference_path():
            reference = _attempt(
                bars, decided, ruleset, horizon=14, policy=policy, profile=PROFILE, spec=spec
            )
        assert_attempts_identical(
            reference,
            fast,
            label=f"{ruleset.ruleset_id} v{ruleset.version} ({root})",
        )


def test_harness_catches_a_planted_price_difference() -> None:
    ruleset = _one_phase_ruleset(
        [
            _rule(
                {
                    "kind": "static_drawdown",
                    "rule_id": "max_loss",
                    "amount_usd": "1000",
                    "basis": "equity",
                    "evaluated": "intraday",
                    "comparison": "<=",
                    "action": "fail",
                }
            )
        ]
    )
    rows = [
        (19_990, 20_010, 20_000, 20_000),
        (19_995, 20_010, 20_000, 20_005),
        (19_980, 20_010, 20_005, 20_000),
        (19_999, 20_001, 20_000, 20_000),
    ]
    bars, decided = _bars_and_targets(DAYS[0], rows, [0, 1, 1, 1])
    baseline = _attempt(bars, decided, ruleset, horizon=2)
    planted_rows = [*rows]
    planted_rows[2] = (19_780, 20_010, 20_005, 20_000)
    planted_bars, planted_decided = _bars_and_targets(DAYS[0], planted_rows, [0, 1, 1, 1])
    planted = _attempt(planted_bars, planted_decided, ruleset, horizon=2)
    differences = attempt_differences(baseline, planted)
    assert differences
    assert any(line.startswith("outcome:") for line in differences)
    assert any("min_buffer_usd" in line for line in differences)


def test_harness_catches_a_planted_event_order_difference() -> None:
    ruleset = _one_phase_ruleset(
        [
            _rule(
                {
                    "kind": "max_contracts",
                    "rule_id": "max_size",
                    "per_instrument": 1,
                    "comparison": "<=",
                    "action": "clip",
                }
            )
        ]
    )
    rows = [(19_999, 20_001, 20_000, 20_000)] * 4
    bars, decided = _bars_and_targets(DAYS[0], rows, [0, 2, 2, 2])
    result = _attempt(bars, decided, ruleset, horizon=2)
    assert len(result.overlay_events) >= 2
    events = result.overlay_events
    reordered = replace(result, overlay_events=(events[1], events[0], *events[2:]))
    differences = attempt_differences(result, reordered)
    assert any(line.startswith("overlay_events[0]") for line in differences)
    assert any(line.startswith("overlay_events[1]") for line in differences)


def test_harness_catches_a_planted_payout_difference() -> None:
    ruleset = _one_phase_ruleset([])
    rows = [(19_999, 20_001, 20_000, 20_000)] * 4
    bars, decided = _bars_and_targets(DAYS[0], rows, [0, 0, 0, 0])
    result = _attempt(bars, decided, ruleset, horizon=2)
    payout = PayoutRecord(
        time_ns=123,
        gross_usd=Decimal("100.000000"),
        net_usd=Decimal("90.000000"),
        rule_id="payout_1",
    )
    with_payout = replace(
        result,
        payouts=(payout,),
        payouts_usd=payout.net_usd,
        net_cash_usd=payout.net_usd - result.fees_usd,
    )
    planted = replace(
        with_payout,
        payouts=(replace(payout, net_usd=Decimal("80.000000")),),
        payouts_usd=Decimal("80.000000"),
        net_cash_usd=Decimal("80.000000") - result.fees_usd,
    )
    differences = attempt_differences(with_payout, planted)
    assert any("payouts[0].net_usd" in line for line in differences)
    assert any(line.startswith("payouts_usd") for line in differences)


def test_harness_catches_a_planted_fee_difference() -> None:
    def fee_rule(amount: str) -> dict[str, object]:
        return _rule(
            {
                "kind": "fee",
                "rule_id": "evaluation_fee",
                "fee_kind": "evaluation",
                "amount_usd": amount,
                "when": "at_start",
                "comparison": ">=",
                "action": "charge",
            }
        )

    rules = [
        _rule(
            {
                "kind": "max_contracts",
                "rule_id": "max_size",
                "per_instrument": 1,
                "comparison": "<=",
                "action": "clip",
            }
        )
    ]
    rows = [(19_999, 20_001, 20_000, 20_000)] * 4
    bars, decided = _bars_and_targets(DAYS[0], rows, [0, 1, 1, 1])
    baseline = _attempt(
        bars, decided, _one_phase_ruleset(rules, fees=[fee_rule("5.00")]), horizon=2
    )
    planted = _attempt(bars, decided, _one_phase_ruleset(rules, fees=[fee_rule("6.00")]), horizon=2)
    differences = attempt_differences(baseline, planted)
    assert any("fees.evaluation_usd" in line for line in differences)
    assert any(line.startswith("fees_usd") for line in differences)
    assert any(line.startswith("net_cash_usd") for line in differences)

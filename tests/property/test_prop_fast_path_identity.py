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
import importlib.util
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import numpy as np
import polars as pl
import prop_engine_coverage as engine_coverage
import prop_engine_mutants as engine_mutants
import prop_engine_scenarios as engine_scenarios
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


def _funded_only_ruleset(rules: list[dict[str, object]], *, per_side: str = "2.00") -> PropRuleset:
    phases = [
        {
            "phase_id": "funded",
            "kind": "funded",
            "starting_balance_usd": "50000",
            "rules": rules,
            "pass_conditions": [],
            "fees": [],
        }
    ]
    return PropRuleset.model_validate(_base_document([], [], phases=phases, per_side=per_side))


def _price_path_scenario(
    name: str,
    ruleset: PropRuleset,
    prices: list[int],
    *,
    tags: tuple[str, ...] = (),
    payout_policy: str = "max_eligible",
) -> engine_scenarios.Scenario:
    sessions = engine_scenarios._sessions(engine_scenarios.DEFAULT_START, len(prices) - 1)
    rows: list[tuple[int, int, int, int, int, int]] = []
    for index in range(len(prices) - 1):
        session = engine_scenarios._session(sessions[index])
        rows.extend(engine_scenarios._day_rows(session, prices[index], prices[index + 1], 1))
    horizon = (sessions[-1] - engine_scenarios.DEFAULT_START).days + 3
    return engine_scenarios._scenario(
        name,
        ruleset,
        rows,
        start=engine_scenarios.DEFAULT_START,
        horizon_days=horizon,
        tags=tags,
        payout_policy=payout_policy,
        root="ES",
    )


def _run_scenario_pair(scenario: engine_scenarios.Scenario) -> tuple[AttemptResult, AttemptResult]:
    fast = engine_scenarios._run_fast(scenario)
    with _reference_path():
        reference = engine_scenarios._run_fast(scenario)
    assert_attempts_identical(reference, fast, label=scenario.name)
    return fast, reference


def _micro_boundary_scenarios() -> list[tuple[str, engine_scenarios.Scenario, str]]:
    base = engine_scenarios.BASE_TICKS

    def target_rule(amount: str) -> dict[str, object]:
        return _rule(
            {
                "kind": "profit_target",
                "rule_id": "target",
                "amount_usd": amount,
                "basis": "balance",
                "evaluated": "eod",
                "comparison": ">=",
                "action": "promote_phase",
                "require_flat": False,
            }
        )

    def static_rule(amount: str) -> dict[str, object]:
        return _rule(
            {
                "kind": "static_drawdown",
                "rule_id": "max_loss",
                "amount_usd": amount,
                "basis": "equity",
                "evaluated": "intraday",
                "comparison": "<=",
                "action": "fail",
            }
        )

    def daily_rule(amount: str, action: str = "fail") -> dict[str, object]:
        return _rule(
            {
                "kind": "daily_loss",
                "rule_id": "dll",
                "amount_usd": amount,
                "reference": "day_start_balance",
                "basis": "equity",
                "evaluated": "intraday",
                "comparison": "<=",
                "action": action,
                "reset": {"time": "17:00:00", "tz": "America/Chicago"},
            }
        )

    cases: list[tuple[str, engine_scenarios.Scenario, str]] = []

    def add_eval(
        name: str, pass_conditions: list[dict[str, object]], ticks: int, verdict: str
    ) -> None:
        ruleset = _one_phase_ruleset([], pass_conditions=pass_conditions)
        sc = _price_path_scenario(name, ruleset, [base, base + ticks])
        cases.append((name, sc, verdict))

    add_eval("target_exact", [target_rule("46.00")], 4, "target_pass")
    add_eval("target_miss_one_tick", [target_rule("46.00")], 3, "target_fail")
    add_eval("target_over_one_tick", [target_rule("46.00")], 5, "target_pass")
    add_eval("target_miss_one_micro", [target_rule("46.000001")], 4, "target_fail")
    add_eval("target_beats_one_micro", [target_rule("45.999999")], 4, "target_pass")

    # A round trip pays $4 of commission and a four-tick adverse move is $50: the loss is $54.
    for name, amount, drop, verdict, kind in (
        ("static_exact", "54.00", 4, "fail", "static"),
        ("static_safe_one_tick", "54.00", 3, "safe", "static"),
        ("static_breach_one_tick", "54.00", 5, "fail", "static"),
        ("static_miss_one_micro", "54.000001", 4, "safe", "static"),
        ("static_beats_one_micro", "53.999999", 4, "fail", "static"),
        ("daily_exact", "54.00", 4, "fail", "daily"),
        ("daily_safe_one_tick", "54.00", 3, "safe", "daily"),
        ("daily_breach_one_tick", "54.00", 5, "fail", "daily"),
        ("daily_miss_one_micro", "54.000001", 4, "safe", "daily"),
        ("daily_beats_one_micro", "53.999999", 4, "fail", "daily"),
    ):
        if kind == "static":
            ruleset = _one_phase_ruleset([static_rule(amount)])
        else:
            ruleset = _one_phase_ruleset([daily_rule(amount)])
        sc = _price_path_scenario(name, ruleset, [base, base - drop])
        cases.append((name, sc, verdict))

    for name, min_usd, verdict in (
        ("payout_min_exact", "46.00", "payout"),
        ("payout_min_miss_one_micro", "46.000001", "no_payout"),
        ("payout_min_beats_one_micro", "45.999999", "payout"),
    ):
        payout = _rule(
            {
                "kind": "payout",
                "rule_id": "payout",
                "window": "all_time",
                "buffer_usd": "0",
                "split": "0.9",
                "min_usd": min_usd,
                "max_usd": "1000",
                "comparison": ">=",
                "action": "withdraw",
                "threshold_after_payout": "unchanged",
            }
        )
        ruleset = _funded_only_ruleset([payout])
        sc = _price_path_scenario(name, ruleset, [base, base + 4])
        cases.append((name, sc, verdict))

    payout_split = _rule(
        {
            "kind": "payout",
            "rule_id": "payout",
            "window": "all_time",
            "buffer_usd": "0",
            "split": "0.9",
            "min_usd": "1",
            "max_usd": "1000",
            "comparison": ">=",
            "action": "withdraw",
            "threshold_after_payout": "unchanged",
        }
    )
    ruleset = _funded_only_ruleset([payout_split], per_side="2.000004")
    cases.append(
        (
            "payout_split_rounding",
            _price_path_scenario("payout_split_rounding", ruleset, [base, base + 4]),
            "split_rounding",
        )
    )

    for name, comparison, verdict in (
        ("consistency_strict_exact", "<", "no_pass"),
        ("consistency_lenient_exact", "<=", "pass"),
    ):
        pass_conditions = [
            target_rule("92.00"),
            _rule(
                {
                    "kind": "consistency",
                    "rule_id": "consistency",
                    "max_day_share": "0.5",
                    "measure": "best_day_profit/total_profit",
                    "applies_to": "pass",
                    "window": "all_time",
                    "comparison": comparison,
                    "action": "promote_phase",
                }
            ),
        ]
        ruleset = _one_phase_ruleset([], pass_conditions=pass_conditions)
        sc = _price_path_scenario(name, ruleset, [base, base + 4, base + 8])
        cases.append((name, sc, verdict))

    order_ruleset = _one_phase_ruleset(
        [
            static_rule("1.00"),
            daily_rule("1.00", action="soft_lock_until_reset"),
        ]
    )
    cases.append(
        (
            "breach_order_tie",
            _price_path_scenario("breach_order_tie", order_ruleset, [base, base]),
            "order_static",
        )
    )
    return cases


def test_micro_dollar_and_one_tick_boundaries() -> None:
    for name, scenario, verdict in _micro_boundary_scenarios():
        fast, reference = _run_scenario_pair(scenario)
        assert not attempt_differences(reference, fast)
        phase = fast.phase_outcomes[0]
        if verdict == "target_pass":
            assert phase.outcome == "pass", name
        elif verdict == "target_fail":
            assert phase.outcome != "pass", name
        elif verdict == "fail":
            assert fast.outcome == "fail", name
        elif verdict == "safe":
            assert fast.outcome != "fail", name
        elif verdict == "payout":
            assert len(fast.payouts) == 1, name
        elif verdict == "no_payout":
            assert len(fast.payouts) == 0, name
        elif verdict == "split_rounding":
            assert len(fast.payouts) == 1, name
            assert fast.payouts[0].net_usd == Decimal("41.399993"), name
        elif verdict == "pass":
            assert phase.outcome == "pass", name
        elif verdict == "no_pass":
            assert phase.outcome != "pass", name
        elif verdict == "order_static":
            assert fast.outcome == "fail", name
            assert fast.breached_rule == "max_loss", name
        else:
            raise AssertionError(f"unknown verdict {verdict}")


def test_simulate_attempt_is_silent_for_default_auto_without_native_and_announces_explicit(
    capfd: pytest.CaptureFixture[str],
) -> None:
    from crucible.prop import engine as engine_module
    from crucible.prop.engine import engine_choice_context

    previous_line = engine_module._ANNOUNCED_LINE
    previous_announcement = engine_module.engine_announcements_enabled()
    engine_module._ANNOUNCED_LINE = None
    try:
        name, scenario, _verdict = _micro_boundary_scenarios()[0]
        engine_scenarios._run_fast(scenario)
        captured = capfd.readouterr()
        resolution = engine_module.last_resolution()
        assert resolution is not None, name
        assert resolution.engine == "python"
        assert resolution.choice == "auto"
        default_lines = [
            line for line in captured.err.splitlines() if line.startswith("prop engine:")
        ]
        if importlib.util.find_spec(engine_module.NATIVE_MODULE_NAME) is None:
            assert default_lines == []
        else:
            assert default_lines == [engine_module.engine_line(resolution)]

        with engine_choice_context("python"):
            engine_scenarios._run_fast(scenario)
        captured = capfd.readouterr()
        resolution = engine_module.last_resolution()
        assert resolution is not None
        assert resolution.choice == "python"
        lines = [line for line in captured.err.splitlines() if line.startswith("prop engine:")]
        assert lines == [engine_module.engine_line(resolution)]
    finally:
        engine_module._ANNOUNCED_LINE = previous_line
        engine_module.set_engine_announcements_enabled(previous_announcement)


def test_adr_0125_and_0126_scenarios_follow_their_derived_expectations() -> None:
    cases = {scenario.name: scenario for scenario in engine_scenarios.adr_scenarios()}
    results: dict[str, AttemptResult] = {}
    for name, scenario in cases.items():
        fast, reference = _run_scenario_pair(scenario)
        assert not attempt_differences(reference, fast), name
        results[name] = fast

    holiday_session = CALENDAR.session(dt.date(2024, 9, 3))
    holiday = results["adr_rule_day_holiday_halt"]
    assert holiday.outcome == "fail"
    assert holiday.breached_rule == "daily"
    assert holiday.phase_outcomes[0].trading_days == 1
    breach_events = [e for e in holiday.overlay_events if e.kind == "breach"]
    assert len(breach_events) == 1
    assert holiday.breach_time_ns == int(holiday_session.segments[-1][1])

    before_fill = results["adr_inactivity_before_fill_breach"]
    assert before_fill.outcome == "fail"
    assert before_fill.breached_rule == "inactive"
    assert any(
        e.kind == "breach" and e.rule_id == "inactive" and e.bar == 4
        for e in before_fill.overlay_events
    )
    gap7_safe = results["adr_inactivity_gap7_first_trade_safe"]
    assert gap7_safe.outcome != "fail"
    assert not any(e.kind == "breach" for e in gap7_safe.overlay_events)

    time_limit = results["adr_time_limit_last_tradeable_close"]
    assert time_limit.outcome == "timeout"
    timeouts = [e for e in time_limit.overlay_events if e.kind == "timeout"]
    assert len(timeouts) == 1
    assert timeouts[0].bar == 2
    assert time_limit.phase_outcomes[0].trading_days == 3

    pre_forfeit_pass = results["adr_pass_after_forfeit"]
    assert pre_forfeit_pass.phase_outcomes[0].outcome != "pass"
    assert not any(e.kind == "promote_phase" for e in pre_forfeit_pass.overlay_events)
    assert any(e.kind == "forfeit_excess" for e in pre_forfeit_pass.overlay_events)
    pre_forfeit_payout = results["adr_payout_after_forfeit"]
    assert len(pre_forfeit_payout.payouts) == 1
    assert pre_forfeit_payout.payouts[0].gross_usd == Decimal("1000")

    group = results["adr_payout_group_shared_cycle"]
    assert len(group.payouts) == 1
    assert group.payouts[0].rule_id == "b"
    assert group.payouts[0].gross_usd == Decimal("2000")
    assert group.phase_outcomes[0].trading_days == 2

    anchor = results["adr_first_payout_from_first_trade"]
    assert len(anchor.payouts) == 1
    assert anchor.payouts[0].time_ns == engine_scenarios._close_time_ns(
        engine_scenarios._session(dt.date(2024, 1, 10))
    )
    assert all(
        e.time_ns != engine_scenarios._close_time_ns(engine_scenarios._session(dt.date(2024, 1, 9)))
        for e in anchor.overlay_events
        if e.kind == "payout"
    )

    reject = results["adr_reject_keeps_position"]
    resizes = [e for e in reject.overlay_events if e.kind == "resize"]
    assert len(resizes) == 1
    assert (resizes[0].requested, resizes[0].allowed, resizes[0].note) == (2, 1, "reject")
    assert reject.outcome != "fail"
    assert not any(e.kind == "breach" for e in reject.overlay_events)

    assert results["adr_promote_cap_below"].phase_outcomes[0].outcome != "pass"
    assert results["adr_promote_cap_exact"].phase_outcomes[0].outcome == "pass"
    assert results["adr_promote_cap_above"].phase_outcomes[0].outcome == "pass"

    post_payout = results["adr_payout_post_threshold_fail"]
    assert post_payout.outcome == "fail"
    assert post_payout.breached_rule == "mll"
    assert len(post_payout.payouts) == 1
    assert post_payout.payouts[0].gross_usd == Decimal("600")
    kinds = [e.kind for e in post_payout.overlay_events]
    assert kinds.index("payout") < kinds.index("breach")

    close_rank = results["adr_close_hard_over_soft"]
    assert close_rank.outcome == "fail"
    assert close_rank.breached_rule == "static"
    assert not any(e.kind == "lock" for e in close_rank.overlay_events)
    assert [e.rule_id for e in close_rank.overlay_events if e.kind == "breach"] == ["static"]

    ladders = results["adr_ladders_after_payout"]
    assert len(ladders.payouts) == 1
    assert ladders.payouts[0].gross_usd == Decimal("2500")
    ladder_resizes = [e for e in ladders.overlay_events if e.kind == "resize"]
    assert len(ladder_resizes) == 1
    assert (ladder_resizes[0].requested, ladder_resizes[0].allowed) == (2, 1)

    gap_once = results["adr_gap_withdrawal_once"]
    assert len(gap_once.payouts) == 1
    assert gap_once.payouts[0].gross_usd == Decimal("3000")
    assert gap_once.outcome != "fail"
    assert not any(e.kind == "breach" for e in gap_once.overlay_events)

    trailing_fill = results["adr_intraday_trailing_fill"]
    assert trailing_fill.outcome == "fail"
    assert trailing_fill.breached_rule == "trail"

    forfeit_post = results["adr_forfeit_post_threshold_fail"]
    assert forfeit_post.outcome == "fail"
    assert forfeit_post.breached_rule == "mll"
    assert any(e.kind == "forfeit_excess" for e in forfeit_post.overlay_events)
    assert forfeit_post.breach_time_ns == engine_scenarios._close_time_ns(
        engine_scenarios._session(dt.date(2024, 6, 3))
    )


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


FAST_SELECTION = (
    ("topstep-trading-combine-50k", 2),
    ("ftmo-futures-growth-100k", 2),
    ("fundednext-futures-rapidpro-25k", 1),
    ("lucid-luciddirect-25k", 1),
    ("lucid-luciddaily-100k-dlloff-evaleod-fundedeod-cons30", 1),
    ("topstep-labs-daily-payouts-plus-50k", 2),
    ("apex-eod-100k", 1),
)
MUTATION_SELECTION = (
    *FAST_SELECTION,
    ("mffu-studio003-5k", 3),
    ("apex-intraday-100k-5pack", 1),
)


def _ruleset_by_key(rulesets: list[PropRuleset], key: tuple[str, int]) -> PropRuleset:
    for ruleset in rulesets:
        if (ruleset.ruleset_id, ruleset.version) == key:
            return ruleset
    raise AssertionError(f"shipped ruleset {key} not found")


def test_fast_and_reference_agree_on_selected_ruleset_scenarios(
    shipped_rulesets: list[PropRuleset],
) -> None:
    for key in FAST_SELECTION:
        ruleset = _ruleset_by_key(shipped_rulesets, key)
        for scenario in engine_scenarios.scenarios_for(ruleset):
            fast = engine_scenarios._run_fast(scenario)
            with _reference_path():
                reference = engine_scenarios._run_fast(scenario)
            assert_attempts_identical(
                reference,
                fast,
                label=f"{key[0]} v{key[1]} scenario {scenario.name}",
            )


@pytest.mark.slow
def test_every_shipped_ruleset_scenario_agrees_with_reference(
    shipped_rulesets: list[PropRuleset],
) -> None:
    for ruleset in shipped_rulesets:
        for scenario in engine_scenarios.scenarios_for(ruleset):
            fast = engine_scenarios._run_fast(scenario)
            with _reference_path():
                reference = engine_scenarios._run_fast(scenario)
            assert_attempts_identical(
                reference,
                fast,
                label=f"{ruleset.ruleset_id} v{ruleset.version} scenario {scenario.name}",
            )


@pytest.mark.slow
def test_shipped_rule_variant_coverage(
    shipped_rulesets: list[PropRuleset],
) -> None:
    observations: dict[tuple[str, int], engine_coverage.Observation] = {}
    expected_payouts = 0
    expected_pass = 0
    for ruleset in shipped_rulesets:
        key = (ruleset.ruleset_id, ruleset.version)
        observation = engine_coverage.Observation()
        observations[key] = observation
        funded = engine_scenarios._phase(ruleset, "funded")
        evaluation = engine_scenarios._phase(ruleset, "evaluation")
        has_payout = funded is not None and bool(engine_scenarios._rules(funded, "payout"))
        has_eval_target = evaluation is not None and bool(
            engine_scenarios._rules(evaluation, "profit_target")
        )
        if has_payout:
            expected_payouts += 1
        if has_eval_target:
            expected_pass += 1
        for scenario in engine_scenarios.scenarios_for(ruleset):
            result = engine_scenarios._run_fast(scenario)
            engine_coverage.observe(observation, scenario, result)
            if "boundary_breach" in scenario.tags:
                target = scenario.tags[1]
                assert result.outcome == "fail", (key, scenario.name)
                assert result.breached_rule == target, (key, scenario.name, result.breached_rule)
            elif "boundary_safe" in scenario.tags:
                target = scenario.tags[1]
                assert result.outcome != "fail", (key, scenario.name, result.breached_rule)
                assert not any(
                    event.kind == "breach" and event.rule_id == target
                    for event in result.overlay_events
                ), (key, scenario.name)
            if scenario.name == "pass_and_payouts":
                if has_payout:
                    assert len(result.payouts) == 2, key
                if has_eval_target:
                    assert any(
                        phase.kind == "evaluation" and phase.outcome == "pass"
                        for phase in result.phase_outcomes
                    ), key
    rows = engine_coverage.build_coverage_rows(shipped_rulesets, observations)
    uncovered = [row for row in rows if row.effect is None and row.allow_reason is None]
    assert not uncovered, "uncovered shipped rule variants:\n" + "\n".join(
        f"  {row.kind} ({row.rulesets} rulesets): {row.variant_text()}" for row in uncovered
    )
    allowlisted = [row for row in rows if row.effect is None and row.allow_reason]
    assert {row.allow_reason for row in allowlisted} <= {
        reason for _pattern, reason in engine_coverage.COVERAGE_EXCEPTIONS
    }
    assert any(row.effect is not None for row in rows)
    assert sum(1 for row in rows if row.kind == "payout" and row.effect) >= 60


@pytest.mark.slow
def test_engine_mutations_are_all_caught_by_the_harness(
    shipped_rulesets: list[PropRuleset],
) -> None:
    selected: list[tuple[str, engine_scenarios.Scenario, AttemptResult]] = []
    for key in MUTATION_SELECTION:
        ruleset = _ruleset_by_key(shipped_rulesets, key)
        for scenario in engine_scenarios.scenarios_for(ruleset):
            selected.append(
                (
                    f"{key[0]} v{key[1]} {scenario.name}",
                    scenario,
                    engine_scenarios._run_fast(scenario),
                )
            )
    for name, scenario, _verdict in _micro_boundary_scenarios():
        selected.append((name, scenario, engine_scenarios._run_fast(scenario)))
    for scenario in engine_scenarios.adr_scenarios():
        selected.append((scenario.name, scenario, engine_scenarios._run_fast(scenario)))
    survivors: list[str] = []
    for mutant in engine_mutants.MUTANTS:
        caught = False
        with mutant.apply():
            for _label, scenario, baseline in selected:
                try:
                    mutated = engine_scenarios._run_fast(scenario)
                except Exception:
                    caught = True
                    break
                if attempt_differences(baseline, mutated):
                    caught = True
                    break
        if not caught:
            survivors.append(mutant.name)
    assert not survivors, "engine mutants survived the harness (missing scenario): " + ", ".join(
        survivors
    )
    assert len(engine_mutants.MUTANTS) >= 25

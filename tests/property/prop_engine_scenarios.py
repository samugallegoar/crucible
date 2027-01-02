"""Deterministic per-ruleset scenarios for the prop engine-equivalence harness (ADR-0122).

Every scenario is derived from one shipped ruleset's own values: its profit target, drawdown,
daily loss, size limits, payout conditions, locks, inactivity, time limit and clocks. Bars are
synthetic integer-tick OHLC on the real CME session calendar, seeded and reproducible; prices are
built from the ruleset's thresholds so the attempt actually reaches the effect (pass, funded
phase, payouts, refusals, locks, limits, news, flats, breaches, brackets, rolls, early close,
censoring). No firm value is hardcoded here: the numbers come from the loaded ruleset.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from functools import cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import polars as pl

from crucible.data.cme_session_table import cme_session_table
from crucible.data.cme_sessions import SessionCalendar, TradeDateSession
from crucible.data.contracts import ROLL_SCHEMA
from crucible.data.exchange_fees import ParticipantProfile
from crucible.data.futures_specs import FuturesContractSpec, futures_spec
from crucible.execution.futures_sim import CostSchedule, ExecutionPolicy
from crucible.prop.news import NewsEvent
from crucible.prop.ruleset import Attribution, PropRuleset

NS = 1_000_000_000
MINUTE = 60 * NS
TICK = 0.25
CALENDAR = SessionCalendar(cme_session_table(), "ES")
ES = futures_spec("ES")
PROFILE = ParticipantProfile.from_mapping(
    {
        "cme_membership_status": "non_member",
        "nfa_assessment_eligibility": "fcm_member",
    }
)
COSTS = CostSchedule(commission=Decimal("2.00"), spread_ticks=Decimal(0), slippage_ticks=Decimal(0))
DEFAULT_START = dt.date(2024, 6, 3)
EARLY_CLOSE_DAY = dt.date(2024, 11, 29)
BASE_TICKS = 20_000
RULESET_ROOT = Path(__file__).resolve().parents[2] / "rulesets" / "prop"


@dataclass(frozen=True)
class Scenario:
    name: str
    ruleset: PropRuleset
    bars: pl.DataFrame
    targets: pl.DataFrame
    rolls: pl.DataFrame
    raw: pl.DataFrame | None
    news_events: tuple[NewsEvent, ...]
    news_coverage: tuple[tuple[int, int], ...] | None
    policy: ExecutionPolicy
    start_trade_date: dt.date
    horizon_days: int
    tags: tuple[str, ...]
    payout_policy: str = "max_eligible"
    root: str | None = None


def spec_for_root(root: str) -> FuturesContractSpec:
    if root == "ES":
        return ES
    return FuturesContractSpec(
        root,
        ES.tick_size,
        ES.point_value / Decimal(10),
        ES.currency,
        ES.exchange,
        "synthetic micro spec derived from ES for equivalence scenarios",
        dt.date(2020, 1, 1),
    )


def root_and_spec(ruleset: PropRuleset) -> tuple[str, FuturesContractSpec]:
    roots = sorted(instrument.root for instrument in ruleset.instruments)
    # The nine mffu-studio files trade only micro roots; the harness uses a synthetic micro spec
    # derived from ES (no micro contract spec exists in the data layer), not each contract's spec.
    root = "ES" if "ES" in roots else roots[0]
    return root, spec_for_root(root)


@cache
def _sessions(start: dt.date, count: int) -> list[dt.date]:
    last = min(CALENDAR.last, start + dt.timedelta(days=count * 2 + 80))
    sessions = CALENDAR.sessions(start, last)
    out: list[dt.date] = []
    for session in sessions:
        if session.trade_date < start:
            continue
        # Holiday-spanning sessions (a 47-hour Juneteenth/Thanksgiving session) contain an
        # internal 17:00 CT rule-day boundary; the regular one-session-per-rule-day scenarios skip
        # them so every synthetic day maps to exactly one rule-day.
        if int(session.close_ns) - int(session.open_ns) > 25 * 3600 * NS:
            continue
        out.append(session.trade_date)
        if len(out) == count:
            break
    if len(out) < count:
        raise RuntimeError(
            f"only {len(out)} usable {CALENDAR.root} sessions from {start}, need {count}"
        )
    return out


def _session(day: dt.date) -> TradeDateSession:
    return CALENDAR.session(day)


def _open_time_ns(session: TradeDateSession) -> int:
    return int(session.segments[0][0])


def _close_time_ns(session: TradeDateSession) -> int:
    return int(session.segments[-1][1])


def _bars_frame(
    rows: list[tuple[int, int, int, int, int, int]], contracts: list[str] | None = None
) -> tuple[pl.DataFrame, pl.DataFrame]:
    stamps = [row[0] for row in rows]
    if contracts is None:
        contracts = ["ESH2024"] * len(rows)
    bars = pl.DataFrame(
        {
            "event_time": stamps,
            "open": [row[1] * TICK for row in rows],
            "high": [row[2] * TICK for row in rows],
            "low": [row[3] * TICK for row in rows],
            "close": [row[4] * TICK for row in rows],
            "contract": contracts,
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
    targets = pl.DataFrame(
        {
            "event_time": pl.Series(stamps, dtype=pl.Int64),
            "target": pl.Series([row[5] for row in rows], dtype=pl.Int64),
        }
    )
    return bars, targets


def _day_rows(
    session: TradeDateSession,
    p0: int,
    p1: int,
    qty: int,
) -> list[tuple[int, int, int, int, int, int]]:
    """Four bars: decide qty, enter at p0 and decide flat at p1, exit at p1, then the close."""
    opened = _open_time_ns(session)
    first = opened + MINUTE
    second = opened + 2 * MINUTE
    third = opened + 3 * MINUTE
    close = _close_time_ns(session)
    if qty == 0:
        return [(close, p0, p0, p0, p0, 0)]
    middle = (second, p0, max(p0, p1), min(p0, p1), p1, 0)
    return [
        (first, p0, p0, p0, p0, qty),
        middle,
        (third, p1, p1, p1, p1, 0),
        (close, p1, p1, p1, p1, 0),
    ]


def _flat_day_rows(session: TradeDateSession, p0: int) -> list[tuple[int, int, int, int, int, int]]:
    return [(_close_time_ns(session), p0, p0, p0, p0, 0)]


def _phase(ruleset: PropRuleset, kind: str) -> Any:
    for phase in ruleset.phases:
        if phase.kind == kind:
            return phase
    return None


def _rules(phase: Any, kind: str) -> list[Any]:
    if phase is None:
        return []
    return [rule for rule in (*phase.rules, *phase.pass_conditions) if rule.kind == kind]


def _all_rules(ruleset: PropRuleset, kind: str) -> list[Any]:
    return [
        rule
        for phase in ruleset.phases
        for rule in (*phase.rules, *phase.pass_conditions)
        if rule.kind == kind
    ]


def _per_side_fee(ruleset: PropRuleset, root: str) -> Decimal:
    try:
        if ruleset.commissions.status == "known":
            value = ruleset.commissions.per_side(root)
            if value is not None:
                return value
    except Exception:
        pass
    return COSTS.commission


def _tick_value(spec: FuturesContractSpec) -> Decimal:
    return spec.tick_value


def _ticks_for_dollars(dollars: Decimal, qty: int, tick_value: Decimal) -> int:
    if dollars <= 0:
        return 0
    value = dollars / (Decimal(qty) * tick_value)
    return max(1, int(value.to_integral_value(rounding=ROUND_CEILING)))


def _daily_profit_params(
    ruleset: PropRuleset, root: str, spec: FuturesContractSpec
) -> tuple[int, Decimal, Decimal]:
    """(qty, delta_ticks, fee_per_day) for the profitable path derived from the ruleset."""
    tick_value = _tick_value(spec)
    qty = 1
    eval_phase = _phase(ruleset, "evaluation")
    funded_phase = _phase(ruleset, "funded")
    target = Decimal(0)
    for rule in _rules(eval_phase, "profit_target"):
        target = max(target, Decimal(rule.amount_usd))
    payout = None
    if funded_phase is not None:
        payouts = _rules(funded_phase, "payout")
        if payouts:
            payout = payouts[0]
    goal = Decimal(0)
    min_day_profit = Decimal(0)
    if payout is not None:
        buffer = Decimal(payout.buffer_usd)
        min_usd = Decimal(payout.min_usd)
        min_day_profit = Decimal(payout.min_day_profit_usd)
        cycle_goal = (
            Decimal(payout.cycle_goal_usd) if payout.cycle_goal_usd is not None else Decimal(0)
        )
        goal = max(
            buffer + min_usd,
            Decimal(payout.min_profit_since_last_usd),
            cycle_goal,
            min_usd,
        )
    daily_needed = max(
        target / Decimal(4) if target > 0 else Decimal(0),
        goal / Decimal(8),
        min_day_profit + Decimal(20),
        Decimal(100),
    )
    caps = _rules(funded_phase, "daily_profit_cap")
    if caps:
        cap_amount = Decimal(caps[0].amount_usd)
        daily_needed = min(daily_needed, cap_amount * Decimal("0.7"))
    fee_per_day = 2 * _per_side_fee(ruleset, root) * qty
    daily_gross = daily_needed + fee_per_day + Decimal("10")
    delta_ticks = _ticks_for_dollars(daily_gross, qty, tick_value)
    if caps:
        cap_amount = Decimal(caps[0].amount_usd)
        max_ticks = int(
            (cap_amount * Decimal("0.8") + fee_per_day)
            .__truediv__(tick_value * qty)
            .to_integral_value(rounding=ROUND_FLOOR)
        )
        delta_ticks = max(1, min(delta_ticks, max_ticks))
    return qty, delta_ticks, fee_per_day


def _scenario(
    name: str,
    ruleset: PropRuleset,
    rows: list[tuple[int, int, int, int, int, int]],
    *,
    start: dt.date,
    horizon_days: int,
    tags: tuple[str, ...],
    rolls: pl.DataFrame | None = None,
    raw: pl.DataFrame | None = None,
    news_events: tuple[NewsEvent, ...] = (),
    news_coverage: tuple[tuple[int, int], ...] | None = None,
    policy: ExecutionPolicy | None = None,
    contracts: list[str] | None = None,
    payout_policy: str = "max_eligible",
    root: str | None = None,
) -> Scenario:
    bars, targets = _bars_frame(rows, contracts)
    return Scenario(
        name=name,
        ruleset=ruleset,
        bars=bars,
        targets=targets,
        rolls=ROLL_EMPTY if rolls is None else rolls,
        raw=raw,
        news_events=news_events,
        news_coverage=news_coverage,
        policy=policy or ExecutionPolicy(),
        start_trade_date=start,
        horizon_days=horizon_days,
        tags=tags,
        payout_policy=payout_policy,
        root=root,
    )


ROLL_EMPTY = pl.DataFrame(schema=ROLL_SCHEMA)


def _profitable_rows(
    ruleset: PropRuleset,
    *,
    sessions_count: int,
    qty: int,
    delta_ticks: int,
    start: dt.date = DEFAULT_START,
) -> tuple[list[tuple[int, int, int, int, int, int]], dt.date, int]:
    days = _sessions(start, sessions_count)
    rows: list[tuple[int, int, int, int, int, int]] = []
    price = BASE_TICKS
    for day in days:
        session = _session(day)
        next_price = price + delta_ticks * qty
        rows.extend(_day_rows(session, price, next_price, qty))
        price = next_price
    horizon = (days[-1] - start).days + 2
    return rows, start, horizon


def _run_fast(scenario: Scenario) -> Any:
    from crucible.prop.attempt import simulate_attempt

    if scenario.root is None:
        _root, spec = root_and_spec(scenario.ruleset)
    else:
        spec = spec_for_root(scenario.root)
    return simulate_attempt(
        bars=scenario.bars,
        targets=scenario.targets,
        rolls=scenario.rolls,
        raw=scenario.raw,
        spec=spec,
        costs=COSTS,
        ruleset=scenario.ruleset,
        start_trade_date=scenario.start_trade_date,
        max_horizon_days=scenario.horizon_days,
        calendar=CALENDAR,
        policy=scenario.policy,
        payout_policy=scenario.payout_policy,
        execution_mode="manual",
        profile=PROFILE,
        news_events=scenario.news_events or None,
        news_coverage=scenario.news_coverage,
    )


def _min_days_for_share(max_share: Decimal, comparison: str) -> int:
    days = 1
    while True:
        share = Decimal(1) / Decimal(days)
        if (share < max_share) if comparison == "<" else (share <= max_share):
            return days
        days += 1


def _min_failure_amount(phase: Any, phase_kind: str) -> Decimal:
    amounts: list[Decimal] = []
    for rule in _rules(phase, "trailing_drawdown"):
        amounts.append(Decimal(rule.amount_usd))
    for rule in _rules(phase, "static_drawdown"):
        amounts.append(Decimal(rule.amount_usd))
    for rule in _rules(phase, "daily_loss"):
        if rule.amount_usd is not None:
            amounts.append(Decimal(rule.amount_usd))
        if rule.amount_by_balance_tier is not None:
            amounts.extend(Decimal(tier.amount_usd) for tier in rule.amount_by_balance_tier)
        if rule.pct_of_reference is not None:
            amounts.append(Decimal("1000000"))
    return min(amounts) if amounts else Decimal("1000000000")


def _payout_cap_floor(payout: Any, index: int) -> Decimal | None:
    values: list[Decimal] = []
    if isinstance(payout.max_usd, Decimal):
        values.append(Decimal(payout.max_usd))
    if payout.max_usd_by_payout:
        declared = payout.max_usd_by_payout[min(index, len(payout.max_usd_by_payout) - 1)]
        if isinstance(declared, Decimal):
            values.append(Decimal(declared))
    return min(values) if values else None


def _payout_gross_and_withdrawable(
    payout: Any,
    index: int,
    balance: Decimal,
    withdrawable: Decimal,
    profit_since: Decimal,
) -> tuple[Decimal, Decimal]:
    """Mirror ``Payout._cap`` and ``decision`` in dollars for planning.

    Returns ``(gross, withdrawable)`` with the same rounding as the engine, expressed in
    dollars rounded down to micro-dollars (the engine's money unit).
    """
    to_micro = Decimal(1_000_000)

    def micro(dollars: Decimal) -> int:
        return int((dollars * to_micro).to_integral_value(rounding=ROUND_FLOOR))

    balance_micro = micro(balance)
    withdrawable_micro = micro(withdrawable)
    profit_micro = micro(profit_since)
    cap = withdrawable_micro
    floor_cap = _payout_cap_floor(payout, index)
    if floor_cap is not None:
        cap = min(cap, micro(floor_cap))
    if payout.max_pct_of_balance is not None:
        cap = min(
            cap,
            int(
                (
                    Decimal(balance_micro) * Decimal(payout.max_pct_of_balance) / 100
                ).to_integral_value(rounding=ROUND_HALF_UP)
            ),
        )
    if payout.max_share_of_withdrawable is not None:
        cap = min(
            cap,
            int(
                (
                    Decimal(withdrawable_micro) * Decimal(payout.max_share_of_withdrawable)
                ).to_integral_value(rounding=ROUND_HALF_UP)
            ),
        )
    if payout.min_new_profit_share_of_request is not None:
        share = Decimal(payout.min_new_profit_share_of_request)
        cap = min(
            cap,
            int((Decimal(profit_micro) / share).to_integral_value(rounding=ROUND_FLOOR)),
        )
    gross_micro = min(cap, withdrawable_micro)
    return Decimal(gross_micro) / to_micro, Decimal(withdrawable_micro) / to_micro


def _required_profit_for_payout(
    payout: Any,
    index: int,
    start_balance: Decimal,
    balance_before: Decimal,
    *,
    first: bool,
) -> tuple[Decimal, Decimal]:
    """(required additional profit, required withdrawable) for gross >= min_usd.

    ``balance_before`` is the adjusted balance immediately before this payout's profit run
    (the starting balance for the first payout, the post-first-payout balance for the second).
    ``required additional profit`` is balance growth from ``balance_before`` to this payout.
    """
    min_usd = Decimal(payout.min_usd)
    buffer = Decimal(payout.buffer_usd)
    withdrawable_needed = min_usd
    if payout.max_share_of_withdrawable is not None:
        share = Decimal(payout.max_share_of_withdrawable)
        withdrawable_needed = max(withdrawable_needed, (min_usd + Decimal(1)) / share)
    # withdrawable = (balance_before + additional) - (start_balance + buffer); base is
    # unchanged in shipped files (unchanged or lock_on_first_payout).
    additional = max(
        Decimal(0),
        start_balance + buffer + withdrawable_needed - balance_before,
    )
    if payout.min_new_profit_share_of_request is not None:
        share = Decimal(payout.min_new_profit_share_of_request)
        additional = max(additional, min_usd * share + Decimal(1))
    if payout.max_pct_of_balance is not None:
        pct = Decimal(payout.max_pct_of_balance)
        balance_needed = (min_usd + Decimal(1)) * Decimal(100) / pct
        additional = max(additional, balance_needed - balance_before)
    additional = max(
        additional,
        Decimal(payout.min_profit_since_last_usd),
    )
    if payout.cycle_goal_usd is not None:
        additional = max(additional, Decimal(payout.cycle_goal_usd))
    _ = (index, first)
    return additional, withdrawable_needed


def _post_payout_threshold_rel(
    phase: Any,
    start_balance: Decimal,
    total_profit: Decimal,
    gross: Decimal,
    fee_day: Decimal,
    *,
    day_start_rel: Decimal,
) -> Decimal:
    """Highest drawdown threshold relative to start at the payout close (ADR-0126).

    Includes trailing (locked or trailing from the pre-payout high-water mark), static and the
    payout day's daily-loss reference. ``total_profit`` is the cumulative adjusted profit at the
    pre-payout close; ``day_start_rel`` is the adjusted balance at that rule-day's start (before
    that day's trading); ``gross`` is the withdrawal.
    """
    max_hwm_rel = total_profit + fee_day
    thresholds: list[Decimal] = []
    trailing_rules = _rules(phase, "trailing_drawdown")
    for rule in trailing_rules:
        amount = Decimal(rule.amount_usd)
        threshold_rel = max_hwm_rel - amount
        lock = rule.lock
        if lock is not None:
            trigger = False
            if lock.on and "first_payout" in lock.on:
                trigger = True
            if lock.on and "hwm" in lock.on:
                if (
                    lock.at_balance_usd is not None
                    and max_hwm_rel >= Decimal(lock.at_balance_usd) - start_balance
                ):
                    trigger = True
                if lock.at_offset_usd is not None and max_hwm_rel >= Decimal(lock.at_offset_usd):
                    trigger = True
            if trigger:
                if lock.locked_threshold_usd is not None:
                    level = Decimal(lock.locked_threshold_usd)
                else:
                    offset = (
                        Decimal(lock.locked_offset_usd)
                        if lock.locked_offset_usd is not None
                        else Decimal(0)
                    )
                    level = start_balance + offset
                threshold_rel = level - start_balance
        thresholds.append(threshold_rel)
    for rule in _rules(phase, "static_drawdown"):
        thresholds.append(-Decimal(rule.amount_usd))
    reference_balance = start_balance + day_start_rel
    for rule in _rules(phase, "daily_loss"):
        amount: Decimal | None = None
        if rule.amount_usd is not None:
            amount = Decimal(rule.amount_usd)
        elif rule.amount_by_balance_tier:
            tiers = list(rule.amount_by_balance_tier)
            chosen = tiers[0]
            for tier in tiers:
                if reference_balance >= Decimal(tier.min_balance_usd):
                    chosen = tier
            amount = Decimal(chosen.amount_usd)
        elif rule.pct_of_peak_profit is not None:
            peak = max(Decimal(0), day_start_rel + fee_day, total_profit + fee_day)
            amount = peak * Decimal(rule.pct_of_peak_profit) / Decimal(100)
        elif rule.pct_of_reference is not None:
            amount = reference_balance * Decimal(rule.pct_of_reference) / Decimal(100)
        if amount is not None:
            thresholds.append(day_start_rel - amount)
    if not thresholds:
        return Decimal(0)
    return max(thresholds)


def _pass_and_payouts(ruleset: PropRuleset) -> list[Scenario]:
    root, spec = root_and_spec(ruleset)
    qty = 1
    tick_value = _tick_value(spec)
    fee_day = 2 * _per_side_fee(ruleset, root) * qty
    eval_phase = _phase(ruleset, "evaluation")
    funded_phase = _phase(ruleset, "funded")
    payouts = _rules(funded_phase, "payout") if funded_phase is not None else []
    payout = payouts[0] if payouts else None
    consistency_rules = (
        [
            rule
            for rule in _rules(funded_phase, "consistency")
            if getattr(rule, "applies_to", None) == "payout"
        ]
        if funded_phase is not None
        else []
    )

    def ticks_for_net(net_target: Decimal) -> int:
        gross = net_target + fee_day
        if gross <= 0:
            return 1
        return max(1, int((gross / (tick_value * qty)).to_integral_value(rounding=ROUND_CEILING)))

    eval_days = 8 if eval_phase is not None else 0
    eval_ticks = 0
    if eval_phase is not None:
        target = max(
            (Decimal(rule.amount_usd) for rule in _rules(eval_phase, "profit_target")),
            default=Decimal(0),
        )
        eval_ticks = ticks_for_net(target * Decimal("1.05") / Decimal(eval_days))

    if payout is None or funded_phase is None:
        sessions = _sessions(DEFAULT_START, max(eval_days + 1, 2))
        rows: list[tuple[int, int, int, int, int, int]] = []
        price = BASE_TICKS
        for index in range(max(eval_days, 1)):
            session = _session(sessions[index])
            next_price = price + (eval_ticks or 1) * qty
            rows.extend(_day_rows(session, price, next_price, qty))
            price = next_price
        horizon = (sessions[max(eval_days - 1, 0)] - DEFAULT_START).days + 2
        return [
            _scenario(
                "pass_and_payouts",
                ruleset,
                rows,
                start=DEFAULT_START,
                horizon_days=horizon,
                tags=("pass", "funded"),
            )
        ]

    start_balance = Decimal(str(funded_phase.starting_balance_usd))
    min_profitable = int(payout.min_profitable_days)
    min_traded = int(payout.min_traded_days)
    min_days_since = int(payout.min_days_since_last)
    min_day_profit = Decimal(payout.min_day_profit_usd)
    buffer = Decimal(payout.buffer_usd)
    consistency_first = 1
    consistency_after = 1
    for rule in consistency_rules:
        needed = _min_days_for_share(Decimal(rule.max_day_share), rule.comparison)
        consistency_first = max(consistency_first, needed)
        consistency_after = max(consistency_after, needed)
    all_sessions = _sessions(DEFAULT_START, eval_days + 70)
    funded_start = all_sessions[eval_days]

    n1 = max(1, min_profitable, min_traded, min_days_since, consistency_first)
    if payout.first_payout_after_calendar_days is not None:
        while (all_sessions[eval_days + n1 - 1] - funded_start).days < int(
            payout.first_payout_after_calendar_days
        ):
            n1 += 1

    required1, _withdrawable1 = _required_profit_for_payout(
        payout, 0, start_balance, start_balance, first=True
    )
    fee_entry = fee_day / Decimal(2)
    cushion_margin = Decimal("50")

    # The withdrawal must leave the adjusted balance above every threshold that stays in
    # force on the next rule-day (a payout-triggered or hwm lock, a trailing threshold from
    # the pre-payout high-water mark, a static floor, and the next day's daily reference).
    # Increase the first run's profit until the post-payout balance clears them with room
    # for the entry fee and an adverse tick at entry. A capped payout leaves the excess in
    # the account; an uncapped payout leaves only the rule's buffer, which is enough when
    # the ruleset ships no threshold above the buffer.
    for _ in range(60):
        per_day1 = max(required1 / Decimal(n1), min_day_profit)
        ticks1 = ticks_for_net(per_day1)
        net1 = Decimal(ticks1) * tick_value * qty - fee_day
        total1 = Decimal(n1) * net1
        withdrawable1 = max(Decimal(0), total1 - buffer)
        gross1, withdrawable1 = _payout_gross_and_withdrawable(
            payout, 0, start_balance + total1, withdrawable1, total1
        )
        post_balance_rel = total1 - gross1
        max_thr = _post_payout_threshold_rel(
            funded_phase,
            start_balance,
            total1,
            gross1,
            fee_day,
            day_start_rel=total1 - net1,
        )
        if post_balance_rel - fee_entry > max_thr:
            break
        deficit = max_thr + fee_entry - post_balance_rel
        required1 += max(deficit, tick_value) + cushion_margin
    else:
        raise LookupError(
            f"{ruleset.ruleset_id} v{ruleset.version}: cannot fund a payout that leaves"
            " the account above its post-payout threshold"
        )

    n2 = max(1, min_profitable, min_traded, min_days_since, consistency_after)
    balance_after_first = start_balance + total1 - gross1
    required2, _withdrawable2 = _required_profit_for_payout(
        payout,
        1,
        start_balance,
        balance_after_first,
        first=False,
    )
    per_day2_net = max(required2 / Decimal(n2), min_day_profit, net1)
    ticks2 = ticks_for_net(per_day2_net)

    total_sessions = eval_days + n1 + n2
    all_sessions = _sessions(DEFAULT_START, total_sessions + 1)
    rows: list[tuple[int, int, int, int, int, int]] = []
    price = BASE_TICKS
    for index in range(eval_days):
        session = _session(all_sessions[index])
        next_price = price + eval_ticks * qty
        rows.extend(_day_rows(session, price, next_price, qty))
        price = next_price
    for index in range(eval_days, eval_days + n1):
        session = _session(all_sessions[index])
        next_price = price + ticks1 * qty
        rows.extend(_day_rows(session, price, next_price, qty))
        price = next_price
    for index in range(eval_days + n1, total_sessions):
        session = _session(all_sessions[index])
        next_price = price + ticks2 * qty
        rows.extend(_day_rows(session, price, next_price, qty))
        price = next_price
    horizon = (all_sessions[total_sessions - 1] - DEFAULT_START).days + 2
    return [
        _scenario(
            "pass_and_payouts",
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=horizon,
            tags=("pass", "funded", "payout", "second_payout"),
        )
    ]


def _eval_prefix(
    ruleset: PropRuleset,
    root: str,
    spec: FuturesContractSpec,
    total_sessions: int,
) -> tuple[int, list[tuple[int, int, int, int, int, int]], int, list[dt.date]]:
    """Profitable evaluation prefix (8 days) that passes the shipped evaluation phase."""
    qty = 1
    tick_value = _tick_value(spec)
    fee_day = 2 * _per_side_fee(ruleset, root) * qty
    eval_phase = _phase(ruleset, "evaluation")
    eval_days = 8 if eval_phase is not None else 0
    sessions = _sessions(DEFAULT_START, max(eval_days + 1, total_sessions))
    rows: list[tuple[int, int, int, int, int, int]] = []
    price = BASE_TICKS
    if eval_phase is not None:
        target = max(
            (Decimal(rule.amount_usd) for rule in _rules(eval_phase, "profit_target")),
            default=Decimal(0),
        )
        gross = target * Decimal("1.05") / Decimal(eval_days) + fee_day
        ticks = max(1, int((gross / (tick_value * qty)).to_integral_value(rounding=ROUND_CEILING)))
        for index in range(eval_days):
            session = _session(sessions[index])
            next_price = price + ticks * qty
            rows.extend(_day_rows(session, price, next_price, qty))
            price = next_price
    return eval_days, rows, price, sessions


def _calendar_days_sessions(
    sessions: list[dt.date], eval_days: int, funded_start: dt.date, calendar_days: int
) -> int:
    n = 1
    while eval_days + n - 1 < len(sessions):
        if (sessions[eval_days + n - 1] - funded_start).days >= calendar_days:
            return n
        n += 1
    raise RuntimeError("not enough sessions for the first-payout calendar gate")


def _payout_refusal_scenarios(ruleset: PropRuleset) -> list[Scenario]:
    """Scenarios that reach every other payout gate and fail one: consistency, buffer, days."""
    root, spec = root_and_spec(ruleset)
    funded = _phase(ruleset, "funded")
    if funded is None:
        return []
    payouts = _rules(funded, "payout")
    if not payouts:
        return []
    payout = payouts[0]
    consistency_rules = [
        rule
        for rule in _rules(funded, "consistency")
        if getattr(rule, "applies_to", None) == "payout"
    ]
    qty = 1
    tick_value = _tick_value(spec)
    fee_day = 2 * _per_side_fee(ruleset, root) * qty

    def net_for_ticks(ticks: int) -> Decimal:
        return Decimal(ticks) * tick_value * qty - fee_day

    def ticks_ceil_net(target_net: Decimal) -> int:
        gross = max(target_net + fee_day, Decimal(0))
        return max(1, int((gross / (tick_value * qty)).to_integral_value(rounding=ROUND_CEILING)))

    min_days_since = int(payout.min_days_since_last)
    min_profitable = int(payout.min_profitable_days)
    min_traded = int(payout.min_traded_days)
    min_day_profit = Decimal(payout.min_day_profit_usd)
    buffer = Decimal(payout.buffer_usd)
    consistency_min = 1
    max_share = Decimal(0)
    strict = False
    for rule in consistency_rules:
        needed = _min_days_for_share(Decimal(rule.max_day_share), rule.comparison)
        consistency_min = max(consistency_min, needed)
        if Decimal(rule.max_day_share) > max_share:
            max_share = Decimal(rule.max_day_share)
            strict = rule.comparison == "<"

    base_sessions_needed = max(1, min_days_since, min_profitable, min_traded, consistency_min)
    eval_days_est = 8 if _phase(ruleset, "evaluation") is not None else 0
    all_sessions_needed = eval_days_est + max(base_sessions_needed, 20) + 10
    if payout.first_payout_after_calendar_days is not None:
        all_sessions_needed = max(all_sessions_needed, eval_days_est + 60)

    scenarios: list[Scenario] = []

    def build(
        name: str,
        tag: str,
        eval_days: int,
        rows: list[tuple[int, int, int, int, int, int]],
        sessions: list[dt.date],
        last_index: int,
    ) -> Scenario:
        horizon = (sessions[last_index] - DEFAULT_START).days + 2
        return _scenario(
            name,
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=horizon,
            tags=(tag, "payout_refused"),
        )

    # 1) Consistency refuses a payout that every other gate allows.
    if consistency_rules and max_share > 0:
        eval_days, rows, price, sessions = _eval_prefix(
            ruleset, root, spec, all_sessions_needed + 1
        )
        funded_start = sessions[eval_days]
        n = max(1, min_days_since, min_profitable, min_traded, 2)
        if payout.first_payout_after_calendar_days is not None:
            n = max(
                n,
                _calendar_days_sessions(
                    sessions, eval_days, funded_start, int(payout.first_payout_after_calendar_days)
                ),
            )
        required, _ = _required_profit_for_payout(
            payout,
            0,
            Decimal(str(funded.starting_balance_usd)),
            Decimal(str(funded.starting_balance_usd)),
            first=True,
        )
        small_ticks = 1
        small_net = net_for_ticks(small_ticks)
        if min_profitable > 0 and small_net < min_day_profit:
            small_ticks = ticks_ceil_net(min_day_profit)
            small_net = net_for_ticks(small_ticks)
        small_total = Decimal(n - 1) * small_net
        share_limit = max_share
        # need P1 / (P1 + small_total) to violate the consistency comparison
        total_target = max(
            required,
            small_total / (Decimal(1) - share_limit) * Decimal("1.2")
            if share_limit < 1
            else required,
        )
        big_net_target = max(Decimal(0), total_target - small_total)
        big_ticks = ticks_ceil_net(big_net_target)
        while True:
            big_net = net_for_ticks(big_ticks)
            total_net = big_net + small_total
            share = big_net / total_net if total_net > 0 else Decimal(0)
            violates = (share >= share_limit) if strict else (share > share_limit)
            if violates and total_net >= required:
                break
            big_ticks += 1
        for index in range(n):
            session = _session(sessions[eval_days + index])
            ticks = big_ticks if index == 0 else small_ticks
            next_price = price + ticks * qty
            rows.extend(_day_rows(session, price, next_price, qty))
            price = next_price
        scenarios.append(
            build(
                "payout_refused_consistency",
                "payout_refused_consistency",
                eval_days,
                rows,
                sessions,
                eval_days + n - 1,
            )
        )

    # 2) Buffer refuses a payout: all days/gates pass, withdrawable <= buffer.
    if buffer > 0:
        eval_days, rows, price, sessions = _eval_prefix(
            ruleset, root, spec, all_sessions_needed + 1
        )
        funded_start = sessions[eval_days]
        n = max(1, min_days_since, min_profitable, min_traded, consistency_min)
        if payout.first_payout_after_calendar_days is not None:
            n = max(
                n,
                _calendar_days_sessions(
                    sessions, eval_days, funded_start, int(payout.first_payout_after_calendar_days)
                ),
            )
        per_day_net_cap = buffer / Decimal(n)
        ticks = max(
            1,
            int(
                ((per_day_net_cap + fee_day) / (tick_value * qty)).to_integral_value(
                    rounding=ROUND_FLOOR
                )
            ),
        )
        net_day = net_for_ticks(ticks)
        if min_profitable > 0 and net_day < min_day_profit:
            ticks = ticks_ceil_net(min_day_profit)
            net_day = net_for_ticks(ticks)
        for index in range(n):
            session = _session(sessions[eval_days + index])
            next_price = price + ticks * qty
            rows.extend(_day_rows(session, price, next_price, qty))
            price = next_price
        scenarios.append(
            build(
                "payout_refused_buffer",
                "payout_refused_buffer",
                eval_days,
                rows,
                sessions,
                eval_days + n - 1,
            )
        )

    # 3) Days gate refuses a payout while consistency, buffer and caps are satisfied.
    has_days_gate = (
        min_days_since > 0
        or min_profitable > 0
        or min_traded > 0
        or payout.first_payout_after_calendar_days is not None
    )
    if has_days_gate:
        eval_days, rows, price, sessions = _eval_prefix(
            ruleset, root, spec, all_sessions_needed + 1
        )
        funded_start = sessions[eval_days]
        n = max(1, consistency_min)
        calendar_ok = payout.first_payout_after_calendar_days is None or (
            sessions[eval_days + n - 1] - funded_start
        ).days >= int(payout.first_payout_after_calendar_days)
        days_gate_fails = (
            n < min_days_since or n < min_profitable or n < min_traded or not calendar_ok
        )
        if days_gate_fails:
            required, _ = _required_profit_for_payout(
                payout,
                0,
                Decimal(str(funded.starting_balance_usd)),
                Decimal(str(funded.starting_balance_usd)),
                first=True,
            )
            ticks = ticks_ceil_net(max(required / Decimal(n), min_day_profit))
            for index in range(n):
                session = _session(sessions[eval_days + index])
                next_price = price + ticks * qty
                rows.extend(_day_rows(session, price, next_price, qty))
                price = next_price
            scenarios.append(
                build(
                    "payout_refused_days",
                    "payout_refused_days",
                    eval_days,
                    rows,
                    sessions,
                    eval_days + n - 1,
                )
            )

    return scenarios


def _daily_amount_dollars(rule: Any, balance: Decimal) -> Decimal:
    if rule.amount_usd is not None:
        return Decimal(rule.amount_usd)
    if rule.amount_by_balance_tier:
        tiers = list(rule.amount_by_balance_tier)
        chosen = tiers[0]
        for tier in tiers:
            if balance >= Decimal(tier.min_balance_usd):
                chosen = tier
        return Decimal(chosen.amount_usd)
    if rule.pct_of_reference is not None:
        return balance * Decimal(rule.pct_of_reference) / Decimal(100)
    return Decimal(0)


def _daily_lock_scenarios(ruleset: PropRuleset) -> list[Scenario]:
    """Soft daily loss: lock, blocked entry during the lock, unlock on the next reset."""
    scenarios: list[Scenario] = []
    for phase_kind in ("evaluation", "funded"):
        phase = _phase(ruleset, phase_kind)
        if phase is None:
            continue
        rules = _rules(phase, "daily_loss")
        if not rules:
            continue
        rule = rules[0]
        root, spec = root_and_spec(ruleset)
        qty = 1
        tick_value = _tick_value(spec)
        fee_entry = _per_side_fee(ruleset, root) * qty
        start_balance = Decimal(str(phase.starting_balance_usd))
        amount = _daily_amount_dollars(rule, start_balance)
        if amount <= 0:
            continue
        eval_days_est = 8 if _phase(ruleset, "evaluation") is not None else 0
        eval_days, rows, price, sessions = _eval_prefix(ruleset, root, spec, eval_days_est + 5)
        if phase_kind == "funded":
            if eval_days == 0:
                pass
            base_index = eval_days
        else:
            rows = []
            price = BASE_TICKS
            base_index = 0
        # Cross the daily threshold just inside this rule-day, above the hard thresholds.
        drop_needed = amount - fee_entry + tick_value + tick_value
        drop_ticks = max(
            1,
            int((drop_needed / (tick_value * qty)).to_integral_value(rounding=ROUND_CEILING)),
        )
        if rule.action == "soft_lock_until_reset":
            day_session = _session(sessions[base_index])
            opened = _open_time_ns(day_session)
            close = _close_time_ns(day_session)
            p0 = price
            p_low = p0 - drop_ticks * qty
            rows.extend(
                [
                    (opened + MINUTE, p0, p0, p0, p0, 1),
                    (
                        opened + 2 * MINUTE,
                        p0,
                        p0,
                        p_low,
                        p_low,
                        0,
                    ),
                    (opened + 3 * MINUTE, p_low, p_low, p_low, p_low, 1),
                    (close, p_low, p_low, p_low, p_low, 0),
                ]
            )
            next_session = _session(sessions[base_index + 1])
            rows.extend(_day_rows(next_session, p_low, p_low, qty=1))
            last_index = base_index + 1
            name = f"soft_daily_lock_{phase_kind}"
            scenarios.append(
                _scenario(
                    name,
                    ruleset,
                    rows,
                    start=DEFAULT_START,
                    horizon_days=(sessions[last_index] - DEFAULT_START).days + 3,
                    tags=("soft_daily_lock", "lock", "unlock", "entry_blocked"),
                    payout_policy="none",
                )
            )
        if rule.action == "fail":
            day_session = _session(sessions[base_index])
            opened = _open_time_ns(day_session)
            close = _close_time_ns(day_session)
            p0 = price
            p_low = p0 - drop_ticks * qty
            rows.extend(
                [
                    (opened + MINUTE, p0, p0, p0, p0, 1),
                    (opened + 2 * MINUTE, p0, p0, p_low, p_low, 0),
                    (close, p_low, p_low, p_low, p_low, 0),
                ]
            )
            scenarios.append(
                _scenario(
                    f"daily_loss_fail_{phase_kind}",
                    ruleset,
                    rows,
                    start=DEFAULT_START,
                    horizon_days=(sessions[base_index] - DEFAULT_START).days + 3,
                    tags=("daily_loss_fail",),
                    payout_policy="none",
                )
            )
    return scenarios


def _hwm_lock_scenario(ruleset: PropRuleset) -> list[Scenario]:
    """Reach a trailing HWM lock, then draw down past the unlocked threshold but above the lock."""
    funded = _phase(ruleset, "funded")
    if funded is None:
        return []
    trailing = [
        rule
        for rule in _rules(funded, "trailing_drawdown")
        if rule.lock is not None and rule.lock.on and "hwm" in rule.lock.on
    ]
    if not trailing:
        return []
    rule = trailing[0]
    lock = rule.lock
    root, spec = root_and_spec(ruleset)
    qty = 1
    tick_value = _tick_value(spec)
    fee_entry = _per_side_fee(ruleset, root) * qty
    fee_day = 2 * fee_entry
    start_balance = Decimal(str(funded.starting_balance_usd))
    amount = Decimal(rule.amount_usd)
    if lock.at_balance_usd is not None:
        trigger_rel = Decimal(lock.at_balance_usd) - start_balance
    else:
        trigger_rel = Decimal(lock.at_offset_usd or 0)
    if lock.locked_threshold_usd is not None:
        locked_rel = Decimal(lock.locked_threshold_usd) - start_balance
    else:
        locked_rel = Decimal(lock.locked_offset_usd or 0)
    eval_days_est = 8 if _phase(ruleset, "evaluation") is not None else 0
    eval_days, rows, price, sessions = _eval_prefix(ruleset, root, spec, eval_days_est + 14)
    # Profit enough to trigger the HWM lock and rise clearly above it, then crash to just
    # above the locked threshold but below the trailing HWM threshold.
    base_profit = max(trigger_rel, locked_rel + amount)
    target_profit = base_profit + max(Decimal("400"), 12 * tick_value)
    n_days = 4
    gross_per_day = target_profit / Decimal(n_days) + fee_day
    ticks_per_day = max(
        1,
        int((gross_per_day / (tick_value * qty)).to_integral_value(rounding=ROUND_CEILING)),
    )
    total_profit = Decimal(n_days) * (Decimal(ticks_per_day) * tick_value * qty - fee_day)
    if total_profit <= locked_rel + amount + 3 * tick_value:
        ticks_per_day += 1
        total_profit = Decimal(n_days) * (Decimal(ticks_per_day) * tick_value * qty - fee_day)
    for index in range(n_days):
        session = _session(sessions[eval_days + index])
        next_price = price + ticks_per_day * qty
        rows.extend(_day_rows(session, price, next_price, qty))
        price = next_price
    # Equity after the crash's entry fee and adverse move: just above the locked threshold.
    margin = 2 * tick_value + fee_entry
    drop_value = total_profit - fee_entry - (locked_rel + margin)
    drop_ticks = max(
        1,
        int((drop_value / (tick_value * qty)).to_integral_value(rounding=ROUND_FLOOR)),
    )
    crash_session = _session(sessions[eval_days + n_days])
    opened = _open_time_ns(crash_session)
    close = _close_time_ns(crash_session)
    p0 = price
    p_low = p0 - drop_ticks * qty
    rows.extend(
        [
            (opened + MINUTE, p0, p0, p0, p0, 1),
            (opened + 2 * MINUTE, p0, p0, p_low, p_low, 0),
            (opened + 3 * MINUTE, p_low, p_low, p_low, p_low, 0),
            (close, p_low, p_low, p_low, p_low, 0),
        ]
    )
    last_session = sessions[eval_days + n_days]
    return [
        _scenario(
            "lock_by_hwm",
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=(last_session - DEFAULT_START).days + 3,
            tags=("lock_by_hwm",),
            payout_policy="none",
        )
    ]


def _first_payout_lock_scenario(ruleset: PropRuleset) -> list[Scenario]:
    """After a first payout, draw down below the payout-locked threshold (which is above the
    unlocked trailing level when the lock tightens after the withdrawal)."""
    funded = _phase(ruleset, "funded")
    if funded is None:
        return []
    trailing = [
        rule
        for rule in _rules(funded, "trailing_drawdown")
        if rule.lock is not None and rule.lock.on and "first_payout" in rule.lock.on
    ]
    payouts = _rules(funded, "payout")
    if not trailing or not payouts:
        return []
    rule = trailing[0]
    payout = payouts[0]
    lock = rule.lock
    root, spec = root_and_spec(ruleset)
    qty = 1
    tick_value = _tick_value(spec)
    fee_day = 2 * _per_side_fee(ruleset, root) * qty
    fee_entry = fee_day / Decimal(2)
    start_balance = Decimal(str(funded.starting_balance_usd))
    amount = Decimal(rule.amount_usd)
    if lock.locked_threshold_usd is not None:
        locked_rel = Decimal(lock.locked_threshold_usd) - start_balance
    else:
        locked_rel = Decimal(lock.locked_offset_usd or 0)
    consistency_rules = [
        r for r in _rules(funded, "consistency") if getattr(r, "applies_to", None) == "payout"
    ]
    min_profitable = int(payout.min_profitable_days)
    min_traded = int(payout.min_traded_days)
    min_days_since = int(payout.min_days_since_last)
    min_day_profit = Decimal(payout.min_day_profit_usd)
    buffer = Decimal(payout.buffer_usd)
    consistency_first = 1
    for r in consistency_rules:
        consistency_first = max(
            consistency_first, _min_days_for_share(Decimal(r.max_day_share), r.comparison)
        )
    eval_days_est = 8 if _phase(ruleset, "evaluation") is not None else 0
    eval_days, rows, price, sessions = _eval_prefix(ruleset, root, spec, eval_days_est + 60)
    funded_start = sessions[eval_days]
    n1 = max(1, min_profitable, min_traded, min_days_since, consistency_first)
    if payout.first_payout_after_calendar_days is not None:
        n1 = max(
            n1,
            _calendar_days_sessions(
                sessions, eval_days, funded_start, int(payout.first_payout_after_calendar_days)
            ),
        )
    required1, _ = _required_profit_for_payout(payout, 0, start_balance, start_balance, first=True)

    def ticks_for_net(net_target: Decimal) -> int:
        gross = max(net_target + fee_day, Decimal(0))
        return max(1, int((gross / (tick_value * qty)).to_integral_value(rounding=ROUND_CEILING)))

    for _ in range(60):
        per_day1 = max(required1 / Decimal(n1), min_day_profit)
        ticks1 = ticks_for_net(per_day1)
        net1 = Decimal(ticks1) * tick_value * qty - fee_day
        total1 = Decimal(n1) * net1
        withdrawable1 = max(Decimal(0), total1 - buffer)
        gross1, withdrawable1 = _payout_gross_and_withdrawable(
            payout, 0, start_balance + total1, withdrawable1, total1
        )
        post_balance_rel = total1 - gross1
        max_thr = _post_payout_threshold_rel(
            funded,
            start_balance,
            total1,
            gross1,
            fee_day,
            day_start_rel=total1 - net1,
        )
        if post_balance_rel - fee_entry > max_thr:
            break
        required1 += max(max_thr + fee_entry - post_balance_rel, tick_value) + Decimal("50")
    else:
        return []
    for index in range(n1):
        session = _session(sessions[eval_days + index])
        next_price = price + ticks1 * qty
        rows.extend(_day_rows(session, price, next_price, qty))
        price = next_price
    # Crash to below the locked threshold but above the trailing level without the lock.
    unlocked_rel = total1 + fee_day - amount
    if locked_rel <= unlocked_rel:
        return []
    target_equity_rel = locked_rel - 3 * tick_value
    if target_equity_rel <= unlocked_rel:
        return []
    drop_value = post_balance_rel - fee_entry - target_equity_rel
    if drop_value <= tick_value:
        return []
    drop_ticks = max(
        1,
        int((drop_value / (tick_value * qty)).to_integral_value(rounding=ROUND_CEILING)),
    )
    crash_index = eval_days + n1
    crash_session = _session(sessions[crash_index])
    opened = _open_time_ns(crash_session)
    close = _close_time_ns(crash_session)
    p0 = price
    p_low = p0 - drop_ticks * qty
    rows.extend(
        [
            (opened + MINUTE, p0, p0, p0, p0, 1),
            (opened + 2 * MINUTE, p0, p0, p_low, p_low, 0),
            (opened + 3 * MINUTE, p_low, p_low, p_low, p_low, 0),
            (close, p_low, p_low, p_low, p_low, 0),
        ]
    )
    return [
        _scenario(
            "lock_by_first_payout",
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=(sessions[crash_index] - DEFAULT_START).days + 3,
            tags=("lock_by_first_payout",),
        )
    ]


def _alternate_payout_scenarios(ruleset: PropRuleset) -> list[Scenario]:
    """When a payout group has several paths, drive the smaller-minimum path so it pays."""
    funded = _phase(ruleset, "funded")
    if funded is None:
        return []
    payouts = _rules(funded, "payout")
    if len(payouts) < 2:
        return []
    root, spec = root_and_spec(ruleset)
    qty = 1
    tick_value = _tick_value(spec)
    fee_day = 2 * _per_side_fee(ruleset, root) * qty
    consistency_rules = [
        rule
        for rule in _rules(funded, "consistency")
        if getattr(rule, "applies_to", None) == "payout"
    ]
    scenarios: list[Scenario] = []
    for target_index, payout in enumerate(payouts):
        other_min = min(
            Decimal(other.min_usd) for index, other in enumerate(payouts) if index != target_index
        )
        if Decimal(payout.min_usd) >= other_min:
            continue
        start_balance = Decimal(str(funded.starting_balance_usd))
        min_profitable = int(payout.min_profitable_days)
        min_traded = int(payout.min_traded_days)
        min_days_since = int(payout.min_days_since_last)
        min_day_profit = Decimal(payout.min_day_profit_usd)
        consistency_min = 1
        for rule in consistency_rules:
            consistency_min = max(
                consistency_min, _min_days_for_share(Decimal(rule.max_day_share), rule.comparison)
            )
        n_days = max(
            1,
            min_profitable,
            min_traded,
            min_days_since,
            consistency_min,
        )
        eval_days_est = 8 if _phase(ruleset, "evaluation") is not None else 0
        eval_days, rows, price, sessions = _eval_prefix(
            ruleset, root, spec, eval_days_est + n_days + 4
        )
        if payout.first_payout_after_calendar_days is not None:
            n_days = max(
                n_days,
                _calendar_days_sessions(
                    sessions,
                    eval_days,
                    sessions[eval_days],
                    int(payout.first_payout_after_calendar_days),
                ),
            )
        required, _ = _required_profit_for_payout(
            payout, target_index, start_balance, start_balance, first=True
        )
        per_day = max(required / Decimal(n_days), min_day_profit)
        ticks = max(
            1,
            int(
                ((per_day + fee_day) / (tick_value * qty)).to_integral_value(rounding=ROUND_CEILING)
            ),
        )
        for index in range(n_days):
            session = _session(sessions[eval_days + index])
            next_price = price + ticks * qty
            rows.extend(_day_rows(session, price, next_price, qty))
            price = next_price
        scenarios.append(
            _scenario(
                f"alternate_payout_{target_index}",
                ruleset,
                rows,
                start=DEFAULT_START,
                horizon_days=(sessions[eval_days + n_days - 1] - DEFAULT_START).days + 3,
                tags=("alternate_payout", payout.rule_id),
            )
        )
    return scenarios


def _payout_gate_boundary_scenarios(ruleset: PropRuleset) -> list[Scenario]:
    """Profit just at a payout profit gate so a one-tick change in the gate is observable."""
    funded = _phase(ruleset, "funded")
    if funded is None:
        return []
    payouts = _rules(funded, "payout")
    if not payouts:
        return []
    payout = payouts[0]
    min_profit = Decimal(payout.min_profit_since_last_usd)
    if min_profit <= 0:
        return []
    root, spec = root_and_spec(ruleset)
    qty = 1
    tick_value = _tick_value(spec)
    fee_day = 2 * _per_side_fee(ruleset, root) * qty
    consistency_rules = [
        rule
        for rule in _rules(funded, "consistency")
        if getattr(rule, "applies_to", None) == "payout"
    ]
    consistency_min = 1
    for rule in consistency_rules:
        consistency_min = max(
            consistency_min, _min_days_for_share(Decimal(rule.max_day_share), rule.comparison)
        )
    min_days = max(
        1,
        int(payout.min_profitable_days),
        int(payout.min_traded_days),
        int(payout.min_days_since_last),
        consistency_min,
    )
    eval_days_est = 8 if _phase(ruleset, "evaluation") is not None else 0
    eval_days, rows, price, sessions = _eval_prefix(
        ruleset, root, spec, eval_days_est + min_days + 40
    )
    if payout.first_payout_after_calendar_days is not None:
        min_days = max(
            min_days,
            _calendar_days_sessions(
                sessions,
                eval_days,
                sessions[eval_days],
                int(payout.first_payout_after_calendar_days),
            ),
        )
    total_ticks = int(
        ((min_profit + Decimal(min_days) * fee_day) / (tick_value * qty)).to_integral_value(
            rounding=ROUND_CEILING
        )
    )
    total_ticks = max(total_ticks, min_days)
    base_ticks = total_ticks // min_days
    remainder = total_ticks % min_days
    for index in range(min_days):
        ticks = base_ticks + (1 if index < remainder else 0)
        ticks = max(1, ticks)
        session = _session(sessions[eval_days + index])
        next_price = price + ticks * qty
        rows.extend(_day_rows(session, price, next_price, qty))
        price = next_price
    return [
        _scenario(
            "payout_min_profit_boundary",
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=(sessions[eval_days + min_days - 1] - DEFAULT_START).days + 3,
            tags=("payout_min_profit_boundary",),
        )
    ]


def _payout_cycle_goal_scenarios(ruleset: PropRuleset) -> list[Scenario]:
    """Profit below a cycle goal at the first eligible close, then enough days to cross it."""
    funded = _phase(ruleset, "funded")
    if funded is None:
        return []
    payouts = _rules(funded, "payout")
    if not payouts:
        return []
    payout = payouts[0]
    if payout.cycle_goal_usd is None:
        return []
    goal = Decimal(payout.cycle_goal_usd)
    root, spec = root_and_spec(ruleset)
    qty = 1
    tick_value = _tick_value(spec)
    fee_day = 2 * _per_side_fee(ruleset, root) * qty
    consistency_rules = [
        rule
        for rule in _rules(funded, "consistency")
        if getattr(rule, "applies_to", None) == "payout"
    ]
    consistency_min = 1
    for rule in consistency_rules:
        consistency_min = max(
            consistency_min, _min_days_for_share(Decimal(rule.max_day_share), rule.comparison)
        )
    eligible_days = max(
        1,
        int(payout.min_profitable_days),
        int(payout.min_traded_days),
        int(payout.min_days_since_last),
        consistency_min,
    )
    eval_days_est = 8 if _phase(ruleset, "evaluation") is not None else 0
    # Total at the first consistency-eligible close is below the goal but above half of it.
    target_at_eligible = goal * Decimal("0.75")
    per_day_net = target_at_eligible / Decimal(eligible_days)
    ticks = max(
        1,
        int(
            ((per_day_net + fee_day) / (tick_value * qty)).to_integral_value(rounding=ROUND_CEILING)
        ),
    )
    per_day_actual = Decimal(ticks) * tick_value * qty - fee_day
    if per_day_actual <= 0:
        return []
    days_needed = max(
        eligible_days + 1,
        int((goal / per_day_actual).to_integral_value(rounding=ROUND_CEILING)) + 2,
    )
    eval_days, rows, price, sessions = _eval_prefix(
        ruleset, root, spec, eval_days_est + days_needed + 4
    )
    for index in range(days_needed):
        session = _session(sessions[eval_days + index])
        next_price = price + ticks * qty
        rows.extend(_day_rows(session, price, next_price, qty))
        price = next_price
    return [
        _scenario(
            "payout_cycle_goal_boundary",
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=(sessions[eval_days + days_needed - 1] - DEFAULT_START).days + 3,
            tags=("payout_cycle_goal_boundary",),
        )
    ]


def _alternate_payout_day_refusals(ruleset: PropRuleset) -> list[Scenario]:
    """A second payout path refused only by its own day counts."""
    funded = _phase(ruleset, "funded")
    if funded is None:
        return []
    payouts = _rules(funded, "payout")
    if len(payouts) < 2:
        return []
    root, spec = root_and_spec(ruleset)
    qty = 1
    tick_value = _tick_value(spec)
    fee_day = 2 * _per_side_fee(ruleset, root) * qty
    consistency_rules = [
        rule
        for rule in _rules(funded, "consistency")
        if getattr(rule, "applies_to", None) == "payout"
    ]
    consistency_min = 1
    for rule in consistency_rules:
        consistency_min = max(
            consistency_min, _min_days_for_share(Decimal(rule.max_day_share), rule.comparison)
        )
    scenarios: list[Scenario] = []
    for index, payout in enumerate(payouts[1:], start=1):
        n = max(1, consistency_min)
        if not (
            n < int(payout.min_days_since_last)
            or n < int(payout.min_profitable_days)
            or n < int(payout.min_traded_days)
        ):
            continue
        eval_days_est = 8 if _phase(ruleset, "evaluation") is not None else 0
        eval_days, rows, price, sessions = _eval_prefix(ruleset, root, spec, eval_days_est + n + 4)
        start_balance = Decimal(str(funded.starting_balance_usd))
        required, _ = _required_profit_for_payout(
            payout, index, start_balance, start_balance, first=True
        )
        ticks = max(
            1,
            int(
                ((required / Decimal(n) + fee_day) / (tick_value * qty)).to_integral_value(
                    rounding=ROUND_CEILING
                )
            ),
        )
        for day_index in range(n):
            session = _session(sessions[eval_days + day_index])
            next_price = price + ticks * qty
            rows.extend(_day_rows(session, price, next_price, qty))
            price = next_price
        scenarios.append(
            _scenario(
                f"alternate_payout_day_refusal_{index}",
                ruleset,
                rows,
                start=DEFAULT_START,
                horizon_days=(sessions[eval_days + n - 1] - DEFAULT_START).days + 3,
                tags=("payout_refused_days",),
            )
        )
    return scenarios


def _funded_failure(ruleset: PropRuleset) -> list[Scenario]:
    root, spec = root_and_spec(ruleset)
    qty, delta_ticks, _fee = _daily_profit_params(ruleset, root, spec)
    has_eval = _phase(ruleset, "evaluation") is not None
    profit_days = 8 if has_eval else 0
    days = _sessions(DEFAULT_START, profit_days + 16)
    rows: list[tuple[int, int, int, int, int, int]] = []
    price = BASE_TICKS
    for day in days[:profit_days]:
        session = _session(day)
        next_price = price + delta_ticks * qty
        rows.extend(_day_rows(session, price, next_price, qty))
        price = next_price
    funded_phase = _phase(ruleset, "funded")
    amounts = [
        Decimal(rule.amount_usd)
        for rule in (
            *_rules(funded_phase, "trailing_drawdown"),
            *_rules(funded_phase, "static_drawdown"),
        )
        if getattr(rule, "amount_usd", None) is not None
    ]
    amounts += [
        Decimal(rule.amount_usd)
        for rule in _rules(funded_phase, "daily_loss")
        if rule.amount_usd is not None
    ]
    if not amounts:
        amounts = [Decimal(3000)]
    drop_dollars = max(amounts) + Decimal(3000)
    drop_ticks = _ticks_for_dollars(drop_dollars, qty, _tick_value(spec))
    for day in days[profit_days:]:
        session = _session(day)
        next_price = price - drop_ticks * qty
        rows.extend(_day_rows(session, price, next_price, qty))
        price = next_price
    horizon = (days[-1] - DEFAULT_START).days + 2
    return [
        _scenario(
            "funded_failure",
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=horizon,
            tags=("funded_failure",),
            payout_policy="none",
        )
    ]


def _forced_flat(ruleset: PropRuleset) -> list[Scenario]:
    day = DEFAULT_START
    session = _session(day)
    rows = [
        (_open_time_ns(session) + MINUTE, BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, 1),
        (_open_time_ns(session) + 2 * MINUTE, BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, 1),
        (_close_time_ns(session), BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, 0),
    ]
    return [
        _scenario(
            "forced_flat",
            ruleset,
            rows,
            start=day,
            horizon_days=3,
            tags=("forced_flat",),
        )
    ]


def _time_limit(ruleset: PropRuleset) -> list[Scenario]:
    eval_phase = _phase(ruleset, "evaluation")
    limits = _rules(eval_phase, "time_limit")
    if not limits:
        return []
    rule = limits[0]
    if rule.max_calendar_days is not None:
        days_needed = int(rule.max_calendar_days) + 3
    elif rule.max_trading_days is not None:
        days_needed = int(rule.max_trading_days) * 2 + 10
    else:
        days_needed = 95
    days = _sessions(DEFAULT_START, 100)
    chosen = [day for day in days if (day - DEFAULT_START).days <= days_needed]
    inactivity = _rules(eval_phase, "inactivity")
    gap = min((int(item.max_gap) for item in inactivity), default=None)
    trade_every = max(1, int(gap * 4 // 7)) if gap is not None else 10
    rows: list[tuple[int, int, int, int, int, int]] = []
    for index, day in enumerate(chosen):
        session = _session(day)
        if index % trade_every == 0:
            rows.extend(_day_rows(session, BASE_TICKS, BASE_TICKS, 1))
        else:
            rows.extend(_flat_day_rows(session, BASE_TICKS))
    horizon = (chosen[-1] - DEFAULT_START).days + 2
    return [
        _scenario(
            "time_limit",
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=horizon,
            tags=("time_limit",),
        )
    ]


def _flat_until_rule(ruleset: PropRuleset, kind: str, tag: str) -> list[Scenario]:
    """An inactivity failure: no trade for longer than the rule's maximum gap."""
    scenarios: list[Scenario] = []
    root, spec = root_and_spec(ruleset)
    for phase in ruleset.phases:
        rules = _rules(phase, kind)
        if not rules:
            continue
        rule = rules[0]
        gap = int(rule.max_gap) if kind == "inactivity" else 34
        if phase.kind == "funded" and _phase(ruleset, "evaluation") is not None:
            eval_days_est = 8
            total_sessions = eval_days_est + gap * 2 + 20
            eval_days, rows, _price, sessions = _eval_prefix(ruleset, root, spec, total_sessions)
        else:
            eval_days = 0
            rows = []
            sessions = _sessions(DEFAULT_START, gap * 2 + 20)
        start_session = sessions[eval_days]
        chosen: list[dt.date] = []
        for day in sessions[eval_days:]:
            if (day - start_session).days > gap + 3:
                break
            chosen.append(day)
        if not chosen:
            continue
        for day in chosen:
            rows.extend(_flat_day_rows(_session(day), BASE_TICKS))
        scenarios.append(
            _scenario(
                f"{kind}_{phase.kind}",
                ruleset,
                rows,
                start=DEFAULT_START,
                horizon_days=(chosen[-1] - DEFAULT_START).days + 2,
                tags=(tag,),
                payout_policy="none",
            )
        )
    return scenarios


def _activity_requirement(ruleset: PropRuleset) -> list[Scenario]:
    funded_phase = _phase(ruleset, "funded")
    rules = _rules(funded_phase, "activity_requirement")
    if not rules:
        return []
    root, spec = root_and_spec(ruleset)
    qty, delta_ticks, _fee = _daily_profit_params(ruleset, root, spec)
    has_eval = _phase(ruleset, "evaluation") is not None
    prefix_days = 8 if has_eval else 0
    days = _sessions(DEFAULT_START, prefix_days + 30)
    rows: list[tuple[int, int, int, int, int, int]] = []
    price = BASE_TICKS
    for day in days[:prefix_days]:
        session = _session(day)
        next_price = price + delta_ticks * qty
        rows.extend(_day_rows(session, price, next_price, qty))
        price = next_price
    funded_start = days[prefix_days]
    funded_days = [day for day in days[prefix_days:] if (day - funded_start).days <= 33]
    trade_days = set(funded_days[::2])
    for day in funded_days:
        session = _session(day)
        if day in trade_days:
            rows.extend(_day_rows(session, price, price, qty))
        else:
            rows.extend(_flat_day_rows(session, price))
    horizon = (funded_days[-1] - DEFAULT_START).days + 2
    return [
        _scenario(
            "activity_requirement",
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=horizon,
            tags=("activity_requirement",),
            payout_policy="none",
        )
    ]


def _profit_cap(ruleset: PropRuleset) -> list[Scenario]:
    funded_phase = _phase(ruleset, "funded")
    rules = _rules(funded_phase, "daily_profit_cap")
    if not rules:
        return []
    root, spec = root_and_spec(ruleset)
    cap = Decimal(rules[0].amount_usd)
    qty = 1
    tick_value = _tick_value(spec)
    fee = 2 * _per_side_fee(ruleset, root) * qty
    delta_ticks = _ticks_for_dollars(cap + Decimal("1500") + fee, qty, tick_value)
    has_eval = _phase(ruleset, "evaluation") is not None
    prefix_days = 8 if has_eval else 0
    days = _sessions(DEFAULT_START, prefix_days + 2)
    rows: list[tuple[int, int, int, int, int, int]] = []
    price = BASE_TICKS
    if prefix_days:
        qty_p, delta_p, _ = _daily_profit_params(ruleset, root, spec)
        for day in days[:prefix_days]:
            session = _session(day)
            next_price = price + delta_p * qty_p
            rows.extend(_day_rows(session, price, next_price, qty_p))
            price = next_price
    session = _session(days[prefix_days])
    next_price = price + delta_ticks
    rows.extend(_day_rows(session, price, next_price, qty))
    horizon = (days[prefix_days] - DEFAULT_START).days + 3
    return [
        _scenario(
            "profit_cap",
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=horizon,
            tags=("profit_cap",),
            payout_policy="none",
        )
    ]


def _gap_and_intraday(ruleset: PropRuleset) -> list[Scenario]:
    phase_kind = "evaluation" if _phase(ruleset, "evaluation") is not None else "funded"
    phase = _phase(ruleset, phase_kind)
    failure_rules = [
        rule
        for rule in (
            *_rules(phase, "trailing_drawdown"),
            *_rules(phase, "static_drawdown"),
            *_rules(phase, "daily_loss"),
        )
        if getattr(rule, "action", "fail") == "fail" or rule.kind == "daily_loss"
    ]
    if not failure_rules:
        return []
    _root, spec = root_and_spec(ruleset)
    amounts = [
        Decimal(rule.amount_usd)
        for rule in failure_rules
        if getattr(rule, "amount_usd", None) is not None
    ]
    if not amounts:
        amounts = [Decimal(1000)]
    drop_dollars = max(amounts) + Decimal(1000)
    drop_ticks = _ticks_for_dollars(drop_dollars, 1, _tick_value(spec))
    day = DEFAULT_START
    session = _session(day)
    first = _open_time_ns(session) + MINUTE
    second = _open_time_ns(session) + 2 * MINUTE
    # Gap down: the bar after entry opens below the entry and the gap test acts at the open.
    gap_rows = [
        (first, BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, 1),
        (second, BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, 1),
        (
            _open_time_ns(session) + 3 * MINUTE,
            BASE_TICKS - drop_ticks,
            BASE_TICKS - drop_ticks,
            BASE_TICKS - drop_ticks,
            BASE_TICKS - drop_ticks,
            0,
        ),
        (
            _close_time_ns(session),
            BASE_TICKS - drop_ticks,
            BASE_TICKS - drop_ticks,
            BASE_TICKS - drop_ticks,
            BASE_TICKS - drop_ticks,
            0,
        ),
    ]
    intra_rows = [
        (first, BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, 1),
        (second, BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, 1),
        (
            _open_time_ns(session) + 3 * MINUTE,
            BASE_TICKS,
            BASE_TICKS,
            BASE_TICKS - drop_ticks,
            BASE_TICKS - drop_ticks,
            0,
        ),
        (
            _close_time_ns(session),
            BASE_TICKS - drop_ticks,
            BASE_TICKS - drop_ticks,
            BASE_TICKS - drop_ticks,
            BASE_TICKS - drop_ticks,
            0,
        ),
    ]
    return [
        _scenario("gap_breach", ruleset, gap_rows, start=day, horizon_days=3, tags=("gap_breach",)),
        _scenario(
            "intraday_breach",
            ruleset,
            intra_rows,
            start=day,
            horizon_days=3,
            tags=("intraday_breach",),
        ),
    ]


def _flat_by_scenarios(ruleset: PropRuleset) -> list[Scenario]:
    """Per flat_by rule: hold a position into its flat clock (forced flat or failure)."""
    scenarios: list[Scenario] = []
    for phase in ruleset.phases:
        rules = _rules(phase, "flat_by")
        if not rules:
            continue
        root, spec = root_and_spec(ruleset)
        for index, rule in enumerate(rules):
            eval_days_est = (
                8 if phase.kind == "funded" and _phase(ruleset, "evaluation") is not None else 0
            )
            eval_days, rows, price, sessions = _eval_prefix(ruleset, root, spec, eval_days_est + 2)
            if phase.kind == "evaluation":
                rows = []
                price = BASE_TICKS
                eval_days = 0
            day = sessions[eval_days]
            session = _session(day)
            opened = _open_time_ns(session)
            close = _close_time_ns(session)
            if rule.minutes_before_session_end is not None:
                flat = close - int(rule.minutes_before_session_end) * 60 * NS
            else:
                tz = ZoneInfo(str(rule.tz))
                close_local = dt.datetime.fromtimestamp(close // NS, dt.UTC).astimezone(tz)
                flat_day = close_local.date()
                flat_dt = dt.datetime.combine(flat_day, rule.time, tzinfo=tz)
                flat = int(flat_dt.timestamp()) * NS
            if flat <= opened + 5 * MINUTE or flat >= close:
                continue
            pre1 = max(opened + MINUTE, flat - 4 * MINUTE)
            pre2 = max(opened + 2 * MINUTE, flat - 2 * MINUTE)
            post = min(close - MINUTE, flat + MINUTE)
            if pre1 >= pre2 or pre2 >= post:
                continue
            rows.extend(
                [
                    (pre1, price, price, price, price, 1),
                    (pre2, price, price, price, price, 1),
                    (post, price, price, price, price, 1),
                    (close, price, price, price, price, 0),
                ]
            )
            scenarios.append(
                _scenario(
                    f"flat_by_{phase.kind}_{index}",
                    ruleset,
                    rows,
                    start=DEFAULT_START,
                    horizon_days=(day - DEFAULT_START).days + 3,
                    tags=("flat_by", rule.rule_id),
                    payout_policy="none",
                )
            )
    return scenarios


def _max_contracts_scenarios(ruleset: PropRuleset) -> list[Scenario]:
    """Request one contract above a max_contracts limit (clip or reject resize event)."""
    scenarios: list[Scenario] = []
    for phase in ruleset.phases:
        rules = _rules(phase, "max_contracts")
        if not rules:
            continue
        root, spec = root_and_spec(ruleset)
        weight = ruleset.weight(root)
        for index, rule in enumerate(rules):
            if rule.per_instrument is not None:
                limit = Decimal(rule.per_instrument) * weight
            else:
                limit = Decimal(rule.limit) if rule.limit is not None else Decimal(0)
            allowed = _allowed_contracts(limit, weight)
            request = max(1, allowed + 1)
            eval_days_est = (
                8 if phase.kind == "funded" and _phase(ruleset, "evaluation") is not None else 0
            )
            eval_days, rows, price, sessions = _eval_prefix(ruleset, root, spec, eval_days_est + 2)
            if phase.kind == "evaluation":
                rows = []
                price = BASE_TICKS
                eval_days = 0
            session = _session(sessions[eval_days])
            flat_rows = [
                (_open_time_ns(session) + MINUTE, price, price, price, price, request),
                (_open_time_ns(session) + 2 * MINUTE, price, price, price, price, 0),
                (_close_time_ns(session), price, price, price, price, 0),
            ]
            rows.extend(flat_rows)
            scenarios.append(
                _scenario(
                    f"max_contracts_{phase.kind}_{index}",
                    ruleset,
                    rows,
                    start=DEFAULT_START,
                    horizon_days=(sessions[eval_days] - DEFAULT_START).days + 3,
                    tags=("max_contracts", rule.rule_id),
                    payout_policy="none",
                )
            )
    return scenarios


def _bounds_ticks(needed: Decimal, tick_value: Decimal) -> tuple[int, int] | None:
    """One tick on each side of the exact loss threshold (total round-trip loss)."""
    if needed <= 0:
        return None
    exact = needed / tick_value
    floor_ticks = int(exact.to_integral_value(rounding=ROUND_FLOOR))
    safe_ticks = floor_ticks if Decimal(floor_ticks) * tick_value < needed else floor_ticks - 1
    breach_ticks = floor_ticks + 1
    return safe_ticks, breach_ticks


def _daily_loss_budget(phase: Any, start_balance: Decimal, low_balance: Decimal) -> Decimal | None:
    amounts: list[Decimal] = []
    for rule in _rules(phase, "daily_loss"):
        for balance in (start_balance, low_balance):
            value = _daily_amount_dollars(rule, balance)
            if value > 0:
                amounts.append(value)
    return min(amounts) if amounts else None


def _failure_scenarios(ruleset: PropRuleset) -> list[Scenario]:
    """Targeted breach/safe scenarios for every hard failure rule (ADR-0126, ADR-0122).

    A drawdown threshold shadowed by a smaller daily loss is reached over several rule-days:
    each earlier day loses less than every daily loss limit, so the limit resets at the next
    trade date and the target threshold is reached on its own, one tick either side. Losses use
    the full round-trip fee (entry and exit), so the safe side stays above the threshold at both
    the intrabar low and the exit fill/close.
    """
    scenarios: list[Scenario] = []
    phase = _phase(ruleset, "evaluation")
    if phase is None:
        phase = _phase(ruleset, "funded")
    if phase is None:
        return []
    root, spec = root_and_spec(ruleset)
    qty = 1
    tick_value = _tick_value(spec) * qty
    fee_entry = _per_side_fee(ruleset, root) * qty
    fee_day = 2 * fee_entry
    start_balance = Decimal(str(phase.starting_balance_usd))
    failure_rules = [
        rule
        for kind in ("static_drawdown", "trailing_drawdown", "daily_loss")
        for rule in _rules(phase, kind)
        if getattr(rule, "action", "fail") == "fail"
    ]
    if not failure_rules:
        return []
    eval_days_est = 8 if phase.kind == "funded" and _phase(ruleset, "evaluation") is not None else 0
    if phase.kind == "evaluation":
        eval_days = 0
        prefix_rows: list[tuple[int, int, int, int, int, int]] = []
        prefix_price = BASE_TICKS
        sessions = _sessions(DEFAULT_START, 40)
    else:
        eval_days, prefix_rows, prefix_price, sessions = _eval_prefix(
            ruleset, root, spec, eval_days_est + 40
        )

    def one_day(rule: Any, variant: str, drop_ticks: int, tag: str) -> Scenario:
        day = sessions[eval_days]
        session = _session(day)
        opened = _open_time_ns(session)
        close = _close_time_ns(session)
        p_low = prefix_price - drop_ticks * qty
        rows = list(prefix_rows)
        rows.extend(
            [
                (opened + MINUTE, prefix_price, prefix_price, prefix_price, prefix_price, 1),
                (opened + 2 * MINUTE, prefix_price, prefix_price, p_low, p_low, 0),
                (opened + 3 * MINUTE, p_low, p_low, p_low, p_low, 0),
                (close, p_low, p_low, p_low, p_low, 0),
            ]
        )
        return _scenario(
            f"failure_{rule.kind}_{rule.rule_id}_{variant}",
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=(day - DEFAULT_START).days + 3,
            tags=(tag, rule.rule_id),
            payout_policy="none",
        )

    def multi_day(
        rule: Any,
        variant: str,
        prior_days: int,
        small_ticks: int,
        final_ticks: int,
        tag: str,
    ) -> Scenario:
        rows = list(prefix_rows)
        price = prefix_price
        last_day = sessions[eval_days]
        for offset in range(prior_days + 1):
            day = sessions[eval_days + offset]
            last_day = day
            session = _session(day)
            ticks = small_ticks if offset < prior_days else final_ticks
            next_price = price - ticks * qty
            rows.extend(_day_rows(session, price, next_price, qty))
            price = next_price
        return _scenario(
            f"failure_{rule.kind}_{rule.rule_id}_{variant}",
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=(last_day - DEFAULT_START).days + 3,
            tags=(tag, rule.rule_id),
            payout_policy="none",
        )

    for rule in failure_rules:
        if rule.kind == "daily_loss":
            amount = _daily_amount_dollars(rule, start_balance)
            if amount <= 0:
                continue
            bounds = _bounds_ticks(amount - fee_day, tick_value)
            if bounds is None:
                continue
            safe_ticks, breach_ticks = bounds
            if safe_ticks < 0:
                safe_ticks = 0
            scenarios.append(one_day(rule, "breach", max(1, breach_ticks), "boundary_breach"))
            scenarios.append(one_day(rule, "safe", safe_ticks, "boundary_safe"))
            continue

        amount = Decimal(rule.amount_usd)
        if amount <= 0:
            continue
        budget = _daily_loss_budget(
            phase,
            start_balance,
            start_balance - amount - Decimal("100"),
        )
        if budget is None:
            bounds = _bounds_ticks(amount - fee_day, tick_value)
            if bounds is None:
                continue
            safe_ticks, breach_ticks = bounds
            scenarios.append(one_day(rule, "breach", max(1, breach_ticks), "boundary_breach"))
            scenarios.append(one_day(rule, "safe", max(0, safe_ticks), "boundary_safe"))
            continue
        # The largest final-day tick move whose full round-trip loss stays strictly below
        # every daily loss threshold (equality would breach the daily rule at that close).
        cap = (budget - fee_day) / tick_value
        max_final_ticks = int(cap.to_integral_value(rounding=ROUND_CEILING)) - 1
        if max_final_ticks < 1:
            bounds = _bounds_ticks(amount - fee_day, tick_value)
            if bounds is None:
                continue
            safe_ticks, breach_ticks = bounds
            scenarios.append(one_day(rule, "breach", max(1, breach_ticks), "boundary_breach"))
            scenarios.append(one_day(rule, "safe", max(0, safe_ticks), "boundary_safe"))
            continue
        small_ticks = max(1, max_final_ticks // 2)
        small_net = Decimal(small_ticks) * tick_value + fee_day
        if small_net >= budget:
            small_ticks = max(1, max_final_ticks)
            small_net = Decimal(small_ticks) * tick_value + fee_day
        found = False
        for prior_days in range(0, 100):
            accumulated = Decimal(prior_days) * small_net
            needed = amount - accumulated - fee_day
            if needed <= 0:
                break
            bounds = _bounds_ticks(needed, tick_value)
            if bounds is None:
                break
            safe_ticks, breach_ticks = bounds
            if breach_ticks <= max_final_ticks and safe_ticks >= 0:
                scenarios.append(
                    multi_day(
                        rule,
                        "breach",
                        prior_days,
                        small_ticks,
                        max(1, breach_ticks),
                        "boundary_breach",
                    )
                )
                scenarios.append(
                    multi_day(
                        rule,
                        "safe",
                        prior_days,
                        small_ticks,
                        safe_ticks,
                        "boundary_safe",
                    )
                )
                found = True
                break
        if not found:
            bounds = _bounds_ticks(amount - fee_day, tick_value)
            if bounds is None:
                continue
            safe_ticks, breach_ticks = bounds
            scenarios.append(one_day(rule, "breach", max(1, breach_ticks), "boundary_breach"))
            scenarios.append(one_day(rule, "safe", max(0, safe_ticks), "boundary_safe"))
    return scenarios


def _evaluation_consistency_refusal(ruleset: PropRuleset) -> list[Scenario]:
    """Meet the evaluation profit target on a path whose best day violates pass consistency."""
    phase = _phase(ruleset, "evaluation")
    if phase is None:
        return []
    consistency_rules = [
        rule for rule in _rules(phase, "consistency") if getattr(rule, "applies_to", None) == "pass"
    ]
    targets = _rules(phase, "profit_target")
    if not consistency_rules or not targets:
        return []
    target = max(Decimal(rule.amount_usd) for rule in targets)
    if target <= 0:
        return []
    root, spec = root_and_spec(ruleset)
    qty = 1
    tick_value = _tick_value(spec)
    fee_day = 2 * _per_side_fee(ruleset, root) * qty

    def net_for_ticks(ticks: int) -> Decimal:
        return Decimal(ticks) * tick_value * qty - fee_day

    def ticks_ceil(net: Decimal) -> int:
        gross = max(net + fee_day, Decimal(0))
        return max(1, int((gross / (tick_value * qty)).to_integral_value(rounding=ROUND_CEILING)))

    n_days = 8
    max_share = max(Decimal(rule.max_day_share) for rule in consistency_rules)
    strict = any(rule.comparison == "<" for rule in consistency_rules)
    small_ticks = 1
    min_day_profit = Decimal(0)
    small_net = net_for_ticks(small_ticks)
    if small_net < min_day_profit:
        small_ticks = ticks_ceil(min_day_profit)
        small_net = net_for_ticks(small_ticks)
    small_total = Decimal(n_days - 1) * small_net
    total_target = max(
        target * Decimal("1.05"),
        small_total / (Decimal(1) - max_share) * Decimal("1.2")
        if max_share < 1
        else target * Decimal("1.05"),
    )
    big_ticks = ticks_ceil(max(Decimal(0), total_target - small_total))
    while True:
        big_net = net_for_ticks(big_ticks)
        total = big_net + small_total
        share = big_net / total if total > 0 else Decimal(0)
        violates = (share >= max_share) if strict else (share > max_share)
        if violates and total >= target:
            break
        big_ticks += 1
    rows: list[tuple[int, int, int, int, int, int]] = []
    price = BASE_TICKS
    sessions = _sessions(DEFAULT_START, n_days + 2)
    for index in range(n_days):
        session = _session(sessions[index])
        ticks = big_ticks if index == 0 else small_ticks
        next_price = price + ticks * qty
        rows.extend(_day_rows(session, price, next_price, qty))
        price = next_price
    return [
        _scenario(
            "pass_refused_consistency",
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=(sessions[n_days - 1] - DEFAULT_START).days + 3,
            tags=("pass_refused_consistency",),
            payout_policy="none",
        )
    ]


def _profit_target_boundary_scenarios(ruleset: PropRuleset) -> list[Scenario]:
    """Evaluation profit target reached or missed by up to one tick on the last day."""
    phase = _phase(ruleset, "evaluation")
    if phase is None:
        return []
    targets = _rules(phase, "profit_target")
    if not targets:
        return []
    target = max(Decimal(rule.amount_usd) for rule in targets)
    if target <= 0:
        return []
    root, spec = root_and_spec(ruleset)
    qty = 1
    tick_value = _tick_value(spec)
    fee_day = 2 * _per_side_fee(ruleset, root) * qty
    n_days = 8

    def net_for_ticks(ticks: int) -> Decimal:
        return Decimal(ticks) * tick_value * qty - fee_day

    def ticks_floor(net: Decimal) -> int:
        gross = net + fee_day
        if gross <= 0:
            return 1
        return max(1, int((gross / (tick_value * qty)).to_integral_value(rounding=ROUND_FLOOR)))

    base_net = target / Decimal(n_days)
    base_ticks = max(1, ticks_floor(base_net))
    base_actual = net_for_ticks(base_ticks)
    first_total = Decimal(n_days - 1) * base_actual
    residual = target - first_total
    last_floor = max(1, ticks_floor(residual))
    last_net_floor = net_for_ticks(last_floor)
    total_floor = first_total + last_net_floor
    if total_floor == target:
        low_ticks = max(1, last_floor - 1)
        high_ticks = last_floor
        low_tag = "boundary_profit_target_below_exact"
        high_tag = "boundary_profit_target_exact"
    else:
        low_ticks = last_floor
        high_ticks = last_floor + 1
        low_tag = "boundary_profit_target_below"
        high_tag = "boundary_profit_target_above"
    scenarios: list[Scenario] = []
    for last_ticks, name, tag in (
        (low_ticks, "profit_target_below", low_tag),
        (high_ticks, "profit_target_above", high_tag),
    ):
        rows: list[tuple[int, int, int, int, int, int]] = []
        price = BASE_TICKS
        sessions = _sessions(DEFAULT_START, n_days + 2)
        for index in range(n_days):
            session = _session(sessions[index])
            ticks = base_ticks if index < n_days - 1 else last_ticks
            next_price = price + ticks * qty
            rows.extend(_day_rows(session, price, next_price, qty))
            price = next_price
        scenarios.append(
            _scenario(
                name,
                ruleset,
                rows,
                start=DEFAULT_START,
                horizon_days=(sessions[n_days - 1] - DEFAULT_START).days + 3,
                tags=(tag,),
                payout_policy="none",
            )
        )
    return scenarios


def _roll_scenario(ruleset: PropRuleset) -> list[Scenario]:
    """A held position rolls from the old contract to the new one, charging both roll legs."""
    root, _spec = root_and_spec(ruleset)
    day = DEFAULT_START
    session = _session(day)
    opened = _open_time_ns(session)
    close = _close_time_ns(session)
    p0 = BASE_TICKS
    old = f"{root}H2024"
    new = f"{root}M2024"
    rows = [
        (opened + MINUTE, p0, p0, p0, p0, 1, old),
        (opened + 2 * MINUTE, p0, p0, p0, p0, 1, old),
        (opened + 3 * MINUTE, p0, p0, p0, p0, 1, new),
        (opened + 4 * MINUTE, p0, p0, p0, p0, 0, new),
        (opened + 5 * MINUTE, p0, p0, p0, p0, 0, new),
        (close, p0, p0, p0, p0, 0, new),
    ]
    bars_rows = [(r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows]
    contracts = [r[6] for r in rows]
    bars, targets = _bars_frame(bars_rows, contracts)
    price = p0 * TICK
    reference_time = opened + 2 * MINUTE
    rolls = pl.DataFrame(
        [
            {
                "symbol": root,
                "event_time": reference_time,
                "available_at": reference_time,
                "from_contract": old,
                "to_contract": new,
                "effective_trade_date": day.isoformat(),
                "reference_time": reference_time,
                "from_price": price,
                "to_price": price,
                "ratio": 1.0,
                "gap_points": 0.0,
                "reason": "volume",
            }
        ],
        schema=ROLL_SCHEMA,
    )
    return [
        Scenario(
            name="roll",
            ruleset=ruleset,
            bars=bars,
            targets=targets,
            rolls=rolls,
            raw=None,
            news_events=(),
            news_coverage=None,
            policy=ExecutionPolicy(roll_execution="reference_approximation"),
            start_trade_date=day,
            horizon_days=3,
            tags=("roll",),
            payout_policy="none",
            root=root,
        )
    ]


def _short_and_censored(ruleset: PropRuleset) -> list[Scenario]:
    day = DEFAULT_START
    session = _session(day)
    drop = 200
    rows = [
        (_open_time_ns(session) + MINUTE, BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, -1),
        (_open_time_ns(session) + 2 * MINUTE, BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, -1),
        (
            _open_time_ns(session) + 3 * MINUTE,
            BASE_TICKS,
            BASE_TICKS,
            BASE_TICKS - drop,
            BASE_TICKS - drop,
            0,
        ),
        (
            _open_time_ns(session) + 4 * MINUTE,
            BASE_TICKS - drop,
            BASE_TICKS - drop,
            BASE_TICKS - drop,
            BASE_TICKS - drop,
            0,
        ),
    ]
    return [
        _scenario(
            "short_and_censored",
            ruleset,
            rows,
            start=day,
            horizon_days=2,
            tags=("short", "censored"),
        )
    ]


def _early_close(ruleset: PropRuleset) -> list[Scenario]:
    day = EARLY_CLOSE_DAY
    session = _session(day)
    rows = [
        (_open_time_ns(session) + MINUTE, BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, 1),
        (_open_time_ns(session) + 2 * MINUTE, BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, 1),
        (_close_time_ns(session), BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, 0),
    ]
    return [
        _scenario(
            "early_close",
            ruleset,
            rows,
            start=day,
            horizon_days=2,
            tags=("early_close",),
        )
    ]


def _stop_and_target_same_bar(ruleset: PropRuleset) -> list[Scenario]:
    day = DEFAULT_START
    session = _session(day)
    # Long entry, then one bar whose high touches the target and low touches the stop.
    rows = [
        (_open_time_ns(session) + MINUTE, BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, 1),
        (_open_time_ns(session) + 2 * MINUTE, BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, 1),
        (
            _open_time_ns(session) + 3 * MINUTE,
            BASE_TICKS,
            BASE_TICKS + 8,
            BASE_TICKS - 8,
            BASE_TICKS,
            0,
        ),
        (_close_time_ns(session), BASE_TICKS, BASE_TICKS, BASE_TICKS, BASE_TICKS, 0),
    ]
    return [
        _scenario(
            "stop_and_target_same_bar",
            ruleset,
            rows,
            start=day,
            horizon_days=2,
            tags=("stop_target_same_bar",),
            policy=ExecutionPolicy(stop_ticks=4, target_ticks=4),
        )
    ]


def _news_scenarios(ruleset: PropRuleset) -> list[Scenario]:
    """News windows with real events: block, flatten and contract-cap effects."""
    scenarios: list[Scenario] = []
    roots = {instrument.root for instrument in ruleset.instruments}
    for phase in ruleset.phases:
        rules = _rules(phase, "news_restriction")
        if not rules:
            continue
        for index, rule in enumerate(rules):
            candidates = [
                root for root in roots if not rule.instruments or root in rule.instruments
            ]
            if not candidates:
                continue
            root = (
                "ES"
                if "ES" in candidates
                else "MES"
                if "MES" in candidates
                else sorted(candidates)[0]
            )
            spec = spec_for_root(root)
            pre = int(rule.pre_minutes)
            post = int(rule.post_minutes)
            eval_days_est = (
                8 if phase.kind == "funded" and _phase(ruleset, "evaluation") is not None else 0
            )
            eval_days, rows, price, sessions = _eval_prefix(ruleset, root, spec, eval_days_est + 2)
            if phase.kind == "evaluation":
                rows = []
                price = BASE_TICKS
                eval_days = 0
            event_day = sessions[eval_days]
            session = _session(event_day)
            opened = _open_time_ns(session)
            window_start = opened + 5 * MINUTE
            event_ns = window_start + pre * MINUTE
            window_end = event_ns + post * MINUTE
            t_before_1 = opened + MINUTE
            t_before_2 = opened + 2 * MINUTE
            t_inside = window_start
            t_end = window_end
            t_after = window_end + 2 * MINUTE
            if rule.effect == "contract_cap":
                if rule.cap_contracts is not None:
                    max_cap = Decimal(rule.cap_contracts)
                else:
                    ladder = rule.cap_ladder
                    assert ladder is not None
                    max_cap = max(Decimal(step.max_contracts) for step in ladder)
                max_allowed = int(
                    (max_cap / ruleset.weight(root)).to_integral_value(rounding=ROUND_FLOOR)
                )
                request = max(1, max_allowed + 2)
            else:
                request = 1
            if rule.scope in ("holding", "all_trading") and rule.flatten == "before_window":
                # Open before the window and hold into it so the window flattens the position.
                rows.extend(
                    [
                        (t_before_1, price, price, price, price, 1),
                        (t_before_2, price, price, price, price, 1),
                        (t_inside, price, price, price, price, request),
                        (t_end, price, price, price, price, request),
                        (t_after, price, price, price, price, 0),
                    ]
                )
            elif rule.effect == "block":
                rows.extend(
                    [
                        (t_before_1, price, price, price, price, request),
                        (t_inside, price, price, price, price, request),
                        (t_end, price, price, price, price, request),
                        (t_after, price, price, price, price, 0),
                    ]
                )
            else:
                rows.extend(
                    [
                        (t_before_1, price, price, price, price, request),
                        (t_inside, price, price, price, price, request),
                        (t_end, price, price, price, price, request),
                        (t_after, price, price, price, price, 0),
                    ]
                )
            events = tuple(
                NewsEvent(
                    f"news-{index}-{j}",
                    event_type,
                    event_ns,
                    time_known=True,
                )
                for j, event_type in enumerate(rule.event_types)
            )
            scenarios.append(
                _scenario(
                    f"news_{phase.kind}_{index}",
                    ruleset,
                    rows,
                    start=DEFAULT_START,
                    horizon_days=(event_day - DEFAULT_START).days + 3,
                    tags=(
                        "news",
                        f"news_{rule.effect}",
                        f"news_{rule.scope}",
                    ),
                    news_events=events,
                    news_coverage=((0, 2**62),),
                    payout_policy="none",
                    root=root,
                )
            )
    return scenarios


def _allowed_contracts(limit: Decimal, weight: Decimal) -> int:
    return int((limit / weight).to_integral_value(rounding=ROUND_FLOOR))


def _scaling_rung(rule: Any, value_dollars: Decimal, *, profit_basis: bool) -> Decimal:
    chosen = Decimal(0)
    for step in rule.steps:
        if profit_basis:
            threshold = step.min_profit_usd
            if threshold is None:
                chosen = Decimal(step.max_contracts)
                continue
            if value_dollars >= Decimal(threshold):
                chosen = Decimal(step.max_contracts)
        else:
            threshold = step.min_balance_usd
            if threshold is None:
                chosen = Decimal(step.max_contracts)
                continue
            hit = (
                value_dollars >= Decimal(threshold)
                if rule.comparison == ">="
                else value_dollars > Decimal(threshold)
            )
            if hit:
                chosen = Decimal(step.max_contracts)
    return chosen


def _scaling_scenarios(ruleset: PropRuleset) -> list[Scenario]:
    """Drive the scaling ladder up to a higher rung, request above it, then drop back down."""
    funded = _phase(ruleset, "funded")
    rules = _rules(funded, "scaling_plan")
    if not rules:
        return []
    root, spec = root_and_spec(ruleset)
    rule = rules[0]
    weight = ruleset.weight(root)
    qty = 1
    tick_value = _tick_value(spec)
    fee_side = _per_side_fee(ruleset, root)
    fee_day = 2 * fee_side * qty
    start_balance = Decimal(str(funded.starting_balance_usd))
    profit_basis = not rule.balance_ladder
    initial_value = Decimal(0) if profit_basis else start_balance
    initial_limit = _scaling_rung(rule, initial_value, profit_basis=profit_basis)
    higher: list[tuple[Decimal, Any]] = []
    for step in rule.steps:
        threshold = step.min_profit_usd if profit_basis else step.min_balance_usd
        if threshold is None:
            continue
        threshold_dollars = Decimal(threshold)
        if step.max_contracts > initial_limit and threshold_dollars > initial_value:
            higher.append((threshold_dollars, step))
    if not higher:
        return []
    threshold, _step = sorted(higher, key=lambda pair: pair[0])[0]
    needed_profit = threshold - initial_value
    margin_up = max(Decimal("100"), 8 * tick_value)
    margin_down = max(2 * tick_value, fee_day)
    target_profit = needed_profit + margin_up
    n_profit_days = 8
    caps = _rules(funded, "daily_profit_cap")
    if caps:
        cap = Decimal(caps[0].amount_usd)
        per_day_net = target_profit / Decimal(n_profit_days)
        if per_day_net > cap * Decimal("0.7"):
            n_profit_days = (
                int(
                    (target_profit / (cap * Decimal("0.6"))).to_integral_value(
                        rounding=ROUND_CEILING
                    )
                )
                + 1
            )
    gross_per_day = target_profit / Decimal(n_profit_days) + fee_day
    ticks_per_day = max(
        1,
        int((gross_per_day / (tick_value * qty)).to_integral_value(rounding=ROUND_CEILING)),
    )
    net_per_day = Decimal(ticks_per_day) * tick_value * qty - fee_day
    total_net = Decimal(n_profit_days) * net_per_day
    eval_days_est = 8 if _phase(ruleset, "evaluation") is not None else 0
    eval_days, rows, price, sessions = _eval_prefix(
        ruleset, root, spec, eval_days_est + n_profit_days + 6
    )
    for index in range(n_profit_days):
        session = _session(sessions[eval_days + index])
        next_price = price + ticks_per_day * qty
        rows.extend(_day_rows(session, price, next_price, qty))
        price = next_price
    value_after_profit = total_net if profit_basis else start_balance + total_net
    limit_after = _scaling_rung(rule, value_after_profit, profit_basis=profit_basis)
    allowed_high = _allowed_contracts(limit_after, weight)
    request_up = max(1, allowed_high + 1)
    up_session = _session(sessions[eval_days + n_profit_days])
    rows.extend(_day_rows(up_session, price, price, request_up))
    allowed_up = 0 if rule.action == "reject" else allowed_high
    fee_up = 2 * fee_side * Decimal(allowed_up)
    current_profit = total_net - fee_up
    loss_needed = current_profit - (needed_profit + threshold - threshold - margin_down)
    # Current profit sits at needed_profit + margin_up; drop clearly below the rung threshold.
    loss_needed = current_profit - (needed_profit - margin_down)
    if loss_needed <= 0:
        loss_needed = margin_up + margin_down
    loss_ticks = max(
        1,
        int(
            ((loss_needed + fee_day) / (tick_value * qty)).to_integral_value(rounding=ROUND_CEILING)
        ),
    )
    loss_session = _session(sessions[eval_days + n_profit_days + 1])
    next_price = price - loss_ticks * qty
    rows.extend(_day_rows(loss_session, price, next_price, qty))
    price = next_price
    request_down = max(1, allowed_high + 1)
    down_session = _session(sessions[eval_days + n_profit_days + 2])
    rows.extend(_day_rows(down_session, price, price, request_down))
    last_index = eval_days + n_profit_days + 2
    return [
        _scenario(
            "scaling_up_down",
            ruleset,
            rows,
            start=DEFAULT_START,
            horizon_days=(sessions[last_index] - DEFAULT_START).days + 3,
            tags=("scaling", "scaling_up", "scaling_down"),
            payout_policy="none",
        )
    ]


def scenarios_for(ruleset: PropRuleset) -> list[Scenario]:
    scenarios: list[Scenario] = []
    scenarios.extend(_pass_and_payouts(ruleset))
    scenarios.extend(_alternate_payout_scenarios(ruleset))
    scenarios.extend(_payout_refusal_scenarios(ruleset))
    scenarios.extend(_alternate_payout_day_refusals(ruleset))
    scenarios.extend(_payout_gate_boundary_scenarios(ruleset))
    scenarios.extend(_payout_cycle_goal_scenarios(ruleset))
    scenarios.extend(_funded_failure(ruleset))
    scenarios.extend(_forced_flat(ruleset))
    scenarios.extend(_flat_by_scenarios(ruleset))
    scenarios.extend(_max_contracts_scenarios(ruleset))
    scenarios.extend(_failure_scenarios(ruleset))
    scenarios.extend(_gap_and_intraday(ruleset))
    scenarios.extend(_short_and_censored(ruleset))
    scenarios.extend(_early_close(ruleset))
    scenarios.extend(_stop_and_target_same_bar(ruleset))
    scenarios.extend(_roll_scenario(ruleset))
    scenarios.extend(_time_limit(ruleset))
    scenarios.extend(_flat_until_rule(ruleset, "inactivity", "inactivity"))
    scenarios.extend(_activity_requirement(ruleset))
    scenarios.extend(_profit_cap(ruleset))
    scenarios.extend(_news_scenarios(ruleset))
    scenarios.extend(_scaling_scenarios(ruleset))
    scenarios.extend(_daily_lock_scenarios(ruleset))
    scenarios.extend(_hwm_lock_scenario(ruleset))
    scenarios.extend(_first_payout_lock_scenario(ruleset))
    scenarios.extend(_evaluation_consistency_refusal(ruleset))
    scenarios.extend(_profit_target_boundary_scenarios(ruleset))
    return scenarios


def _adr_source() -> dict[str, object]:
    return Attribution(
        url="https://example.invalid/synthetic-rules",
        quote="Synthetic rule value invented for a test, not a real firm's rule",
        snapshot_sha256="0" * 64,
        retrieved_at=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
        synthetic=True,
    ).model_dump(mode="json")


def _adr_rule(rule: dict[str, object]) -> dict[str, object]:
    return {"source": _adr_source(), "evidence": "official_quote", **rule}


def _adr_document(
    phases: list[dict[str, object]],
    *,
    starting: str = "50000",
) -> dict[str, object]:
    source = _adr_source()
    return {
        "schema_version": 2,
        "ruleset_id": "synthetic-adr-0125-0126",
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
        "conflicts": [],
        "not_modeled": [],
        "phases": phases,
    }


def _adr_phase(
    phase_id: str,
    kind: str,
    rules: list[dict[str, object]],
    *,
    pass_conditions: list[dict[str, object]] | None = None,
    starting: str = "50000",
) -> dict[str, object]:
    return {
        "phase_id": phase_id,
        "kind": kind,
        "starting_balance_usd": starting,
        "rules": [_adr_rule(rule) for rule in rules],
        "pass_conditions": [_adr_rule(rule) for rule in (pass_conditions or [])],
        "fees": [],
    }


def _adr_ruleset(
    rules: list[dict[str, object]],
    *,
    pass_conditions: list[dict[str, object]] | None = None,
    starting: str = "50000",
    kind: str = "evaluation",
) -> PropRuleset:
    return PropRuleset.model_validate(
        _adr_document(
            [
                _adr_phase(
                    "phase",
                    kind,
                    rules,
                    pass_conditions=pass_conditions,
                    starting=starting,
                )
            ],
            starting=starting,
        )
    )


def _adr_payout_rule(**extra: object) -> dict[str, object]:
    rule: dict[str, object] = {
        "kind": "payout",
        "rule_id": "payout",
        "window": "all_time",
        "buffer_usd": "0",
        "split": "1",
        "min_usd": "1",
        "max_usd": "unlimited",
        "min_days_since_last": 0,
        "min_profitable_days": 0,
        "min_traded_days": 0,
        "min_day_profit_usd": "0",
        "min_profit_since_last_usd": "0",
        "comparison": ">=",
        "action": "withdraw",
        "threshold_after_payout": "unchanged",
    }
    rule.update(extra)
    return rule


def _adr_price_path(
    name: str,
    ruleset: PropRuleset,
    prices: list[int],
    *,
    tags: tuple[str, ...],
    payout_policy: str = "max_eligible",
) -> Scenario:
    sessions = _sessions(DEFAULT_START, len(prices) - 1)
    rows: list[tuple[int, int, int, int, int, int]] = []
    for index in range(len(prices) - 1):
        rows.extend(_day_rows(_session(sessions[index]), prices[index], prices[index + 1], 1))
    horizon = (sessions[-1] - DEFAULT_START).days + 3
    return _scenario(
        name,
        ruleset,
        rows,
        start=DEFAULT_START,
        horizon_days=horizon,
        tags=tags,
        payout_policy=payout_policy,
    )


def adr_scenarios() -> list[Scenario]:
    """Synthetic scenarios for the ADR-0125/0126 rules the shipped rulesets do not isolate.

    Every expectation is derived from the ADR text/arithmetic: two-segment holiday rule-day,
    inactivity before fill, calendar limit ``start + C - 1``, forfeit before pass/payout, payout
    group cycle sharing, first-payout anchor at the first trade, reject keeps the position,
    promote at the exact cap, post-payout threshold test, hard-over-soft close breach, ladders
    after payout, and one withdrawal in the gap test.
    """
    cases: list[Scenario] = []
    base = BASE_TICKS
    session = _session(DEFAULT_START)

    # 1. A two-segment holiday session is one rule-day: the daily loss does not reset at 17:00.
    holiday = dt.date(2024, 9, 3)
    holiday_session = _session(holiday)
    assert len(holiday_session.segments) >= 2
    seg1 = holiday_session.segments[0]
    seg2 = holiday_session.segments[-1]
    p0 = base
    p1 = p0 - 40  # first segment: 500 loss + 4 fees
    p2 = p1 - 56  # second segment: 700 loss + 4 fees, 1,208 total from the day start
    holiday_rows: list[tuple[int, int, int, int, int, int]] = [
        (int(seg1[0]) + MINUTE, p0, p0, p0, p0, 1),
        (int(seg1[0]) + 2 * MINUTE, p0, p0, p1, p1, 0),
        (int(seg1[0]) + 3 * MINUTE, p1, p1, p1, p1, 0),
        (int(seg2[0]) + MINUTE, p1, p1, p1, p1, 1),
        (int(seg2[0]) + 2 * MINUTE, p1, p1, p2, p2, 0),
        (int(seg2[0]) + 3 * MINUTE, p2, p2, p2, p2, 0),
        (int(seg2[1]), p2, p2, p2, p2, 0),
    ]
    daily = {
        "kind": "daily_loss",
        "rule_id": "daily",
        "amount_usd": "1000",
        "reference": "day_start_balance",
        "basis": "equity",
        "evaluated": "eod",
        "comparison": "<=",
        "action": "fail",
        "reset": {"time": "17:00:00", "tz": "America/Chicago"},
    }
    cases.append(
        _scenario(
            "adr_rule_day_holiday_halt",
            _adr_ruleset([daily], starting="50000"),
            holiday_rows,
            start=holiday,
            horizon_days=2,
            tags=("adr_rule_day_holiday",),
            payout_policy="none",
        )
    )

    # 2. Inactivity is tested before any fill of the breach trade date (ADR-0125).
    inactivity = {
        "kind": "inactivity",
        "rule_id": "inactive",
        "max_gap": 7,
        "unit": "calendar_days",
        "rolling_window": True,
        "observed": "eod",
        "comparison": ">=",
        "action": "fail",
    }
    inactivity_ruleset = _adr_ruleset([inactivity], starting="50000")

    def inactivity_rows(
        trade_day: dt.date, include_trade: bool
    ) -> list[tuple[int, int, int, int, int, int]]:
        rows: list[tuple[int, int, int, int, int, int]] = []
        for day in (
            dt.date(2024, 1, 10),
            dt.date(2024, 1, 11),
            dt.date(2024, 1, 12),
            dt.date(2024, 1, 16),
            dt.date(2024, 1, 17),
        ):
            ses = _session(day)
            if day == trade_day and include_trade:
                rows.extend(_day_rows(ses, p0, p0 + 4, 1))
            else:
                rows.extend(_flat_day_rows(ses, p0))
        return rows

    cases.append(
        _scenario(
            "adr_inactivity_before_fill_breach",
            inactivity_ruleset,
            inactivity_rows(dt.date(2024, 1, 17), True),
            start=dt.date(2024, 1, 10),
            horizon_days=10,
            tags=("adr_inactivity_before_fill", "breach"),
            payout_policy="none",
        )
    )
    cases.append(
        _scenario(
            "adr_inactivity_gap7_first_trade_safe",
            inactivity_ruleset,
            inactivity_rows(dt.date(2024, 1, 16), True),
            start=dt.date(2024, 1, 10),
            horizon_days=10,
            tags=("adr_inactivity_before_fill", "safe"),
            payout_policy="none",
        )
    )

    # 3. Calendar time limit: day 1 is the start trade date, expiry at start + C - 1 (C = 3).
    time_limit = {
        "kind": "time_limit",
        "rule_id": "limit",
        "max_calendar_days": 3,
        "unit": "calendar_days",
        "comparison": ">=",
        "action": "timeout",
    }
    time_days = (dt.date(2024, 6, 12), dt.date(2024, 6, 13), dt.date(2024, 6, 14))
    time_rows = [row for day in time_days for row in _flat_day_rows(_session(day), base)]
    cases.append(
        _scenario(
            "adr_time_limit_last_tradeable_close",
            _adr_ruleset([time_limit], starting="50000"),
            time_rows,
            start=time_days[0],
            horizon_days=4,
            tags=("adr_time_limit_close",),
            payout_policy="none",
        )
    )

    # 4a. Forfeit before the same close's pass condition and payout (ADR-0126).
    cap = {
        "kind": "daily_profit_cap",
        "rule_id": "cap",
        "amount_usd": "1000",
        "basis": "balance",
        "evaluated": "eod",
        "comparison": ">=",
        "action": "forfeit_excess",
    }
    target = {
        "kind": "profit_target",
        "rule_id": "target",
        "amount_usd": "1050",
        "basis": "balance",
        "evaluated": "eod",
        "comparison": ">=",
        "action": "promote_phase",
        "require_flat": False,
    }
    profit_ticks = 89  # 89 * 12.5 - 4 fees = 1108.50; post-forfeit 1000 < 1050
    cases.append(
        _adr_price_path(
            "adr_pass_after_forfeit",
            _adr_ruleset([cap], pass_conditions=[target], starting="50000"),
            [base, base + profit_ticks],
            tags=("adr_forfeit_pass",),
            payout_policy="none",
        )
    )
    cases.append(
        _adr_price_path(
            "adr_payout_after_forfeit",
            _adr_ruleset(
                [cap, _adr_payout_rule(rule_id="pay", min_usd="100", max_usd="unlimited")],
                starting="50000",
                kind="funded",
            ),
            [base, base + profit_ticks],
            tags=("adr_forfeit_payout",),
        )
    )

    # 4b. A payout_group shares its cycle anchors/base; count is per path (ADR-0126).
    group_rules = [
        _adr_payout_rule(
            rule_id="a",
            payout_group="g1",
            max_usd="100000",
            max_usd_by_payout=["500", "1500"],
            window="since_last_payout",
            min_profitable_days=1,
            min_day_profit_usd="0.01",
        ),
        _adr_payout_rule(
            rule_id="b",
            payout_group="g1",
            max_usd="2000",
            window="since_last_payout",
            min_profitable_days=1,
            min_day_profit_usd="0.01",
        ),
        _adr_payout_rule(
            rule_id="c",
            payout_group="g2",
            max_usd="300",
            min_days_since_last=5,
        ),
    ]
    day1 = _session(dt.date(2024, 6, 3))
    day2 = _session(dt.date(2024, 6, 4))
    # Day 1: +5,008.50 net; b pays 2,000. Day 2: -1,004; a must not pay on the stale window.
    group_rows = _day_rows(day1, base, base + 401, 1) + _day_rows(
        day2, base + 401, base + 401 - 80, 1
    )
    cases.append(
        _scenario(
            "adr_payout_group_shared_cycle",
            _adr_ruleset(group_rules, starting="25000", kind="funded"),
            group_rows,
            start=dt.date(2024, 6, 3),
            horizon_days=4,
            tags=("adr_payout_group_cycle",),
        )
    )

    # 4c. first_payout_after_calendar_days counts from the first trade, not the phase start.
    anchor_payout = _adr_payout_rule(
        rule_id="pay",
        first_payout_after_calendar_days=1,
        max_usd="1000",
        min_usd="100",
    )
    day8 = _session(dt.date(2024, 1, 8))
    day9 = _session(dt.date(2024, 1, 9))
    day10 = _session(dt.date(2024, 1, 10))
    anchor_rows = (
        _flat_day_rows(day8, base)
        + _day_rows(day9, base, base + 81, 1)
        + _flat_day_rows(day10, base + 81)
    )
    cases.append(
        _scenario(
            "adr_first_payout_from_first_trade",
            _adr_ruleset([anchor_payout], starting="25000", kind="funded"),
            anchor_rows,
            start=dt.date(2024, 1, 8),
            horizon_days=5,
            tags=("adr_first_payout_anchor",),
        )
    )

    # 4d. reject refuses an increase and keeps the position (never closes it).
    reject_rule = {
        "kind": "max_contracts",
        "rule_id": "size",
        "per_instrument": 1,
        "comparison": "<=",
        "action": "reject",
    }
    opened = _open_time_ns(session)
    close_time = _close_time_ns(session)
    reject_rows = [
        (opened + MINUTE, base, base, base, base, 1),
        (opened + 2 * MINUTE, base, base, base, base, 2),
        (opened + 3 * MINUTE, base, base, base, base, 1),
        (opened + 4 * MINUTE, base, base, base, base, 0),
        (opened + 5 * MINUTE, base, base, base, base, 0),
        (close_time, base, base, base, base, 0),
    ]
    cases.append(
        _scenario(
            "adr_reject_keeps_position",
            _adr_ruleset([reject_rule], starting="50000", kind="funded"),
            reject_rows,
            start=dt.date(2024, 6, 3),
            horizon_days=3,
            tags=("adr_reject_keeps_position",),
            payout_policy="none",
        )
    )

    # 4e. promote_phase fires at profit >= cap; one tick below does not, one tick above does.
    promote = {
        "kind": "daily_profit_cap",
        "rule_id": "cap",
        "amount_usd": "46",
        "basis": "balance",
        "evaluated": "eod",
        "comparison": ">=",
        "action": "promote_phase",
    }
    promote_ruleset = _adr_ruleset([promote], starting="50000")
    for suffix, ticks in (("below", 3), ("exact", 4), ("above", 5)):
        cases.append(
            _adr_price_path(
                f"adr_promote_cap_{suffix}",
                promote_ruleset,
                [base, base + ticks],
                tags=("adr_promote_cap", suffix),
                payout_policy="none",
            )
        )

    # 4f. After a payout the loss threshold is tested on the new balance; the payout counts.
    trailing_first_payout = {
        "kind": "trailing_drawdown",
        "rule_id": "mll",
        "amount_usd": "2000",
        "mode": "eod",
        "evaluated": "intraday",
        "basis": "equity",
        "hwm_basis": "balance",
        "comparison": "<=",
        "action": "fail",
        "lock": {"on": ["first_payout"], "locked_offset_usd": "100"},
    }
    payout_600 = _adr_payout_rule(rule_id="pay", buffer_usd="0", max_usd="600", min_usd="100")
    cases.append(
        _adr_price_path(
            "adr_payout_post_threshold_fail",
            _adr_ruleset(
                [trailing_first_payout, payout_600],
                starting="25000",
                kind="funded",
            ),
            [base, base + 49],
            tags=("adr_post_payout_threshold",),
        )
    )

    # 4g. Simultaneous close breaches: hard wins over soft whatever the declaration order.
    soft_daily = {
        "kind": "daily_loss",
        "rule_id": "soft_daily",
        "amount_usd": "1000",
        "reference": "day_start_balance",
        "basis": "equity",
        "evaluated": "eod",
        "comparison": "<=",
        "action": "soft_lock_until_reset",
        "reset": {"time": "17:00:00", "tz": "America/Chicago"},
    }
    hard_static = {
        "kind": "static_drawdown",
        "rule_id": "static",
        "amount_usd": "1000",
        "basis": "equity",
        "evaluated": "eod",
        "comparison": "<=",
        "action": "fail",
    }
    cases.append(
        _adr_price_path(
            "adr_close_hard_over_soft",
            _adr_ruleset([soft_daily, hard_static], starting="50000"),
            [base, base - 160],
            tags=("adr_close_hard_over_soft",),
            payout_policy="none",
        )
    )

    # 4h. Balance-keyed ladders read the closing balance AFTER this close's payout.
    scaling_rule = {
        "kind": "scaling_plan",
        "rule_id": "scale",
        "steps": [
            {"max_contracts": "1"},
            {"min_balance_usd": "52500", "max_contracts": "2"},
            {"min_balance_usd": "55000", "max_contracts": "3"},
        ],
        "evaluated": "eod",
        "basis": "balance",
        "comparison": ">=",
        "action": "clip",
    }
    ladder_payout = _adr_payout_rule(rule_id="pay", max_usd="2500", min_usd="100")
    ladder_day1 = _session(dt.date(2024, 6, 3))
    ladder_day2 = _session(dt.date(2024, 6, 4))
    # Day 1 profit 240 ticks = 2,996 net; payout 2,500 leaves 50,496 (floor rung 1, not rung 2).
    ladder_rows = _day_rows(ladder_day1, base, base + 240, 1)
    opened2 = _open_time_ns(ladder_day2)
    close2 = _close_time_ns(ladder_day2)
    ladder_rows += [
        (opened2 + MINUTE, base + 240, base + 240, base + 240, base + 240, 2),
        (opened2 + 2 * MINUTE, base + 240, base + 240, base + 240, base + 240, 0),
        (opened2 + 3 * MINUTE, base + 240, base + 240, base + 240, base + 240, 0),
        (close2, base + 240, base + 240, base + 240, base + 240, 0),
    ]
    cases.append(
        _scenario(
            "adr_ladders_after_payout",
            _adr_ruleset([scaling_rule, ladder_payout], starting="50000", kind="funded"),
            ladder_rows,
            start=dt.date(2024, 6, 3),
            horizon_days=4,
            tags=("adr_ladders_after_payout",),
        )
    )

    # 4i. The gap test subtracts a withdrawal exactly once, with a position held across the payout.
    static_rule = {
        "kind": "static_drawdown",
        "rule_id": "static",
        "amount_usd": "2000",
        "basis": "equity",
        "evaluated": "intraday",
        "comparison": "<=",
        "action": "fail",
    }
    gap_payout = _adr_payout_rule(rule_id="pay", buffer_usd="0", max_usd="3000", min_usd="100")
    gap_day1 = _session(dt.date(2024, 6, 3))
    gap_day2 = _session(dt.date(2024, 6, 4))
    g_open = _open_time_ns(gap_day1)
    g_close = _close_time_ns(gap_day1)
    # Day 1: round-trip +3,008.50, then buy 1 held through the close (cost basis 20,241).
    gap_rows = [
        (g_open + MINUTE, base, base, base, base, 1),
        (g_open + 2 * MINUTE, base, base, base, base, 0),
        (g_open + 3 * MINUTE, base + 241, base + 241, base + 241, base + 241, 0),
        (g_open + 4 * MINUTE, base + 241, base + 241, base + 241, base + 241, 1),
        (g_close - 60 * MINUTE, base + 241, base + 241, base + 241, base + 241, 1),
        (g_close, base + 241, base + 241, base + 241, base + 241, 1),
    ]
    o2 = _open_time_ns(gap_day2)
    c2 = _close_time_ns(gap_day2)
    gap_rows += [
        (o2 + MINUTE, base + 241, base + 241, base + 241, base + 241, 1),
        (o2 + 2 * MINUTE, base + 241, base + 241, base + 241, base + 241, 0),
        (o2 + 3 * MINUTE, base + 241, base + 241, base + 241, base + 241, 0),
        (c2, base + 241, base + 241, base + 241, base + 241, 0),
    ]
    cases.append(
        _scenario(
            "adr_gap_withdrawal_once",
            _adr_ruleset([static_rule, gap_payout], starting="25000", kind="funded"),
            gap_rows,
            start=dt.date(2024, 6, 3),
            horizon_days=4,
            tags=("adr_gap_withdrawal_once",),
        )
    )

    # 4j. Intraday trailing high-water mark counts equity realised at a fill (flat gap exit).
    trailing_fill = {
        "kind": "trailing_drawdown",
        "rule_id": "trail",
        "amount_usd": "1000",
        "mode": "intraday",
        "evaluated": "intraday",
        "basis": "equity",
        "hwm_basis": "equity",
        "comparison": "<=",
        "action": "fail",
    }
    fill_day1 = _session(dt.date(2024, 6, 3))
    fill_day2 = _session(dt.date(2024, 6, 4))
    f1_open = _open_time_ns(fill_day1)
    f1_close = _close_time_ns(fill_day1)
    f2_open = _open_time_ns(fill_day2)
    f2_close = _close_time_ns(fill_day2)
    p_gap = base + 200  # +2,500 - 4 fees = +2,496 realised at the day-2 open fill
    fill_rows = [
        (f1_open + MINUTE, base, base, base, base, 1),
        (f1_open + 2 * MINUTE, base, base, base, base, 1),
        (f1_close - MINUTE, base, base, base, base, 0),
        (f1_close, base, base, base, base, 0),
        (f2_open, p_gap, p_gap, p_gap, p_gap, 1),
        (f2_open + 2 * MINUTE, p_gap, p_gap, p_gap, p_gap, 1),
        (f2_open + 3 * MINUTE, p_gap, p_gap, p_gap - 80, p_gap - 80, 0),
        (f2_close, p_gap - 80, p_gap - 80, p_gap - 80, p_gap - 80, 0),
    ]
    cases.append(
        _scenario(
            "adr_intraday_trailing_fill",
            _adr_ruleset([trailing_fill], starting="25000", kind="funded"),
            fill_rows,
            start=dt.date(2024, 6, 3),
            horizon_days=4,
            tags=("adr_intraday_trailing_fill",),
            payout_policy="none",
        )
    )

    # 4k. A forfeit that leaves the balance at the locked threshold fails at that close.
    forfeit_trail = {
        "kind": "trailing_drawdown",
        "rule_id": "mll",
        "amount_usd": "2000",
        "mode": "eod",
        "evaluated": "intraday",
        "basis": "equity",
        "hwm_basis": "balance",
        "comparison": "<=",
        "action": "fail",
        "lock": {
            "on": ["hwm"],
            "at_offset_usd": "100",
            "locked_offset_usd": "100",
        },
    }
    forfeit_cap = {
        "kind": "daily_profit_cap",
        "rule_id": "cap",
        "amount_usd": "100",
        "basis": "balance",
        "evaluated": "eod",
        "comparison": ">=",
        "action": "forfeit_excess",
    }
    # +996 net; the lock is at 25,100; cap 100 forfeits 896, leaving 25,100 <= 25,100.
    cases.append(
        _adr_price_path(
            "adr_forfeit_post_threshold_fail",
            _adr_ruleset([forfeit_trail, forfeit_cap], starting="25000", kind="funded"),
            [base, base + 80],
            tags=("adr_post_forfeit_threshold",),
            payout_policy="none",
        )
    )
    return cases


def load_shipped_rulesets() -> list[PropRuleset]:
    from crucible.prop.ruleset import load_ruleset

    paths = sorted(
        path
        for path in RULESET_ROOT.rglob("*.yaml")
        if not path.name.endswith(".verification.yaml") and "cost_assumptions" not in path.parts
    )
    return [load_ruleset(path) for path in paths]

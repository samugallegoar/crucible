"""Single-behaviour mutations of the Python prop engine for harness validation (ADR-0122)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from decimal import ROUND_FLOOR, Decimal
from types import ModuleType
from typing import Any

from crucible.execution.futures_sim import CostSchedule
from crucible.prop import attempt as attempt_module
from crucible.prop import rules as rl
from crucible.prop.overlay import PropAccountOverlay

_NS = 1_000_000_000
_TICK_MICRO = 12_500_000


@dataclass(frozen=True)
class Mutant:
    name: str
    description: str
    apply: Callable[[], Any]


@contextmanager
def _patched(owner: object, attribute: str, replacement: object) -> Iterator[None]:
    previous = getattr(owner, attribute)
    setattr(owner, attribute, replacement)
    try:
        yield
    finally:
        setattr(owner, attribute, previous)


def _method(owner: object, attribute: str) -> Callable[..., Any]:
    original = getattr(owner, attribute)

    def factory() -> Iterator[None]:
        @contextmanager
        def context() -> Iterator[None]:
            with _patched(owner, attribute, original):
                yield

        return context()

    return factory


def _patch_method(
    owner: object, attribute: str, replacement: Callable[..., Any]
) -> Callable[[], Any]:
    @contextmanager
    def context() -> Iterator[None]:
        with _patched(owner, attribute, replacement):
            yield

    return context()


def _property_shift(cls: type, attribute: str, delta: int) -> Callable[[], Any]:
    original = getattr(cls, attribute).fget

    @contextmanager
    def context() -> Iterator[None]:
        with _patched(cls, attribute, property(lambda self: int(original(self)) + delta)):
            yield

    return context()


def _profit_target_plus_micro() -> Any:
    return _property_shift(rl.ProfitTarget, "threshold", 1)


def _profit_target_minus_tick() -> Any:
    return _property_shift(rl.ProfitTarget, "threshold", -_TICK_MICRO)


def _static_minus_micro() -> Any:
    return _property_shift(rl.StaticDrawdown, "threshold", -1)


def _daily_plus_micro() -> Any:
    return _property_shift(rl.DailyLoss, "threshold", 1)


def _daily_hard_always() -> Any:
    @contextmanager
    def context() -> Iterator[None]:
        with _patched(rl.DailyLoss, "hard", property(lambda self: True)):
            yield

    return context()


def _daily_amount_plus_tick() -> Any:
    original = rl.DailyLoss._recompute

    def mutated(self: Any, marks: Any) -> None:
        original(self, marks)
        self.amount += _TICK_MICRO

    return _patch_method(rl.DailyLoss, "_recompute", mutated)


def _breach_price_off_one_tick() -> Any:
    original = rl.breach_price

    def mutated(marks: Any, threshold_micro: int) -> int | None:
        price = original(marks, threshold_micro)
        return None if price is None else price - 1

    return _patch_method(rl, "breach_price", mutated)


def _trailing_favorable_off() -> Any:
    def mutated(self: Any, marks: Any, price_ticks: int) -> None:
        return None

    return _patch_method(rl.TrailingDrawdown, "favorable", mutated)


def _trailing_lock_offset_plus_100() -> Any:
    original = rl.TrailingDrawdown._locked_value

    def mutated(self: Any) -> int:
        return original(self) + 100_000_000

    return _patch_method(rl.TrailingDrawdown, "_locked_value", mutated)


def _trailing_first_payout_lock_off() -> Any:
    def mutated(self: Any) -> None:
        self.first_payout = True

    return _patch_method(rl.TrailingDrawdown, "on_first_payout", mutated)


def _trailing_hwm_lock_off() -> Any:
    def mutated(self: Any) -> None:
        return None

    return _patch_method(rl.TrailingDrawdown, "_apply_lock", mutated)


def _trailing_threshold_plus_tick() -> Any:
    return _property_shift(rl.TrailingDrawdown, "threshold", _TICK_MICRO)


def _max_contracts_plus_weight() -> Any:
    original = rl.MaxContracts.contract_limit

    def mutated(self: Any) -> Decimal:
        return original(self) + self.weight

    return _patch_method(rl.MaxContracts, "contract_limit", mutated)


def _max_contracts_action_swapped() -> Any:
    original = rl.MaxContracts.on_excess

    def mutated(self: Any) -> str:
        return "reject" if original(self) == "clip" else "clip"

    return _patch_method(rl.MaxContracts, "on_excess", mutated)


def _overlay_on_excess_clip() -> Any:
    def mutated(self: Any) -> str:
        return "clip"

    return _patch_method(PropAccountOverlay, "_on_excess", mutated)


def _scaling_threshold_shift_1000() -> Any:
    original = rl.ScalingPlan._rung

    def mutated(self: Any, value_micro: int) -> Decimal:
        return original(self, value_micro - 1_000_000_000)

    return _patch_method(rl.ScalingPlan, "_rung", mutated)


def _scaling_close_off() -> Any:
    def mutated(self: Any, marks: Any) -> None:
        return None

    return _patch_method(rl.ScalingPlan, "close_of_day", mutated)


def _scaling_action_swapped() -> Any:
    original = rl.ScalingPlan.on_excess

    def mutated(self: Any) -> str:
        return "reject" if original(self) == "clip" else "clip"

    return _patch_method(rl.ScalingPlan, "on_excess", mutated)


def _payout_second_disabled() -> Any:
    original = rl.Payout.decision

    def mutated(
        self: Any,
        marks: Any,
        days: Any,
        *,
        trading_days: int,
        calendar_days: int,
        consistency_holds: bool,
    ) -> Any:
        if self.count >= 1:
            return None
        return original(
            self,
            marks,
            days,
            trading_days=trading_days,
            calendar_days=calendar_days,
            consistency_holds=consistency_holds,
        )

    return _patch_method(rl.Payout, "decision", mutated)


def _payout_split_floor() -> Any:
    original = rl.Payout.decision

    def mutated(
        self: Any,
        marks: Any,
        days: Any,
        *,
        trading_days: int,
        calendar_days: int,
        consistency_holds: bool,
    ) -> Any:
        decision = original(
            self,
            marks,
            days,
            trading_days=trading_days,
            calendar_days=calendar_days,
            consistency_holds=consistency_holds,
        )
        if decision is None:
            return None
        net = int(
            (Decimal(decision.gross) * self.rule.split).to_integral_value(rounding=ROUND_FLOOR)
        )
        return rl.PayoutDecision(
            decision.gross,
            net,
            decision.rule_id,
            payout_group=decision.payout_group,
            payout_index=decision.payout_index,
            reason=decision.reason,
            bound=decision.bound,
        )

    return _patch_method(rl.Payout, "decision", mutated)


def _micro_shift(what: str, delta: int | Callable[[int], int]) -> Any:
    @contextmanager
    def context() -> Iterator[None]:
        original = rl.micro

        def mutated(amount: Decimal, label: str = "amount") -> int:
            value = original(amount, label)
            if label == what:
                return value + delta if isinstance(delta, int) else int(delta(value))
            return value

        with _patched(rl, "micro", mutated):
            yield

    return context()


def _payout_buffer_plus_100() -> Any:
    return _micro_shift("payout.buffer_usd", 100_000_000)


def _payout_min_usd_plus_one() -> Any:
    return _micro_shift("payout.min_usd", 1)


def _payout_min_profit_plus_tick() -> Any:
    return _micro_shift("min_profit_since_last_usd", _TICK_MICRO)


def _payout_cycle_goal_halved() -> Any:
    return _micro_shift("payout.cycle_goal_usd", lambda value: value // 2)


def _payout_trading_days_minus_one() -> Any:
    original = rl.Payout.decision

    def mutated(
        self: Any,
        marks: Any,
        days: Any,
        *,
        trading_days: int,
        calendar_days: int,
        consistency_holds: bool,
    ) -> Any:
        return original(
            self,
            marks,
            days,
            trading_days=trading_days - 1,
            calendar_days=calendar_days,
            consistency_holds=consistency_holds,
        )

    return _patch_method(rl.Payout, "decision", mutated)


def _payout_profitable_days_always_enough() -> Any:
    def mutated(self: Any, days: Any) -> int:
        return int(self.rule.min_profitable_days)

    return _patch_method(rl.Payout, "profitable_days", mutated)


def _payout_rounding_floor() -> Any:
    @contextmanager
    def context() -> Iterator[None]:
        with _patched(rl, "ROUND_HALF_UP", ROUND_FLOOR):
            yield

    return context()


def _consistency_strict_flipped() -> Any:
    original = rl.consistency_ok

    def mutated(
        rule: Any,
        days: Any,
        since_day: int | None = None,
        *,
        cycle_profit: int | None = None,
    ) -> bool:
        if rule.comparison != "<":
            return original(rule, days, since_day, cycle_profit=cycle_profit)
        if rule.best_day_window == "since_last_payout" and since_day is not None:
            numerator = [stats.pnl for day, stats in days.items() if day > since_day]
        else:
            numerator = [stats.pnl for stats in days.values()]
        if rule.profit_window == "all_time":
            total = sum(stats.pnl for stats in days.values())
        elif rule.profit_window == "current_cycle" and cycle_profit is not None:
            total = int(cycle_profit)
        elif since_day is not None:
            total = sum(stats.pnl for day, stats in days.items() if day > since_day)
        else:
            total = sum(stats.pnl for stats in days.values())
        if not numerator or total <= 0:
            return False
        share = Decimal(max(numerator)) / Decimal(total)
        return bool(share <= rule.max_day_share)

    return _patch_method(rl, "consistency_ok", mutated)


def _news_end_minus_two_minutes() -> Any:
    original = PropAccountOverlay._news_windows

    def mutated(self: Any, evaluator: Any) -> list[tuple[int, int, str]]:
        return [
            (start, end - 120 * _NS, event_id) for start, end, event_id in original(self, evaluator)
        ]

    return _patch_method(PropAccountOverlay, "_news_windows", mutated)


def _flat_clock_plus_two_minutes() -> Any:
    original = rl.FlatBy.flat_and_reopen

    def mutated(
        self: Any, open_ns: int, close_ns: int, session_close_ns: int = 0
    ) -> tuple[int, int] | None:
        window = original(self, open_ns, close_ns, session_close_ns)
        if window is None:
            return None
        flat, reopen = window
        return flat + 2 * 60 * _NS, reopen + 2 * 60 * _NS

    return _patch_method(rl.FlatBy, "flat_and_reopen", mutated)


def _inactivity_ge() -> Any:
    def mutated(self: Any, day: int, trade_date: Any) -> bool:
        self.days_since_trade += 1
        if self.rule.unit == "calendar_days":
            anchor = self.last_trade_date if self.last_trade_date is not None else self.start_anchor
            gap = (trade_date - anchor).days
        else:
            gap = self.days_since_trade
        return bool(gap >= self.rule.max_gap)

    return _patch_method(rl.Inactivity, "on_new_day", mutated)


def _time_limit_one_day_late() -> Any:
    def mutated(self: Any, today: Any) -> bool:
        if self.rule.max_calendar_days is not None:
            return bool((today - self.start_day).days > self.rule.max_calendar_days - 1)
        return bool(self.trading_days > self.rule.max_trading_days)

    def mutated_expired(self: Any, today: Any) -> bool:
        if self.rule.max_calendar_days is None:
            return False
        return bool((today - self.start_day).days > self.rule.max_calendar_days)

    @contextmanager
    def context() -> Iterator[None]:
        with (
            _patched(rl.TimeLimit, "timed_out", mutated),
            _patched(rl.TimeLimit, "expired_before_session", mutated_expired),
        ):
            yield

    return context()


def _profit_cap_zero() -> Any:
    def mutated(self: Any, marks: Any, day_start: int) -> int:
        return 0

    return _patch_method(rl.DailyProfitCap, "excess", mutated)


def _fee_per_side_plus_one() -> Any:
    original = CostSchedule.fees_per_side.fget

    @contextmanager
    def context() -> Iterator[None]:
        with _patched(
            CostSchedule,
            "fees_per_side",
            property(lambda self: original(self) + Decimal("1")),
        ):
            yield

    return context()


def _fee_monthly_dropped() -> Any:
    original = attempt_module._fees

    def mutated(*args: Any, **kwargs: Any) -> Any:
        breakdown = original(*args, **kwargs)
        if breakdown.monthly_usd == 0:
            return breakdown
        return type(breakdown)(
            evaluation_usd=breakdown.evaluation_usd,
            activation_usd=breakdown.activation_usd,
            monthly_usd=Decimal(0),
            reset_usd=breakdown.reset_usd,
            total_usd=breakdown.total_usd - breakdown.monthly_usd,
        )

    return _patch_method(attempt_module, "_fees", mutated)


def _breach_after_fill_soft_first() -> Any:
    def mutated(self: Any, marks: Any, price_ticks: int, time_ns: int) -> None:
        found: list[tuple[int, int, str, Any]] = []
        for evaluator in self.failure_rules:
            for breach in evaluator.observed(marks, price_ticks):
                threshold = getattr(evaluator, "threshold", None)
                found.append(
                    (
                        1 if breach.hard else 0,
                        -int(threshold) if threshold is not None else 0,
                        breach.rule_id,
                        breach,
                    )
                )
        if not found:
            return
        found.sort(key=lambda item: (item[0], item[1], item[2]))
        breach = found[0][3]
        self._consequence(breach.rule_id, breach.hard, marks, price_ticks, when=time_ns)
        if marks.position != 0:
            self.pending_liquidation = breach

    return _patch_method(PropAccountOverlay, "_breach_after_fill", mutated)


def _gap_withdrawal_double() -> Any:
    original = PropAccountOverlay._gap_breach

    def mutated(self: Any, marks: Any) -> Any:
        if self.withdrawn:
            marks = replace(marks, balance_micro=marks.balance_micro - self.withdrawn)
        return original(self, marks)

    return _patch_method(PropAccountOverlay, "_gap_breach", mutated)


def _rule_day_split_holiday_halt() -> Any:
    def mutated(self: Any, marks: Any) -> int:
        return rl.local_day(marks.open_time_ns, self.reset_time, self.reset_tz)

    return _patch_method(PropAccountOverlay, "_rule_day_key", mutated)


def _inactivity_after_fill() -> Any:
    original_new_day = PropAccountOverlay._new_day
    original_fill = PropAccountOverlay.fill
    original_end_bar = PropAccountOverlay.end_bar

    def mutated_new_day(self: Any, day: int, marks: Any) -> None:
        inactivity = self.inactivity
        self.inactivity = []
        try:
            original_new_day(self, day, marks)
        finally:
            self.inactivity = inactivity
        self._deferred_inactivity = True

    def mutated_fill(
        self: Any, i: int, marks: Any, quantity: int, price_ticks: int, kind: str, time_ns: int
    ) -> None:
        original_fill(self, i, marks, quantity, price_ticks, kind, time_ns)
        if kind not in ("roll_close", "roll_open"):
            self._deferred_inactivity = False

    def mutated_end_bar(self: Any, i: int, marks: Any) -> Any:
        if (
            getattr(self, "_deferred_inactivity", False)
            and not self.closed
            and self._rule_day_ended(i, marks)
        ):
            self._deferred_inactivity = False
            trade_date = self._trade_date(self._adjusted(marks))
            for evaluator in self.inactivity:
                if evaluator.on_new_day(self.day, trade_date):
                    self._fail(evaluator.rule_id, marks, marks.open_ticks)
                    return None
        return original_end_bar(self, i, marks)

    @contextmanager
    def context() -> Iterator[None]:
        with (
            _patched(PropAccountOverlay, "_new_day", mutated_new_day),
            _patched(PropAccountOverlay, "fill", mutated_fill),
            _patched(PropAccountOverlay, "end_bar", mutated_end_bar),
        ):
            yield

    return context()


def _pass_reads_pre_forfeit() -> Any:
    original = PropAccountOverlay._pass_action

    def mutated(self: Any, marks: Any, *, at_close: bool) -> Any:
        if self.forfeited:
            marks = replace(marks, balance_micro=marks.balance_micro + self.forfeited)
        return original(self, marks, at_close=at_close)

    return _patch_method(PropAccountOverlay, "_pass_action", mutated)


def _payout_reads_pre_forfeit() -> Any:
    original = PropAccountOverlay._maybe_pay

    def mutated(self: Any, raw_marks: Any) -> Any:
        saved = self.forfeited
        if saved:
            self.forfeited = 0
        try:
            return original(self, raw_marks)
        finally:
            self.forfeited = saved

    return _patch_method(PropAccountOverlay, "_maybe_pay", mutated)


def _payout_group_not_reset() -> Any:
    original = rl.Payout.apply_cycle

    def mutated(self: Any, *, day: int, trading_days: int, balance: int) -> None:
        if self.rule.payout_group is not None and self.count == 0:
            return
        original(self, day=day, trading_days=trading_days, balance=balance)

    return _patch_method(rl.Payout, "apply_cycle", mutated)


def _first_payout_counted_from_phase_start() -> Any:
    original = PropAccountOverlay._maybe_pay

    def mutated(self: Any, raw_marks: Any) -> Any:
        saved = self._first_trade_date
        self._first_trade_date = self._start_day
        try:
            return original(self, raw_marks)
        finally:
            self._first_trade_date = saved

    return _patch_method(PropAccountOverlay, "_maybe_pay", mutated)


def _reject_closes_position() -> Any:
    original = PropAccountOverlay.admit

    def mutated(self: Any, i: int, marks: Any, requested: int) -> int:
        first_event = len(self.events)
        allowed = original(self, i, marks, requested)
        if len(self.events) > first_event:
            last = self.events[-1]
            if last.kind == "resize" and last.note == "reject":
                self.events[-1] = replace(last, allowed=0)
                return 0
        return allowed

    return _patch_method(PropAccountOverlay, "admit", mutated)


def _promote_phase_only_above_cap() -> Any:
    def mutated(self: Any, marks: Any, day_start: int) -> bool:
        value = rl.basis_at(marks, marks.close_ticks, self.rule.basis)
        cap = rl.micro(self.rule.amount_usd, "daily_profit_cap.amount_usd")
        return bool(value - day_start > cap)

    return _patch_method(rl.DailyProfitCap, "triggered", mutated)


def _no_threshold_test_after_payout() -> Any:
    original = PropAccountOverlay._maybe_pay
    missing = object()

    def mutated(self: Any, raw_marks: Any) -> Any:
        saved = self.__dict__.get("_close_breach_action", missing)
        self._close_breach_action = lambda marks: None
        try:
            return original(self, raw_marks)
        finally:
            if saved is missing:
                self.__dict__.pop("_close_breach_action", None)
            else:
                self._close_breach_action = saved

    return _patch_method(PropAccountOverlay, "_maybe_pay", mutated)


def _close_soft_breach_first() -> Any:
    def mutated(self: Any, evaluator: Any, breach: Any) -> tuple[int, int, str]:
        threshold = getattr(evaluator, "threshold", None)
        return (
            0 if not breach.hard else 1,
            -int(threshold) if threshold is not None else 0,
            breach.rule_id,
        )

    @contextmanager
    def context() -> Iterator[None]:
        previous = PropAccountOverlay.__dict__["_breach_rank"]
        PropAccountOverlay._breach_rank = mutated  # type: ignore[method-assign]
        try:
            yield
        finally:
            PropAccountOverlay._breach_rank = previous  # type: ignore[method-assign]

    return context()


def _ladders_read_before_payout() -> Any:
    original = PropAccountOverlay._close_ladders

    def mutated(self: Any, marks: Any) -> None:
        if self.withdrawn:
            marks = replace(marks, balance_micro=marks.balance_micro + self.withdrawn)
        original(self, marks)

    return _patch_method(PropAccountOverlay, "_close_ladders", mutated)


MUTANTS: tuple[Mutant, ...] = (
    Mutant(
        "profit_target_plus_micro",
        "profit target reaches the threshold one micro-dollar late",
        _profit_target_plus_micro,
    ),
    Mutant(
        "profit_target_minus_tick",
        "profit target threshold one tick low",
        _profit_target_minus_tick,
    ),
    Mutant(
        "static_drawdown_minus_micro",
        "static drawdown threshold one micro-dollar low",
        _static_minus_micro,
    ),
    Mutant(
        "daily_loss_plus_micro", "daily loss threshold one micro-dollar high", _daily_plus_micro
    ),
    Mutant("daily_loss_soft_as_hard", "a soft daily loss fails the account", _daily_hard_always),
    Mutant(
        "daily_loss_amount_plus_tick",
        "daily loss amount one tick too large",
        _daily_amount_plus_tick,
    ),
    Mutant(
        "breach_price_off_one_tick",
        "breach price solver floors one tick low",
        _breach_price_off_one_tick,
    ),
    Mutant(
        "trailing_favorable_off", "intraday high-water mark never updates", _trailing_favorable_off
    ),
    Mutant(
        "trailing_lock_offset_plus_100",
        "trailing lock level is $100 too high",
        _trailing_lock_offset_plus_100,
    ),
    Mutant(
        "trailing_first_payout_lock_off",
        "first payout does not lock trailing drawdown",
        _trailing_first_payout_lock_off,
    ),
    Mutant(
        "trailing_hwm_lock_off",
        "high-water-mark trigger does not lock trailing drawdown",
        _trailing_hwm_lock_off,
    ),
    Mutant(
        "trailing_threshold_plus_tick",
        "trailing drawdown threshold one tick high",
        _trailing_threshold_plus_tick,
    ),
    Mutant(
        "max_contracts_plus_weight",
        "max contracts limit one contract weight too high",
        _max_contracts_plus_weight,
    ),
    Mutant(
        "max_contracts_action_swapped",
        "max contracts clips and rejects swapped",
        _max_contracts_action_swapped,
    ),
    Mutant(
        "overlay_on_excess_clip",
        "entry excess always clips instead of rejecting",
        _overlay_on_excess_clip,
    ),
    Mutant(
        "scaling_threshold_shift_1000",
        "scaling ladder steps $1000 higher",
        _scaling_threshold_shift_1000,
    ),
    Mutant("scaling_close_off", "scaling plan never updates for the next day", _scaling_close_off),
    Mutant(
        "scaling_action_swapped", "scaling plan clips and rejects swapped", _scaling_action_swapped
    ),
    Mutant("payout_second_disabled", "only one payout is ever paid", _payout_second_disabled),
    Mutant(
        "payout_split_floor", "payout split rounds down instead of half-up", _payout_split_floor
    ),
    Mutant("payout_buffer_plus_100", "payout buffer $100 too high", _payout_buffer_plus_100),
    Mutant(
        "payout_min_usd_plus_one_micro",
        "payout minimum one micro-dollar too high",
        _payout_min_usd_plus_one,
    ),
    Mutant(
        "payout_min_profit_plus_tick",
        "payout profit floor one tick too high",
        _payout_min_profit_plus_tick,
    ),
    Mutant("payout_cycle_goal_halved", "payout cycle goal halved", _payout_cycle_goal_halved),
    Mutant(
        "payout_trading_days_minus_one",
        "payout day counter loses a day",
        _payout_trading_days_minus_one,
    ),
    Mutant(
        "payout_profitable_days_always_enough",
        "profitable-day gate always passes",
        _payout_profitable_days_always_enough,
    ),
    Mutant("payout_rounding_floor", "payout rounding direction floor", _payout_rounding_floor),
    Mutant(
        "consistency_strict_flipped",
        "strict consistency boundary treats equality as passing",
        _consistency_strict_flipped,
    ),
    Mutant(
        "news_window_end_minus_two_minutes",
        "news window closes two minutes early",
        _news_end_minus_two_minutes,
    ),
    Mutant(
        "flat_clock_plus_two_minutes",
        "flat-by clock two minutes late",
        _flat_clock_plus_two_minutes,
    ),
    Mutant("inactivity_ge", "inactivity gap comparison >= instead of >", _inactivity_ge),
    Mutant(
        "time_limit_one_day_late",
        "calendar time limit expires one session late",
        _time_limit_one_day_late,
    ),
    Mutant("profit_cap_zero", "daily profit cap never forfeits or promotes", _profit_cap_zero),
    Mutant(
        "fee_per_side_plus_one", "commission per side one dollar too high", _fee_per_side_plus_one
    ),
    Mutant("fee_monthly_dropped", "monthly fees dropped", _fee_monthly_dropped),
    Mutant(
        "breach_order_soft_first",
        "soft breach wins ties over a hard breach",
        _breach_after_fill_soft_first,
    ),
    Mutant(
        "gap_withdrawal_subtracted_twice",
        "the gap test subtracts the withdrawn amount a second time",
        _gap_withdrawal_double,
    ),
    Mutant(
        "rule_day_split_holiday_halt",
        "a two-segment holiday session restarts the rule-day at 17:00",
        _rule_day_split_holiday_halt,
    ),
    Mutant(
        "inactivity_after_fill",
        "inactivity is tested after a fill instead of before it",
        _inactivity_after_fill,
    ),
    Mutant(
        "pass_reads_pre_forfeit_balance",
        "a pass condition reads the balance before the close's forfeit",
        _pass_reads_pre_forfeit,
    ),
    Mutant(
        "payout_reads_pre_forfeit_balance",
        "a payout reads the balance before the close's forfeit",
        _payout_reads_pre_forfeit,
    ),
    Mutant(
        "payout_group_not_reset",
        "a payout of one group path leaves the other paths' cycle stale",
        _payout_group_not_reset,
    ),
    Mutant(
        "first_payout_from_phase_start",
        "the first-payout calendar gate counts from the phase start",
        _first_payout_counted_from_phase_start,
    ),
    Mutant(
        "reject_closes_position",
        "a rejected size increase closes the existing position",
        _reject_closes_position,
    ),
    Mutant(
        "promote_phase_only_above_cap",
        "promote_phase needs profit strictly above the cap",
        _promote_phase_only_above_cap,
    ),
    Mutant(
        "no_threshold_test_after_payout",
        "a payout skips the post-payout loss-threshold test",
        _no_threshold_test_after_payout,
    ),
    Mutant(
        "close_soft_breach_first",
        "a soft close breach wins over a hard one",
        _close_soft_breach_first,
    ),
    Mutant(
        "ladders_read_before_payout",
        "balance ladders are computed before the close's payout",
        _ladders_read_before_payout,
    ),
)

# The generic helper is unused; keep module import side effects minimal.
_ = (_method, ModuleType)

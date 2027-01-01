"""Coverage table for the shipped rulesets driven by the prop engine harness (ADR-0122)."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from crucible.prop.engine import RuleVariant, rule_variant_fields

RULESET_KEY = tuple[str, int]
SCENARIO_TAGS_TO_FLAG = (
    "payout_refused_consistency",
    "payout_refused_buffer",
    "payout_refused_days",
    "pass_refused_consistency",
    "soft_daily_lock",
    "daily_loss_fail",
    "lock_by_hwm",
    "lock_by_first_payout",
    "boundary_breach",
    "boundary_safe",
    "boundary_profit_target_above",
    "boundary_profit_target_exact",
    "boundary_profit_target_below",
    "boundary_profit_target_below_exact",
)

COVERAGE_EXCEPTIONS: tuple[tuple[str, str], ...] = (
    (
        "compliance",
        "compliance rules are execution-mode eligibility metadata; the simulation loop "
        "never reads them (they stay in the whitelist, not in the bar loop)",
    ),
    (
        "fee when=on_reset",
        "a reset fee needs a purchased reset; this harness runs one attempt with no reset",
    ),
    (
        "fee when=at_pass",
        "an at-pass fee needs the final outcome to be pass; shipped funded phases without a "
        "pass condition end censored after payouts (the profit-cap promote rulesets do pass)",
    ),
    (
        "fee amount_usd=0",
        "a zero fee charges exactly zero, so no field or event can differentiate it",
    ),
    (
        "payout days gate <= consistency minimum",
        "the day gate(s) are no stricter than the consistency rule's minimum day count, so no "
        "path can satisfy consistency while failing the day gate",
    ),
)


@dataclass
class Observation:
    """Everything the harness observed for one shipped ruleset over all of its scenarios."""

    events_by_rule: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    payout_events: Counter[str] = field(default_factory=Counter)
    outcomes_by_phase: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    tags: set[str] = field(default_factory=set)
    fee_fields: set[str] = field(default_factory=set)
    flags: set[str] = field(default_factory=set)
    payouts_total: int = 0
    scenario_counts: Counter[str] = field(default_factory=Counter)


def observe(
    observation: Observation,
    scenario: Any,
    result: Any,
) -> None:
    """Fold one scenario result into the observation of its ruleset."""
    tags = tuple(str(tag) for tag in scenario.tags)
    observation.tags.update(tags)
    for tag in tags:
        observation.scenario_counts[tag] += 1
    for event in result.overlay_events:
        observation.events_by_rule[event.rule_id].add(event.kind)
        if event.kind == "payout":
            observation.payout_events[event.rule_id] += 1
    for phase_outcome in result.phase_outcomes:
        observation.outcomes_by_phase[phase_outcome.kind].add(phase_outcome.outcome)
    observation.payouts_total += len(result.payouts)
    fees = result.fees
    for field_name in ("evaluation_usd", "activation_usd", "monthly_usd", "reset_usd"):
        if getattr(fees, field_name) > 0:
            observation.fee_fields.add(field_name)
    kinds = {event.kind for event in result.overlay_events}

    scenario_pass = any(
        phase_outcome.kind == "evaluation" and phase_outcome.outcome == "pass"
        for phase_outcome in result.phase_outcomes
    )

    if "payout_refused_consistency" in tags and len(result.payouts) == 0:
        observation.flags.add("payout_refused_consistency")
    if "payout_refused_buffer" in tags and len(result.payouts) == 0:
        observation.flags.add("payout_refused_buffer")
    if "payout_refused_days" in tags and len(result.payouts) == 0:
        observation.flags.add("payout_refused_days")
    if "pass_refused_consistency" in tags and not scenario_pass:
        observation.flags.add("pass_refused_consistency")
    if "soft_daily_lock" in tags and {"lock", "unlock", "entry_blocked"} <= kinds:
        observation.flags.add("soft_daily_lock")
    if "daily_loss_fail" in tags and any(event.kind == "breach" for event in result.overlay_events):
        observation.flags.add("daily_loss_fail")
    if "lock_by_hwm" in tags and result.outcome != "fail":
        observation.flags.add("lock_by_hwm")
    if (
        "lock_by_first_payout" in tags
        and len(result.payouts) >= 1
        and result.outcome == "fail"
        and result.breached_rule is not None
    ):
        observation.flags.add("lock_by_first_payout")
        observation.flags.add(f"lock_first:{result.breached_rule}")
    if "scaling_up" in tags:
        resizes = [event for event in result.overlay_events if event.kind == "resize"]
        if len(resizes) >= 2:
            observation.flags.add("scaling_up_down")
    if (
        "boundary_profit_target_above" in tags or "boundary_profit_target_exact" in tags
    ) and scenario_pass:
        observation.flags.add("boundary_profit_target_above")
    if (
        "boundary_profit_target_below" in tags or "boundary_profit_target_below_exact" in tags
    ) and not scenario_pass:
        observation.flags.add("boundary_profit_target_below")
    if "roll" in tags and result.outcome != "fail":
        observation.flags.add("roll")


def _raw(value: str) -> str:
    try:
        decoded = json.loads(value)
    except (TypeError, ValueError):
        return value
    return decoded if isinstance(decoded, str) else value


def _field_map(fields: tuple[RuleVariant, ...]) -> dict[str, str]:
    return {field: _raw(value) for _kind, field, value in fields}


def _instance_effect(
    rule: Any,
    phase: Any,
    observation: Observation,
) -> str | None:
    kind = str(rule.kind)
    events = observation.events_by_rule.get(rule.rule_id, set())
    fields = _field_map(rule_variant_fields(rule))
    if kind == "profit_target":
        return (
            "pass evaluation"
            if "pass" in observation.outcomes_by_phase.get("evaluation", set())
            or "boundary_profit_target_above" in observation.flags
            else None
        )
    if kind == "min_trading_days":
        return (
            "pass evaluation"
            if "pass" in observation.outcomes_by_phase.get("evaluation", set())
            else None
        )
    if kind == "static_drawdown":
        return "breach" if "breach" in events else None
    if kind == "trailing_drawdown":
        effects: list[str] = []
        if "breach" in events:
            effects.append("breach")
        lock_info = getattr(rule, "lock", None)
        if lock_info is not None and "hwm" in lock_info.on and "lock_by_hwm" in observation.flags:
            effects.append("lock by high-water mark")
        if (
            lock_info is not None
            and "first_payout" in lock_info.on
            and "lock_by_first_payout" in observation.flags
        ):
            effects.append("lock by first payout")
        return "; ".join(effects) if effects else None
    if kind == "daily_loss":
        effects = []
        if "lock" in events:
            effects.append("soft lock, unlock and blocked entry")
        if "breach" in events:
            effects.append("breach")
        return "; ".join(effects) if effects else None
    if kind == "flat_by":
        effects = sorted(events & {"forced_flat", "session_entry_block", "breach"})
        return "; ".join(effects) if effects else None
    if kind == "max_contracts":
        return "resize" if "resize" in events else None
    if kind == "scaling_plan":
        if "resize" in events and "scaling_up_down" in observation.flags:
            return "resize up and down"
        return None
    if kind == "consistency":
        if getattr(rule, "applies_to", None) == "pass":
            return (
                "pass refused by consistency"
                if "pass_refused_consistency" in observation.flags
                else None
            )
        return (
            "payout refused by consistency"
            if "payout_refused_consistency" in observation.flags
            else None
        )
    if kind == "payout":
        if observation.payout_events.get(rule.rule_id, 0) == 0:
            return None
        effects = ["payout"]
        if observation.payouts_total >= 2:
            effects.append("second payout")
        if (
            fields.get("buffer_usd") not in (None, "0")
            and "payout_refused_buffer" not in observation.flags
        ):
            return None
        if "payout_refused_buffer" in observation.flags:
            effects.append("refused by buffer")
        has_days_gate = (
            fields.get("min_days_since_last") not in (None, "0")
            or fields.get("min_profitable_days") not in (None, "0")
            or fields.get("min_traded_days") not in (None, "0")
            or fields.get("first_payout_after_calendar_days") not in (None, "null")
        )
        if has_days_gate:
            if "payout_refused_days" not in observation.flags:
                return None
            effects.append("refused by days")
        if (
            fields.get("threshold_after_payout") == "lock_on_first_payout"
            and "lock_by_first_payout" not in observation.flags
            and "lock_first:" + rule.rule_id not in observation.flags
        ):
            effects.append("lock on first payout configured")
        return "; ".join(effects)
    if kind == "time_limit":
        return "timeout" if "timeout" in events else None
    if kind == "inactivity":
        return next(
            (event for event in ("breach", "close_account") if event in events),
            None,
        )
    if kind == "activity_requirement":
        return next(
            (event for event in ("close_account", "breach") if event in events),
            None,
        )
    if kind == "daily_profit_cap":
        return next(
            (event for event in ("forfeit_excess", "promote_phase") if event in events),
            None,
        )
    if kind == "news_restriction":
        if getattr(rule, "effect", None) == "block":
            return next(
                (event for event in ("news_entry_block", "news_flatten") if event in events),
                None,
            )
        return "resize" if "resize" in events else None
    if kind == "fee":
        amount = Decimal(str(rule.amount_usd))
        if amount == 0:
            return "zero fee"
        when = str(rule.when)
        fee_kind = str(rule.fee_kind)
        bucket = {
            "evaluation": "evaluation_usd",
            "activation": "activation_usd",
            "monthly": "monthly_usd",
            "reset": "reset_usd",
        }[fee_kind]
        if when == "per_month":
            bucket = "monthly_usd"
        if bucket in observation.fee_fields:
            return f"charged in {bucket}"
        return None
    if kind == "compliance":
        return None
    return "observed"


def _exception_reason(kind: str, fields: tuple[RuleVariant, ...]) -> str | None:
    if kind == "compliance":
        return COVERAGE_EXCEPTIONS[0][1]
    if kind == "fee":
        values = _field_map(fields)
        if values.get("amount_usd") == "0":
            return COVERAGE_EXCEPTIONS[3][1]
        if values.get("when") == "on_reset":
            return COVERAGE_EXCEPTIONS[1][1]
        if values.get("when") == "at_pass":
            return COVERAGE_EXCEPTIONS[2][1]
    return None


@dataclass(frozen=True)
class CoverageRow:
    kind: str
    fields: tuple[RuleVariant, ...]
    occurrences: int
    rulesets: int
    effect: str | None
    allow_reason: str | None

    def variant_text(self) -> str:
        return "; ".join(f"{_raw(field)}={value}" for _kind, field, value in self.fields)


def _consistency_min_days(ruleset: Any) -> int:
    needed = 1
    for phase in ruleset.phases:
        for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
            if str(rule.kind) != "consistency" or getattr(rule, "applies_to", None) != "payout":
                continue
            days = 1
            share_limit = Decimal(str(rule.max_day_share))
            while True:
                share = Decimal(1) / Decimal(days)
                if (share < share_limit) if rule.comparison == "<" else (share <= share_limit):
                    break
                days += 1
            needed = max(needed, days)
    return needed


def _day_gate_not_stricter_than_consistency(ruleset: Any, rule: Any) -> bool:
    gates = [
        int(getattr(rule, "min_days_since_last", 0)),
        int(getattr(rule, "min_profitable_days", 0)),
        int(getattr(rule, "min_traded_days", 0)),
    ]
    if getattr(rule, "first_payout_after_calendar_days", None) is not None:
        return False
    positive = [gate for gate in gates if gate > 0]
    if not positive:
        return False
    return max(positive) <= _consistency_min_days(ruleset)


def build_coverage_rows(
    rulesets: list[Any],
    observations: dict[RULESET_KEY, Observation],
) -> list[CoverageRow]:
    """Group shipped rule instances by (kind, all behavioral field values) and check each."""
    ruleset_by_key = {(ruleset.ruleset_id, ruleset.version): ruleset for ruleset in rulesets}
    grouped: dict[tuple[str, tuple[RuleVariant, ...]], list[tuple[Any, Any, Any]]] = defaultdict(
        list
    )
    for ruleset in rulesets:
        key = (ruleset.ruleset_id, ruleset.version)
        for phase in ruleset.phases:
            for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
                grouped[(str(rule.kind), rule_variant_fields(rule))].append((key, phase, rule))
    rows: list[CoverageRow] = []
    for (kind, fields), instances in sorted(grouped.items()):
        effects: list[str] = []
        ruleset_keys = {key for key, _phase, _rule in instances}
        for key, phase, rule in instances:
            effect = _instance_effect(rule, phase, observations[key])
            if effect is not None and effect not in effects:
                effects.append(effect)
        effect_text = "; ".join(sorted(effects)) if effects else None
        allow_reason = None if effect_text is not None else _exception_reason(kind, fields)
        if (
            effect_text is None
            and allow_reason is None
            and kind == "payout"
            and all(
                _day_gate_not_stricter_than_consistency(ruleset_by_key[key], rule)
                for key, _phase, rule in instances
            )
        ):
            allow_reason = COVERAGE_EXCEPTIONS[4][1]
        rows.append(
            CoverageRow(
                kind=kind,
                fields=fields,
                occurrences=len(instances),
                rulesets=len(ruleset_keys),
                effect=effect_text,
                allow_reason=allow_reason,
            )
        )
    return rows

"""Values the schema accepts but the engine does not honour are refused at load (ADR-0126).

Shipped values that have no effect still load (``inactivity: >=``, ``max_contracts: >``,
``payout.threshold_after_payout: lock_on_first_payout``, the vestigial profit-ladder
``comparison: <=`` ...) and are listed in ``docs/modules/prop.md`` as not read. Everything else
this test covers was accepted before and silently ignored or misread; it is refused by name now.
"""

from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError

from crucible.prop.ruleset import Attribution, PropRuleset

SOURCE = Attribution(
    url="https://example.invalid/synthetic-rules",
    quote="Synthetic rule value invented for a test, not a real firm's rule",
    snapshot_sha256="0" * 64,
    retrieved_at=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
    synthetic=True,
).model_dump(mode="json")


def _rule(rule: dict[str, object]) -> dict[str, object]:
    return {"source": SOURCE, "evidence": "official_quote", **rule}


def _ruleset(
    rules: list[dict[str, object]] | None = None,
    *,
    pass_conditions: list[dict[str, object]] | None = None,
    phase_extra: dict[str, object] | None = None,
    reset: dict[str, object] | None = None,
) -> PropRuleset:
    phase: dict[str, object] = {
        "phase_id": "evaluation",
        "kind": "evaluation",
        "starting_balance_usd": "50000",
        "rules": [_rule(rule) for rule in (rules or [])],
        "pass_conditions": [_rule(rule) for rule in (pass_conditions or [])],
        "fees": [],
        **(phase_extra or {}),
    }
    return PropRuleset.model_validate(
        {
            "schema_version": 2,
            "ruleset_id": "synthetic-refused-fields",
            "version": 1,
            "firm": "SyntheticFirm A",
            "program": "Synthetic Evaluation",
            "account_size_usd": "50000",
            "as_of": "2024-01-01",
            "effective_from": "2024-01-01",
            "instruments": [{"root": "ES", "contract_weight": "1"}],
            "reset": reset or {"time": "17:00:00", "tz": "America/Chicago"},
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
                "source": SOURCE,
            },
            "phases": [phase],
        }
    )


def _static(**extra: object) -> dict[str, object]:
    return {
        "kind": "static_drawdown",
        "rule_id": "dd",
        "amount_usd": "500",
        "basis": "equity",
        "evaluated": "intraday",
        "comparison": "<=",
        "action": "fail",
        **extra,
    }


def _daily(**extra: object) -> dict[str, object]:
    return {
        "kind": "daily_loss",
        "rule_id": "dll",
        "amount_usd": "1000",
        "reference": "day_start_balance",
        "basis": "equity",
        "evaluated": "intraday",
        "comparison": "<=",
        "action": "soft_lock_until_reset",
        "reset": {"time": "17:00:00", "tz": "America/Chicago"},
        **extra,
    }


def _payout(**extra: object) -> dict[str, object]:
    return {
        "kind": "payout",
        "rule_id": "pay",
        "buffer_usd": "0",
        "split": "1",
        "min_usd": "100",
        "max_usd": "1000",
        "window": "all_time",
        "comparison": ">=",
        "action": "withdraw",
        "threshold_after_payout": "unchanged",
        **extra,
    }


def _news(**extra: object) -> dict[str, object]:
    return {
        "kind": "news_restriction",
        "rule_id": "news",
        "event_types": ["CPI"],
        "pre_minutes": 5,
        "post_minutes": 5,
        "scope": "new_entries",
        "flatten": "none",
        "effect": "block",
        "comparison": ">=",
        "action": "block_entries",
        **extra,
    }


def _scaling(**extra: object) -> dict[str, object]:
    return {
        "kind": "scaling_plan",
        "rule_id": "scale",
        "steps": [{"max_contracts": "2"}],
        "evaluated": "eod",
        "basis": "equity",
        "comparison": "<=",
        "action": "clip",
        **extra,
    }


@pytest.mark.parametrize(
    ("rules", "pass_conditions", "phase_extra", "reset", "match"),
    [
        ([_static(comparison="<")], None, None, None, "comparison"),
        ([_static(action="none")], None, None, None, "action"),
        (
            [
                {
                    "kind": "trailing_drawdown",
                    "rule_id": "trail",
                    "amount_usd": "500",
                    "mode": "intraday",
                    "evaluated": "intraday",
                    "basis": "equity",
                    "hwm_basis": "equity",
                    "comparison": "<=",
                    "action": "soft_lock_until_reset",
                }
            ],
            None,
            None,
            None,
            "action",
        ),
        (
            [
                {
                    "kind": "trailing_drawdown",
                    "rule_id": "trail",
                    "amount_usd": "500",
                    "mode": "intraday",
                    "evaluated": "on_request",
                    "basis": "equity",
                    "hwm_basis": "equity",
                    "comparison": "<=",
                    "action": "fail",
                }
            ],
            None,
            None,
            None,
            "on_request",
        ),
        ([_daily(pct_of_peak_profit="60")], None, None, None, "pct_of_peak_profit"),
        ([_daily(non_decreasing=True)], None, None, None, "non_decreasing"),
        ([_daily(evaluated="on_request")], None, None, None, "on_request"),
        (
            [_daily(reset={"time": "17:00:30", "tz": "America/Chicago"})],
            None,
            None,
            None,
            "seconds",
        ),
        (
            [_daily(reset={"time": "19:00:00", "tz": "America/Chicago"})],
            None,
            None,
            None,
            "second daily_loss clock",
        ),
        (
            None,
            [
                {
                    "kind": "profit_target",
                    "rule_id": "target",
                    "amount_usd": "100",
                    "basis": "balance",
                    "evaluated": "eod",
                    "comparison": ">",
                    "action": "promote_phase",
                }
            ],
            None,
            None,
            "comparison",
        ),
        (
            [
                {
                    "kind": "time_limit",
                    "rule_id": "limit",
                    "max_calendar_days": 5,
                    "unit": "calendar_days",
                    "comparison": ">",
                    "action": "timeout",
                }
            ],
            None,
            None,
            None,
            "comparison",
        ),
        ([_payout(comparison=">")], None, None, None, "comparison"),
        (
            [
                {
                    "kind": "fee",
                    "rule_id": "fee",
                    "fee_kind": "evaluation",
                    "amount_usd": "10",
                    "when": "at_start",
                    "comparison": ">",
                    "action": "charge",
                }
            ],
            None,
            None,
            None,
            "comparison",
        ),
        ([], None, {"max_trading_days": 5}, None, "time_limit rule"),
        (
            [
                {
                    "kind": "min_trading_days",
                    "rule_id": "days",
                    "days": 2,
                    "unit": "calendar_days",
                    "day_counts_if": {"min_trades": 1},
                    "comparison": ">=",
                    "action": "promote_phase",
                }
            ],
            None,
            None,
            None,
            "unit",
        ),
        (
            [
                {
                    "kind": "min_trading_days",
                    "rule_id": "days",
                    "days": 2,
                    "unit": "trading_days",
                    "day_counts_if": {"min_trades": 1},
                    "comparison": ">",
                    "action": "promote_phase",
                }
            ],
            None,
            None,
            None,
            "comparison",
        ),
        (
            [
                {
                    "kind": "inactivity",
                    "rule_id": "idle",
                    "max_gap": 7,
                    "unit": "winning_days",
                    "observed": "eod",
                    "comparison": ">=",
                    "action": "fail",
                }
            ],
            None,
            None,
            None,
            "unit",
        ),
        (
            [
                {
                    "kind": "inactivity",
                    "rule_id": "idle",
                    "max_gap": 7,
                    "unit": "calendar_days",
                    "observed": "eod",
                    "comparison": "<",
                    "action": "fail",
                }
            ],
            None,
            None,
            None,
            "comparison",
        ),
        (
            [
                {
                    "kind": "inactivity",
                    "rule_id": "idle",
                    "max_gap": 7,
                    "unit": "calendar_days",
                    "rolling_window": False,
                    "observed": "eod",
                    "comparison": ">=",
                    "action": "fail",
                }
            ],
            None,
            None,
            None,
            "rolling_window",
        ),
        ([_scaling(evaluated="intraday")], None, None, None, "evaluated"),
        ([_scaling(comparison=">=")], None, None, None, "comparison"),
        (
            [_news(effect="contract_cap", cap_contracts="0.3", action="flatten_and_block")],
            None,
            None,
            None,
            "action",
        ),
        (
            [_news(effect="block", action="block_entries", flatten="before_window")],
            None,
            None,
            None,
            "flatten",
        ),
        (
            [_news(effect="block", action="fail", flatten="none")],
            None,
            None,
            None,
            "action",
        ),
        (
            None,
            [
                {
                    "kind": "consistency",
                    "rule_id": "cons",
                    "max_day_share": "0.5",
                    "measure": "best_day_profit/total_profit",
                    "applies_to": "pass",
                    "window": "since_last_payout",
                    "comparison": "<=",
                    "action": "promote_phase",
                }
            ],
            None,
            None,
            "pass-scoped",
        ),
        (
            [
                {
                    "kind": "flat_by",
                    "rule_id": "flat",
                    "minutes_before_session_end": 10,
                    "reopen": "17:00:00",
                    "comparison": ">=",
                    "action": "auto_liquidate",
                }
            ],
            None,
            None,
            None,
            "reopen",
        ),
        (
            [
                {
                    "kind": "max_contracts",
                    "rule_id": "size",
                    "limit": "2",
                    "comparison": "<",
                    "action": "clip",
                }
            ],
            None,
            None,
            None,
            "comparison",
        ),
    ],
)
def test_a_value_the_engine_does_not_honour_is_refused_at_load(
    rules, pass_conditions, phase_extra, reset, match
) -> None:
    with pytest.raises(ValidationError, match=match):
        _ruleset(
            rules,
            pass_conditions=pass_conditions,
            phase_extra=phase_extra,
            reset=reset,
        )


def test_the_shipped_declared_values_that_are_not_read_still_load() -> None:
    """Every shipped-but-inert declaration keeps loading and is documented as not read."""
    ruleset = _ruleset(
        [
            _static(),
            _daily(),
            _payout(threshold_after_payout="lock_on_first_payout", window="since_last_payout"),
            _scaling(),
            _news(
                effect="block",
                action="flatten_and_block",
                flatten="before_window",
                scope="all_trading",
            ),
            _news(rule_id="news2", effect="contract_cap", cap_contracts="0.3", comparison=">="),
            {
                "kind": "inactivity",
                "rule_id": "idle",
                "max_gap": 7,
                "unit": "calendar_days",
                "observed": "eod",
                "comparison": ">=",
                "action": "fail",
            },
            {
                "kind": "max_contracts",
                "rule_id": "size",
                "limit": "2",
                "comparison": ">",
                "action": "clip",
            },
            {
                "kind": "activity_requirement",
                "rule_id": "active",
                "days": 2,
                "window": 30,
                "unit": "calendar_days",
                "qualifies_if": {"min_pnl_usd": "50"},
                "observed": "eod",
                "comparison": ">=",
                "action": "close_account",
            },
        ],
        pass_conditions=[
            {
                "kind": "profit_target",
                "rule_id": "target",
                "amount_usd": "100",
                "basis": "balance",
                "evaluated": "eod",
                "comparison": ">=",
                "action": "promote_phase",
            },
            {
                "kind": "min_trading_days",
                "rule_id": "days",
                "days": 2,
                "unit": "trading_days",
                "day_counts_if": {"min_trades": 1},
                "comparison": ">=",
                "action": "promote_phase",
            },
            {
                "kind": "consistency",
                "rule_id": "cons",
                "max_day_share": "0.5",
                "measure": "best_day_profit/total_profit",
                "applies_to": "pass",
                "window": "all_time",
                "comparison": "<=",
                "action": "promote_phase",
            },
        ],
    )
    assert ruleset.phases[0].phase_id == "evaluation"

"""What an attempt pays (ADR-0107, amendments, ADR-0121).

Three FTMO review findings (F14, F15, F16) were accounting bugs, not rule values, and the
ADR-0121 fee-timing fix and its stress axis are pinned here by hand on synthetic bars and the
shipped rulesets:

- **F14.** A monthly subscription is charged for every calendar month STARTED while the attempt is
  alive, from the purchase month up to and including the month of its terminal event. An attempt
  that dies on its first session pays ONE month, not one per month of the analyst's horizon, and
  no month after the terminal event is charged.

- **F15.** "The economic calendar does not cover the attempt period" may only be listed when a
  ``news_restriction`` rule REQUESTED an event type the calendar does not cover. A ruleset with no
  news rule never says it, even when a ``not_modeled`` entry's id contains the word "news".
- **F16.** ``phase_outcomes[*].trading_days`` is the number of trading days actually elapsed in
  that phase up to its terminal event: an attempt failing in its first session reports 1, not the
  horizon's 20.

- **ADR-0121.** ``when`` decides when and how often a fee is charged: ``at_start`` once,
  ``at_pass`` once only on a pass, ``per_month`` for every started calendar month (the F14
  window), ``on_reset`` per reset bought. Every ``per_month`` fee is reported in
  ``fees_monthly_usd`` whatever its ``fee_kind``; the other buckets follow ``fee_kind``, promoted
  fee values apply in the simulated attempt, and an unknown ``when`` raises. Only the 48 released
  Topstep Combine files (24 v1 + 24 v2) change fee totals, and only for attempts spanning more
  than one started month.

The bars are the scheduled 60-minute ES sessions of real trade dates, every bar flat except the
breach bar; one ES contract at $50 a point on a $50,000 account, no commission, no spread and no
slippage, so every number below is arithmetic on the price series.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import polars as pl
import pytest

from crucible.core.errors import ConfigurationError
from crucible.data.cme_session_table import cme_session_table
from crucible.data.cme_sessions import SessionCalendar
from crucible.data.contracts import ROLL_SCHEMA
from crucible.data.exchange_fees import ParticipantProfile
from crucible.data.futures_specs import futures_spec
from crucible.execution.futures_sim import CostSchedule
from crucible.prop.attempt import _fees, simulate_attempt
from crucible.prop.ruleset import Attribution, PropRuleset, load_ruleset

_COMPONENTS_ALL_IN = {
    name: {"status": "included", "evidence": "official_quote", "text": "SYNTHETIC TEST VALUE"}
    for name in ("exchange", "clearing", "nfa", "other")
}
"""A commission whose four cost components are all inside it (synthetic, all-in)."""

NS = 1_000_000_000
CALENDAR = SessionCalendar(cme_session_table(), "ES")
ENTRY = 4800.0
"""Every bar's open: one ES contract at $50 a point, so one point is $50."""

FIRST = dt.date(2024, 6, 12)
"""The first session of the short attempt (a Wednesday: one full CME session)."""

LATER = dt.date(2024, 7, 15)
"""A session past the June/July boundary, so a horizon window can outlive the terminal event."""


def _source() -> Attribution:
    return Attribution(
        url="https://example.invalid/synthetic-rules",
        quote="Synthetic rule value invented for a test, not a real firm's rule",
        snapshot_sha256="0" * 64,
        retrieved_at=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
        synthetic=True,
    )


def _ruleset(
    *,
    rules: list[dict[str, object]] | None = None,
    fees: list[dict[str, object]] | None = None,
    not_modeled: list[dict[str, object]] | None = None,
) -> PropRuleset:
    source = _source().model_dump(mode="json")
    declared = [_drawdown("500")] if rules is None else rules
    for rule in declared + (fees or []):
        rule.setdefault("source", source)
        rule.setdefault("evidence", "official_quote")
    return PropRuleset.model_validate(
        {
            "schema_version": 2,
            "ruleset_id": "synthetic-accounting",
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
                "components": _COMPONENTS_ALL_IN,
                "per_side_usd": {"ES": "0.00"},
                "platform": None,
                "source": source,
            },
            "phases": [
                {
                    "phase_id": "evaluation",
                    "kind": "evaluation",
                    "starting_balance_usd": "50000",
                    "rules": declared,
                    "pass_conditions": [],
                    "fees": fees or [],
                }
            ],
            "not_modeled": [
                {**entry, "source": entry.get("source", source)} for entry in (not_modeled or [])
            ],
        }
    )


def _drawdown(amount: str) -> dict[str, object]:
    """A static equity drawdown of ``amount`` below the start, failed intraday at the breach."""
    return {
        "kind": "static_drawdown",
        "rule_id": "max_loss",
        "amount_usd": amount,
        "basis": "equity",
        "evaluated": "intraday",
        "comparison": "<=",
        "action": "fail",
        "evidence": "official_quote",
    }


def _monthly(amount: str) -> dict[str, object]:
    return {
        "kind": "fee",
        "rule_id": "monthly",
        "fee_kind": "monthly",
        "amount_usd": amount,
        "when": "per_month",
        "comparison": ">=",
        "action": "charge",
        "evidence": "official_quote",
    }


def _session(day: dt.date, *, breach_bar: int | None, low: float) -> list[tuple[int, float, float]]:
    """One scheduled ES session as ``(bar_end_ns, low, close)``; every other price is the entry.

    ``breach_bar`` is the index whose low is ``low`` (and which closes at the entry price, so the
    loss is a touch); ``None`` keeps every bar flat at 4,800.00.
    """
    rows: list[tuple[int, float, float]] = []
    for index, end in enumerate(CALENDAR.session(day).bar_ends(3600)):
        if breach_bar is not None and index == breach_bar:
            rows.append((end, low, ENTRY))
        else:
            rows.append((end, ENTRY, ENTRY))
    return rows


def _bars(rows: list[tuple[int, float, float]]) -> tuple[pl.DataFrame, pl.DataFrame]:
    bars = pl.DataFrame(
        {
            "event_time": [row[0] for row in rows],
            "open": [ENTRY] * len(rows),
            "high": [ENTRY] * len(rows),
            "low": [row[1] for row in rows],
            "close": [row[2] for row in rows],
            "contract": ["ESM4"] * len(rows),
        }
    )
    targets = pl.DataFrame(
        {"event_time": bars["event_time"], "target": pl.Series([1] * len(rows), dtype=pl.Int64)}
    )
    return bars, targets


def _attempt(
    rows: list[tuple[int, float, float]],
    ruleset: PropRuleset,
    *,
    start: dt.date,
    horizon: int,
    profile: ParticipantProfile | None = None,
    fixed_fee_multiplier: Decimal = Decimal(1),
):
    bars, targets = _bars(rows)
    return simulate_attempt(
        bars=bars,
        targets=targets,
        rolls=pl.DataFrame(schema=ROLL_SCHEMA),
        spec=futures_spec("ES"),
        costs=CostSchedule(commission=Decimal(0)),
        ruleset=ruleset,
        start_trade_date=start,
        max_horizon_days=horizon,
        calendar=CALENDAR,
        profile=profile,
        fixed_fee_multiplier=fixed_fee_multiplier,
        execution_mode="manual",
    )


# --------------------------------------------------------------------------- F14: the fee window


def test_a_first_session_failure_pays_one_monthly_subscription() -> None:
    """F14: 4,800.00 -> a low of 4,788.00 is 12 points = $600, past the $500 drawdown.

    The account dies on its first session (2024-06-12) while the data runs on to 2024-07-15
    (inside the 40-day horizon), so the monthly fee of 119.00 is charged ONCE: one calendar month
    started (June). Before F14 the same attempt paid for the window's last bar's month too, i.e.
    June + July = 238.00.
    """
    rows = (
        _session(FIRST, breach_bar=10, low=4788.0)
        + _session(dt.date(2024, 6, 13), breach_bar=None, low=ENTRY)
        + _session(LATER, breach_bar=None, low=ENTRY)
    )
    result = _attempt(rows, _ruleset(fees=[_monthly("119")]), start=FIRST, horizon=40)
    assert result.outcome == "fail"
    assert result.breached_rule == "max_loss"
    assert result.fees.monthly_usd == Decimal("119")
    assert result.fees.total_usd == Decimal("119")


def test_the_fee_window_ends_with_the_terminal_event_not_the_horizon() -> None:
    """F14: a start on 2024-01-08 whose data ends on 2024-03-08 pays Jan + Feb + Mar = 3 months.

    The two sessions are 4,800.00 for their whole length, so the $500 drawdown is never touched and
    the attempt is censored at the data end (its terminal event is the horizon end): 3 x 119.00 =
    357.00, and no month after March is charged.
    """
    rows = _session(dt.date(2024, 1, 8), breach_bar=None, low=ENTRY) + _session(
        dt.date(2024, 3, 8), breach_bar=None, low=ENTRY
    )
    result = _attempt(
        rows,
        _ruleset(fees=[_monthly("119")]),
        start=dt.date(2024, 1, 8),
        horizon=70,  # 2024-01-08 + 70 days = 2024-03-18, past the last session
    )
    assert result.outcome == "censored"
    assert result.fees.monthly_usd == Decimal("357")


def test_a_month_without_a_terminal_event_is_not_charged() -> None:
    """F14: start 2024-01-08, fail on 2024-01-09, data runnning on to 2024-03-08: 119.00, once."""
    rows = (
        _session(dt.date(2024, 1, 8), breach_bar=None, low=ENTRY)
        + _session(dt.date(2024, 1, 9), breach_bar=10, low=4788.0)
        + _session(dt.date(2024, 3, 8), breach_bar=None, low=ENTRY)
    )
    result = _attempt(rows, _ruleset(fees=[_monthly("119")]), start=dt.date(2024, 1, 8), horizon=70)
    assert result.outcome == "fail"
    assert result.fees.monthly_usd == Decimal("119")


# ------------------------------------------------------------------- F16: the trading-day count


def test_a_first_session_failure_reports_one_trading_day() -> None:
    """F16: the attempt dies on 2024-06-12 with the data running to 2024-07-15, so it reports 1 day.

    Before F16 the count ran to the analyst's window end, so the same attempt reported every
    trading day of the window (the packet measured 20 on a 20-trading-day horizon).
    """
    rows = (
        _session(FIRST, breach_bar=10, low=4788.0)
        + _session(dt.date(2024, 6, 13), breach_bar=None, low=ENTRY)
        + _session(LATER, breach_bar=None, low=ENTRY)
    )
    result = _attempt(rows, _ruleset(), start=FIRST, horizon=40)
    assert result.outcome == "fail"
    assert result.phase_outcomes[0].trading_days == 1


def test_the_count_is_the_days_elapsed_up_to_the_terminal_event() -> None:
    """F16: a failure on the SECOND of three sessions reports 2 trading days, not 3."""
    rows = (
        _session(dt.date(2024, 1, 8), breach_bar=None, low=ENTRY)
        + _session(dt.date(2024, 1, 9), breach_bar=10, low=4788.0)
        + _session(dt.date(2024, 1, 10), breach_bar=None, low=ENTRY)
    )
    result = _attempt(rows, _ruleset(), start=dt.date(2024, 1, 8), horizon=30)
    assert result.outcome == "fail"
    assert result.phase_outcomes[0].trading_days == 2


# ------------------------------------------------------------------- F15: the estimate reason


def _news_not_modeled() -> dict[str, object]:
    return {
        "rule": "news_event_concentration",
        "description": "A discretionary news rule that names no event type, window or instrument.",
        "materiality": "material",
    }


def test_a_ruleset_with_no_news_rule_never_reports_a_calendar_gap() -> None:
    """F15: FTMO requests no event type, so the estimate lists no coverage reason.

    The attempt is ``partial`` because the discretionary rule is a material unmodeled rule (the
    reason names it); it is NOT made to look like an economic-calendar gap.
    """
    result = _attempt(
        _session(FIRST, breach_bar=None, low=ENTRY),
        _ruleset(not_modeled=[_news_not_modeled()]),
        start=FIRST,
        horizon=5,
    )
    assert result.estimate_status == "partial"
    assert any(
        reason == "unmodeled material rule news_event_concentration"
        for reason in result.estimate_reasons
    )
    assert not any(
        "does not cover the attempt period" in reason for reason in result.estimate_reasons
    )


def test_a_requested_event_type_without_coverage_still_reports_the_gap() -> None:
    """F15: a ``news_restriction`` rule whose period the calendar does not cover DOES list it."""
    ruleset = _ruleset(
        rules=[
            {
                "kind": "news_restriction",
                "rule_id": "news_fomc",
                "event_types": ["FOMC_STATEMENT"],
                "instruments": ["ES"],
                "pre_minutes": 5,
                "post_minutes": 5,
                "scope": "new_entries",
                "flatten": "none",
                "effect": "block",
                "comparison": ">=",
                "action": "block_entries",
                "evidence": "official_quote",
            }
        ]
    )
    result = _attempt(
        _session(FIRST, breach_bar=None, low=ENTRY),
        ruleset,
        start=FIRST,
        horizon=5,
    )
    assert result.news_covered is False
    assert any("does not cover the attempt period" in reason for reason in result.estimate_reasons)


# ----------------------------------------------------------- ADR-0121: fee timing


def _fee_amount(
    rule_id: str = "monthly",
    *,
    fee_kind: str = "evaluation",
    amount: str = "100",
    when: str = "per_month",
    promotions: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    fee: dict[str, object] = {
        "kind": "fee",
        "rule_id": rule_id,
        "fee_kind": fee_kind,
        "amount_usd": amount,
        "when": when,
        "comparison": ">=",
        "action": "charge",
        "evidence": "official_quote",
    }
    if promotions is not None:
        fee["promotions"] = promotions
    return fee


def _three_month_rows() -> list[tuple[int, float, float]]:
    return _session(dt.date(2024, 1, 8), breach_bar=None, low=ENTRY) + _session(
        dt.date(2024, 3, 8), breach_bar=None, low=ENTRY
    )


def test_a_topstep_combine_evaluation_fee_is_charged_every_started_month() -> None:
    """``topstep-trading-combine-50k.v2``: 49.00 for one month, 147.00 for Jan-Mar.

    The shipped file declares the $49 subscription with ``fee_kind: evaluation`` and
    ``when: per_month``. Before ADR-0121 the old ``_fees`` charged it once (49.00 for both
    windows); it is now 3 x 49 = 147.00 for the three started months and stays 49.00 for one.
    """
    path = (
        Path(__file__).resolve().parents[2]
        / "rulesets"
        / "prop"
        / "topstep"
        / "topstep-trading-combine-50k.v2.yaml"
    )
    ruleset = load_ruleset(path)
    one = _fees(
        ruleset,
        dt.date(2026, 1, 8),
        dt.date(2026, 1, 20),
        passed=False,
        resets_purchased=0,
    )
    three = _fees(
        ruleset,
        dt.date(2026, 1, 8),
        dt.date(2026, 3, 9),
        passed=False,
        resets_purchased=0,
    )
    assert one.evaluation_usd == Decimal("0")
    assert one.monthly_usd == Decimal("49")
    assert one.total_usd == Decimal("49")
    assert three.evaluation_usd == Decimal("0")
    assert three.monthly_usd == Decimal("147")
    assert three.total_usd == Decimal("147")


def test_an_activation_fee_is_charged_on_a_pass_and_at_start_ignores_the_pass() -> None:
    """``at_pass`` pays only on a pass; a nonzero ``at_start`` activation pays either way.

    ``topstep-trading-combine-50k.v2`` charges its $149 activation fee at pass: one month with
    the $49 monthly fee is 49.00 without the pass and 49 + 149 = 198.00 with it. The MFFU files
    declare activation at_start with amount 0 (50 entries), so no MFFU result changes; a synthetic
    nonzero at_start activation proves the bucket is charged even when the attempt did not pass.
    """
    path = (
        Path(__file__).resolve().parents[2]
        / "rulesets"
        / "prop"
        / "topstep"
        / "topstep-trading-combine-50k.v2.yaml"
    )
    ruleset = load_ruleset(path)
    failed = _fees(
        ruleset,
        dt.date(2026, 1, 8),
        dt.date(2026, 1, 20),
        passed=False,
        resets_purchased=0,
    )
    passed = _fees(
        ruleset,
        dt.date(2026, 1, 8),
        dt.date(2026, 1, 20),
        passed=True,
        resets_purchased=0,
    )
    assert (failed.monthly_usd, failed.activation_usd, failed.total_usd) == (
        Decimal("49"),
        Decimal("0"),
        Decimal("49"),
    )
    assert (passed.monthly_usd, passed.activation_usd, passed.total_usd) == (
        Decimal("49"),
        Decimal("149"),
        Decimal("198"),
    )

    mffu = load_ruleset(
        Path(__file__).resolve().parents[2]
        / "rulesets"
        / "prop"
        / "mffu"
        / "mffu-builder-50k.v3.yaml"
    )
    for is_passed in (False, True):
        mffu_fee = _fees(
            mffu,
            dt.date(2026, 1, 8),
            dt.date(2026, 1, 20),
            passed=is_passed,
            resets_purchased=0,
        )
        assert mffu_fee.activation_usd == Decimal("0")

    synthetic = _ruleset(
        fees=[_fee_amount("activation", fee_kind="activation", amount="12", when="at_start")]
    )
    for is_passed in (False, True):
        activation = _fees(
            synthetic,
            dt.date(2024, 1, 1),
            dt.date(2024, 1, 31),
            passed=is_passed,
            resets_purchased=0,
        )
        assert activation.activation_usd == Decimal("12")
        assert activation.total_usd == Decimal("12")


def test_a_promotion_on_a_per_month_evaluation_fee_is_applied_every_month() -> None:
    """A promoted per_month evaluation fee is 3 x 80 = 240.00, not 300.00 or one-month-only.

    The fee is declared ``fee_kind: evaluation`` and ``when: per_month`` (the Topstep v2 shape)
    with a synthetic promotion replacing 100 with 80 for a new purchase. The simulated attempt
    spans January through March 2024 and must use the promoted value in every month AND in the
    fee breakdown (``_fees`` reads the promoted ruleset), proving the run applies it.
    """
    promotion = {
        "id": "eighty_per_month",
        "field": "amount_usd",
        "value": "80",
        "starts_on": "2024-01-01",
        "ends_on": "2024-12-31",
        "purchase_on_or_after": "2024-01-01",
        "requires": {"account_purchase": "new"},
        "source": _source().model_dump(mode="json"),
    }
    ruleset = _ruleset(
        fees=[
            _fee_amount(
                "evaluation_fee",
                fee_kind="evaluation",
                amount="100",
                when="per_month",
                promotions=[promotion],
            )
        ]
    )
    rows = _three_month_rows()
    base = _attempt(rows, ruleset, start=dt.date(2024, 1, 8), horizon=70)
    assert base.outcome == "censored"
    assert base.fees.evaluation_usd == Decimal("0")
    assert base.fees.monthly_usd == Decimal("300")
    assert base.fees.total_usd == Decimal("300")

    eligible = ParticipantProfile.from_mapping(
        {"account_purchase": "new", "purchase_date": "2024-01-08"}
    )
    promoted = _attempt(
        rows,
        ruleset,
        start=dt.date(2024, 1, 8),
        horizon=70,
        profile=eligible,
    )
    assert promoted.outcome == "censored"
    assert promoted.fees.evaluation_usd == Decimal("0")
    assert promoted.fees.monthly_usd == Decimal("240")
    assert promoted.fees.total_usd == Decimal("240")
    assert promoted.net_cash_usd == Decimal("-240")
    assert any("eighty_per_month" in entry for entry in promoted.promotions_applied)


def test_an_unhandled_fee_when_raises_instead_of_using_a_default_bucket() -> None:
    """A fee whose ``when`` is outside the four declared values is refused, never bucketed."""
    ruleset = _ruleset(fees=[_fee_amount()])
    fee = ruleset.phases[0].fees[0]
    bad_fee = fee.model_copy(update={"when": "at_maturity"})
    phase = ruleset.phases[0].model_copy(update={"fees": (bad_fee,)})
    bad_ruleset = ruleset.model_copy(update={"phases": (phase,)})
    with pytest.raises(ConfigurationError, match="at_maturity"):
        _fees(
            bad_ruleset,
            dt.date(2024, 1, 1),
            dt.date(2024, 3, 1),
            passed=False,
            resets_purchased=0,
        )


def test_fixed_fee_multiplier_scales_every_per_month_fee_in_the_attempt() -> None:
    """The C7c ``fixed_fee_multiplier`` axis multiplies the 3 x 100 per_month fee by 1.5.

    Baseline: 3 months x 100 = 300.00 in ``monthly_usd``; at multiplier 1.5 it is 450.00, not
    300.00 plus a separately scaled bucket, and the result records the multiplier it ran under.
    """
    ruleset = _ruleset(fees=[_fee_amount("evaluation_fee", fee_kind="evaluation", amount="100")])
    rows = _three_month_rows()
    base = _attempt(rows, ruleset, start=dt.date(2024, 1, 8), horizon=70)
    assert base.fees.monthly_usd == Decimal("300")
    assert base.fees.total_usd == Decimal("300")
    stressed = _attempt(
        rows,
        ruleset,
        start=dt.date(2024, 1, 8),
        horizon=70,
        fixed_fee_multiplier=Decimal("1.5"),
    )
    assert stressed.outcome == "censored"
    assert stressed.fixed_fee_multiplier == Decimal("1.5")
    assert stressed.fees.evaluation_usd == Decimal("0")
    assert stressed.fees.monthly_usd == Decimal("450")
    assert stressed.fees.total_usd == Decimal("450")
    assert stressed.net_cash_usd == Decimal("-450")


def _old_fee_total(ruleset: PropRuleset, start: dt.date, end: dt.date, *, passed: bool) -> Decimal:
    """The pre-ADR-0121 ``_fees`` total, kept here only to prove the size of the change."""
    months = max(1, (end.year - start.year) * 12 + (end.month - start.month) + 1)
    total = Decimal(0)
    for phase in ruleset.phases:
        for fee in phase.fees:
            if fee.fee_kind == "monthly":
                total += fee.amount_usd * months
            elif fee.fee_kind == "reset":
                total += Decimal(0)
            elif fee.fee_kind == "activation":
                if passed:
                    total += fee.amount_usd
            else:
                total += fee.amount_usd
    return total


def test_only_the_48_released_topstep_combine_files_change_fee_totals() -> None:
    """All 284 shipped files, every version, one and three started months, pass and fail.

    One started month: every total is unchanged. Three started months: exactly the 48 released
    Topstep Combine files (24 v1 + 24 v2) change, because they declare a per_month evaluation
    fee that was previously charged once; the six v3 files already declare ``fee_kind: monthly``
    and do not change. Nothing else in the repository's shipped rulesets moves.
    """
    root = Path(__file__).resolve().parents[2] / "rulesets" / "prop"
    files = sorted(
        path
        for path in root.glob("*/*.yaml")
        if not path.name.endswith(".verification.yaml") and "cost_assumptions" not in path.parts
    )
    assert len(files) == 284
    expected = {
        path.name
        for path in files
        if path.parent.name == "topstep"
        and path.name.startswith("topstep-trading-combine-")
        and path.name.endswith((".v1.yaml", ".v2.yaml"))
    }
    assert len(expected) == 48
    changed: set[str] = set()
    rows: list[tuple[Path, Decimal, Decimal]] = []
    one_start, one_end = dt.date(2026, 1, 8), dt.date(2026, 1, 20)
    three_start, three_end = dt.date(2026, 1, 8), dt.date(2026, 3, 9)
    for path in files:
        ruleset = load_ruleset(path)
        for passed in (False, True):
            old_one = _old_fee_total(ruleset, one_start, one_end, passed=passed)
            new_one = _fees(
                ruleset, one_start, one_end, passed=passed, resets_purchased=0
            ).total_usd
            assert old_one == new_one, path.name
            old_three = _old_fee_total(ruleset, three_start, three_end, passed=passed)
            new_three = _fees(
                ruleset, three_start, three_end, passed=passed, resets_purchased=0
            ).total_usd
            if old_three != new_three:
                changed.add(path.name)
                if passed is False:
                    rows.append((path, old_three, new_three))
                    assert new_three > old_three
    assert changed == expected
    assert {path.name for path, _, _ in rows} == expected
    assert len(rows) == 48

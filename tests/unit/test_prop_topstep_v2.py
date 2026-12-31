"""The 26 Topstep v2 rulesets (ADR-0119): the value changes the v2 pass makes.

These are data assertions on the shipped v2 files: the 24 Trading Combine funded Tier 1 micro
ladders, the evaluation flat caps, the strict flat-by wording, the new scaling/promotion quotes,
the 2 Labs files re-sourced from the help article (EOD $119, Static $149), the Labs Tier 1 lower
candidate assumptions, the daily-payout intraday-request not_modeled entry and the availability
gap. The v1 files stay untouched and are checked by the INDEX lock test.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from crucible.prop.rules_schema import ScalingStep
from crucible.prop.ruleset import PropRuleset, load_ruleset
from crucible.prop.scenarios import scenarios
from tests.prop_verified import CONFIRMED_BY

ROOT = Path(__file__).resolve().parents[2] / "rulesets" / "prop" / "topstep"
COMBINE = sorted(ROOT.glob("topstep-trading-combine-*.v2.yaml"))
LABS = sorted(ROOT.glob("topstep-labs-*.v2.yaml"))

LADDERS = {
    "50000": [("0.1", None), ("0.1", "1500"), ("0.3", "2000")],
    "100000": [("0.1", None), ("0.2", "1500"), ("0.3", "2000"), ("0.6", "3000")],
    "150000": [("0.1", None), ("0.2", "1500"), ("0.3", "2000"), ("0.6", "3000"), ("0.9", "4500")],
}
EVAL_CAPS = {"50000": "0.3", "100000": "0.6", "150000": "0.9"}


def _rule(ruleset: PropRuleset, phase_id: str, rule_id: str):
    phase = ruleset.phase(phase_id)
    for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
        if rule.rule_id == rule_id:
            return rule
    raise AssertionError(f"{ruleset.ruleset_id}: no rule {phase_id}.{rule_id}")


def test_the_24_combine_v2_files_exist_at_version_2_and_only_confirmed_ones_are_verified() -> None:
    assert len(COMBINE) == 24
    assert len(LABS) == 2
    for path in COMBINE + LABS:
        ruleset = load_ruleset(path)
        assert ruleset.version == 2
        assert ruleset.verified is ((ruleset.ruleset_id, 2) in CONFIRMED_BY), path.name
        assert ruleset.as_of.isoformat() == "2026-12-30"
        # the v1 file is still present and is never superseded by an edit
        assert (ROOT / f"{ruleset.ruleset_id}.v1.yaml").is_file()


@pytest.mark.parametrize("path", COMBINE, ids=lambda path: path.stem)
def test_the_combine_funded_news_cap_is_the_balance_ladder_and_evaluation_stays_flat(
    path: Path,
) -> None:
    ruleset = load_ruleset(path)
    size = str(int(ruleset.account_size_usd))
    evaluation = _rule(ruleset, "evaluation", "tier1_news_micro_contract_caps")
    assert evaluation.effect == "contract_cap"
    assert evaluation.cap_contracts == Decimal(EVAL_CAPS[size])
    assert evaluation.cap_ladder is None
    funded = _rule(ruleset, "funded", "tier1_news_micro_contract_caps")
    assert funded.effect == "contract_cap"
    assert funded.cap_contracts is None
    assert funded.comparison == ">"
    assert funded.cap_ladder == tuple(
        ScalingStep(
            **({"min_balance_usd": Decimal(threshold)} if threshold else {}),
            max_contracts=Decimal(cap),
        )
        for cap, threshold in LADDERS[size]
    )
    assert {a.name for a in funded.all_assumptions()} == {
        "tier1_news_cap_boundary_belongs_to_the_lower_rung",
        "tier1_news_cap_negative_balance_uses_the_floor_rung",
    }
    assert "Express Funded Accounts" in (funded.source.section or "")


def test_the_flat_by_quote_is_before_and_the_scaling_image_is_dated_20261230() -> None:
    for path in COMBINE:
        ruleset = load_ruleset(path)
        for phase in ruleset.phases:
            for rule in phase.rules:
                if rule.kind == "flat_by":
                    assert "before 3:10 PM CT" in rule.source.quote
                    assert rule.time is not None
                    assert rule.time.isoformat() == "15:10:00"
                    assert "NOT compliant" in (rule.description or "")
                if rule.kind == "scaling_plan":
                    assert rule.source.image_path == (
                        "topstep/20261230_hc_scaling-plan-xfa-charts.png"
                    )
                    assert "feature of the Express Funded Account" in (rule.description or "")
                    assert next(iter(rule.supporting_sources)).quote.startswith(
                        "Your XFA (or Pro Account) starts at a $0 balance"
                    )


def test_the_12_dll_files_quote_the_new_limited_time_offer() -> None:
    dll_files = [path for path in COMBINE if "-daily-loss-limit." in path.name]
    assert len(dll_files) == 12
    for path in dll_files:
        ruleset = load_ruleset(path)
        rules = [rule for phase in ruleset.phases for rule in phase.rules if rule.kind == "payout"]
        assert rules, path
        for rule in rules:
            promotions = [
                promotion
                for promotion in rule.promotions
                if promotion.id == "dll_doubled_payout_cap"
            ]
            assert len(promotions) == 1
            promotion = promotions[0]
            assert promotion.multiplier == Decimal("2")
            assert promotion.ends_on == "unknown"
            assert promotion.source is not None
            assert promotion.source.quote.startswith("Limited Time Offering:")
            assert "Available starting at 3:30 PM CT on Tuesday, June 2nd, 2026." in (
                promotion.source.quote
            )


@pytest.mark.parametrize("path", LABS, ids=lambda path: path.stem)
def test_the_labs_files_source_the_help_article_and_declare_their_assumptions(
    path: Path,
) -> None:
    ruleset = load_ruleset(path)
    static = "-static" in path.stem
    fee = _rule(ruleset, "evaluation", "labs_one_time_fee")
    assert fee.amount_usd == (Decimal("149") if static else Decimal("119"))
    evaluation_cap = _rule(ruleset, "evaluation", "tier1_news_micro_contract_caps")
    assert evaluation_cap.effect == "contract_cap"
    assert evaluation_cap.cap_contracts == Decimal("0.2")  # lower of 3 and 2 micros
    assert evaluation_cap.evidence == "assumption"
    assert evaluation_cap.assumption is not None
    assert evaluation_cap.assumption.name == "labs_tier1_cap_lower_combine_candidate"
    funded_cap = _rule(ruleset, "funded", "tier1_news_micro_contract_caps")
    assert funded_cap.cap_contracts is None
    assert funded_cap.cap_ladder == (
        ScalingStep(max_contracts=Decimal("0.1")),
        ScalingStep(min_balance_usd=Decimal("1500"), max_contracts=Decimal("0.1")),
        ScalingStep(min_balance_usd=Decimal("2000"), max_contracts=Decimal("0.2")),
    )
    assert funded_cap.assumption is not None
    assert funded_cap.assumption.name == "labs_tier1_cap_funded_ladder_lower_candidate"

    payout = _rule(ruleset, "funded", "payout_daily")
    assert payout.min_profitable_days == 1
    assert payout.min_day_profit_usd == Decimal("0.01")
    assert "request_timing" not in payout.model_dump()
    raw = path.read_text(encoding="utf-8")
    assert "request_timing" not in raw
    assert "labs_daily_payout_timing" not in raw
    assert "request_timing" not in type(payout).model_fields
    conflicts = {conflict.conflict_id: conflict for conflict in ruleset.conflicts}
    assert set(conflicts) == {"labs_daily_payout_minimum"}
    assert conflicts["labs_daily_payout_minimum"].selected_value == "250"
    scenario_ids = [item.scenario_id for item in scenarios(ruleset)]
    assert scenario_ids == ["primary", "labs_daily_payout_minimum#0"]

    intraday = [
        entry for entry in ruleset.not_modeled if entry.rule == "labs_daily_payout_intraday_request"
    ]
    assert len(intraday) == 1
    timing_entry = intraday[0]
    assert timing_entry.materiality == "material"
    assert "Request a Payout intraday" in timing_entry.description
    assert "4:00 PM CT is when your profits for the day are locked in" in (timing_entry.description)
    assert "17:00 CT" in timing_entry.description
    assert "unknown" in timing_entry.description
    assert "Request a Payout intraday" in timing_entry.source.quote
    support = [
        source
        for source in payout.supporting_sources
        if "4:00 PM CT is when your profits for the day are locked in" in source.quote
    ]
    assert len(support) == 1
    assert support[0].snapshot_sha256 == timing_entry.source.snapshot_sha256

    availability = [
        entry for entry in ruleset.not_modeled if entry.rule == "labs_drop_availability"
    ]
    assert len(availability) == 1
    assert availability[0].materiality == "immaterial"
    assert "unknown" in availability[0].description

    # no model rule cites the removed drop page; only the immaterial availability note cites
    # the saved Labs page (which still exists today, without this drop)
    for phase in ruleset.phases:
        for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
            for source in (rule.source, *rule.supporting_sources):
                assert "www.topstep.com/labs" not in (source.url or "")

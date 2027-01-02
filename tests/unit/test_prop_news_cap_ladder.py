"""The balance-dependent news contract cap (ADR-0119): schema, ladder reading and review text.

The ladder is the ``Express Funded Accounts`` Tier 1 table (Minis/Micros column): the micro cap
rises with the account's closing balance and holds for the whole next rule-day, exactly like the
balance-keyed ``scaling_plan``: the first rung is the floor (an XFA starts at $0), thresholds
ascend, and ``comparison: '>'`` keeps an exact boundary in the LOWER rung (the conservative
reading). Every expected value is written out as arithmetic in the test.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from crucible.cli.main import main
from crucible.execution.interfaces import AccountMarks
from crucible.prop import rules as rl
from crucible.prop.confirm import review_lines
from crucible.prop.rules_schema import NewsRestrictionRule, ScalingStep
from crucible.prop.ruleset import (
    RULE_SCHEMA_VERSION,
    Attribution,
    PropRuleset,
    load_ruleset,
)
from crucible.prop.validate import ruleset_document, ruleset_json_schema

TICK = 12_500_000  # $12.50 per tick in micro-dollars
SOURCE = Attribution(
    url="https://example.invalid/synthetic-rules",
    quote="Synthetic rule value invented for a test, not a real firm's rule",
    snapshot_sha256="0" * 64,
    retrieved_at=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
    synthetic=True,
)
COMPONENTS = {
    name: {"status": "included", "evidence": "official_quote", "text": "SYNTHETIC TEST VALUE"}
    for name in ("exchange", "clearing", "nfa", "other")
}

# The $100K XFA ladder as the page table states it (micro weights: 1 = 0.1, 2 = 0.2, 3 = 0.3,
# 6 = 0.6). Below $1,500 -> 1 micro, $1,500-$2,000 -> 2, $2,000-$3,000 -> 3, above $3,000 -> 6.
STEPS_100K = (
    ScalingStep(max_contracts=Decimal("0.1")),
    ScalingStep(min_balance_usd=Decimal("1500"), max_contracts=Decimal("0.2")),
    ScalingStep(min_balance_usd=Decimal("2000"), max_contracts=Decimal("0.3")),
    ScalingStep(min_balance_usd=Decimal("3000"), max_contracts=Decimal("0.6")),
)


def news_rule(
    *,
    comparison: str = ">",
    steps: tuple[ScalingStep, ...] | None = STEPS_100K,
    cap_contracts: str | None = None,
    effect: str = "contract_cap",
) -> NewsRestrictionRule:
    raw: dict[str, object] = {
        "rule_id": "tier1_news_micro_contract_caps",
        "event_types": ["CPI"],
        "instruments": ["MES"],
        "pre_minutes": 5,
        "post_minutes": 5,
        "scope": "new_entries",
        "flatten": "none",
        "effect": effect,
        "comparison": comparison,
        "action": "block_entries",
        "source": SOURCE,
        "evidence": "official_quote",
    }
    if cap_contracts is not None:
        raw["cap_contracts"] = cap_contracts
    if steps is not None:
        raw["cap_ladder"] = steps
    return NewsRestrictionRule.model_validate(raw)


def synthetic_ruleset(rule: NewsRestrictionRule) -> PropRuleset:
    source = SOURCE.model_dump(mode="json")
    return PropRuleset.model_validate(
        {
            "schema_version": RULE_SCHEMA_VERSION,
            "ruleset_id": "synthetic-news-ladder",
            "version": 1,
            "firm": "SyntheticFirm A",
            "program": "Synthetic Evaluation",
            "account_size_usd": "100000",
            "as_of": "2024-01-01",
            "effective_from": "2024-01-01",
            "instruments": [{"root": "MES", "contract_weight": "0.1"}],
            "reset": {"time": "17:00:00", "tz": "America/Chicago"},
            "commissions": {
                "status": "known",
                "components": COMPONENTS,
                "per_side_usd": {"MES": "0.61"},
                "platform": None,
                "source": source,
            },
            "conflicts": [],
            "phases": [
                {
                    "phase_id": "funded",
                    "kind": "funded",
                    "starting_balance_usd": "0",
                    "rules": [rule.model_dump(mode="python") | {"source": SOURCE}],
                    "pass_conditions": [],
                    "fees": [],
                }
            ],
        }
    )


def marks(balance: str) -> AccountMarks:
    """A flat book whose end-of-day close marks the balance (equity == balance when flat)."""
    return AccountMarks(
        bar=0,
        open_time_ns=0,
        close_time_ns=0,
        open_ticks=0,
        high_ticks=0,
        low_ticks=0,
        close_ticks=0,
        position=0,
        balance_micro=rl.micro(Decimal(balance)),
        cost_basis_ticks=0,
        tick_micro=TICK,
    )


def news_evaluator(rule: NewsRestrictionRule | None = None) -> rl.News:
    built = rl.build(rule or news_rule(), rl.micro(Decimal("0")), Decimal("0.1"))
    assert isinstance(built, rl.News)
    built.cap_active = True
    return built


# ------------------------------------------------------------------------- schema shape


def test_contract_cap_needs_exactly_one_of_cap_contracts_or_cap_ladder() -> None:
    """Both, neither, and a ladder with effect block are all refused by name."""
    with pytest.raises(ValidationError, match="EXACTLY ONE"):
        news_rule(steps=STEPS_100K, cap_contracts="0.3")
    with pytest.raises(ValidationError, match="EXACTLY ONE"):
        news_rule(steps=None, cap_contracts=None)
    with pytest.raises(ValidationError, match="effect block takes no"):
        news_rule(steps=STEPS_100K, effect="block")
    # the historical flat form still validates unchanged
    flat = news_rule(steps=None, cap_contracts="0.3", comparison=">=")
    assert flat.cap_contracts == Decimal("0.3")
    assert flat.cap_ladder is None


def test_a_cap_ladder_refuses_a_profit_key_a_bad_boundary_or_a_missing_floor() -> None:
    """Refuse, do not warn: the ladder is read against the closing BALANCE alone."""
    with pytest.raises(ValidationError, match="read against the BALANCE"):
        news_rule(
            steps=(ScalingStep(min_profit_usd=Decimal("1000"), max_contracts=Decimal("0.2")),)
        )
    with pytest.raises(ValidationError, match="cannot read a balance ladder"):
        news_rule(comparison="<=")
    with pytest.raises(ValidationError, match="FLOOR rung"):
        news_rule(
            steps=(
                ScalingStep(min_balance_usd=Decimal("500"), max_contracts=Decimal("0.1")),
                ScalingStep(max_contracts=Decimal("0.2")),
                ScalingStep(min_balance_usd=Decimal("2000"), max_contracts=Decimal("0.3")),
            )
        )
    with pytest.raises(ValidationError, match="sorted"):
        news_rule(
            steps=(
                ScalingStep(max_contracts=Decimal("0.1")),
                ScalingStep(min_balance_usd=Decimal("2000"), max_contracts=Decimal("0.3")),
                ScalingStep(min_balance_usd=Decimal("1500"), max_contracts=Decimal("0.2")),
            )
        )


def test_the_schema_document_and_validate_report_show_the_ladder(tmp_path: Path) -> None:
    """``crucible schema`` and ``crucible prop validate`` expose the ladder, not just an id."""
    schema = ruleset_json_schema()
    news = schema["$defs"]["NewsRestrictionRule"]["properties"]
    assert "cap_ladder" in news
    assert "cap_contracts" in news
    ruleset = synthetic_ruleset(news_rule())
    document = ruleset_document(ruleset)
    row = next(entry for entry in document["rules"] if entry["rule_id"] == news_rule().rule_id)
    ladder = row["fields"]["cap_ladder"]
    assert [step["max_contracts"] for step in ladder] == ["0.1", "0.2", "0.3", "0.6"]
    assert ladder[0]["min_balance_usd"] is None
    assert ladder[1]["min_balance_usd"] == "1500"

    path = tmp_path / "ruleset.yaml"
    path.write_text(
        yaml.safe_dump(ruleset.model_dump(mode="json"), sort_keys=False), encoding="utf-8"
    )
    assert main(["prop", "validate", str(path), "--json"]) == 0
    # the CLI's own readable report prints the ladder line
    assert main(["prop", "validate", str(path)]) == 0


# ------------------------------------------------------------------ the ladder reading is exact


def test_the_first_day_reads_the_starting_balance_and_uses_the_floor_rung() -> None:
    """An XFA starts at $0; below $1,500 the $100K tier is 1 micro = 0.1 weight."""
    plan = news_evaluator()
    assert plan.contract_limit() == Decimal("0.1")


def test_every_rung_and_both_sides_of_each_boundary_are_hand_computed() -> None:
    """Exact boundary takes the LOWER rung (comparison '>'), one cent above takes the next rung."""
    cases = [
        ("0.00", "0.1"),
        ("1499.99", "0.1"),
        ("1500.00", "0.1"),  # exactly $1,500 stays below the $1,500-$2,000 rung
        ("1500.01", "0.2"),
        ("1999.99", "0.2"),
        ("2000.00", "0.2"),  # exactly $2,000 stays in the $1,500-$2,000 rung
        ("2000.01", "0.3"),
        ("2999.99", "0.3"),
        ("3000.00", "0.3"),  # exactly $3,000 stays in the $2,000-$3,000 rung
        ("3000.01", "0.6"),
        ("4500.00", "0.6"),
    ]
    for balance, expected in cases:
        plan = news_evaluator()
        plan.close_of_day(marks(balance))
        plan.new_day(1, marks(balance))
        assert plan.contract_limit() == Decimal(expected), balance


def test_the_50k_and_150k_ladders_use_their_own_rungs_and_boundaries() -> None:
    steps_50k = (
        ScalingStep(max_contracts=Decimal("0.1")),
        ScalingStep(min_balance_usd=Decimal("1500"), max_contracts=Decimal("0.1")),
        ScalingStep(min_balance_usd=Decimal("2000"), max_contracts=Decimal("0.3")),
    )
    plan = news_evaluator(news_rule(steps=steps_50k))
    assert plan.contract_limit() == Decimal("0.1")
    plan.close_of_day(marks("2000.00"))
    plan.new_day(1, marks("2000.00"))
    assert plan.contract_limit() == Decimal("0.1")  # exact boundary stays below "Above $2,000"
    plan.close_of_day(marks("2000.01"))
    plan.new_day(2, marks("2000.01"))
    assert plan.contract_limit() == Decimal("0.3")

    steps_150k = (
        ScalingStep(max_contracts=Decimal("0.1")),
        ScalingStep(min_balance_usd=Decimal("1500"), max_contracts=Decimal("0.2")),
        ScalingStep(min_balance_usd=Decimal("2000"), max_contracts=Decimal("0.3")),
        ScalingStep(min_balance_usd=Decimal("3000"), max_contracts=Decimal("0.6")),
        ScalingStep(min_balance_usd=Decimal("4500"), max_contracts=Decimal("0.9")),
    )
    plan = news_evaluator(news_rule(steps=steps_150k))
    for balance, expected in (
        ("4499.99", "0.6"),
        ("4500.00", "0.6"),
        ("4500.01", "0.9"),
    ):
        plan = news_evaluator(news_rule(steps=steps_150k))
        plan.close_of_day(marks(balance))
        plan.new_day(1, marks(balance))
        assert plan.contract_limit() == Decimal(expected), balance


def test_the_same_ladder_read_inclusively_puts_the_boundary_in_the_upper_rung() -> None:
    plan = news_evaluator(news_rule(comparison=">="))
    plan.close_of_day(marks("1500.00"))
    plan.new_day(1, marks("1500.00"))
    assert plan.contract_limit() == Decimal("0.2")


def test_a_negative_balance_keeps_the_floor_rung() -> None:
    plan = news_evaluator()
    plan.close_of_day(marks("-250.00"))
    plan.new_day(1, marks("-250.00"))
    assert plan.contract_limit() == Decimal("0.1")


def test_the_cap_holds_for_the_whole_rule_day_and_never_rises_inside_one() -> None:
    """A close at $1,800 sets day 2 to 2 micros; the close at $2,400 sets day 3 to 3 micros."""
    plan = news_evaluator()
    plan.close_of_day(marks("1800.00"))
    plan.new_day(1, marks("1800.00"))
    assert plan.contract_limit() == Decimal("0.2")
    # the account trades up inside day 2: the close is known now, but the limit does not move
    plan.close_of_day(marks("2400.00"))
    assert plan.contract_limit() == Decimal("0.2")
    plan.new_day(2, marks("2400.00"))
    assert plan.contract_limit() == Decimal("0.3")


def test_the_cap_ladder_is_absent_from_the_content_hash_when_it_is_not_declared(
    tmp_path: Path,
) -> None:
    """Absent ``cap_ladder`` must not enter the canonical content: all 201 v1 hashes stand."""
    root = Path(__file__).resolve().parents[2]
    index = json.loads((root / "rulesets" / "prop" / "INDEX.json").read_text(encoding="utf-8"))
    checked = 0
    old_v1 = 0
    for entry in index["entries"]:
        if entry.get("kind") == "cost_assumption":
            continue
        path = root / str(entry["path"])
        ruleset = load_ruleset(path)
        assert ruleset.ruleset_sha256 == entry["ruleset_sha256"], entry["path"]
        checked += 1
        old_v1 += int(str(entry["path"]).endswith(".v1.yaml"))
    assert checked == 374
    assert old_v1 == 201
    # the new field only enters the bytes when it is declared
    flat = synthetic_ruleset(news_rule(steps=None, cap_contracts="0.3", comparison=">="))
    with_ladder = synthetic_ruleset(news_rule(steps=STEPS_100K))
    assert flat.ruleset_sha256 != with_ladder.ruleset_sha256
    raw = flat.model_dump(mode="json")
    first_rule = raw["phases"][0]["rules"][0]
    assert "cap_ladder" not in first_rule
    # writing and reloading the flat form keeps the same hash
    path = tmp_path / "flat.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    assert load_ruleset(path).ruleset_sha256 == flat.ruleset_sha256


# ------------------------------------------------------------- confirm review and mutations


def test_the_confirm_review_shows_every_rung_and_changes_on_any_rung_mutation() -> None:
    """The batch review renders the ladder fields and mutating ONE rung changes its text."""
    base = synthetic_ruleset(news_rule())
    text = "\n".join(review_lines([base]))
    assert "cap_ladder.0.max_contracts" in text
    assert "cap_ladder.1.min_balance_usd" in text
    assert "1500" in text
    assert "2000" in text
    assert "3000" in text
    raw = base.model_dump(mode="json")
    ladder = raw["phases"][0]["rules"][0]["cap_ladder"]
    for index, step in enumerate(ladder):
        if step["min_balance_usd"] is not None:
            mutated = base.model_dump(mode="json")
            mutated["phases"][0]["rules"][0]["cap_ladder"][index]["min_balance_usd"] = str(
                int(step["min_balance_usd"]) + 100
            )
            assert "\n".join(review_lines([PropRuleset.model_validate(mutated)])) != text, (
                f"rung {index} threshold mutation did not change the review"
            )
        mutated = base.model_dump(mode="json")
        mutated["phases"][0]["rules"][0]["cap_ladder"][index]["max_contracts"] = "9"
        assert "\n".join(review_lines([PropRuleset.model_validate(mutated)])) != text, (
            f"rung {index} cap mutation did not change the review"
        )

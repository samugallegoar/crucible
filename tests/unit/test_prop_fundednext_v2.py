"""The 12 FundedNext Futures v2 rulesets (2026-12-31, follows ADR-0119).

Values are typed from today's public pages (snapshots 20261231_*.html): the four removed Rapid
Pro / Rapid Daily help articles (17229677, 17229713, 17229762, 17229779) are 404 and every
attribution is re-sourced to the two replacement articles (18568699 Rapid Pro, 18568768 Rapid
Daily); the account-prices article now lists the same base prices as the plan pages, so the
Rapid Pro / Rapid Daily 25K and 100K base moves to $125.99 / $483.99 and Direct to $249.99 /
$516.99 / $666.99 with first-purchase promotions $129.99 / $269.99 / $349.99; the temporary
inactivity pause (22 December 2026 to 4 January 2027) is recorded as an immaterial not_modeled
entry and the normal rule stays; the Direct page's one-trade-per-Monday-Friday-week sentence is
recorded as a material not_modeled entry beside the 7-calendar-day inactivity rule from the
inactivity article. Every other value agrees with today's pages. 9 of the 12 v2 files
were confirmed on 2026-12-31 (not the 3 Rapid Daily ones, ADR-0107 section 2); the 3 Flex v1
files are untouched and verified.

Engine runs below are hand-computed on the funded phase:
- Direct 50K: five days of +$580 give $2,900 cycle profit and Best Day $580 / $2,900 = exactly
  20%, buffer $2,100 so withdrawable $800 = the $800 minimum, capped at $1,200 -> $800 gross,
  $720 net at 90/10. Four days of +$600 and one of +$500 give the same $2,900 profit but a
  $600 best day = 20.69% > 20% -> blocked.
- Rapid Pro 25K: three days of +$200 give $600 profit and Best Day $200 / $600 = 33.3% <= 40%,
  at least $500 cycle profit and 3 trading days -> $600 gross (the 1-to-3 cap), $540 net at
  90/10. Two days of +$300 are short of the 3-day cadence -> blocked.
- Rapid Daily 25K: +$500, +$500, +$500 reaches $26,500; the $26,100 buffer (starting balance +
  MLL $1,000 + $100) leaves $400 withdrawable -> $400 gross, $360 net at 90/10; the $26,000
  close after day 2 is below/at the buffer and pays nothing.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from io import StringIO
from pathlib import Path

import numpy as np
import pytest

from crucible.data.exchange_fees import ParticipantProfile
from crucible.execution.interfaces import AccountMarks
from crucible.prop.attempt import _fees
from crucible.prop.confirm import confirm_batch, prepare_batch
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.promotions import resolve_promotions
from crucible.prop.ruleset import PropRuleset, load_ruleset
from tests.prop_verified import CONFIRMED_BY

ROOT = Path(__file__).resolve().parents[2]
FN = ROOT / "rulesets" / "prop" / "fundednext"
FILES = sorted(FN.glob("*.v2.yaml"))
ID = {path.name[: -len(".v2.yaml")] for path in FILES}

TODAY = {
    "52114e57aa683b5e20465dda15f054b21aee57f2c93ecd3e5044ab5bb04c4754": "2026-12-31T06:04:44Z",
    "a25840ee6e83812a0149d64579a28edcf0d480b6ae55e846d9ae628f01a431e4": "2026-12-31T06:04:48Z",
    "f45e7d230eb959b3aa13aab9dcc108072af8ab5ee661d101ab44c6468d29e315": "2026-12-31T06:04:50Z",
    "cc25b0a7371d416d1e46149142b6876a61354783bdf7b6a5b18aa0acaf913b2b": "2026-12-31T06:04:55Z",
    "9b660a6f1f10c4807b22f8506b6aed48825456538c9c65de7412590ed2f7e36e": "2026-12-31T06:04:58Z",
    "5053a3fd8a8fbf6e6b12b6ba9a9f6e647070b8fd2cf7d3c13c773d298c5843b1": "2026-12-31T06:05:00Z",
    "3bea7ebc477bbce5d73cc6e7f7088f1dcc14e5559cb34983155e4557ef974198": "2026-12-31T06:05:03Z",
    "de3d1aae6c7378ab725facf17b7ec85ce97e84ed062a741c81bdeaa5dd4344b4": "2026-12-31T06:05:06Z",
    "c29265810c619df88d85232a61cf6ff8cc2fd9461061011568d7d471b25eb752": "2026-12-31T06:05:08Z",
    "2e3c31cffe5b52e16ac4305763f43708b06155034bd6ca5014de30d2a52bf22b": "2026-12-31T06:05:15Z",
    "0059b13e8b2c584238a1e84bb3aa6a03033b88e535efe68e2ea7928449a696d8": "2026-12-31T06:05:18Z",
}
OLD_ARTICLES = ("17229677", "17229713", "17229762", "17229779")

EXPECTED = {
    "fundednext-futures-direct-50k": {
        "plan": "direct",
        "addon": False,
        "size": "50000",
        "target": None,
        "mll": "2000",
        "dll": "1000",
        "contracts": "3",
        "consistency": "0.20",
        "buffer": "2100",
        "min_usd": "800",
        "max_usd": "1200",
        "max_usd_by_payout": None,
        "split": "0.90",
        "min_profit": "0",
        "max_payouts": 5,
        "min_days_since_last": 0,
        "inactivity": 7,
        "fee": "249.99",
        "first": "129.99",
        "reset": None,
    },
    "fundednext-futures-direct-100k": {
        "plan": "direct",
        "addon": False,
        "size": "100000",
        "target": None,
        "mll": "3500",
        "dll": "2000",
        "contracts": "6",
        "consistency": "0.20",
        "buffer": "3600",
        "min_usd": "1500",
        "max_usd": "2000",
        "max_usd_by_payout": None,
        "split": "0.90",
        "min_profit": "0",
        "max_payouts": 5,
        "min_days_since_last": 0,
        "inactivity": 7,
        "fee": "516.99",
        "first": "269.99",
        "reset": None,
    },
    "fundednext-futures-direct-150k": {
        "plan": "direct",
        "addon": False,
        "size": "150000",
        "target": None,
        "mll": "5000",
        "dll": "3000",
        "contracts": "8",
        "consistency": "0.20",
        "buffer": "5100",
        "min_usd": "2000",
        "max_usd": "2500",
        "max_usd_by_payout": None,
        "split": "0.90",
        "min_profit": "0",
        "max_payouts": 5,
        "min_days_since_last": 0,
        "inactivity": 7,
        "fee": "666.99",
        "first": "349.99",
        "reset": None,
    },
    "fundednext-futures-rapidpro-25k": {
        "plan": "rapidpro",
        "addon": False,
        "size": "25000",
        "target": "1500",
        "mll": "1000",
        "dll": None,
        "contracts": "2",
        "consistency": "0.4",
        "buffer": "0",
        "min_usd": "250",
        "max_usd": "600",
        "max_usd_by_payout": ("600", "600", "600", "850", "850"),
        "split": "0.90",
        "min_profit": "500",
        "max_payouts": 5,
        "min_days_since_last": 3,
        "inactivity": 30,
        "fee": "125.99",
        "first": "64.99",
        "reset": "72.99",
    },
    "fundednext-futures-rapidpro-50k": {
        "plan": "rapidpro",
        "addon": False,
        "size": "50000",
        "target": "3000",
        "mll": "2000",
        "dll": None,
        "contracts": "4",
        "consistency": "0.4",
        "buffer": "0",
        "min_usd": "250",
        "max_usd": "1000",
        "max_usd_by_payout": ("1000", "1000", "1000", "1250", "1250"),
        "split": "0.90",
        "min_profit": "500",
        "max_payouts": 5,
        "min_days_since_last": 3,
        "inactivity": 30,
        "fee": "299.99",
        "first": "149.99",
        "reset": "172.99",
    },
    "fundednext-futures-rapidpro-100k": {
        "plan": "rapidpro",
        "addon": False,
        "size": "100000",
        "target": "5000",
        "mll": "2500",
        "dll": None,
        "contracts": "6",
        "consistency": "0.4",
        "buffer": "0",
        "min_usd": "250",
        "max_usd": "2000",
        "max_usd_by_payout": ("2000", "2000", "2000", "2500", "2500"),
        "split": "0.90",
        "min_profit": "500",
        "max_payouts": 5,
        "min_days_since_last": 3,
        "inactivity": 30,
        "fee": "483.99",
        "first": "249.99",
        "reset": "287.99",
    },
    "fundednext-futures-rapidpro-25k-dlladdon": {
        "plan": "rapidpro",
        "addon": True,
        "size": "25000",
        "target": "1500",
        "mll": "1000",
        "dll": "500",
        "contracts": "2",
        "consistency": "0.4",
        "buffer": "0",
        "min_usd": "250",
        "max_usd": "600",
        "max_usd_by_payout": ("600", "600", "600", "850", "850"),
        "split": "0.90",
        "min_profit": "500",
        "max_payouts": 5,
        "min_days_since_last": 3,
        "inactivity": 30,
        "fee": "105.99",
        "first": "44.99",
        "reset": "52.99",
    },
    "fundednext-futures-rapidpro-50k-dlladdon": {
        "plan": "rapidpro",
        "addon": True,
        "size": "50000",
        "target": "3000",
        "mll": "2000",
        "dll": "1000",
        "contracts": "4",
        "consistency": "0.4",
        "buffer": "0",
        "min_usd": "250",
        "max_usd": "1000",
        "max_usd_by_payout": ("1000", "1000", "1000", "1250", "1250"),
        "split": "0.90",
        "min_profit": "500",
        "max_payouts": 5,
        "min_days_since_last": 3,
        "inactivity": 30,
        "fee": "259.99",
        "first": "109.99",
        "reset": "132.99",
    },
    "fundednext-futures-rapidpro-100k-dlladdon": {
        "plan": "rapidpro",
        "addon": True,
        "size": "100000",
        "target": "5000",
        "mll": "2500",
        "dll": "1250",
        "contracts": "6",
        "consistency": "0.4",
        "buffer": "0",
        "min_usd": "250",
        "max_usd": "2000",
        "max_usd_by_payout": ("2000", "2000", "2000", "2500", "2500"),
        "split": "0.90",
        "min_profit": "500",
        "max_payouts": 5,
        "min_days_since_last": 3,
        "inactivity": 30,
        "fee": "433.99",
        "first": "199.99",
        "reset": "237.99",
    },
    "fundednext-futures-rapiddaily-25k": {
        "plan": "rapiddaily",
        "addon": False,
        "size": "25000",
        "target": "1500",
        "mll": "1000",
        "dll": "500",
        "contracts": "2",
        "consistency": None,
        "buffer": "1100",
        "min_usd": "250",
        "max_usd": "600",
        "max_usd_by_payout": ("600", "600", "600", "850", "850"),
        "split": "0.90",
        "min_profit": "500",
        "max_payouts": 5,
        "min_days_since_last": 0,
        "inactivity": 30,
        "fee": "125.99",
        "first": "64.99",
        "reset": "72.99",
    },
    "fundednext-futures-rapiddaily-50k": {
        "plan": "rapiddaily",
        "addon": False,
        "size": "50000",
        "target": "3000",
        "mll": "2000",
        "dll": "1000",
        "contracts": "4",
        "consistency": None,
        "buffer": "2100",
        "min_usd": "250",
        "max_usd": "1000",
        "max_usd_by_payout": ("1000", "1000", "1000", "1250", "1250"),
        "split": "0.90",
        "min_profit": "500",
        "max_payouts": 5,
        "min_days_since_last": 0,
        "inactivity": 30,
        "fee": "299.99",
        "first": "149.99",
        "reset": "177.99",
    },
    "fundednext-futures-rapiddaily-100k": {
        "plan": "rapiddaily",
        "addon": False,
        "size": "100000",
        "target": "5000",
        "mll": "2500",
        "dll": "1250",
        "contracts": "6",
        "consistency": None,
        "buffer": "2600",
        "min_usd": "250",
        "max_usd": "2000",
        "max_usd_by_payout": ("2000", "2000", "2000", "2500", "2500"),
        "split": "0.90",
        "min_profit": "500",
        "max_payouts": 5,
        "min_days_since_last": 0,
        "inactivity": 30,
        "fee": "483.99",
        "first": "249.99",
        "reset": "287.99",
    },
}

assert set(EXPECTED) == ID


def _rule(ruleset: PropRuleset, rule_id: str, phase_id: str | None = None):
    phases = [ruleset.phase(phase_id)] if phase_id is not None else list(ruleset.phases)
    for phase in phases:
        for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
            if rule.rule_id == rule_id:
                return rule
    raise AssertionError(f"{ruleset.ruleset_id}: no rule {phase_id}.{rule_id}")


def _sources(ruleset: PropRuleset):
    found = [ruleset.commissions.source]
    for phase in ruleset.phases:
        for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
            found.append(rule.source)
            found.extend(rule.supporting_sources)
            found.extend(p.source for p in rule.promotions if p.source is not None)
    for conflict in ruleset.conflicts:
        found.append(conflict.selected_source)
        found.extend(alt.source for alt in conflict.alternatives)
    found.extend(entry.source for entry in ruleset.not_modeled)
    return found


def test_the_twelve_v2_files_exist_at_version_2_and_flex_stays_v1() -> None:
    assert len(FILES) == 12
    for path in FILES:
        ruleset = load_ruleset(path)
        assert ruleset.version == 2
        assert ruleset.verified is ((ruleset.ruleset_id, 2) in CONFIRMED_BY), path.name
        assert ruleset.as_of == dt.date(2026, 12, 31), path.name
        assert ruleset.effective_from == dt.date(2026, 12, 31), path.name
        assert (FN / f"{ruleset.ruleset_id}.v1.yaml").is_file()
    for size in ("50k", "100k", "150k"):
        flex = FN / f"fundednext-futures-flex-{size}.v1.yaml"
        assert flex.is_file()
        assert not (FN / f"fundednext-futures-flex-{size}.v2.yaml").exists()
        assert load_ruleset(flex).version == 1
        assert load_ruleset(flex).verified is True


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_typed_values_match_todays_pages(path: Path) -> None:
    ruleset = load_ruleset(path)
    expected = EXPECTED[ruleset.ruleset_id]
    assert str(ruleset.account_size_usd) == expected["size"]
    assert {item.root for item in ruleset.instruments} == {"ES", "NQ", "MES", "MNQ"}
    assert ruleset.addons == (("daily_loss_limit",) if expected["addon"] else ())
    plan = expected["plan"]
    phase_ids = {phase.phase_id for phase in ruleset.phases}
    if plan == "direct":
        assert phase_ids == {"fundednext_account"}
    else:
        assert phase_ids == {"challenge", "fundednext_account"}

    for phase_id in phase_ids:
        mll = _rule(
            ruleset,
            ("funded_" if phase_id != "challenge" else "challenge_") + "max_loss_limit",
            phase_id,
        )
        assert str(mll.amount_usd) == expected["mll"]
        assert mll.mode == "eod"
        assert mll.evaluated == "intraday"
        assert mll.comparison == "<="
        assert mll.action == "fail"
        assert mll.lock is not None
        assert mll.lock.at_offset_usd == Decimal(expected["mll"]) + Decimal("100")
        assert mll.lock.locked_offset_usd == Decimal("100")
        assert mll.lock.on == (("hwm", "first_payout") if phase_id != "challenge" else ("hwm",))

        contracts = _rule(
            ruleset,
            ("funded_" if phase_id != "challenge" else "challenge_") + "contract_limit",
            phase_id,
        )
        assert str(contracts.limit) == expected["contracts"]
        assert contracts.action == "clip"

        inactivity = _rule(
            ruleset,
            ("funded_" if phase_id != "challenge" else "challenge_") + "inactivity",
            phase_id,
        )
        assert inactivity.max_gap == expected["inactivity"]
        assert inactivity.unit == "calendar_days"

        if expected["dll"] is None:
            assert not [rule for rule in ruleset.phase(phase_id).rules if rule.kind == "daily_loss"]
        else:
            dll = _rule(
                ruleset,
                ("funded_" if phase_id != "challenge" else "challenge_") + "daily_loss",
                phase_id,
            )
            assert str(dll.amount_usd) == expected["dll"]
            assert dll.action == "soft_lock_until_reset"

    if plan == "direct":
        target = list(ruleset.phase("fundednext_account").pass_conditions)
        assert target == []
    else:
        target = _rule(ruleset, "challenge_profit_target", "challenge")
        assert str(target.amount_usd) == expected["target"]

    if expected["consistency"] is None:
        assert not [
            rule for rule in ruleset.phase("fundednext_account").rules if rule.kind == "consistency"
        ]
    else:
        consistency = _rule(
            ruleset,
            "funded_perpetual_consistency" if plan == "direct" else "funded_consistency",
            "fundednext_account",
        )
        assert str(consistency.max_day_share) == expected["consistency"]
        assert consistency.applies_to == "payout"
        assert consistency.comparison == "<="
        assert consistency.action == "block_payout"
        if plan == "direct":
            assert consistency.numerator_window == "all_time"
            assert consistency.denominator_window == "current_cycle"
        else:
            assert consistency.window == "since_last_payout"

    payout = _rule(ruleset, "funded_performance_reward", "fundednext_account")
    assert str(payout.buffer_usd) == expected["buffer"]
    assert str(payout.split) == expected["split"]
    assert str(payout.min_usd) == expected["min_usd"]
    assert str(payout.max_usd) == expected["max_usd"]
    assert str(payout.min_profit_since_last_usd) == expected["min_profit"]
    assert payout.max_payouts == expected["max_payouts"]
    assert payout.min_days_since_last == expected["min_days_since_last"]
    assert payout.threshold_after_payout == "lock_on_first_payout"
    if expected["max_usd_by_payout"] is None:
        assert payout.max_usd_by_payout is None
    else:
        assert tuple(str(v) for v in payout.max_usd_by_payout) == expected["max_usd_by_payout"]

    fee_id = "account_purchase_fee" if plan == "direct" else "challenge_entry_fee"
    fee_phase = "fundednext_account" if plan == "direct" else "challenge"
    fee = _rule(ruleset, fee_id, fee_phase)
    assert str(fee.amount_usd) == expected["fee"]
    assert fee.fee_kind == "evaluation"
    assert fee.when == "at_start"
    assert len(fee.promotions) == 1
    assert str(fee.promotions[0].value) == expected["first"]
    if expected["reset"] is None:
        assert not [
            rule for phase in ruleset.phases for rule in phase.fees if rule.fee_kind == "reset"
        ]
    else:
        reset = _rule(ruleset, "challenge_reset_fee", "challenge")
        assert str(reset.amount_usd) == expected["reset"]
        assert reset.fee_kind == "reset"
        assert reset.when == "on_reset"


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_fees_charged_at_purchase_on_reset_and_for_the_addon(path: Path) -> None:
    ruleset = load_ruleset(path)
    expected = EXPECTED[ruleset.ruleset_id]
    fee_id = "account_purchase_fee" if expected["plan"] == "direct" else "challenge_entry_fee"
    fee_phase = "fundednext_account" if expected["plan"] == "direct" else "challenge"
    fee = _rule(ruleset, fee_id, fee_phase)

    profile = ParticipantProfile.from_mapping(
        {
            "account_purchase": "new",
            "purchase_ordinal": "1",
            "purchase_date": "2026-12-31",
        }
    )
    promoted, outcome = resolve_promotions(ruleset, profile)
    assert _rule(promoted, fee_id, fee_phase).amount_usd == Decimal(expected["first"])
    assert fee.promotions[0].id in outcome.applied_ids
    base, no_profile = resolve_promotions(ruleset, None)
    assert _rule(base, fee_id, fee_phase).amount_usd == Decimal(expected["fee"])
    assert no_profile.applied_ids == ()

    charge = _fees(
        ruleset,
        dt.date(2026, 12, 31),
        dt.date(2027, 1, 15),
        passed=False,
        resets_purchased=1,
    )
    assert charge.evaluation_usd == Decimal(expected["fee"])
    assert charge.reset_usd == (
        Decimal(0) if expected["reset"] is None else Decimal(expected["reset"])
    )
    if expected["addon"]:
        assert ruleset.addons == ("daily_loss_limit",)
        assert "DLL Add-On" in fee.promotions[0].source.quote or "Add-On" in fee.source.quote
        reset = _rule(ruleset, "challenge_reset_fee", "challenge")
        assert "Reset Price" in reset.source.quote
    else:
        assert ruleset.addons == ()


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_every_source_carries_todays_hash_and_the_old_articles_are_gone(path: Path) -> None:
    ruleset = load_ruleset(path)
    raw = path.read_text(encoding="utf-8")
    for old in OLD_ARTICLES:
        assert old not in raw, (path.name, old)
    sources = _sources(ruleset)
    assert sources
    for source in sources:
        assert source.synthetic is False, path.name
        assert source.snapshot_sha256 in TODAY, (path.name, source.section)
        stored = source.retrieved_at.strftime("%Y-%m-%dT%H:%M:%SZ")
        assert stored == TODAY[source.snapshot_sha256], (path.name, source.section)
    if EXPECTED[ruleset.ruleset_id]["plan"] in {"rapidpro", "rapiddaily"}:
        help_urls = {source.url for source in sources if source.url and "helpfutures" in source.url}
        assert any(url.endswith("18568699-fundednext-futures-rapid-pro") for url in help_urls) or (
            EXPECTED[ruleset.ruleset_id]["plan"] == "rapiddaily"
        )
        if EXPECTED[ruleset.ruleset_id]["plan"] == "rapiddaily":
            assert any(url.endswith("18568768-fundednext-futures-rapid-daily") for url in help_urls)


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_the_inactivity_pause_is_recorded_and_direct_carries_the_weekly_wording(
    path: Path,
) -> None:
    ruleset = load_ruleset(path)
    entries = {entry.rule: entry for entry in ruleset.not_modeled}
    pause = entries["inactivity_pause_december_2026"]
    assert pause.materiality == "immaterial"
    assert "December 22, 2026" in pause.source.quote
    assert "January 4, 2027" in pause.source.quote
    if EXPECTED[ruleset.ruleset_id]["plan"] == "direct":
        weekly = entries["direct_inactivity_trading_week_requirement"]
        assert weekly.materiality == "immaterial"
        assert "at least one trade per week (Monday through Friday)" in weekly.source.quote
        assert "7 calendar days" in weekly.description
        assert "7 consecutive calendar days of no trades" in weekly.description
        assert "partial week of the purchase" in weekly.description
        assert "full Monday-Friday week is already enforced" in (weekly.becomes_immaterial_if or "")
        assert _rule(ruleset, "funded_inactivity", "fundednext_account").max_gap == 7
    else:
        assert "direct_inactivity_trading_week_requirement" not in entries
        for phase_id in ("challenge", "fundednext_account"):
            rule_id = "challenge_inactivity" if phase_id == "challenge" else "funded_inactivity"
            assert _rule(ruleset, rule_id, phase_id).max_gap == 30


def test_confirm_review_selects_the_3_unconfirmed_latest_files_and_skips_the_12_verified() -> None:
    root = ROOT / "rulesets" / "prop"
    plan = prepare_batch(firm="fundednext", root=root)
    unconfirmed = {f"fundednext-futures-rapiddaily-{size}" for size in ("25k", "50k", "100k")}
    assert {entry.path.name for entry in plan.pending} == {
        f"{ruleset_id}.v3.yaml" for ruleset_id in unconfirmed
    }
    assert len(plan.pending) == 3
    assert {entry.path.name for entry in plan.skipped} == {
        f"{ruleset_id}.v2.yaml" for ruleset_id in EXPECTED if ruleset_id not in unconfirmed
    } | {f"fundednext-futures-flex-{size}.v1.yaml" for size in ("50k", "100k", "150k")}
    assert len(plan.skipped) == 12
    assert {item.path.name for item in plan.left_out} == {
        f"{ruleset_id}.v1.yaml" for ruleset_id in EXPECTED
    } | {f"{ruleset_id}.v2.yaml" for ruleset_id in unconfirmed}
    assert len(plan.left_out) == 15
    out = StringIO()
    result = confirm_batch(firm="fundednext", root=root, stdout=out, review_only=True)
    text = out.getvalue()
    assert result.written == ()
    assert "batch review: firm FundedNext, 3 ruleset(s)" in text
    assert "Skipped (already verified): 12" in text
    assert "Left out (superseded): 15 file(s)" in text
    assert "fundednext-futures-flex-50k v1" in text


# ----------------------------------------------------------------- engine runs, hand-computed

_NS = 1_000_000_000
_MIN = 60 * _NS
_T0 = int(dt.datetime(2024, 1, 8, 15, 1, tzinfo=dt.UTC).timestamp()) * _NS
TICK = 12_500_000


def _marks(bar: int, balance: str, *, open_ns: int, close_ns: int) -> AccountMarks:
    return AccountMarks(
        bar=bar,
        open_time_ns=open_ns,
        close_time_ns=close_ns,
        open_ticks=20_000,
        high_ticks=20_000,
        low_ticks=20_000,
        close_ticks=20_000,
        position=0,
        balance_micro=int(Decimal(balance) * 1_000_000),
        cost_basis_ticks=0,
        tick_micro=TICK,
    )


def _drive_funded(ruleset: PropRuleset, days: list[tuple[str, str, int]]) -> PropAccountOverlay:
    """Drive the funded phase over ``days`` (open, close balances, fills), one bar per day."""
    phase = ruleset.phase("fundednext_account")
    n = len(days)
    close_ns = np.zeros(n, dtype=np.int64)
    overlay = PropAccountOverlay(
        ruleset=ruleset,
        phase=phase,
        root="ES",
        tick_micro=TICK,
        session_close_ns=close_ns,
        start_day=dt.date(2024, 1, 7),
        payout_policy="max_eligible",
    )
    last = 0
    for bar, (opening, closing, trades) in enumerate(days):
        last = bar
        open_ns = _T0 + bar * 24 * 60 * _MIN
        close_ns[bar] = open_ns + _MIN
        sheet = _marks(bar, opening, open_ns=open_ns, close_ns=open_ns + _MIN)
        assert overlay.begin_bar(bar, sheet) is None
        for _ in range(trades):
            overlay.fill(bar, sheet, 1, 20_000, "signal", 20_000)
        end = _marks(bar, closing, open_ns=open_ns, close_ns=open_ns + _MIN)
        action = overlay.end_bar(bar, end)
        if action is not None or overlay.closed:
            break
    open_ns = _T0 + last * 24 * 60 * _MIN
    overlay.finish(_marks(last, days[last][1], open_ns=open_ns, close_ns=open_ns + _MIN))
    return overlay


def test_direct_50k_funded_payout_is_20_percent_consistency_and_the_800_minimum() -> None:
    direct = load_ruleset(FN / "fundednext-futures-direct-50k.v2.yaml")
    # +580 x 5 = 2,900 profit, best day 580/2,900 = exactly 20%, buffer 2,100 -> 800 withdrawable
    # = the 800 minimum and below the 1,200 cap -> 800 gross / 720 net at 90/10.
    exact = _drive_funded(
        direct,
        [
            ("50000", "50580", 1),
            ("50580", "51160", 1),
            ("51160", "51740", 1),
            ("51740", "52320", 1),
            ("52320", "52900", 1),
        ],
    )
    assert [(gross, net, rule) for _when, gross, net, rule in exact.payouts] == [
        (800_000_000, 720_000_000, "funded_performance_reward")
    ]
    assert exact.withdrawn == 800_000_000
    assert exact.outcome == "running"
    # +600 x 4 + 500 = 2,900 profit, best day 600/2,900 = 20.69% > 20% -> blocked.
    above = _drive_funded(
        direct,
        [
            ("50000", "50600", 1),
            ("50600", "51200", 1),
            ("51200", "51800", 1),
            ("51800", "52400", 1),
            ("52400", "52900", 1),
        ],
    )
    assert above.payouts == []
    assert above.withdrawn == 0


def test_rapid_pro_25k_funded_payout_is_600_gross_at_the_first_cap() -> None:
    rapid = load_ruleset(FN / "fundednext-futures-rapidpro-25k.v2.yaml")
    # +200 x 3 = 600 profit, best day 200/600 = 33.3% <= 40%, >= 500 cycle profit, 3 days.
    # buffer 0, minimum 250, first cap 600 -> 600 gross / 540 net at 90/10. The first payout
    # locks the trailing threshold at 25,100.00; the withdrawal takes the rule-visible balance
    # 25,600 - 600 = 25,000.00, which is <= 25,100.00, so the loss threshold fails AT that close
    # and the payout already taken still counts (ADR-0126).
    paid = _drive_funded(
        rapid, [("25000", "25200", 1), ("25200", "25400", 1), ("25400", "25600", 1)]
    )
    assert [(gross, net, rule) for _when, gross, net, rule in paid.payouts] == [
        (600_000_000, 540_000_000, "funded_performance_reward")
    ]
    assert paid.withdrawn == 600_000_000
    assert paid.outcome == "fail"
    assert paid.breached_rule == "funded_max_loss_limit"
    # +300 x 2 = 600 profit but only 2 trading days, short of the 3-day cadence -> blocked.
    too_early = _drive_funded(rapid, [("25000", "25300", 1), ("25300", "25600", 1)])
    assert too_early.payouts == []
    assert too_early.withdrawn == 0


def test_rapid_daily_25k_funded_payout_waits_for_the_26_100_buffer() -> None:
    daily = load_ruleset(FN / "fundednext-futures-rapiddaily-25k.v2.yaml")
    # +500 x 3: day 2 closes at 26,100 (exactly the buffer, withdrawable 0); day 3 closes at
    # 26,500 -> withdrawable 400, minimum 250, first cap 600 -> 400 gross / 360 net at 90/10.
    overlay = _drive_funded(
        daily, [("25000", "25500", 1), ("25500", "26000", 1), ("26000", "26500", 1)]
    )
    assert [(gross, net, rule) for _when, gross, net, rule in overlay.payouts] == [
        (400_000_000, 360_000_000, "funded_performance_reward")
    ]
    assert overlay.withdrawn == 400_000_000
    assert overlay.outcome == "running"
    at_buffer = _drive_funded(daily, [("25000", "25500", 1), ("25500", "26000", 1)])
    assert at_buffer.payouts == []
    assert at_buffer.withdrawn == 0

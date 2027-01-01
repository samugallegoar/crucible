"""The 19 version 3 corrections (follows ADR-0119).

Every correction is a new ``<id>.v3.yaml`` beside the immutable v1 and v2 files. The five groups:

- A: the five MFFU Builder files add the ``hwm`` lock trigger to the funded drawdown beside
  ``first_payout`` (``at_offset_usd`` = the file's MLL + 100, ``locked_offset_usd`` = 100),
  quoting the Builder guide's lock sentence and the payout policy's first-payout reset sentence.
- B: the six Topstep No Activation Fee files with a daily loss limit declare the recurring
  monthly DLL discount on ``combine_subscription`` and keep ``fee_kind: monthly`` (ADR-0121
  charges every ``per_month`` fee for every started calendar month whatever its ``fee_kind``).
- C: the three FundedNext Rapid Daily files drop the Rapid Pro three-day reward-cadence
  assumption and quote Rapid Daily's sentence allowing a reward every day.
- D: the three MFFU Signature files quote only the stable no-daily-profit-cap sentence.
- E: the two MFFU Rapid EOD DLL files declare the DLL-version fee as an assumption (the plain
  plan's published price, with the direction of the possible error).

Engine runs below are hand-computed:
- A (Builder 50K): the funded phase starts at $0 with a $2,000 MLL. A close at $2,200 triggers the
  HWM lock at +$100 (threshold $100), and a later close of $5,000 leaves the threshold at $100
  (not $3,000); a close at $1,000 survives (an unlocked floor would be $3,000) and a close at
  $100 fails on the funded drawdown. Before any HWM trigger, ``on_first_payout`` alone also
  freezes the threshold at $100.
- B (three months, January through March 2026): each subscription is 3 x the monthly amount.
  50K: 3 x 95 = 285 without the discount, 3 x 85 = 255 with it; 100K: 3 x 149 = 447 vs 3 x 129 =
  387; 150K: 3 x 229 = 687 vs 3 x 199 = 597. The discount is applied in each month, not only the
  first.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml

from crucible.data.exchange_fees import ParticipantProfile
from crucible.execution.interfaces import AccountMarks
from crucible.prop import rules as rl
from crucible.prop.attempt import _fees
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.promotions import resolve_promotions
from crucible.prop.rules_schema import (
    FeeRule,
    PayoutRule,
    TrailingDrawdownRule,
)
from crucible.prop.ruleset import PropRuleset, load_ruleset
from tests.prop_verified import CONFIRMED_BY, THIRD_DELEGATION

ROOT = Path(__file__).resolve().parents[2]
PROP = ROOT / "rulesets" / "prop"
MFFU = PROP / "mffu"
TOPSTEP = PROP / "topstep"
FUNDEDNEXT = PROP / "fundednext"

V3_FILES = sorted(PROP.glob("*/*.v3.yaml"))
V3_IDS = {path.name[: -len(".v3.yaml")] for path in V3_FILES}

BUILDERS = {
    "mffu-builder-25k": ("1000", "1100"),
    "mffu-builder-50k": ("2000", "2100"),
    "mffu-builder-50k-addon": ("1500", "1600"),
    "mffu-builder-100k": ("3000", "3100"),
    "mffu-builder-150k": ("4500", "4600"),
}
STUDIOS = ("mffu-studio001-10k", "mffu-studio002-20k", "mffu-studio003-5k")
RAPIDEOD_DLL = ("mffu-rapideod-25k-dll", "mffu-rapideod-50k-dll")
FUNDEDNEXT_DAILY = (
    "fundednext-futures-rapiddaily-25k",
    "fundednext-futures-rapiddaily-50k",
    "fundednext-futures-rapiddaily-100k",
)
TOPSTEP_DLL = {
    "topstep-trading-combine-50k-no-activation-fee-daily-loss-limit": ("95", "85"),
    "topstep-trading-combine-50k-no-activation-fee-consistency-payout-daily-loss-limit": (
        "95",
        "85",
    ),
    "topstep-trading-combine-100k-no-activation-fee-daily-loss-limit": ("149", "129"),
    "topstep-trading-combine-100k-no-activation-fee-consistency-payout-daily-loss-limit": (
        "149",
        "129",
    ),
    "topstep-trading-combine-150k-no-activation-fee-daily-loss-limit": ("229", "199"),
    "topstep-trading-combine-150k-no-activation-fee-consistency-payout-daily-loss-limit": (
        "229",
        "199",
    ),
}

B50 = "topstep-trading-combine-50k-no-activation-fee-daily-loss-limit"
TOPSTEP_PROMO = "dll_monthly_discount_responsible_trading_advantage"
GUIDE_LOCK_QUOTE = (
    "The MLL locks permanently once it reaches $100 above the starting balance. From that point, "
    "it does not trail further."
)
FIRST_PAYOUT_QUOTE = "After your first payout, the Max Loss Limit resets to $100"
RAPID_DAILY_QUOTE = (
    "Because there's no Consistency Rule and no fixed waiting period , you can request a "
    "Performance Reward every day , as long as your EOD balance is at or above the buffer level "
    "and you've earned at least $500 profit in the current cycle."
)
DLL_GUIDE_QUOTE = "The default is No DLL, at the updated price."
SIGNATURE_QUOTE = "No daily profit cap on Signature until Jan 7 (ET)."

NEW_SNAPSHOTS = {
    "builder25k": (
        "mffu/20261231_v3_art_builder25k.html",
        "5ecc27e11b781d5799179a165b84a25f80abca9846b5013d9139a09b4f5fcc03",
        "2026-12-31T19:06:20Z",
    ),
    "builder50k": (
        "mffu/20261231_v3_art_builder50k.html",
        "2aa9f659b2c7940b5061b89db55bc48e919d8ea6e1fd52df16da0d2cd645c47d",
        "2026-12-31T19:06:08Z",
    ),
    "builder100k": (
        "mffu/20261231_v3_art_builder100k.html",
        "0e541c56ce23022442871ff8b376010f33095fba102951d8626ebe317342e098",
        "2026-12-31T19:06:14Z",
    ),
    "builder150k": (
        "mffu/20261231_v3_art_builder150k.html",
        "6e3e94df72c40ff03fcb86b1a2076d3693e794443d8096f3b7fc14d828b177a5",
        "2026-12-31T19:06:17Z",
    ),
    "payout_policy": (
        "mffu/20261231_v3_art_payout_policy.html",
        "e7627a35a41929c139489966315b56e42280cc88143a297f314ca83430d92b0a",
        "2026-12-31T19:06:05Z",
    ),
    "dll_guide": (
        "mffu/20261231_v3_art_rapideod_dll.html",
        "491b067f88c7160c971ef13221fb97294c84242c89197c91a96218825cd0ead4",
        "2026-12-31T19:06:26Z",
    ),
    "signature": (
        "mffu/20261231_v3_plans_signature.html",
        "993c816ed8ab032c89165afe6a5f10300a35b01d841580965b36c1ab21e353fe",
        "2026-12-31T19:07:01Z",
    ),
    "pricing": (
        "topstep/20261231_v3_hc_pricing-and-payment-questions.html",
        "c32ab9732ccff795c34584666fb2473bc9140fa0540f8afbec1bdfc328dd4c07",
        "2026-12-31T19:07:20Z",
    ),
    "rapid_daily": (
        "fundednext/20261231_v3_fn_18568768-rapid-daily.html",
        "fe5417d9c89b018b79b269c87bcc42b59049b3ca889a3150185870b73e639009",
        "2026-12-31T19:08:16Z",
    ),
}


def _rule(ruleset: PropRuleset, phase_id: str, rule_id: str) -> Any:
    phase = ruleset.phase(phase_id)
    for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
        if rule.rule_id == rule_id:
            return rule
    raise AssertionError(f"{ruleset.ruleset_id}: no rule {phase_id}.{rule_id}")


def _funded_drawdown(ruleset: PropRuleset) -> TrailingDrawdownRule:
    rules = [rule for rule in ruleset.phase("funded").rules if rule.kind == "trailing_drawdown"]
    assert len(rules) == 1
    assert isinstance(rules[0], TrailingDrawdownRule)
    return rules[0]


def _join(path: str, key: str) -> str:
    return f"{path}.{key}" if path else key


# ------------------------------------------------------------------ the files and the diff


def test_the_19_v3_files_exist_at_version_3_and_are_the_third_delegation() -> None:
    assert len(V3_FILES) == 19
    assert (
        set(BUILDERS) | set(STUDIOS) | set(RAPIDEOD_DLL) | set(FUNDEDNEXT_DAILY) | set(TOPSTEP_DLL)
    ) == V3_IDS
    assert set(THIRD_DELEGATION) == {(ruleset_id, 3) for ruleset_id in V3_IDS}
    for path in V3_FILES:
        ruleset = load_ruleset(path)
        assert ruleset.version == 3, path.name
        assert ruleset.verified is True, path.name
        assert ruleset.verification.confirmed_by == CONFIRMED_BY[ruleset.ruleset_id, 3]
        assert (path.with_name(f"{ruleset.ruleset_id}.v1.yaml")).is_file()
        assert (path.with_name(f"{ruleset.ruleset_id}.v2.yaml")).is_file()
        assert ruleset.as_of == dt.date(2026, 12, 31), path.name
        assert ruleset.effective_from == dt.date(2026, 12, 31), path.name


def test_the_index_gains_the_19_v3_entries_and_the_verified_set_is_the_delegations() -> None:
    document = json.loads((PROP / "INDEX.json").read_text(encoding="utf-8"))
    entries = document["entries"]
    by_path = {entry["path"]: entry for entry in entries}
    for path in V3_FILES:
        relative = path.relative_to(ROOT).as_posix()
        entry = by_path[relative]
        ruleset = load_ruleset(path)
        assert entry["version"] == 3
        assert entry["verification"] == "verified"
        assert entry["ruleset_sha256"] == ruleset.ruleset_sha256
    verified = {
        (entry["ruleset_id"], entry["version"])
        for entry in entries
        if entry.get("verification") == "verified"
    }
    assert verified == set(CONFIRMED_BY)
    assert len(verified) == 47 + 39 + 19


IGNORED = {"snapshot_sha256", "retrieved_at", "section", "version", "as_of", "effective_from"}


def _diff_paths(left: object, right: object, path: str = "") -> set[str]:
    if type(left) is not type(right):
        return {path}
    if isinstance(left, dict) and isinstance(right, dict):
        out: set[str] = set()
        for key in sorted(set(left) | set(right)):
            if key in IGNORED:
                continue
            child = _join(path, key)
            if key not in left or key not in right:
                out.add(child)
            else:
                out |= _diff_paths(left[key], right[key], child)
        return out
    if isinstance(left, list) and isinstance(right, list):
        out = set()
        if len(left) != len(right):
            out.add(f"{path}[len]")
        for index in range(min(len(left), len(right))):
            out |= _diff_paths(left[index], right[index], f"{path}[{index}]")
        return out
    return {path} if left != right else set()


def _allowed_changes(stem: str) -> set[str]:
    if stem in BUILDERS:
        return {
            "phases[1].rules[0].description",
            "phases[1].rules[0].lock.at_offset_usd",
            "phases[1].rules[0].lock.on[0]",
            "phases[1].rules[0].lock.on[len]",
            "phases[1].rules[0].supporting_sources[len]",
        }
    if stem in TOPSTEP_DLL:
        return {
            "phases[0].fees[0].description",
            "phases[0].fees[0].fee_kind",
            "phases[0].fees[0].promotions",
        }
    if stem in FUNDEDNEXT_DAILY:
        return {
            "phases[1].rules[4].assumptions[0].name",
            "phases[1].rules[4].assumptions[0].rationale",
            "phases[1].rules[4].assumptions[len]",
            "phases[1].rules[4].supporting_sources",
        }
    if stem in STUDIOS:
        return {
            "not_modeled[8].description",
            "not_modeled[8].source.quote",
        }
    if stem in RAPIDEOD_DLL:
        return {
            "phases[0].fees[0].assumption",
            "phases[0].fees[0].description",
            "phases[0].fees[0].evidence",
            "phases[0].fees[0].supporting_sources",
        }
    raise AssertionError(stem)


@pytest.mark.parametrize("path", V3_FILES, ids=lambda path: path.stem)
def test_the_semantic_difference_v2_to_v3_is_only_the_correction(path: Path) -> None:
    v2 = path.with_name(path.name.replace(".v3.yaml", ".v2.yaml"))
    old = yaml.safe_load(v2.read_text(encoding="utf-8"))
    new = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert old["version"] == 2
    assert new["version"] == 3
    changed = _diff_paths(old, new)
    stem = path.name[: -len(".v3.yaml")]
    unexpected = sorted(changed - _allowed_changes(stem))
    assert changed == _allowed_changes(stem), (
        f"{path.name}: unexpected semantic changes {unexpected}"
    )


# --------------------------------------------------------------------------- A: Builder


@pytest.mark.parametrize("stem", sorted(BUILDERS))
def test_builder_funded_lock_declares_both_triggers_and_quotes_both_sources(stem: str) -> None:
    ruleset = load_ruleset(MFFU / f"{stem}.v3.yaml")
    mll, at_offset = BUILDERS[stem]
    rule = _funded_drawdown(ruleset)
    assert str(rule.amount_usd) == mll
    assert rule.lock is not None
    assert rule.lock.on == ("hwm", "first_payout")
    assert str(rule.lock.at_offset_usd) == at_offset
    assert str(rule.lock.locked_offset_usd) == "100"
    assert rule.lock.at_balance_usd is None
    assert rule.lock.locked_threshold_usd is None
    quotes = [source.quote for source in rule.supporting_sources]
    assert GUIDE_LOCK_QUOTE in quotes
    assert FIRST_PAYOUT_QUOTE in quotes
    guide = next(source for source in rule.supporting_sources if source.quote == GUIDE_LOCK_QUOTE)
    payout = next(
        source for source in rule.supporting_sources if source.quote == FIRST_PAYOUT_QUOTE
    )
    builder_key = {
        "mffu-builder-25k": "builder25k",
        "mffu-builder-50k": "builder50k",
        "mffu-builder-50k-addon": "builder50k",
        "mffu-builder-100k": "builder100k",
        "mffu-builder-150k": "builder150k",
    }[stem]
    assert guide.snapshot_sha256 == NEW_SNAPSHOTS[builder_key][1]
    expected_at = dt.datetime.fromisoformat(NEW_SNAPSHOTS[builder_key][2].replace("Z", "+00:00"))
    assert guide.retrieved_at == expected_at
    assert payout.snapshot_sha256 == NEW_SNAPSHOTS["payout_policy"][1]
    assert "Builder Plan Payouts" in (payout.section or "")
    assert "Account Rules" in (guide.section or "")
    assert "Sim Funded account rules" in (guide.section or "")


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


def _drive_funded(
    ruleset: PropRuleset,
    days: list[tuple[str, str]],
    *,
    payout_policy: str,
) -> PropAccountOverlay:
    phase = ruleset.phase("funded")
    close_ns = np.zeros(len(days), dtype=np.int64)
    overlay = PropAccountOverlay(
        ruleset=ruleset,
        phase=phase,
        root="ES",
        tick_micro=TICK,
        session_close_ns=close_ns,
        start_day=dt.date(2024, 1, 7),
        payout_policy=payout_policy,
    )
    for bar, (opening, closing) in enumerate(days):
        open_ns = _T0 + bar * 24 * 60 * _MIN
        close_ns[bar] = open_ns + _MIN
        sheet = _marks(bar, opening, open_ns=open_ns, close_ns=open_ns + _MIN)
        assert overlay.begin_bar(bar, sheet) is None
        overlay.fill(bar, sheet, 1, 20_000, "signal", 20_000)
        end = _marks(bar, closing, open_ns=open_ns, close_ns=open_ns + _MIN)
        overlay.end_bar(bar, end)
        if overlay.closed:
            break
    return overlay


def test_builder_50k_floor_locks_at_plus_100_on_hwm_before_any_payout() -> None:
    """The funded accounts start at $0; the $2,000 MLL locks the floor at +$100 at a $2,200 HWM."""
    ruleset = load_ruleset(MFFU / "mffu-builder-50k.v3.yaml")
    # close 2,200 triggers the HWM lock (threshold $100); 5,000 leaves it at $100, not $3,000;
    # 1,000 survives only because the floor is locked (an unlocked floor would be $3,000); close
    # 100 fails.
    overlay = _drive_funded(
        ruleset,
        [("0", "0"), ("2200", "2200"), ("5000", "5000"), ("1000", "1000"), ("100", "100")],
        payout_policy="none",
    )
    assert overlay.payouts == []
    assert overlay.outcome == "fail"
    assert overlay.breached_rule == "funded_eod_trailing_drawdown"


def test_builder_50k_floor_locks_at_plus_100_when_the_first_payout_comes_first() -> None:
    ruleset = load_ruleset(MFFU / "mffu-builder-50k.v3.yaml")
    rule = _funded_drawdown(ruleset)
    evaluator = rl.build(rule, 0, Decimal(1))
    assert evaluator.threshold == -2_000_000_000  # -$2,000 at the start
    evaluator.on_first_payout()
    assert evaluator.threshold == 100_000_000  # +$100, the locked offset
    evaluator.eod(_marks(0, "5000", open_ns=_T0, close_ns=_T0 + _MIN))
    assert evaluator.threshold == 100_000_000  # does not trail once locked
    assert evaluator.observed(_marks(1, "100", open_ns=_T0, close_ns=_T0 + _MIN), 20_000)


def test_builder_all_five_sizes_share_the_offset_and_lock_values() -> None:
    for stem, (mll, at_offset) in BUILDERS.items():
        ruleset = load_ruleset(MFFU / f"{stem}.v3.yaml")
        rule = _funded_drawdown(ruleset)
        assert rule.lock is not None
        assert str(rule.lock.at_offset_usd) == at_offset
        assert Decimal(at_offset) == Decimal(mll) + 100
        assert str(rule.lock.locked_offset_usd) == "100"


# --------------------------------------------------------------------------- B: Topstep


def _trading_month_fees(ruleset: PropRuleset) -> Decimal:
    """Three started calendar months (January, February and March 2026)."""
    fees = _fees(
        ruleset,
        dt.date(2026, 1, 8),
        dt.date(2026, 3, 9),
        passed=False,
        resets_purchased=0,
    )
    assert fees.evaluation_usd == 0
    assert fees.reset_usd == 0
    return fees.monthly_usd


@pytest.mark.parametrize("stem", sorted(TOPSTEP_DLL))
def test_topstep_monthly_dll_discount_is_a_promotion_on_the_monthly_fee(stem: str) -> None:
    list_price, discounted = TOPSTEP_DLL[stem]
    ruleset = load_ruleset(TOPSTEP / f"{stem}.v3.yaml")
    fee = _rule(ruleset, "evaluation", "combine_subscription")
    assert isinstance(fee, FeeRule)
    assert fee.fee_kind == "monthly"
    assert fee.when == "per_month"
    assert str(fee.amount_usd) == list_price
    assert "higher list price" in (fee.description or "")
    assert "monthly" in (fee.description or "")
    (promotion,) = fee.promotions
    assert promotion.id == TOPSTEP_PROMO
    assert promotion.field == "amount_usd"
    assert str(promotion.value) == discounted
    assert promotion.requires == {
        "account_purchase": "new",
        "dll_selected_at_purchase": "true",
    }
    assert promotion.ends_on == "unknown"
    assert promotion.source is not None
    assert "Discount recurs monthly" in promotion.source.quote
    assert promotion.source.snapshot_sha256 == NEW_SNAPSHOTS["pricing"][1]


@pytest.mark.parametrize("stem", sorted(TOPSTEP_DLL))
def test_topstep_discount_applies_to_every_started_month(stem: str) -> None:
    list_price, discounted = TOPSTEP_DLL[stem]
    ruleset = load_ruleset(TOPSTEP / f"{stem}.v3.yaml")
    assert _trading_month_fees(ruleset) == Decimal(list_price) * 3
    eligible = ParticipantProfile.from_mapping(
        {
            "account_purchase": "new",
            "dll_selected_at_purchase": "true",
            "purchase_date": "2026-12-31",
        }
    )
    promoted, outcome = resolve_promotions(ruleset, eligible)
    assert TOPSTEP_PROMO in outcome.applied_ids
    assert _trading_month_fees(promoted) == Decimal(discounted) * 3
    # three months at the discounted price, not one month discounted and two at list:
    assert _trading_month_fees(promoted) != Decimal(discounted) + Decimal(list_price) * 2
    # an ineligible profile keeps the list price and the promotion is reported as not applied
    ineligible = ParticipantProfile.from_mapping(
        {
            "account_purchase": "new",
            "dll_selected_at_purchase": "false",
            "purchase_date": "2026-12-31",
        }
    )
    kept, kept_outcome = resolve_promotions(ruleset, ineligible)
    assert TOPSTEP_PROMO not in kept_outcome.applied_ids
    assert _trading_month_fees(kept) == Decimal(list_price) * 3


# --------------------------------------------------------------------------- C: FundedNext


@pytest.mark.parametrize("stem", FUNDEDNEXT_DAILY)
def test_rapiddaily_drops_the_rapid_pro_reward_cadence_assumption(stem: str) -> None:
    ruleset = load_ruleset(FUNDEDNEXT / f"{stem}.v3.yaml")
    payout = _rule(ruleset, "fundednext_account", "funded_performance_reward")
    assert isinstance(payout, PayoutRule)
    assert payout.min_days_since_last == 0
    names = {assumption.name for assumption in payout.all_assumptions()}
    assert "reward_cadence_days_are_trading_days" not in names
    assert "mll_resets_to_initial_plus_100_after_a_payout" in names
    assert any(source.quote == RAPID_DAILY_QUOTE for source in payout.supporting_sources)
    source = next(
        source for source in payout.supporting_sources if source.quote == RAPID_DAILY_QUOTE
    )
    assert source.snapshot_sha256 == NEW_SNAPSHOTS["rapid_daily"][1]
    raw = (FUNDEDNEXT / f"{stem}.v3.yaml").read_text(encoding="utf-8")
    assert "every 3 days" not in raw
    assert "reward_cadence_days_are_trading_days" not in raw


# --------------------------------------------------------------------------- D: Signature


@pytest.mark.parametrize("stem", STUDIOS)
def test_signature_promo_quotes_only_the_stable_sentence(stem: str) -> None:
    ruleset = load_ruleset(MFFU / f"{stem}.v3.yaml")
    entries = [
        entry
        for entry in ruleset.not_modeled
        if entry.rule == "signature_christmas_promo_no_daily_profit_cap"
    ]
    assert len(entries) == 1
    entry = entries[0]
    assert entry.materiality == "material"
    assert entry.source.quote == SIGNATURE_QUOTE
    assert "Christmas promo" not in entry.description
    assert entry.source.snapshot_sha256 == NEW_SNAPSHOTS["signature"][1]
    raw = (MFFU / f"{stem}.v3.yaml").read_text(encoding="utf-8")
    assert "Christmas promo" not in raw


# --------------------------------------------------------------------------- E: Rapid EOD DLL


@pytest.mark.parametrize("stem", RAPIDEOD_DLL)
def test_rapideod_dll_fee_is_the_plain_plan_price_declared_as_assumption(stem: str) -> None:
    ruleset = load_ruleset(MFFU / f"{stem}.v3.yaml")
    fee = _rule(ruleset, "evaluation", "evaluation_fee")
    assert isinstance(fee, FeeRule)
    expected = "162.00" if stem.endswith("25k-dll") else "275.00"
    assert str(fee.amount_usd) == expected
    assert fee.evidence == "assumption"
    assert fee.assumption is not None
    assert fee.assumption.name == "dll_plan_fee_is_the_plain_plan_price"
    assert fee.assumption.assumption_kind == "provisional_conservative"
    rationale = fee.assumption.rationale
    assert "plain Rapid EOD plan" in rationale
    assert "understates" in rationale
    assert "overstates" in rationale
    assert any(source.quote == DLL_GUIDE_QUOTE for source in fee.supporting_sources)
    guide = next(source for source in fee.supporting_sources if source.quote == DLL_GUIDE_QUOTE)
    assert guide.snapshot_sha256 == NEW_SNAPSHOTS["dll_guide"][1]


@pytest.mark.parametrize("stem", RAPIDEOD_DLL)
def test_the_dll_fee_assumption_is_not_an_assumption_in_v2(stem: str) -> None:
    old = load_ruleset(MFFU / f"{stem}.v2.yaml")
    fee = _rule(old, "evaluation", "evaluation_fee")
    assert fee.evidence == "official_quote"
    assert fee.assumption is None

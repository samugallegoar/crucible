"""The 6 FTMO Futures v2 rulesets (2026-12-30, follows ADR-0119).

Values are typed from today's public pages (snapshots 20261230_*.html): the Sim-Funded payout gate
is now the per-payout-cycle Consistency Rule (40% Growth / 50% Pro, ``applies_to: payout``,
``action: block_payout``, ``window: since_last_payout``, ``<=``), the qualifying-days and
request-cadence gates are gone because today's pages no longer state them, ``funded_inactivity``
is 30 calendar days ("may be closed" read restrictively) with the old warning entry removed, and
NKD is removed from the instruments and the per-side costs while the evaluation values, targets,
drawdown, consistency, contracts, fees and commissions are unchanged. All 6 v2 files were
confirmed on 2026-12-31 (ADR-0107 section 2); the v1 files are untouched siblings.

The engine runs below are hand-computed on the funded phase:
- Growth: days +400 / +400 / +200 have Best Day 400/1000 = exactly 40%, so the payout is allowed
  ($500 gross = 50% of the $1,000 profit above start, $450 net at 90/10); +400 / +400 / +199 has
  Best Day 400/999 > 40%, so the payout is blocked.
- Pro: days +500 / +500 have Best Day 500/1000 = exactly 50%, allowed ($1,000 gross, $900 net);
  +500 / +499 has 500/999 > 50%, blocked.
- After the Growth payout on day 3, days +600 / +400 / +500 make the window restart: day 4 is
  600/600 = 100% blocked (all-time would have been 600/1600 = 37.5% and paid), day 5 is 600/1000 =
  60% blocked, and day 6 is 600/1500 = exactly 40% allowed ($1,000 gross, $900 net).
- Inactivity: a 29-day and a 30-day gap survive; the 31st consecutive calendar day fails
  ``funded_inactivity`` (the engine breaches when gap > max_gap, i.e. at the start of the 31st
  calendar day after the last fill, once 30 full calendar days have elapsed).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest

from crucible.execution.interfaces import AccountMarks
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.rules_schema import is_pass_condition
from crucible.prop.ruleset import PropRuleset, load_ruleset
from tests.prop_verified import CONFIRMED_BY

ROOT = Path(__file__).resolve().parents[2]
FTMO = ROOT / "rulesets" / "prop" / "ftmo"
FILES = sorted(FTMO.glob("*.v2.yaml"))

TOR = "c2d423167c5f5d2158bb7161795e18f582594a2d93993ba259dcc9471dd25c29"
FORBIDDEN = "c4e1af86d3810e276f6513e524f9ac9529b238717d4c20afc8353ffe51b0d645"
FAQ_INSTRUMENTS = "65f4cc4372718ac3f615970b0f6f7d06835a0a5355774a424732bdda76307670"
FAQ_OVERNIGHT = "0b8eb7ef56b0d9d0d9e9fe1804cdce35824f924b51c5e5a4e5f43fd53daddcde"
HOW_IT_WORKS = "054586e4826ff8e3c22450262260280159f42c7855b2950465583bfc8bc6cfb6"
TODAY = {
    TOR: "2026-12-31T04:30:29Z",
    FORBIDDEN: "2026-12-31T04:30:42Z",
    FAQ_INSTRUMENTS: "2026-12-31T04:30:46Z",
    FAQ_OVERNIGHT: "2026-12-31T04:30:49Z",
    HOW_IT_WORKS: "2026-12-31T04:30:36Z",
}
OLD_SNAPSHOTS = (
    "d18fbddf728f67093605e9b0651c640447417038831ce759732c8e299abddcc2",
    "de1eb1d68e84f734a53caf23cf673043e869213c0adf5b6eb3a15bc5038dd39b",
    "e96ed87290cc5aff5cbc2bf2bb4af0c5bd5ec3028b4b09d02f8c5346c6d716a8",
    "965825eb9b123a6de03877be02464dc148349d0955b389b2a07dea7cac34b606",
    "8e3659d8587843006b15d0eda1599339fa8e3e97fbb65dea7fc3c6cdcf9521e8",
)

INSTRUMENTS = {"ES", "NQ", "YM", "RTY", "MES", "MNQ", "MYM", "M2K"}
"""The 8 equity-index roots left in scope once NKD is removed: the page's 29 instruments (18
mini + 11 micro) no longer include NKD, and the metals/energy/FX/crypto roots are outside the
simulated runs' tick universe as in v1."""

# Values typed from the 20261230 pages (evaluation unchanged from v1; Sim-Funded payout gate
# changed to the consistency rule).
EXPECTED = {
    "ftmo-futures-growth-50k": {
        "product": "growth",
        "target": "3000",
        "eval_dd": "2000",
        "eval_daily_loss": None,
        "contracts": "5",
        "consistency": "0.4",
        "monthly": "119",
        "reset": "109",
        "funded_dd": "2000",
        "funded_daily_loss": ("1000", "soft_lock_until_reset"),
        "payout_cap": "2500",
        "share": "0.5",
    },
    "ftmo-futures-growth-100k": {
        "product": "growth",
        "target": "6000",
        "eval_dd": "3000",
        "eval_daily_loss": None,
        "contracts": "10",
        "consistency": "0.4",
        "monthly": "169",
        "reset": "159",
        "funded_dd": "3000",
        "funded_daily_loss": ("2000", "soft_lock_until_reset"),
        "payout_cap": "3000",
        "share": "0.5",
    },
    "ftmo-futures-growth-150k": {
        "product": "growth",
        "target": "9000",
        "eval_dd": "4500",
        "eval_daily_loss": None,
        "contracts": "15",
        "consistency": "0.4",
        "monthly": "229",
        "reset": "219",
        "funded_dd": "4500",
        "funded_daily_loss": ("3000", "soft_lock_until_reset"),
        "payout_cap": "4000",
        "share": "0.5",
    },
    "ftmo-futures-pro-50k": {
        "product": "pro",
        "target": "3000",
        "eval_dd": "3000",
        "eval_daily_loss": ("1000", "fail"),
        "contracts": "5",
        "consistency": "0.5",
        "monthly": "139",
        "reset": "129",
        "funded_dd": "3000",
        "funded_daily_loss": ("1000", "fail"),
        "payout_cap": "5000",
        "share": "1",
    },
    "ftmo-futures-pro-100k": {
        "product": "pro",
        "target": "6000",
        "eval_dd": "4500",
        "eval_daily_loss": ("1500", "fail"),
        "contracts": "10",
        "consistency": "0.5",
        "monthly": "199",
        "reset": "189",
        "funded_dd": "4500",
        "funded_daily_loss": ("1500", "fail"),
        "payout_cap": "6000",
        "share": "1",
    },
    "ftmo-futures-pro-150k": {
        "product": "pro",
        "target": "9000",
        "eval_dd": "6000",
        "eval_daily_loss": ("2000", "fail"),
        "contracts": "15",
        "consistency": "0.5",
        "monthly": "269",
        "reset": "259",
        "funded_dd": "6000",
        "funded_daily_loss": ("2000", "fail"),
        "payout_cap": "8000",
        "share": "1",
    },
}

_NS = 1_000_000_000
_MIN = 60 * _NS
_T0 = int(dt.datetime(2024, 1, 8, 15, 1, tzinfo=dt.UTC).timestamp()) * _NS
TICK = 12_500_000


def _rule(ruleset: PropRuleset, phase_id: str, rule_id: str):
    phase = ruleset.phase(phase_id)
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
    found.extend(entry.source for entry in ruleset.not_modeled)
    return found


def test_the_six_v2_files_exist_at_version_2_and_only_confirmed_ones_are_verified() -> None:
    assert len(FILES) == 6
    for path in FILES:
        ruleset = load_ruleset(path)
        assert ruleset.version == 2
        assert ruleset.verified is ((ruleset.ruleset_id, 2) in CONFIRMED_BY), path.name
        assert ruleset.as_of == dt.date(2026, 12, 30), path.name
        assert ruleset.effective_from == dt.date(2026, 12, 30), path.name
        assert (FTMO / f"{ruleset.ruleset_id}.v1.yaml").is_file()


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_typed_values_match_todays_pages(path: Path) -> None:
    ruleset = load_ruleset(path)
    expected = EXPECTED[ruleset.ruleset_id]
    assert ruleset.program == (
        "Futures Growth" if expected["product"] == "growth" else "Futures Pro"
    )
    assert {item.root for item in ruleset.instruments} == INSTRUMENTS
    weights = {item.root: str(item.contract_weight) for item in ruleset.instruments}
    assert all(weights[root] == "1" for root in ("ES", "NQ", "YM", "RTY"))
    assert all(weights[root] == "0.1" for root in ("MES", "MNQ", "MYM", "M2K"))
    assert set(ruleset.commissions.per_side_usd) == INSTRUMENTS
    for root, amount in ruleset.commissions.per_side_usd.items():
        assert str(amount) == ("0.50" if root in {"ES", "NQ", "YM", "RTY"} else "0.20")
    components = ruleset.commissions.components
    assert components.status("exchange") == "excluded"
    assert components.status("nfa") == "excluded"
    assert components.status("clearing") == "unknown"
    assert components.status("other") == "unknown"

    evaluation = ruleset.phase("evaluation")
    assert str(_rule(ruleset, "evaluation", "eval_profit_target").amount_usd) == expected["target"]
    assert str(_rule(ruleset, "evaluation", "eval_max_drawdown").amount_usd) == expected["eval_dd"]
    assert str(_rule(ruleset, "evaluation", "eval_max_contracts").limit) == expected["contracts"]
    eval_consistency = _rule(ruleset, "evaluation", "eval_consistency")
    assert str(eval_consistency.max_day_share) == expected["consistency"]
    assert eval_consistency.applies_to == "pass"
    assert eval_consistency.window == "all_time"
    assert eval_consistency.comparison == "<="
    assert (
        str(_rule(ruleset, "evaluation", "eval_monthly_subscription").amount_usd)
        == (expected["monthly"])
    )
    assert str(_rule(ruleset, "evaluation", "eval_reset_fee").amount_usd) == expected["reset"]
    eval_daily = [rule for rule in evaluation.rules if rule.rule_id == "eval_daily_loss"]
    if expected["eval_daily_loss"] is None:
        assert eval_daily == []
    else:
        assert len(eval_daily) == 1
        assert str(eval_daily[0].amount_usd) == expected["eval_daily_loss"][0]
        assert eval_daily[0].action == expected["eval_daily_loss"][1]

    funded = ruleset.phase("sim_funded")
    assert (
        str(_rule(ruleset, "sim_funded", "funded_max_drawdown").amount_usd)
        == (expected["funded_dd"])
    )
    funded_daily = _rule(ruleset, "sim_funded", "funded_daily_loss")
    assert str(funded_daily.amount_usd) == expected["funded_daily_loss"][0]
    assert funded_daily.action == expected["funded_daily_loss"][1]
    assert [rule.rule_id for rule in funded.pass_conditions] == []
    assert {rule.rule_id for rule in funded.rules} == {
        "funded_max_drawdown",
        "funded_daily_loss",
        "funded_scaling_plan",
        "funded_flat_by",
        "funded_consistency",
        "funded_payout",
        "funded_inactivity",
    }


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_the_funded_payout_gate_is_the_consistency_rule(path: Path) -> None:
    ruleset = load_ruleset(path)
    expected = EXPECTED[ruleset.ruleset_id]
    consistency = _rule(ruleset, "sim_funded", "funded_consistency")
    assert consistency.kind == "consistency"
    assert str(consistency.max_day_share) == expected["consistency"]
    assert consistency.measure == "best_day_profit/total_profit"
    assert consistency.applies_to == "payout"
    assert consistency.window == "since_last_payout"
    assert consistency.comparison == "<="
    assert consistency.action == "block_payout"
    assert is_pass_condition(consistency) is False
    assert ruleset.phase("sim_funded").rules  # in rules, not pass_conditions
    assert consistency.source.url == ("https://ftmo.com/en/futures/trading-objectives-and-rules/")
    assert consistency.source.section == "sim-funded-consistency-rule"
    assert consistency.source.snapshot_sha256 == TOR
    assert "since your last payout" in consistency.source.quote
    assert "not represent more than" in consistency.source.quote
    assert "After each payout the calculation starts again." in consistency.source.quote
    assert consistency.all_assumptions()[0].name == (
        "funded_consistency_share_undefined_at_non_positive_total"
    )
    assert consistency.all_assumptions()[0].assumption_kind == "provisional_conservative"

    payout = _rule(ruleset, "sim_funded", "funded_payout")
    assert payout.min_days_since_last == 0
    assert payout.min_profitable_days == 0
    assert payout.min_traded_days == 0
    assert payout.min_day_profit_usd == 0
    assert payout.window == "since_last_payout"
    assert payout.buffer_usd == 0
    assert payout.split == Decimal("0.9")
    assert payout.min_usd == Decimal("20")
    assert str(payout.max_usd) == expected["payout_cap"]
    assert str(payout.max_share_of_withdrawable) == expected["share"]
    assert payout.min_new_profit_share_of_request == Decimal("0.5")
    assert payout.min_profit_since_last_usd == 0
    assert payout.threshold_after_payout == "unchanged"
    assert payout.source.section == "sim-funded-min-new-profit-for-request"
    assert "at least 50% of the requested amount" in payout.source.quote
    assert any(
        item.section == "sim-funded-payout-cap" and "The remaining" in item.quote
        for item in payout.supporting_sources
    )
    assert not any(
        item.section == "sim-funded-payout-eligibility" for item in payout.supporting_sources
    )
    assert payout.all_assumptions()[0].name == "no_minimum_net_profit_since_the_last_payout"
    assert payout.all_assumptions()[0].assumption_kind == "owner_decision"


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_funded_inactivity_is_thirty_days_and_the_warning_is_gone(path: Path) -> None:
    ruleset = load_ruleset(path)
    inactivity = _rule(ruleset, "sim_funded", "funded_inactivity")
    assert inactivity.max_gap == 30
    assert inactivity.unit == "calendar_days"
    assert inactivity.observed == "eod"
    assert inactivity.action == "fail"
    assert inactivity.source.section == "Account Access and Personal Use"
    assert inactivity.source.snapshot_sha256 == FORBIDDEN
    assert "no simulated trade has been opened for 30 consecutive calendar days may be closed" in (
        inactivity.source.quote
    )
    (assumption,) = inactivity.all_assumptions()
    assert assumption.name == "inactivity_may_be_closed_after_thirty_calendar_days"
    assert assumption.assumption_kind == "provisional_conservative"
    assert "gap > max_gap" in assumption.rationale
    entries = {entry.rule: entry for entry in ruleset.not_modeled}
    assert "inactivity_warning_30_days" not in entries
    assert {entry.rule for entry in ruleset.not_modeled if entry.materiality == "material"} == {
        "cme_price_limit_2pct_entry_ban",
        "discretionary_risk_management_clause",
        "inconsistent_position_sizing",
        "news_event_concentration",
    }
    assert {entry.rule for entry in ruleset.not_modeled if entry.materiality == "immaterial"} == {
        "live_funded_account",
        "cross_account_hedging",
        "evaluation_vs_funded_mismatch",
        "exploit_simulation_artifacts",
        "max_concurrent_accounts_3",
    }
    evaluation = ruleset.phase("evaluation")
    assert not any(
        rule.kind == "inactivity" for rule in (*evaluation.rules, *evaluation.pass_conditions)
    )


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_every_source_carries_todays_snapshot_and_hash(path: Path) -> None:
    ruleset = load_ruleset(path)
    raw = path.read_text(encoding="utf-8")
    for old in OLD_SNAPSHOTS:
        assert old not in raw, path.name
    sources = _sources(ruleset)
    assert sources
    for source in sources:
        assert source.synthetic is False, path.name
        assert source.snapshot_sha256 in TODAY, (path.name, source.section)
        stored = source.retrieved_at.strftime("%Y-%m-%dT%H:%M:%SZ")
        assert stored == TODAY[source.snapshot_sha256], (path.name, source.section)
    assert "NKD" not in {item.root for item in ruleset.instruments}
    assert "NKD" not in ruleset.commissions.per_side_usd


# ----------------------------------------------------------------- engine runs, hand-computed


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


def _drive(
    ruleset: PropRuleset,
    days: list[tuple[str, str, int]],
    *,
    payout_policy: str = "max_eligible",
) -> PropAccountOverlay:
    """Drive the funded phase over ``days`` (open, close balances and fills), one bar per day."""
    phase = ruleset.phase("sim_funded")
    n = len(days)
    close_ns = np.zeros(n, dtype=np.int64)
    overlay = PropAccountOverlay(
        ruleset=ruleset,
        phase=phase,
        root="ES",
        tick_micro=TICK,
        session_close_ns=close_ns,
        start_day=dt.date(2024, 1, 8),
        payout_policy=payout_policy,
    )
    bar = 0
    for bar, (opening, closing, trades) in enumerate(days):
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
    open_ns = _T0 + bar * 24 * 60 * _MIN
    overlay.finish(_marks(bar, days[bar][1], open_ns=open_ns, close_ns=open_ns + _MIN))
    return overlay


def test_growth_payout_allows_a_best_day_at_exactly_40_percent_and_blocks_above() -> None:
    growth = load_ruleset(FTMO / "ftmo-futures-growth-50k.v2.yaml")
    # +400 / +400 / +200: total 1,000, best day 400 = exactly 40% -> allowed.
    # withdrawable = 1,000; 50% share = 500; new-profit cap = 1,000/0.5 = 2,000; cap 2,500.
    exact = _drive(
        growth,
        [("50000", "50400", 1), ("50400", "50800", 1), ("50800", "51000", 1)],
    )
    assert [(gross, net, rule) for _when, gross, net, rule in exact.payouts] == [
        (500_000_000, 450_000_000, "funded_payout")
    ]
    assert exact.withdrawn == 500_000_000
    assert exact.outcome == "running"
    # +400 / +400 / +199: total 999, best day 400 -> 400/999 = 0.4004.. > 40% -> blocked.
    above = _drive(
        growth,
        [("50000", "50400", 1), ("50400", "50800", 1), ("50800", "50999", 1)],
    )
    assert above.payouts == []
    assert above.withdrawn == 0


def test_pro_payout_allows_a_best_day_at_exactly_50_percent_and_blocks_above() -> None:
    pro = load_ruleset(FTMO / "ftmo-futures-pro-50k.v2.yaml")
    # +500 / +500: total 1,000, best day 500 = exactly 50% -> allowed.
    # withdrawable 1,000, 100% share = 1,000, new-profit cap 1,000/0.5 = 2,000, cap 5,000.
    exact = _drive(pro, [("50000", "50500", 1), ("50500", "51000", 1)])
    assert [(gross, net, rule) for _when, gross, net, rule in exact.payouts] == [
        (1_000_000_000, 900_000_000, "funded_payout")
    ]
    assert exact.outcome == "running"
    # +500 / +499: total 999, best day 500 -> 500/999 = 0.5005.. > 50% -> blocked.
    above = _drive(pro, [("50000", "50500", 1), ("50500", "50999", 1)])
    assert above.payouts == []


def test_the_consistency_window_restarts_after_a_payout() -> None:
    """Growth: days +400/+400/+200 pay $500 gross on day 3; then +600 on day 4 is blocked because
    the window restarted (600/600 = 100%; all-time would be 600/1,600 = 37.5% and paid $550). Day
    5 (+400: 600/1,000 = 60%) is blocked; day 6 (+500: 600/1,500 = exactly 40%) pays $1,000 gross
    (withdrawable 2,000, 50% share = 1,000, 90% split = 900)."""
    growth = load_ruleset(FTMO / "ftmo-futures-growth-50k.v2.yaml")
    overlay = _drive(
        growth,
        [
            ("50000", "50400", 1),
            ("50400", "50800", 1),
            ("50800", "51000", 1),
            ("51000", "51600", 1),
            ("51600", "52000", 1),
            ("52000", "52500", 1),
        ],
    )
    assert [(gross, net) for _when, gross, net, _rule in overlay.payouts] == [
        (500_000_000, 450_000_000),
        (1_000_000_000, 900_000_000),
    ]
    assert overlay.withdrawn == 1_500_000_000
    assert overlay.outcome == "running"


def test_inactivity_survives_29_and_30_days_and_fails_at_31() -> None:
    growth = load_ruleset(FTMO / "ftmo-futures-growth-50k.v2.yaml")
    for days in (29, 30):
        quiet = _drive(growth, [("50000", "50000", 0)] * days)
        assert quiet.outcome == "running", days
        assert quiet.breached_rule is None, days
    closed = _drive(growth, [("50000", "50000", 0)] * 31)
    assert closed.outcome == "fail"
    assert closed.breached_rule == "funded_inactivity"

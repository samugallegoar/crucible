"""The 90 Apex Trader Funding v2 rulesets (follows ADR-0119): no consistency rule in the
evaluation.

Every v2 file is a new sibling of the immutable v1 file. The only per-field changes are the
version, the removal of the evaluation consistency rule (``consistency_eval``, its assumption
``consistency_30_is_best_day_share_of_total_profit`` and the conflict
``evaluation_consistency``), and the replacement of the old
``evaluation_daily_profit_percent_field`` ``not_modeled`` entry by one
``evaluation_consistency_store_fields`` entry that keeps both store
fields visible. The funded Performance Account consistency rule (best day strictly below 50%)
and every other rule are unchanged. The engine runs below are hand-computed: one day makes the
whole evaluation target, v1 withholds the pass on that day and v2 passes; the PA consistency still
blocks a payout at exactly 50% and allows one below it.
"""

from __future__ import annotations

import copy
import datetime as dt
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest

from crucible.execution.interfaces import AccountMarks
from crucible.prop._yaml import safe_load
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.ruleset import PropRuleset, load_ruleset
from tests.prop_verified import CONFIRMED_BY

ROOT = Path(__file__).resolve().parents[2]
APEX = ROOT / "rulesets" / "prop" / "apex"

V1_FILES = sorted(APEX.glob("*.v1.yaml"))
V2_FILES = sorted(APEX.glob("*.v2.yaml"))
INTRADAY = [path for path in V2_FILES if "intraday" in path.name]
EOD = [path for path in V2_FILES if "-eod-" in path.name]

INTRA_FAQ_QUOTE = (
    "The Evaluation phase is designed to measure profitability under the trailing drawdown model. "
    "Consistency requirements are introduced later in the Performance Account phase."
)
INTRA_FAQ_QUESTION = "Why is there no consistency rule in the Evaluation?"
TABLE_QUOTE = "Consistency Not Applied Not Applied Not Applied Not Applied"
HOME_QUOTE = "NO Eval consistency rules"
STORE_FIELD_QUOTES = ('"consistency_rule_percentage":30', '"max_eval_daily_profit_percent":30')
PA_CONSISTENCY_ASSUMPTION = "consistency_30_is_best_day_share_of_total_profit"
NEW_ENTRY = "evaluation_consistency_store_fields"
OLD_ENTRY = "evaluation_daily_profit_percent_field"

SNAPSHOTS = {
    "intraday": {
        "url": (
            "https://apextraderfunding.com/help-center/evaluation-accounts-ea/"
            "intraday-trailing-drawdown-evaluations/"
        ),
        "quote": INTRA_FAQ_QUOTE,
        "snapshot_sha256": "c07282c0eecf409c11e4ae948ecb285e9ce4d0d64a6d62b588444b6406bd1b6e",
        "retrieved_at": "2026-11-22T01:39:30Z",
        "section": "FAQ: Why is there no consistency rule in the Evaluation?",
    },
    "eod": {
        "url": "https://apextraderfunding.com/help-center/eod-trailing-drawdown-accounts/eod-evaluations/",
        "quote": TABLE_QUOTE,
        "snapshot_sha256": "b66748ac193d77d668067c2177676f65f43eb7b8b684613311bdb7cb721cd829",
        "retrieved_at": "2026-11-22T01:36:04Z",
        "section": "Account Parameters table, Consistency row",
    },
}


def _product(path: Path) -> str:
    return "intraday" if "intraday" in path.name else "eod"


def _evaluation(raw: dict[str, object]) -> dict[str, object]:
    phases = raw["phases"]
    assert isinstance(phases, list)
    found = [phase for phase in phases if phase["phase_id"] == "evaluation"]
    assert len(found) == 1
    return found[0]


def _funded(raw: dict[str, object]) -> dict[str, object]:
    phases = raw["phases"]
    assert isinstance(phases, list)
    found = [phase for phase in phases if phase["phase_id"] == "funded"]
    assert len(found) == 1
    return found[0]


def _rule(phase: dict[str, object], key: str, rule_id: str) -> dict[str, object]:
    rules = phase[key]
    assert isinstance(rules, list)
    found = [rule for rule in rules if rule.get("rule_id") == rule_id]
    assert len(found) == 1, rule_id
    return found[0]


def _not_modeled(raw: dict[str, object], rule_id: str) -> dict[str, object]:
    entries = raw["not_modeled"]
    assert isinstance(entries, list)
    found = [entry for entry in entries if entry.get("rule") == rule_id]
    assert len(found) == 1, rule_id
    return found[0]


def test_the_90_v2_files_exist_at_version_2_and_only_confirmed_ones_are_verified() -> None:
    assert len(V1_FILES) == 90
    assert len(V2_FILES) == 90
    assert len(INTRADAY) == 48
    assert len(EOD) == 42
    for path in V2_FILES:
        ruleset = load_ruleset(path)
        assert ruleset.version == 2, path.name
        assert ruleset.verified is ((ruleset.ruleset_id, 2) in CONFIRMED_BY), path.name
        assert ruleset.verified is False, path.name
        assert ruleset.as_of == dt.date(2026, 11, 22), path.name
        assert ruleset.effective_from == dt.date(2026, 11, 22), path.name
        assert (APEX / f"{ruleset.ruleset_id}.v1.yaml").is_file(), path.name


@pytest.mark.parametrize("path", V2_FILES, ids=lambda path: path.stem)
def test_v1_to_v2_changes_only_the_evaluation_consistency_rule_and_its_note(path: Path) -> None:
    v1_path = path.with_name(path.name.replace(".v2.yaml", ".v1.yaml"))
    v1 = safe_load(v1_path.read_text(encoding="utf-8"))
    v2 = safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(v1, dict)
    assert isinstance(v2, dict)
    assert v1["version"] == 1
    assert v2["version"] == 2
    # The dates stay on the November snapshots: the only December observation was the owner's
    # live reading of the intraday FAQ on 2026-12-31, recorded in RESEARCH.md; nothing else was
    # re-read then, so a December as_of would claim a full re-read that did not happen.
    assert v1["as_of"] == v2["as_of"] == "2026-11-22"
    assert v1["effective_from"] == v2["effective_from"] == "2026-11-22"

    # The conflict and the evaluation pass condition are removed, the other conflicts stay.
    assert [c["conflict_id"] for c in v1["conflicts"]].count("evaluation_consistency") == 1
    assert "evaluation_consistency" not in {c["conflict_id"] for c in v2["conflicts"]}
    evaluation_v1 = _evaluation(v1)
    consistency = _rule(evaluation_v1, "pass_conditions", "consistency_eval")
    assert consistency["kind"] == "consistency"
    assert str(consistency["max_day_share"]) == "0.3"
    assert consistency["applies_to"] == "pass"
    assert consistency["window"] == "all_time"
    assert consistency["comparison"] == "<="
    assert consistency["action"] == "promote_phase"
    assert [a["name"] for a in consistency["assumptions"]] == [PA_CONSISTENCY_ASSUMPTION]
    assert "consistency_eval" not in {
        rule.get("rule_id")
        for phase in v2["phases"]
        for key in ("rules", "pass_conditions", "fees")
        for rule in phase.get(key, ())
    }
    assert PA_CONSISTENCY_ASSUMPTION not in path.read_text(encoding="utf-8")

    # The store fields move into ONE immaterial not_modeled entry, replacing the old field note.
    old_note = _not_modeled(v1, OLD_ENTRY)
    assert old_note["materiality"] == "immaterial"
    assert not any(entry.get("rule") == OLD_ENTRY for entry in v2["not_modeled"])
    entry = _not_modeled(v2, NEW_ENTRY)
    assert entry["materiality"] == "immaterial"
    assert entry["becomes_immaterial_if"] == (
        "becomes material if an official Apex page or platform rule states that evaluations "
        "enforce a consistency rule"
    )
    description = entry["description"]
    for quote in STORE_FIELD_QUOTES:
        assert quote in description
    assert "v1" in description
    assert "30%" in description
    assert HOME_QUOTE in description
    assert TABLE_QUOTE in description
    if _product(path) == "intraday":
        assert INTRA_FAQ_QUESTION in description
        assert INTRA_FAQ_QUOTE in description
    else:
        assert "no FAQ" in description
        assert "intraday evaluation page" in description
        assert INTRA_FAQ_QUOTE not in description
    source = entry["source"]
    expected = SNAPSHOTS[_product(path)]
    for key in ("url", "quote", "snapshot_sha256", "retrieved_at", "section"):
        assert source[key] == expected[key], (path.name, key)
    assert source["synthetic"] is False

    # The PA consistency rule and every other field are byte-for-byte the v1 value.
    funded = _funded(v2)
    payout_consistency = _rule(funded, "rules", "consistency_payout")
    assert str(payout_consistency["max_day_share"]) == "0.5"
    assert payout_consistency["applies_to"] == "payout"
    assert payout_consistency["window"] == "since_last_payout"
    assert payout_consistency["comparison"] == "<"
    assert payout_consistency["action"] == "block_payout"

    stripped_v1 = copy.deepcopy(v1)
    stripped_v2 = copy.deepcopy(v2)
    stripped_v1["version"] = stripped_v2["version"] = 0
    stripped_v1["conflicts"] = [
        c for c in stripped_v1["conflicts"] if c["conflict_id"] != "evaluation_consistency"
    ]
    stripped_v1_eval = _evaluation(stripped_v1)
    stripped_v1_eval["pass_conditions"] = [
        rule
        for rule in stripped_v1_eval["pass_conditions"]
        if rule["rule_id"] != "consistency_eval"
    ]
    stripped_v1["not_modeled"] = [
        entry for entry in stripped_v1["not_modeled"] if entry["rule"] != OLD_ENTRY
    ]
    stripped_v2["not_modeled"] = [
        entry for entry in stripped_v2["not_modeled"] if entry["rule"] != NEW_ENTRY
    ]
    assert stripped_v1 == stripped_v2, path.name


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


def _drive(
    ruleset: PropRuleset,
    phase_id: str,
    days: list[tuple[str, str, int]],
    *,
    payout_policy: str = "max_eligible",
) -> PropAccountOverlay:
    """Drive one phase over ``days`` (open, close balances and fills), one bar per rule-day."""
    phase = ruleset.phase(phase_id)
    n = len(days)
    close_ns = np.zeros(n, dtype=np.int64)
    for bar in range(n):
        close_ns[bar] = _T0 + bar * 24 * 60 * _MIN + _MIN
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


@pytest.mark.parametrize("kind", ["eod", "intraday"])
def test_v1_does_not_pass_when_one_day_makes_the_whole_target_and_v2_does(kind: str) -> None:
    """The $25K target is $1,500 over $25,000. A single +$1,500 day is 100% of total profit:
    v1's 30% best-day pass condition refuses it; v2 has no evaluation consistency rule and
    passes at that rule-day's close."""
    v1 = load_ruleset(APEX / f"apex-{kind}-25k.v1.yaml")
    v2 = load_ruleset(APEX / f"apex-{kind}-25k.v2.yaml")
    days = [("25000", "26500", 1)]
    refused = _drive(v1, "evaluation", days, payout_policy="none")
    assert refused.outcome == "running"
    assert refused.passed_at is None
    assert "pass" not in [event.kind for event in refused.events]
    passed = _drive(v2, "evaluation", days, payout_policy="none")
    assert passed.outcome == "pass"
    assert passed.passed_at == 0
    assert [event.kind for event in passed.events] == ["pass"]


@pytest.mark.parametrize("kind", ["eod", "intraday"])
def test_pa_consistency_blocks_a_payout_at_exactly_50_percent_and_allows_below(
    kind: str,
) -> None:
    """The $25K PA needs 5 profitable days of >= $100, a balance above the $26,100 safety net and
    a best day strictly below 50% of profit since the last payout.

    +$1,000, +$250, +$250, +$250, +$250: total $2,000, best day $1,000 = exactly 50% -> the
    payout is blocked although the balance ($27,000), withdrawable ($900) and 5 profitable days
    all qualify. +$1,000, +$250, +$250, +$250, +$251: total $2,001, best day $1,000 = 49.975% <
    50% -> the payout is $901 (the whole withdrawable, under the $1,000 cap) with a 100% split.
    """
    ruleset = load_ruleset(APEX / f"apex-{kind}-25k.v2.yaml")
    blocked = _drive(
        ruleset,
        "funded",
        [
            ("25000", "26000", 1),
            ("26000", "26250", 1),
            ("26250", "26500", 1),
            ("26500", "26750", 1),
            ("26750", "27000", 1),
        ],
    )
    assert blocked.outcome == "running"
    assert blocked.payouts == []
    assert blocked.withdrawn == 0
    allowed = _drive(
        ruleset,
        "funded",
        [
            ("25000", "26000", 1),
            ("26000", "26250", 1),
            ("26250", "26500", 1),
            ("26500", "26750", 1),
            ("26750", "27001", 1),
        ],
    )
    assert [(gross, net, rule) for _when, gross, net, rule in allowed.payouts] == [
        (901_000_000, 901_000_000, "payout")
    ]
    assert allowed.withdrawn == 901_000_000

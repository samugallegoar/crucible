"""The 20 MyFundedFutures v2 rulesets (2026-12-31, follows ADR-0119).

Values are typed from today's public pages (snapshots 20261231_*.html): NKD is removed from the
instruments, costs and instrument-list quote (the live list has no Nikkei row); the Rapid 50k
evaluation cap is 4 minis / 40 micros for new purchases (the 8 December 2026 note) and its funded
cap is the 4 / 40 row of the plans page, with the article's 5 minis reading as the sensitivity
scenario; the four Rapid files quote the evaluation table with its unmodelled w/ DLL column; the
four Pro files drop the obsolete `pro_buffer_withdrawal_while_in_buffer` entry and model the funded
"3 mini / 3 micro" contract row literally per instrument (the restrictive reading); - the three
Studio files are the renamed Signature 5k/10k/20k plans, re-sourced to the Signature guide with
the 80/20 base split (the 90/10 and 95/5 add-ons are recorded in RESEARCH.md, not modelled); each
declares conflict signature_evaluation_fee (plans-page list $233 / $467 / $125 selected vs the
guide's $140 / $280 / $75) with the 50% current promotion declared on the fee as
new_trader_50_off_first_evaluation.
6 v2 files (Rapid and Rapid EOD without DLL) were confirmed on 2026-12-31 (ADR-0107 section 2);
the other v2 files stay unverified and the v1 files are untouched siblings.

Engine runs below are hand-computed:
- Rapid 50k: the funded limit is 4 weighted contracts (primary) and 5 (conflict sensitivity):
  admit(5 ES) clips to 4, admit(41 MES) clips to 40 under the primary; the sensitivity admits
  5 ES and 50 MES (41 MES is not clipped).
- Pro 50k funded: a balance below the 2,100 buffer (51,900) and a balance exactly at the buffer
  (52,100) pay nothing; once the buffer is cleared with the 1,000 minimum withdrawable (53,100)
  the payout is 1,000 gross / 800 net at the 80/20 split.
- Pro funded per-instrument contract cap: 3 ES allowed, 4 ES clipped to 3; 3 MES allowed, 4 MES
  clipped to 3, while the evaluation weighted limit 3 admits 30 MES.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest

from crucible.data.exchange_fees import ParticipantProfile
from crucible.execution.interfaces import AccountMarks
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.promotions import resolve_promotions
from crucible.prop.rules_schema import (
    DailyLossRule,
    MaxContractsRule,
    PayoutRule,
    StaticDrawdownRule,
    TrailingDrawdownRule,
)
from crucible.prop.ruleset import PropRuleset, load_ruleset
from crucible.prop.scenarios import scenario, scenarios
from tests.prop_verified import CONFIRMED_BY

ROOT = Path(__file__).resolve().parents[2]
MFFU = ROOT / "rulesets" / "prop" / "mffu"
FILES = sorted(MFFU.glob("*.v2.yaml"))
INSTRUMENTS = {"ES", "NQ", "YM", "RTY", "MES", "MNQ", "MYM", "M2K"}
"""The 8 equity-index roots left in scope once NKD is removed: the instrument list still prices
ES/NQ/RTY at $4.68, YM at $5.76 and MES/MNQ/MYM/M2K at $1.90 per round trip."""
MICROS = {"MES", "MNQ", "MYM", "M2K"}

SIGNATURE_GUIDE = "dd65778abd97c372ccd2fd4d8223b3ae47927a3aad6b02d684d200c5aee62028"
PLANS_SIGNATURE = "e69a46fbc1ed54177eee14974ce2aea39008d837483bc309d04b55d245a84cca"
TODAY = {
    "029642074ca2ba984e31ffce17cdb361962df4230c685c18b1ffc1812a9af8dd": "2026-12-31T05:03:51Z",
    "046611b1701a17dd72200b4063aad200ae284b1f811ac6b21c1d42585f5fa175": "2026-12-31T05:04:33Z",
    "184cd5c0c672378c0ee3d1465300dbdedce10acac404b869150f86819b57fa94": "2026-12-31T05:04:50Z",
    "1a35992c57639e84c386b703760162d7cc0da777391b0779cf3a8dfb1d36b299": "2026-12-31T05:03:11Z",
    "20a9cab6b5eff32149bf8bc11a80f2b7a5926b33b9d365133a3109d8c4d1f1b2": "2026-12-31T05:03:29Z",
    "308c02c8ada0b208221eac9c51700669733998abde68b5535bdac915e828ccd1": "2026-12-31T05:03:22Z",
    "458910a7428ab47b30c1cfab003319bf5250f878bc0416d6454082db8ad5ce1c": "2026-12-31T05:04:22Z",
    "4a260ef577b0ff77743ae81e818772c9f834de2776f17886eb73809de3b2f5c1": "2026-12-31T05:04:26Z",
    "5195dd4b6a181a63206676e6a6302ae4cc4432eca106be85531ea634ef4e9bb6": "2026-12-31T05:03:33Z",
    "5280b0e59f76ebf1df6bff03c5390cc7d9774fe990e15f864393e8fc48cf584d": "2026-12-31T05:03:26Z",
    "59acb53cec77ebdd10165cee70dc233f5d14a2801c34ff499f0463cf1775a4a4": "2026-12-31T05:03:15Z",
    "6b0f461035b7b2aa3fb821073248c764f100f51973ab849c50279f9b94097c5f": "2026-12-31T05:04:12Z",
    "7082c97bba0d21ac9d103e3476b4390b09cb91de70cc32e39321f35aae0b2b14": "2026-12-31T05:04:05Z",
    "7b49588b95f3ee2b1f844224c62551bab4d7e1d18a9b8c8dc859f6d05f031038": "2026-12-31T05:03:58Z",
    "7df2a89b4b7d831ceee6d1dfd6843ea39b8f014a66a6335faede926183788d3a": "2026-12-31T05:04:43Z",
    "7e734a1b68693d3e5d8265695f111252c0e02b5197a42ee90169abf092b08a3d": "2026-12-31T05:04:01Z",
    "96edaffc7f2ec63833838df644f581ec7b1b8f499c8f5387ffa35af066a42eb1": "2026-12-31T05:03:04Z",
    "97b7217769576c8e4bda3008a34cd5f5da39896d0e23e553e2ebc915f1b3913a": "2026-12-31T05:04:15Z",
    "9e0fce1a4287f6591778cc679bdcb3189004b5481c9dfcffde2675ec85a76b15": "2026-12-31T05:02:57Z",
    "a6420f95081e5930e7beae0c281511bf84f310f2996d593ef1317b84daf9a1d1": "2026-12-31T05:03:40Z",
    "b132a2114d9c5deca4f1a132865ee16f600b3c2c5065c4129b9464b5a93176d5": "2026-12-31T05:03:07Z",
    "be5ce6a42a0ea029e2e1dc9ef3d0c5cb3c3faba057ff4d1ca22d052777868595": "2026-12-31T05:04:19Z",
    "d4626be5563a6eb3282e075d10baa375981366b4d7928f8b4c633d8683d84a2e": "2026-12-31T05:03:44Z",
    "d57d3c9016ba0e5792123bc318271688a20b6d77ec1358eacac35db2cff6393b": "2026-12-31T05:03:54Z",
    "d81900454d46d441cab82e3f6ee64e35d365008915173d25aff6beb873ac3250": "2026-12-31T05:04:29Z",
    "dd65778abd97c372ccd2fd4d8223b3ae47927a3aad6b02d684d200c5aee62028": "2026-12-31T05:04:40Z",
    "de60e9d5c84063eed3617ccf504690911480d2b3bae74141572b4b65436b2e16": "2026-12-31T05:03:47Z",
    "e20bee9bcfd2bdfb93c22076ed2b526f11427bedbbe23b56b0d8be36d3ad5948": "2026-12-31T05:04:53Z",
    "e69a46fbc1ed54177eee14974ce2aea39008d837483bc309d04b55d245a84cca": "2026-12-31T05:04:57Z",
    "e98a829c997d5bc8f80ce922359bcb1595350e8f0f63370ac0120d30f17f59d5": "2026-12-31T05:03:36Z",
    "ea153d42d20985b797b8a2b3b813d01400af04b83fd493d217b315cc00c40df7": "2026-12-31T05:04:46Z",
    "f4d77b14138272adeb36e31f3d4a00757cde4d8d37f3c5c7fee00421ac39319d": "2026-12-31T05:03:01Z",
    "f77eac692a713a9c592d38d3c68102aa68427038be59f4011e2012f6be74662e": "2026-12-31T05:03:19Z",
    "ff9ad045a2d2f0a3d3763771f023495d8e7b025b7fa93e9520a38179080e9951": "2026-12-31T05:04:08Z",
}

# Values typed from the 20261231 pages. `eval_contracts` / `funded_contracts` are a weighted
# `limit` or `pi:<per_instrument>`; `dd_kind` is trailing or static; None = no such rule.
EXPECTED = {
    "mffu-builder-25k": {
        "program": "Builder",
        "target": "1500",
        "dd": "1000",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "2",
        "funded_contracts": "2",
        "fee": "105.00",
        "eval_dll": "600",
        "funded_dll": "600",
        "min_days": 1,
        "cons_eval": None,
        "cons_funded": "0.5",
        "buffer": "1100",
        "min_usd": "250",
        "max_usd": "1000",
        "split": "0.8",
        "min_profit": "250",
        "max_payouts": 5,
        "first_payout_days": 2,
        "daily_cap": None,
        "inactivity": 7,
    },
    "mffu-builder-50k": {
        "program": "Builder",
        "target": "3000",
        "dd": "2000",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "4",
        "funded_contracts": "4",
        "fee": "153.00",
        "eval_dll": "1000",
        "funded_dll": "1000",
        "min_days": 1,
        "cons_eval": None,
        "cons_funded": "0.5",
        "buffer": "2100",
        "min_usd": "500",
        "max_usd": "2000",
        "split": "0.8",
        "min_profit": "500",
        "max_payouts": 5,
        "first_payout_days": 2,
        "daily_cap": None,
        "inactivity": 7,
    },
    "mffu-builder-50k-addon": {
        "program": "Builder (Add-On)",
        "target": "3000",
        "dd": "1500",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "4",
        "funded_contracts": "4",
        "fee": "125.00",
        "eval_dll": "1000",
        "funded_dll": "1000",
        "min_days": 1,
        "cons_eval": None,
        "cons_funded": "0.5",
        "buffer": "1600",
        "min_usd": "500",
        "max_usd": "2000",
        "split": "0.8",
        "min_profit": "500",
        "max_payouts": 5,
        "first_payout_days": 2,
        "daily_cap": None,
        "inactivity": 7,
    },
    "mffu-builder-100k": {
        "program": "Builder",
        "target": "6000",
        "dd": "3000",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "6",
        "funded_contracts": "6",
        "fee": "282.00",
        "eval_dll": "1750",
        "funded_dll": "1750",
        "min_days": 1,
        "cons_eval": None,
        "cons_funded": "0.5",
        "buffer": "3100",
        "min_usd": "1000",
        "max_usd": "3000",
        "split": "0.8",
        "min_profit": "1000",
        "max_payouts": 5,
        "first_payout_days": 2,
        "daily_cap": None,
        "inactivity": 7,
    },
    "mffu-builder-150k": {
        "program": "Builder",
        "target": "9000",
        "dd": "4500",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "9",
        "funded_contracts": "9",
        "fee": "398.00",
        "eval_dll": "2500",
        "funded_dll": "2500",
        "min_days": 1,
        "cons_eval": None,
        "cons_funded": "0.5",
        "buffer": "4600",
        "min_usd": "1500",
        "max_usd": "3500",
        "split": "0.8",
        "min_profit": "1500",
        "max_payouts": 5,
        "first_payout_days": 2,
        "daily_cap": None,
        "inactivity": 7,
    },
    "mffu-pro-50k": {
        "program": "Pro",
        "target": "3000",
        "dd": "2000",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "3",
        "funded_contracts": "pi:3",
        "fee": "265.00",
        "eval_dll": None,
        "funded_dll": None,
        "min_days": 2,
        "cons_eval": "0.5",
        "cons_funded": None,
        "buffer": "2100",
        "min_usd": "1000",
        "max_usd": "100000",
        "split": "0.8",
        "min_profit": "0",
        "max_payouts": None,
        "first_payout_days": 14,
        "daily_cap": None,
        "inactivity": 7,
    },
    "mffu-pro-50k-1day": {
        "program": "Pro (One Day add-on)",
        "target": "4000",
        "dd": "2000",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "3",
        "funded_contracts": "pi:3",
        "fee": "265.00",
        "eval_dll": None,
        "funded_dll": None,
        "min_days": 1,
        "cons_eval": None,
        "cons_funded": None,
        "buffer": "2100",
        "min_usd": "1000",
        "max_usd": "100000",
        "split": "0.8",
        "min_profit": "0",
        "max_payouts": None,
        "first_payout_days": 14,
        "daily_cap": None,
        "inactivity": 7,
    },
    "mffu-pro-100k": {
        "program": "Pro",
        "target": "6000",
        "dd": "3000",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "6",
        "funded_contracts": "pi:6",
        "fee": "401.00",
        "eval_dll": None,
        "funded_dll": None,
        "min_days": 2,
        "cons_eval": "0.5",
        "cons_funded": None,
        "buffer": "3100",
        "min_usd": "1000",
        "max_usd": "100000",
        "split": "0.8",
        "min_profit": "0",
        "max_payouts": None,
        "first_payout_days": 14,
        "daily_cap": None,
        "inactivity": 7,
    },
    "mffu-pro-150k": {
        "program": "Pro",
        "target": "9000",
        "dd": "4500",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "9",
        "funded_contracts": "pi:9",
        "fee": "557.00",
        "eval_dll": None,
        "funded_dll": None,
        "min_days": 2,
        "cons_eval": "0.5",
        "cons_funded": None,
        "buffer": "4600",
        "min_usd": "1000",
        "max_usd": "100000",
        "split": "0.8",
        "min_profit": "0",
        "max_payouts": None,
        "first_payout_days": 14,
        "daily_cap": None,
        "inactivity": 7,
    },
    "mffu-rapid-25k": {
        "program": "Rapid",
        "target": "1500",
        "dd": "1000",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "3",
        "funded_contracts": "3",
        "fee": "145.00",
        "eval_dll": None,
        "funded_dll": None,
        "min_days": 2,
        "cons_eval": "0.5",
        "cons_funded": None,
        "buffer": "1100",
        "min_usd": "500",
        "max_usd": "unknown",
        "split": "0.9",
        "min_profit": "0",
        "max_payouts": None,
        "first_payout_days": 1,
        "daily_cap": "10000",
        "inactivity": 7,
    },
    "mffu-rapid-50k": {
        "program": "Rapid",
        "target": "3000",
        "dd": "2000",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "4",
        "funded_contracts": "4",
        "fee": "209.00",
        "eval_dll": None,
        "funded_dll": None,
        "min_days": 2,
        "cons_eval": "0.5",
        "cons_funded": None,
        "buffer": "2100",
        "min_usd": "500",
        "max_usd": "unknown",
        "split": "0.9",
        "min_profit": "0",
        "max_payouts": None,
        "first_payout_days": 1,
        "daily_cap": "10000",
        "inactivity": 7,
    },
    "mffu-rapid-100k": {
        "program": "Rapid",
        "target": "6000",
        "dd": "3000",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "8",
        "funded_contracts": "8",
        "fee": "356.00",
        "eval_dll": None,
        "funded_dll": None,
        "min_days": 2,
        "cons_eval": "0.5",
        "cons_funded": None,
        "buffer": "3100",
        "min_usd": "500",
        "max_usd": "unknown",
        "split": "0.9",
        "min_profit": "0",
        "max_payouts": None,
        "first_payout_days": 1,
        "daily_cap": "10000",
        "inactivity": 7,
    },
    "mffu-rapid-150k": {
        "program": "Rapid",
        "target": "9000",
        "dd": "4500",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "10",
        "funded_contracts": "10",
        "fee": "463.00",
        "eval_dll": None,
        "funded_dll": None,
        "min_days": 2,
        "cons_eval": "0.5",
        "cons_funded": None,
        "buffer": "4600",
        "min_usd": "500",
        "max_usd": "unknown",
        "split": "0.9",
        "min_profit": "0",
        "max_payouts": None,
        "first_payout_days": 1,
        "daily_cap": "10000",
        "inactivity": 7,
    },
    "mffu-rapideod-25k": {
        "program": "Rapid EOD",
        "target": "1500",
        "dd": "1000",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "2",
        "funded_contracts": "2",
        "fee": "162.00",
        "eval_dll": None,
        "funded_dll": None,
        "min_days": 4,
        "cons_eval": "0.3",
        "cons_funded": None,
        "buffer": "1100",
        "min_usd": "500",
        "max_usd": "unlimited",
        "split": "0.9",
        "min_profit": "250",
        "max_payouts": None,
        "first_payout_days": 1,
        "daily_cap": "10000",
        "inactivity": 7,
    },
    "mffu-rapideod-25k-dll": {
        "program": "Rapid EOD (DLL add-on)",
        "target": "1500",
        "dd": "1000",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "2",
        "funded_contracts": "2",
        "fee": "162.00",
        "eval_dll": "500",
        "funded_dll": "500",
        "min_days": 4,
        "cons_eval": "0.3",
        "cons_funded": None,
        "buffer": "1100",
        "min_usd": "500",
        "max_usd": "unlimited",
        "split": "0.9",
        "min_profit": "250",
        "max_payouts": None,
        "first_payout_days": 1,
        "daily_cap": "10000",
        "inactivity": 7,
    },
    "mffu-rapideod-50k": {
        "program": "Rapid EOD",
        "target": "3000",
        "dd": "2000",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "3",
        "funded_contracts": "3",
        "fee": "275.00",
        "eval_dll": None,
        "funded_dll": None,
        "min_days": 4,
        "cons_eval": "0.3",
        "cons_funded": None,
        "buffer": "2100",
        "min_usd": "500",
        "max_usd": "unlimited",
        "split": "0.9",
        "min_profit": "500",
        "max_payouts": None,
        "first_payout_days": 1,
        "daily_cap": "10000",
        "inactivity": 7,
    },
    "mffu-rapideod-50k-dll": {
        "program": "Rapid EOD (DLL add-on)",
        "target": "3000",
        "dd": "2000",
        "dd_kind": "trailing_drawdown",
        "eval_contracts": "3",
        "funded_contracts": "3",
        "fee": "275.00",
        "eval_dll": "1000",
        "funded_dll": "1000",
        "min_days": 4,
        "cons_eval": "0.3",
        "cons_funded": None,
        "buffer": "2100",
        "min_usd": "500",
        "max_usd": "unlimited",
        "split": "0.9",
        "min_profit": "500",
        "max_payouts": None,
        "first_payout_days": 1,
        "daily_cap": "10000",
        "inactivity": 7,
    },
    "mffu-studio001-10k": {
        "program": "Signature 10k",
        "target": "1000",
        "dd": "500",
        "dd_kind": "static_drawdown",
        "eval_contracts": "1",
        "funded_contracts": "1",
        "fee": "233.00",
        "eval_dll": None,
        "funded_dll": None,
        "min_days": None,
        "cons_eval": None,
        "cons_funded": None,
        "buffer": "0",
        "min_usd": "250",
        "max_usd": "unlimited",
        "split": "0.8",
        "min_profit": "0",
        "max_payouts": None,
        "first_payout_days": None,
        "daily_cap": "5000",
        "inactivity": 7,
    },
    "mffu-studio002-20k": {
        "program": "Signature 20k",
        "target": "2000",
        "dd": "1000",
        "dd_kind": "static_drawdown",
        "eval_contracts": "2",
        "funded_contracts": "2",
        "fee": "467.00",
        "eval_dll": None,
        "funded_dll": None,
        "min_days": None,
        "cons_eval": None,
        "cons_funded": None,
        "buffer": "0",
        "min_usd": "250",
        "max_usd": "unlimited",
        "split": "0.8",
        "min_profit": "0",
        "max_payouts": None,
        "first_payout_days": None,
        "daily_cap": "10000",
        "inactivity": 7,
    },
    "mffu-studio003-5k": {
        "program": "Signature 5k",
        "target": "500",
        "dd": "250",
        "dd_kind": "static_drawdown",
        "eval_contracts": "0.5",
        "funded_contracts": "0.5",
        "fee": "125.00",
        "eval_dll": None,
        "funded_dll": None,
        "min_days": None,
        "cons_eval": None,
        "cons_funded": None,
        "buffer": "0",
        "min_usd": "100",
        "max_usd": "unlimited",
        "split": "0.8",
        "min_profit": "0",
        "max_payouts": None,
        "first_payout_days": None,
        "daily_cap": "2500",
        "inactivity": 7,
    },
}


def _rule(ruleset: PropRuleset, phase_id: str, rule_id: str):
    phase = ruleset.phase(phase_id)
    for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
        if rule.rule_id == rule_id:
            return rule
    raise AssertionError(f"{ruleset.ruleset_id}: no rule {phase_id}.{rule_id}")


def _find(ruleset: PropRuleset, phase_id: str, kind: str):
    phase = ruleset.phase(phase_id)
    for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
        if rule.kind == kind:
            return rule
    return None


def _sources(ruleset: PropRuleset):
    found = [ruleset.commissions.source]
    for phase in ruleset.phases:
        for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
            found.append(rule.source)
            found.extend(rule.supporting_sources)
            for promotion in getattr(rule, "promotions", ()):
                if promotion.source is not None:
                    found.append(promotion.source)
    for conflict in ruleset.conflicts:
        found.append(conflict.selected_source)
        found.extend(alt.source for alt in conflict.alternatives)
    found.extend(entry.source for entry in ruleset.not_modeled)
    return found


def _contracts(rule: MaxContractsRule) -> str:
    if rule.per_instrument is not None:
        return f"pi:{rule.per_instrument}"
    assert rule.limit is not None
    return str(rule.limit)


def test_the_twenty_v2_files_exist_at_version_2_and_only_confirmed_ones_are_verified() -> None:
    assert len(FILES) == 20
    for path in FILES:
        ruleset = load_ruleset(path)
        assert ruleset.version == 2
        assert ruleset.verified is ((ruleset.ruleset_id, 2) in CONFIRMED_BY), path.name
        assert ruleset.as_of == dt.date(2026, 12, 31), path.name
        assert ruleset.effective_from == dt.date(2026, 12, 31), path.name
        assert (MFFU / f"{ruleset.ruleset_id}.v1.yaml").is_file()


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_typed_values_match_todays_pages(path: Path) -> None:
    ruleset = load_ruleset(path)
    expected = EXPECTED[ruleset.ruleset_id]
    assert ruleset.program == expected["program"]
    studio = ruleset.ruleset_id.startswith("mffu-studio")
    assert {item.root for item in ruleset.instruments} == (MICROS if studio else INSTRUMENTS)
    weights = {item.root: str(item.contract_weight) for item in ruleset.instruments}
    assert all(weights[root] == "1" for root in ("ES", "NQ", "YM", "RTY") if root in weights)
    assert all(weights[root] == "0.1" for root in ("MES", "MNQ", "MYM", "M2K"))
    per_side = ruleset.commissions.per_side_usd
    assert set(per_side) == INSTRUMENTS
    for root, amount in per_side.items():
        want = "2.88" if root == "YM" else ("2.34" if root in {"ES", "NQ", "RTY"} else "0.95")
        assert str(amount) == want, (path.name, root)
    components = ruleset.commissions.components
    assert components.status("exchange") == "included"
    assert components.status("nfa") == "included"
    assert components.status("clearing") == "unknown"
    assert components.status("other") == "unknown"
    assert "NKD" not in ruleset.commissions.source.quote
    assert "Nikkei" not in ruleset.commissions.source.quote

    evaluation = ruleset.phase("evaluation")
    funded = ruleset.phase("funded")
    assert str(_rule(ruleset, "evaluation", "profit_target").amount_usd) == expected["target"]
    drawdown = next(
        rule
        for rule in evaluation.rules
        if isinstance(rule, TrailingDrawdownRule | StaticDrawdownRule)
    )
    assert drawdown.kind == expected["dd_kind"]
    assert str(drawdown.amount_usd) == expected["dd"]
    assert (
        _contracts(_rule(ruleset, "evaluation", "eval_max_contracts"))
        == (expected["eval_contracts"])
    )
    assert (
        _contracts(_rule(ruleset, "funded", "funded_max_contracts"))
        == (expected["funded_contracts"])
    )
    assert str(_rule(ruleset, "evaluation", "evaluation_fee").amount_usd) == expected["fee"]

    eval_dll = _find(ruleset, "evaluation", "daily_loss")
    funded_dll = _find(ruleset, "funded", "daily_loss")
    assert (str(eval_dll.amount_usd) if isinstance(eval_dll, DailyLossRule) else None) == (
        expected["eval_dll"]
    )
    assert (str(funded_dll.amount_usd) if isinstance(funded_dll, DailyLossRule) else None) == (
        expected["funded_dll"]
    )

    min_days = next((r for r in evaluation.pass_conditions if r.kind == "min_trading_days"), None)
    assert (min_days.days if min_days is not None else None) == expected["min_days"]
    eval_consistency = next(
        (r for r in evaluation.pass_conditions if r.kind == "consistency"), None
    )
    assert (
        str(eval_consistency.max_day_share) if eval_consistency is not None else None
    ) == expected["cons_eval"]
    funded_consistency = next((r for r in funded.rules if r.kind == "consistency"), None)
    assert (
        str(funded_consistency.max_day_share) if funded_consistency is not None else None
    ) == expected["cons_funded"]

    payout = _rule(ruleset, "funded", "payout")
    assert isinstance(payout, PayoutRule)
    assert str(payout.buffer_usd) == expected["buffer"]
    assert str(payout.min_usd) == expected["min_usd"]
    assert str(payout.max_usd) == expected["max_usd"]
    assert str(payout.split) == expected["split"]
    assert str(payout.min_profit_since_last_usd) == expected["min_profit"]
    assert payout.max_payouts == expected["max_payouts"]
    assert payout.first_payout_after_calendar_days == expected["first_payout_days"]

    cap = next((r for r in funded.rules if r.kind == "daily_profit_cap"), None)
    assert (str(cap.amount_usd) if cap is not None else None) == expected["daily_cap"]

    inactivity = _rule(ruleset, "funded", "funded_inactivity_7_calendar_days")
    assert inactivity.max_gap == expected["inactivity"]
    assert inactivity.unit == "calendar_days"
    assert not any(rule.kind == "news_restriction" for rule in evaluation.rules)


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_every_source_carries_todays_snapshot_and_hash(path: Path) -> None:
    ruleset = load_ruleset(path)
    raw = path.read_text(encoding="utf-8")
    assert "17589665-studio-plans-a-comprehensive-guide" not in raw
    assert "NKD:" not in raw
    sources = _sources(ruleset)
    assert sources
    for source in sources:
        assert source.synthetic is False, path.name
        assert source.snapshot_sha256 in TODAY, (path.name, source.section)
        stored = source.retrieved_at.strftime("%Y-%m-%dT%H:%M:%SZ")
        assert stored == TODAY[source.snapshot_sha256], (path.name, source.section)
        assert "Nikkei" not in source.quote
        assert "NKD" not in source.quote


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_nkd_is_gone_and_the_funded_rules_are_unchanged_in_count(path: Path) -> None:
    ruleset = load_ruleset(path)
    assert "NKD" not in {item.root for item in ruleset.instruments}
    assert "NKD" not in ruleset.commissions.per_side_usd
    # v1's eight funded rules/fees and every phase still load
    assert {phase.phase_id for phase in ruleset.phases} == {"evaluation", "funded"}


def test_the_rapid_50k_contract_limits_and_its_conflict_scenarios() -> None:
    ruleset = load_ruleset(MFFU / "mffu-rapid-50k.v2.yaml")
    evaluation = _rule(ruleset, "evaluation", "eval_max_contracts")
    funded = _rule(ruleset, "funded", "funded_max_contracts")
    assert evaluation.limit == Decimal("4")
    assert "December 8th, 2026" in evaluation.source.quote
    assert "4 mini /40 micro" in evaluation.source.quote
    assert funded.limit == Decimal("4")
    assert "4 / 40" in funded.source.quote

    (conflict,) = [
        item for item in ruleset.conflicts if item.conflict_id == "rapid_funded_contract_limit"
    ]
    assert conflict.selected_value == "4"
    assert [alt.value for alt in conflict.alternatives] == ["5"]
    assert "Max Contracts: 5 minis / 50 micros" in conflict.alternatives[0].source.quote
    assert "4 / 40" in conflict.selected_source.quote
    assert "scaling plan" in conflict.rationale
    assert [item.scenario_id for item in scenarios(ruleset)] == [
        "primary",
        "rapid_funded_lock_level#0",
        "rapid_funded_contract_limit#0",
    ]
    alternative = scenario(ruleset, "rapid_funded_contract_limit#0").ruleset
    assert _rule(alternative, "funded", "funded_max_contracts").limit == Decimal("5")

    scaling = next(
        entry
        for entry in ruleset.not_modeled
        if entry.rule == "funded_scaling_schedule_unpublished"
    )
    assert "5 contracts (5 minis OR 50 micros) due to the scaling plan" in scaling.source.quote
    assert "Entering 6 minis" in scaling.source.quote


@pytest.mark.parametrize(
    "name",
    [
        "mffu-rapid-25k.v2.yaml",
        "mffu-rapid-50k.v2.yaml",
        "mffu-rapid-100k.v2.yaml",
        "mffu-rapid-150k.v2.yaml",
    ],
)
def test_the_rapid_evaluation_quote_has_the_unmodelled_dll_column(name: str) -> None:
    ruleset = load_ruleset(MFFU / name)
    quote = _rule(ruleset, "evaluation", "eval_max_contracts").source.quote
    assert "w/ DLL" in quote
    # the files stay the variant WITHOUT the daily loss limit
    assert _find(ruleset, "evaluation", "daily_loss") is None
    assert _find(ruleset, "funded", "daily_loss") is None


@pytest.mark.parametrize(
    "name",
    [
        "mffu-rapid-25k.v2.yaml",
        "mffu-rapid-50k.v2.yaml",
        "mffu-rapid-100k.v2.yaml",
        "mffu-rapid-150k.v2.yaml",
    ],
)
def test_the_rapid_scaling_gap_quotes_todays_cross_instrument_example(name: str) -> None:
    ruleset = load_ruleset(MFFU / name)
    rules = {entry.rule for entry in ruleset.not_modeled}
    assert "funded_scaling_schedule_unpublished" in rules
    entry = next(e for e in ruleset.not_modeled if e.rule == "funded_scaling_schedule_unpublished")
    assert "Rapid 50k sim funded plan" in entry.source.quote
    assert "5 contracts (5 minis OR 50 micros)" in entry.source.quote


@pytest.mark.parametrize(
    "name",
    [
        "mffu-pro-50k.v2.yaml",
        "mffu-pro-50k-1day.v2.yaml",
        "mffu-pro-100k.v2.yaml",
        "mffu-pro-150k.v2.yaml",
    ],
)
def test_pro_buffer_withdrawal_is_modelled_not_an_unmodeled_gap(name: str) -> None:
    ruleset = load_ruleset(MFFU / name)
    assert not any(
        entry.rule == "pro_buffer_withdrawal_while_in_buffer" for entry in ruleset.not_modeled
    )
    payout = _rule(ruleset, "funded", "payout")
    quotes = " ".join(source.quote for source in payout.supporting_sources)
    assert "Withdrawal While in Buffer: No." in quotes
    assert "Buffer must be cleared to be eligible for a payout" in quotes
    assert "Withdrawal While in Buffer: No." in payout.description
    assert any(entry.rule == "payout_cadence_14_calendar_days" for entry in ruleset.not_modeled)
    assert payout.first_payout_after_calendar_days == 14


@pytest.mark.parametrize(
    ("name", "per_instrument"),
    [
        ("mffu-pro-50k.v2.yaml", 3),
        ("mffu-pro-50k-1day.v2.yaml", 3),
        ("mffu-pro-100k.v2.yaml", 6),
        ("mffu-pro-150k.v2.yaml", 9),
    ],
)
def test_pro_funded_contract_cap_is_the_literal_per_instrument_reading(
    name: str, per_instrument: int
) -> None:
    ruleset = load_ruleset(MFFU / name)
    rule = _rule(ruleset, "funded", "funded_max_contracts")
    assert rule.evidence == "assumption"
    assert rule.limit is None
    assert rule.per_instrument == per_instrument
    assert rule.assumption is not None
    assert rule.assumption.name == "pro_funded_micro_limit_literal_per_instrument"
    assert rule.assumption.assumption_kind == "provisional_conservative"
    assert f"{per_instrument} mini / {per_instrument} micro" in rule.source.quote
    assert "Scaling / Max Contracts" in rule.source.quote
    assert "Max Contacts" not in rule.source.quote
    assert "mimi" not in rule.source.quote


@pytest.mark.parametrize(
    "name",
    ["mffu-studio001-10k.v2.yaml", "mffu-studio002-20k.v2.yaml", "mffu-studio003-5k.v2.yaml"],
)
def test_studio_is_renamed_signature_and_sourced_from_the_signature_guide(name: str) -> None:
    ruleset = load_ruleset(MFFU / name)
    assert ruleset.program.startswith("Signature ")
    assert ruleset.ruleset_id.startswith("mffu-studio")
    fee = _rule(ruleset, "evaluation", "evaluation_fee")
    assert fee.source.url == "https://myfundedfutures.com/plans/signature"
    support = " ".join(source.quote for source in fee.supporting_sources)
    assert (
        "formerly released under Studio are now Signature 5k, Signature 10k and Signature 20k"
    ) in support
    assert any(conflict.conflict_id == "signature_evaluation_fee" for conflict in ruleset.conflicts)
    payout = _rule(ruleset, "funded", "payout")
    assert str(payout.split) == "0.8"
    assert "80/20" in payout.source.quote
    assert "90/10 or 95/5 available as add-ons" in payout.source.quote
    entries = {entry.rule: entry for entry in ruleset.not_modeled}
    assert "signature_evaluation_minimum_trading_days" in entries
    assert entries["signature_evaluation_minimum_trading_days"].materiality == "immaterial"
    assert "Minimum trading days 1" in (
        entries["signature_evaluation_minimum_trading_days"].source.quote
    )
    assert "signature_christmas_promo_no_daily_profit_cap" in entries
    assert entries["signature_christmas_promo_no_daily_profit_cap"].materiality == "material"
    assert "January" not in entries["signature_christmas_promo_no_daily_profit_cap"].source.quote
    assert "Jan 7 (ET)" in entries["signature_christmas_promo_no_daily_profit_cap"].source.quote
    # no minimum-trading-day rule was added: it would be inert
    evaluation = ruleset.phase("evaluation")
    assert not any(rule.kind == "min_trading_days" for rule in evaluation.pass_conditions)


@pytest.mark.parametrize(
    ("name", "primary", "alternative", "discounted"),
    [
        ("mffu-studio001-10k.v2.yaml", "233", "140", "116.50"),
        ("mffu-studio002-20k.v2.yaml", "467", "280", "233.50"),
        ("mffu-studio003-5k.v2.yaml", "125", "75", "62.50"),
    ],
)
def test_the_signature_fee_conflict_scenarios_charge_different_fees(
    name: str, primary: str, alternative: str, discounted: str
) -> None:
    """Primary = the plans-page struck-through list price; alternative = the guide price.

    The 50% current promotion is only a declared promotion: without a qualifying participant
    profile neither the primary scenario nor resolve_promotions applies it.
    """
    ruleset = load_ruleset(MFFU / name)
    (conflict,) = ruleset.conflicts
    assert conflict.conflict_id == "signature_evaluation_fee"
    assert conflict.rule_id == "evaluation_fee"
    assert conflict.field == "amount_usd"
    assert conflict.selected_value == primary
    assert [alt.value for alt in conflict.alternatives] == [alternative]
    assert conflict.selected_source.url == "https://myfundedfutures.com/plans/signature"
    assert primary in conflict.selected_source.quote
    assert "Based on current promotions" in conflict.selected_source.quote
    assert conflict.selected_source.snapshot_sha256 == PLANS_SIGNATURE
    assert conflict.alternatives[0].source.snapshot_sha256 == SIGNATURE_GUIDE
    assert alternative in conflict.alternatives[0].source.quote
    assert [item.scenario_id for item in scenarios(ruleset)] == [
        "primary",
        "signature_evaluation_fee#0",
    ]
    primary_fee = _rule(scenarios(ruleset)[0].ruleset, "evaluation", "evaluation_fee")
    alternative_fee = _rule(
        scenario(ruleset, "signature_evaluation_fee#0").ruleset, "evaluation", "evaluation_fee"
    )
    assert primary_fee.amount_usd == Decimal(primary)
    assert alternative_fee.amount_usd == Decimal(alternative)
    assert primary_fee.amount_usd != alternative_fee.amount_usd
    assert primary_fee.amount_usd != Decimal(discounted)
    from crucible.prop.attempt import _fees

    primary_charge = _fees(
        scenarios(ruleset)[0].ruleset,
        dt.date(2024, 1, 8),
        dt.date(2024, 1, 10),
        passed=False,
        resets_purchased=0,
    )
    alternative_charge = _fees(
        scenario(ruleset, "signature_evaluation_fee#0").ruleset,
        dt.date(2024, 1, 8),
        dt.date(2024, 1, 10),
        passed=False,
        resets_purchased=0,
    )
    assert primary_charge.evaluation_usd == Decimal(primary)
    assert alternative_charge.evaluation_usd == Decimal(alternative)
    assert primary_charge.evaluation_usd != alternative_charge.evaluation_usd

    base, outcome = resolve_promotions(ruleset, None)
    assert _rule(base, "evaluation", "evaluation_fee").amount_usd == Decimal(primary)
    assert outcome.applied == ()
    fee = _rule(ruleset, "evaluation", "evaluation_fee")
    assert [promotion.id for promotion in fee.promotions] == ["new_trader_50_off_first_evaluation"]
    promotion = fee.promotions[0]
    assert promotion.multiplier == Decimal("0.5")
    assert promotion.ends_on == "unknown"
    assert promotion.requires == {
        "account_purchase": "new",
        "discount_taken": "first_evaluation_50_off",
    }
    profile = ParticipantProfile.from_mapping(
        {
            "account_purchase": "new",
            "discount_taken": "first_evaluation_50_off",
            "purchase_date": "2026-12-31",
        }
    )
    promoted, outcome = resolve_promotions(ruleset, profile)
    assert _rule(promoted, "evaluation", "evaluation_fee").amount_usd == Decimal(discounted)
    assert "new_trader_50_off_first_evaluation" in outcome.applied_ids


def test_the_builder_150k_payout_cap_conflict_is_preserved() -> None:
    ruleset = load_ruleset(MFFU / "mffu-builder-150k.v2.yaml")
    (conflict,) = ruleset.conflicts
    assert conflict.conflict_id == "builder_150k_payout_cap"
    assert conflict.selected_value == "3500"
    assert [alt.value for alt in conflict.alternatives] == ["4500"]
    assert [item.scenario_id for item in scenarios(ruleset)] == [
        "primary",
        "builder_150k_payout_cap#0",
    ]


# ----------------------------------------------------------------- engine runs, hand-computed

_NS = 1_000_000_000
_MIN = 60 * _NS
_T0 = int(dt.datetime(2024, 1, 8, 15, 1, tzinfo=dt.UTC).timestamp()) * _NS
TICK = 12_500_000
MES_TICK = 1_250_000


def _marks(bar: int, balance: str, *, open_ns: int, close_ns: int, tick_micro: int = TICK):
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
        tick_micro=tick_micro,
    )


def _admit(ruleset: PropRuleset, phase_id: str, root: str, requested: int) -> int:
    tick = MES_TICK if root in {"MES", "MNQ", "MYM", "M2K"} else TICK
    overlay = PropAccountOverlay(
        ruleset=ruleset,
        phase=ruleset.phase(phase_id),
        root=root,
        tick_micro=tick,
        session_close_ns=np.zeros(2, dtype=np.int64),
        start_day=dt.date(2024, 1, 7),
        payout_policy="none",
    )
    marks = _marks(0, "50000", open_ns=_T0, close_ns=_T0 + _MIN, tick_micro=tick)
    assert overlay.begin_bar(0, marks) is None
    return overlay.admit(0, marks, requested)


def test_rapid_50k_funded_limit_is_4_minis_or_40_micros_and_one_more_is_clipped() -> None:
    ruleset = load_ruleset(MFFU / "mffu-rapid-50k.v2.yaml")
    assert _admit(ruleset, "funded", "ES", 4) == 4
    assert _admit(ruleset, "funded", "ES", 5) == 4  # one more mini is clipped
    assert _admit(ruleset, "funded", "MES", 40) == 40
    assert _admit(ruleset, "funded", "MES", 41) == 40  # one more micro is clipped


def test_the_rapid_50k_conflict_sensitivity_admits_5_minis_or_50_micros() -> None:
    primary = load_ruleset(MFFU / "mffu-rapid-50k.v2.yaml")
    alternative = scenario(primary, "rapid_funded_contract_limit#0").ruleset
    assert _admit(alternative, "funded", "ES", 5) == 5
    assert _admit(alternative, "funded", "MES", 50) == 50
    assert _admit(alternative, "funded", "MES", 51) == 50
    # the two scenarios really size the engine differently
    assert _admit(primary, "funded", "ES", 5) != _admit(alternative, "funded", "ES", 5)
    assert _admit(primary, "funded", "MES", 45) != _admit(alternative, "funded", "MES", 45)


def test_pro_funded_per_instrument_cap_clips_a_4th_mini_or_micro_but_evaluation_does_not() -> None:
    pro = load_ruleset(MFFU / "mffu-pro-50k.v2.yaml")
    assert _admit(pro, "funded", "ES", 3) == 3
    assert _admit(pro, "funded", "ES", 4) == 3
    assert _admit(pro, "funded", "MES", 3) == 3
    assert _admit(pro, "funded", "MES", 4) == 3
    # the evaluation's "3 mini / 30 micro" weighted cap still admits 30 micros
    assert _admit(pro, "evaluation", "MES", 30) == 30
    assert _admit(pro, "evaluation", "MES", 31) == 30


def _drive_funded(ruleset: PropRuleset, days: list[tuple[str, str, int]]) -> PropAccountOverlay:
    """Drive the funded phase over ``days`` (open, close balances, fills), one bar per day."""
    phase = ruleset.phase("funded")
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


def test_pro_payout_is_blocked_below_the_buffer_and_allowed_once_it_is_cleared() -> None:
    pro = load_ruleset(MFFU / "mffu-pro-50k.v2.yaml")
    # 13 flat days keep the 14-calendar-day gate closed; day 14 (index 13) is 51,900 (below the
    # 2,100 buffer), day 15 is 52,100 (exactly at the buffer, withdrawable 0), and day 16 is
    # 53,100 (profit 3,100; withdrawable 1,000 = minimum request) -> 1,000 gross / 800 net.
    days = [("50000", "50000", 1)] * 13 + [
        ("50000", "51900", 1),
        ("51900", "52100", 1),
        ("52100", "53100", 1),
    ]
    overlay = _drive_funded(pro, days)
    assert overlay.outcome == "running"
    assert [(gross, net, rule_id) for _when, gross, net, rule_id in overlay.payouts] == [
        (1_000_000_000, 800_000_000, "payout")
    ]
    assert overlay.withdrawn == 1_000_000_000

    # stop before the buffer is cleared: below the buffer and exactly at it both pay nothing
    below = _drive_funded(pro, [("50000", "50000", 1)] * 13 + [("50000", "51900", 1)])
    assert below.payouts == []
    assert below.withdrawn == 0
    at_buffer = _drive_funded(
        pro, [("50000", "50000", 1)] * 13 + [("50000", "51900", 1), ("51900", "52100", 1)]
    )
    assert at_buffer.payouts == []
    assert at_buffer.withdrawn == 0

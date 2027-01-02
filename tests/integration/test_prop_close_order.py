"""The close order, payouts and post-payout threshold tests (ADR-0126), hand-computed.

Every expected number is written out as arithmetic from the rule text:

- A forfeit is taken before the same close's pass and payout read the balance.
- The balance-keyed scaling and news-cap ladders read the balance AFTER the close's forfeit and
  payout; ``daily_loss.reference: prior_eod_balance`` also reads that post-close balance.
- A payout on a soft-locked day is recorded and the account stays locked until its reset.
- A payout_group shares its cycle state; ``count`` (``max_usd_by_payout`` / ``max_payouts``) is per
  path; an independent group is untouched.
- ``first_payout_after_calendar_days`` counts from the phase's first trade; no trade -> no payout.
- ``daily_profit_cap.promote_phase`` fires at profit >= cap; ``forfeit_excess`` takes only the
  excess above the cap.
- After a payout or a forfeit the loss thresholds are tested on the new balance at that close.
- With simultaneous close breaches a hard rule wins over a soft rule whatever the declaration order.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import numpy as np

from crucible.execution.interfaces import AccountMarks
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.ruleset import Attribution, PropRuleset

NS = 1_000_000_000
MIN = 60 * NS
TICK = 12_500_000
BALANCE = 25_000_000_000


def _source() -> dict[str, object]:
    return Attribution(
        url="https://example.invalid/synthetic-rules",
        quote="Synthetic rule value invented for a test, not a real firm's rule",
        snapshot_sha256="0" * 64,
        retrieved_at=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
        synthetic=True,
    ).model_dump(mode="json")


def _rule(rule: dict[str, object]) -> dict[str, object]:
    return {"source": _source(), "evidence": "official_quote", **rule}


def _ruleset(
    rules: list[dict[str, object]],
    *,
    pass_conditions: list[dict[str, object]] | None = None,
    starting: str = "25000",
    kind: str = "funded",
    fees: list[dict[str, object]] | None = None,
) -> PropRuleset:
    source = _source()
    return PropRuleset.model_validate(
        {
            "schema_version": 2,
            "ruleset_id": "synthetic-close-order",
            "version": 1,
            "firm": "SyntheticFirm A",
            "program": "Synthetic Evaluation",
            "account_size_usd": starting,
            "as_of": "2024-01-01",
            "effective_from": "2024-01-01",
            "instruments": [{"root": "ES", "contract_weight": "1"}],
            "reset": {"time": "17:00:00", "tz": "America/Chicago"},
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
                "source": source,
            },
            "phases": [
                {
                    "phase_id": "phase",
                    "kind": kind,
                    "starting_balance_usd": starting,
                    "rules": [_rule(rule) for rule in rules],
                    "pass_conditions": [_rule(rule) for rule in (pass_conditions or [])],
                    "fees": [_rule(rule) for rule in (fees or [])],
                }
            ],
        }
    )


def _marks(
    bar: int,
    balance: int,
    *,
    open_ns: int = 0,
    close_ns: int = 0,
    position: int = 0,
    open_ticks: int = 20_000,
    high_ticks: int = 20_000,
    low_ticks: int = 20_000,
    close_ticks: int = 20_000,
    cost_basis_ticks: int = 0,
    tick_micro: int = TICK,
) -> AccountMarks:
    return AccountMarks(
        bar=bar,
        open_time_ns=open_ns,
        close_time_ns=close_ns,
        open_ticks=open_ticks,
        high_ticks=high_ticks,
        low_ticks=low_ticks,
        close_ticks=close_ticks,
        position=position,
        balance_micro=balance,
        cost_basis_ticks=cost_basis_ticks,
        tick_micro=tick_micro,
    )


def _overlay(
    ruleset: PropRuleset,
    *,
    bars: int = 1,
    close_ns: list[int] | None = None,
    trade_dates: list[dt.date] | None = None,
    start_day: dt.date = dt.date(2024, 1, 8),
    payout_policy: str = "max_eligible",
) -> PropAccountOverlay:
    close = close_ns if close_ns is not None else [0] * bars
    return PropAccountOverlay(
        ruleset=ruleset,
        phase=ruleset.phases[0],
        root="ES",
        tick_micro=TICK,
        session_close_ns=np.asarray(close, dtype=np.int64),
        start_day=start_day,
        payout_policy=payout_policy,
        trade_date_ordinals=(
            None if trade_dates is None else [day.toordinal() for day in trade_dates]
        ),
    )


def _payout_rule(**extra: object) -> dict[str, object]:
    rule: dict[str, object] = {
        "kind": "payout",
        "rule_id": "pay",
        "window": "all_time",
        "buffer_usd": "0",
        "split": "1",
        "min_usd": "100",
        "max_usd": "1000",
        "comparison": ">=",
        "action": "withdraw",
        "threshold_after_payout": "unchanged",
    }
    rule.update(extra)
    return rule


# --------------------------------------------------------------------------------- B1


def test_a_forfeit_is_removed_before_the_same_close_pass_and_payout_read_the_balance() -> None:
    """Start 50,000, close 51,200 (+1,200); cap 1,000 forfeits 200 -> balance 51,000.

    The +1,100 target is NOT met on the post-forfeit 51,000 (51,000 < 51,100), and the payout's
    withdrawable is 51,000 - 50,000 = 1,000 (not the pre-forfeit 1,200).
    """
    ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "daily_profit_cap",
                    "rule_id": "cap",
                    "amount_usd": "1000",
                    "basis": "balance",
                    "evaluated": "eod",
                    "comparison": ">=",
                    "action": "forfeit_excess",
                }
            ),
            _payout_rule(max_usd="unlimited"),
        ],
        pass_conditions=[
            {
                "kind": "profit_target",
                "rule_id": "target",
                "amount_usd": "1100",
                "basis": "balance",
                "evaluated": "eod",
                "comparison": ">=",
                "action": "promote_phase",
            }
        ],
        starting="50000",
        kind="evaluation",
    )
    close_ns = 1_704_758_460 * NS
    overlay = _overlay(ruleset, close_ns=[close_ns])
    opening = _marks(0, 50_000_000_000, open_ns=close_ns - MIN, close_ns=close_ns)
    assert overlay.begin_bar(0, opening) is None
    overlay.fill(0, opening, 1, 20_000, "signal", int(opening.open_time_ns))
    closing = _marks(0, 51_200_000_000, open_ns=close_ns - MIN, close_ns=close_ns)
    assert overlay.end_bar(0, closing) is None
    assert overlay.outcome == "running"
    assert overlay.forfeited == 200_000_000
    assert overlay.payouts == [(close_ns, 1_000_000_000, 1_000_000_000, "pay")]
    assert not [event for event in overlay.events if event.kind == "pass"]


# --------------------------------------------------------------------------------- B2


def test_balance_ladders_and_prior_eod_balance_read_the_post_payout_balance() -> None:
    """Start 0, close 3,000; payout 2,500 leaves 500.

    Balance ladder floor 1, >=1,500 -> 2, >=2,500 -> 3: post-payout 500 takes the floor rung 1
    (not 3). The news cap ladder floor 0.1, >=1,500 -> 0.2, >=2,500 -> 0.3: 500 takes 0.1. The
    daily loss ``prior_eod_balance`` close snapshot is 500.
    """
    ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "scaling_plan",
                    "rule_id": "scale",
                    "steps": [
                        {"max_contracts": "1"},
                        {"min_balance_usd": "1500", "max_contracts": "2"},
                        {"min_balance_usd": "2500", "max_contracts": "3"},
                    ],
                    "evaluated": "eod",
                    "basis": "balance",
                    "comparison": ">=",
                    "action": "clip",
                }
            ),
            _rule(
                {
                    "kind": "news_restriction",
                    "rule_id": "news",
                    "event_types": ["CPI"],
                    "pre_minutes": 5,
                    "post_minutes": 5,
                    "scope": "new_entries",
                    "flatten": "none",
                    "effect": "contract_cap",
                    "cap_ladder": [
                        {"max_contracts": "0.1"},
                        {"min_balance_usd": "1500", "max_contracts": "0.2"},
                        {"min_balance_usd": "2500", "max_contracts": "0.3"},
                    ],
                    "comparison": ">=",
                    "action": "block_entries",
                }
            ),
            _rule(
                {
                    "kind": "daily_loss",
                    "rule_id": "dll",
                    "amount_usd": "100",
                    "reference": "prior_eod_balance",
                    "basis": "equity",
                    "evaluated": "eod",
                    "comparison": "<=",
                    "action": "fail",
                    "reset": {"time": "17:00:00", "tz": "America/Chicago"},
                }
            ),
            _payout_rule(buffer_usd="0", max_usd="2500", split="1"),
        ],
        starting="0",
    )
    close1 = 1_704_758_460 * NS
    close2 = close1 + 24 * 60 * MIN
    overlay = _overlay(
        ruleset,
        close_ns=[close1, close2],
        trade_dates=[dt.date(2024, 1, 8), dt.date(2024, 1, 9)],
    )
    opening = _marks(0, 0, open_ns=close1 - MIN, close_ns=close1)
    assert overlay.begin_bar(0, opening) is None
    overlay.fill(0, opening, 1, 20_000, "signal", int(opening.open_time_ns))
    closing = _marks(0, 3_000_000_000, open_ns=close1 - MIN, close_ns=close1)
    assert overlay.end_bar(0, closing) is None
    assert overlay.payouts == [(close1, 2_500_000_000, 2_500_000_000, "pay")]

    scaling = next(e for e in overlay.rules if e.kind == "scaling_plan")
    news = next(e for e in overlay.rules if e.kind == "news_restriction")
    daily = next(e for e in overlay.rules if e.kind == "daily_loss")
    assert scaling.next_limit == Decimal("1")
    assert news.next_limit == Decimal("0.1")
    assert daily.prior_close == 500_000_000

    day2 = _marks(1, 3_000_000_000, open_ns=close2 - MIN, close_ns=close2)
    assert overlay.begin_bar(1, day2) is None
    assert scaling.limit == Decimal("1")
    assert news.limit == Decimal("0.1")
    assert daily.reference == 500_000_000


def test_the_scaling_ladder_reads_the_balance_after_a_same_close_forfeit() -> None:
    """Start 0, close 3,100; cap 1,000 forfeits 2,100 -> post-forfeit 1,000 takes floor rung 1."""
    ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "scaling_plan",
                    "rule_id": "scale",
                    "steps": [
                        {"max_contracts": "1"},
                        {"min_balance_usd": "1500", "max_contracts": "2"},
                        {"min_balance_usd": "2500", "max_contracts": "3"},
                    ],
                    "evaluated": "eod",
                    "basis": "balance",
                    "comparison": ">=",
                    "action": "clip",
                }
            ),
            _rule(
                {
                    "kind": "daily_profit_cap",
                    "rule_id": "cap",
                    "amount_usd": "1000",
                    "basis": "balance",
                    "evaluated": "eod",
                    "comparison": ">=",
                    "action": "forfeit_excess",
                }
            ),
        ],
        starting="0",
    )
    close_ns = 1_704_758_460 * NS
    overlay = _overlay(ruleset, close_ns=[close_ns], payout_policy="none")
    opening = _marks(0, 0, open_ns=close_ns - MIN, close_ns=close_ns)
    assert overlay.begin_bar(0, opening) is None
    closing = _marks(0, 3_100_000_000, open_ns=close_ns - MIN, close_ns=close_ns)
    assert overlay.end_bar(0, closing) is None
    assert overlay.forfeited == 2_100_000_000
    scaling = next(e for e in overlay.rules if e.kind == "scaling_plan")
    assert scaling.next_limit == Decimal("1")


# --------------------------------------------------------------------------------- B3


def test_a_payout_on_a_soft_locked_day_is_recorded_and_the_lock_survives_the_reset() -> None:
    """Phase start 47,000, day opens at 50,000; a $1,000 soft daily loss locks at 49,000.

    The close at 49,500 is 2,500 above the 47,000 base, capped at 1,000 -> the payout is paid
    (raw 49,500 - 1,000), the account stays locked after the close, and the next rule-day's reset
    unlocks it without a no-op lifecycle transition.
    """
    ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "daily_loss",
                    "rule_id": "dll",
                    "amount_usd": "1000",
                    "reference": "day_start_balance",
                    "basis": "equity",
                    "evaluated": "intraday",
                    "comparison": "<=",
                    "action": "soft_lock_until_reset",
                    "reset": {"time": "17:00:00", "tz": "America/Chicago"},
                }
            ),
            _payout_rule(buffer_usd="0", max_usd="1000", split="1"),
        ],
        starting="47000",
    )
    open1 = 1_704_758_400 * NS
    close1 = open1 + MIN
    open2 = close1 + 24 * 60 * MIN
    close2 = open2 + MIN
    overlay = _overlay(
        ruleset,
        close_ns=[close1, close2],
        trade_dates=[dt.date(2024, 1, 8), dt.date(2024, 1, 9)],
    )
    book = _marks(0, 50_000_000_000, open_ns=open1, close_ns=close1)
    assert overlay.begin_bar(0, book) is None
    # tick value 1.00 in this synthetic mark: (19,000 - 20,000) * 1.00 = -1,000 -> equity 49,000
    at_breach = _marks(
        0,
        50_000_000_000,
        open_ns=open1,
        close_ns=close1,
        position=1,
        cost_basis_ticks=20_000,
        tick_micro=1_000_000,
    )
    overlay.fill(0, at_breach, 1, 19_000, "signal", open1 + 1)
    assert overlay.locked_by == "dll"
    closing = _marks(0, 49_500_000_000, open_ns=open1, close_ns=close1)
    assert overlay.end_bar(0, closing) is None
    assert overlay.outcome == "running"
    assert overlay.payouts == [(close1, 1_000_000_000, 1_000_000_000, "pay")]
    assert overlay.locked_by == "dll"
    assert overlay.lifecycle.state == "funded_locked_until_reset"

    next_day = _marks(1, 49_500_000_000, open_ns=open2, close_ns=close2)
    assert overlay.begin_bar(1, next_day) is None
    assert overlay.locked_by is None
    assert overlay.lifecycle.state == "funded_active"
    assert [event.kind for event in overlay.events if event.kind == "unlock"] == ["unlock"]


# --------------------------------------------------------------------------------- B4


def test_payout_group_paths_share_cycle_state_but_count_is_per_path() -> None:
    """Group g1 has paths a (cap ladder 500/1,500) and b (cap 2,000); group g2 has c.

    Day 1 close 30,000 (profit 5,000 over the 25,000 start): b pays 2,000 (larger net). The group
    resets both paths' last-payout anchors to day 1 and balance 28,000, but ``count`` is per path:
    b = 1, a = 0 (a's 500 rung stays its first). c, blocked by its 5-day cadence, is untouched.
    Day 2 is a loss (-1,000) after the day-1 payout: the shared window excludes day 1, so neither
    path a nor b can pay on day 2 (the stale-window bug would let a pay 500).
    """
    ruleset = _ruleset(
        [
            _payout_rule(
                rule_id="a",
                payout_group="g1",
                max_usd="100000",
                max_usd_by_payout=["500", "1500"],
                window="since_last_payout",
                min_profitable_days=1,
                min_day_profit_usd="0.01",
                split="1",
            ),
            _payout_rule(
                rule_id="b",
                payout_group="g1",
                max_usd="2000",
                window="since_last_payout",
                min_profitable_days=1,
                min_day_profit_usd="0.01",
                split="1",
            ),
            _payout_rule(
                rule_id="c",
                payout_group="g2",
                max_usd="300",
                min_days_since_last=5,
                split="1",
            ),
        ],
        starting="25000",
    )
    close1 = 1_704_758_460 * NS
    close2 = close1 + 24 * 60 * MIN
    overlay = _overlay(
        ruleset,
        close_ns=[close1, close2],
        trade_dates=[dt.date(2024, 1, 8), dt.date(2024, 1, 9)],
    )
    open1 = _marks(0, 25_000_000_000, open_ns=close1 - MIN, close_ns=close1)
    assert overlay.begin_bar(0, open1) is None
    overlay.fill(0, open1, 1, 20_000, "signal", int(open1.open_time_ns))
    assert (
        overlay.end_bar(0, _marks(0, 30_000_000_000, open_ns=close1 - MIN, close_ns=close1)) is None
    )
    assert overlay.payouts == [(close1, 2_000_000_000, 2_000_000_000, "b")]

    by_id = {e.rule_id: e for e in overlay.payouts_rules}
    assert (by_id["a"].count, by_id["b"].count) == (0, 1)
    assert by_id["a"].last_payout_day == 20240108
    assert by_id["a"].last_payout_balance == 28_000_000_000
    assert by_id["a"].base == 25_000_000_000  # threshold_after_payout unchanged
    assert by_id["b"].last_payout_day == 20240108
    assert by_id["b"].last_payout_balance == 28_000_000_000
    assert by_id["c"].count == 0
    assert by_id["c"].last_payout_day is None
    assert by_id["c"].base == 25_000_000_000

    open2 = _marks(1, 30_000_000_000, open_ns=close2 - MIN, close_ns=close2)
    assert overlay.begin_bar(1, open2) is None
    assert (
        overlay.end_bar(1, _marks(1, 29_000_000_000, open_ns=close2 - MIN, close_ns=close2)) is None
    )
    assert len(overlay.payouts) == 1


# --------------------------------------------------------------------------------- B5


def test_first_payout_calendar_days_count_from_the_first_trade_and_restore() -> None:
    """Start 25,000 on Jan 8, first payout gate 1 calendar day.

    Jan 8: no trade -> no payout. Jan 9: first trade on Jan 9, close 26,000 -> calendar days
    (Jan 9 - Jan 9) = 0 < 1, blocked. Jan 10: Apr ... 1 calendar day since Jan 9 -> withdrawable
    26,500 - 25,000 = 1,500, capped at 1,000 -> 1,000 gross / 1,000 net (split 1). The restored
    copy at the end of Jan 9 takes the same Jan 10 payout.
    """
    ruleset = _ruleset(
        [
            _payout_rule(
                first_payout_after_calendar_days=1,
                buffer_usd="0",
                max_usd="1000",
                split="1",
            )
        ],
        starting="25000",
    )
    days = [dt.date(2024, 1, 8), dt.date(2024, 1, 9), dt.date(2024, 1, 10)]
    closes = [1_704_758_460 * NS + i * 24 * 60 * MIN for i in range(3)]
    overlay = _overlay(ruleset, close_ns=closes, trade_dates=days)
    for bar in range(3):
        opening = _marks(bar, 25_000_000_000, open_ns=closes[bar] - MIN, close_ns=closes[bar])
        assert overlay.begin_bar(bar, opening) is None
        if bar == 1:
            overlay.fill(bar, opening, 1, 20_000, "signal", int(opening.open_time_ns))
        closing = _marks(
            bar,
            26_000_000_000 if bar <= 1 else 26_500_000_000,
            open_ns=closes[bar] - MIN,
            close_ns=closes[bar],
        )
        assert overlay.end_bar(bar, closing) is None
        if bar == 0:
            assert overlay.payouts == []
            assert overlay.snapshot()["first_trade_date"] is None
        elif bar == 1:
            assert overlay.payouts == []
            assert overlay.snapshot()["first_trade_date"] == dt.date(2024, 1, 9).toordinal()
    assert overlay.payouts == [(closes[2], 1_000_000_000, 1_000_000_000, "pay")]

    # snapshot/restore at the end of Jan 9 preserves the first-trade anchor
    restored = _overlay(ruleset, close_ns=closes, trade_dates=days)
    restored.restore(overlay.snapshot())
    assert restored.snapshot() == overlay.snapshot()
    assert restored.snapshot()["first_trade_date"] == dt.date(2024, 1, 9).toordinal()


# --------------------------------------------------------------------------------- B6


def test_promote_phase_fires_at_the_cap_and_forfeit_excess_takes_only_the_excess() -> None:
    """Cap 6,000 promote_phase: close 31,000 from 25,000 is +6,000 -> pass; one micro below is not.

    Cap 1,000 forfeit_excess: close 26,000 is +1,000 -> excess 0, nothing forfeited; one micro
    above -> exactly 1 micro forfeited.
    """
    promote = _ruleset(
        [
            _rule(
                {
                    "kind": "daily_profit_cap",
                    "rule_id": "cap",
                    "amount_usd": "6000",
                    "basis": "balance",
                    "evaluated": "eod",
                    "comparison": ">=",
                    "action": "promote_phase",
                }
            )
        ],
        starting="25000",
    )

    def drive(ruleset: PropRuleset, close_balance: int) -> PropAccountOverlay:
        close_ns = 1_704_758_460 * NS
        overlay = _overlay(ruleset, close_ns=[close_ns], payout_policy="none")
        opening = _marks(0, 25_000_000_000, open_ns=close_ns - MIN, close_ns=close_ns)
        assert overlay.begin_bar(0, opening) is None
        overlay.end_bar(0, _marks(0, close_balance, open_ns=close_ns - MIN, close_ns=close_ns))
        return overlay

    exact = drive(promote, 31_000_000_000)
    assert exact.outcome == "pass"
    assert [event.kind for event in exact.events if event.kind == "promote_phase"] == [
        "promote_phase"
    ]
    below = drive(promote, 30_999_999_999)
    assert below.outcome == "running"
    assert not [event for event in below.events if event.kind == "promote_phase"]

    forfeit = _ruleset(
        [
            _rule(
                {
                    "kind": "daily_profit_cap",
                    "rule_id": "cap",
                    "amount_usd": "1000",
                    "basis": "balance",
                    "evaluated": "eod",
                    "comparison": ">=",
                    "action": "forfeit_excess",
                }
            )
        ],
        starting="25000",
    )
    at_cap = drive(forfeit, 26_000_000_000)
    assert at_cap.forfeited == 0
    above = drive(forfeit, 26_000_000_001)
    assert above.forfeited == 1


# --------------------------------------------------------------------------------- B7


def test_a_forfeit_that_leaves_the_balance_at_the_locked_threshold_fails_at_that_close() -> None:
    """Start 25,000; trailing lock at start+100 = 25,100 triggers at the 26,000 close (+1,000).

    Cap 100 forfeits 900 -> rule-visible balance 25,100 <= 25,100: the hard trailing rule fails
    at that close's timestamp, not on the next fill.
    """
    ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "trailing_drawdown",
                    "rule_id": "mll",
                    "amount_usd": "2000",
                    "mode": "eod",
                    "evaluated": "intraday",
                    "basis": "equity",
                    "hwm_basis": "balance",
                    "comparison": "<=",
                    "action": "fail",
                    "lock": {
                        "on": ["hwm"],
                        "at_offset_usd": "100",
                        "locked_offset_usd": "100",
                    },
                }
            ),
            _rule(
                {
                    "kind": "daily_profit_cap",
                    "rule_id": "cap",
                    "amount_usd": "100",
                    "basis": "balance",
                    "evaluated": "eod",
                    "comparison": ">=",
                    "action": "forfeit_excess",
                }
            ),
        ],
        starting="25000",
    )
    close_ns = 1_704_758_460 * NS
    overlay = _overlay(ruleset, close_ns=[close_ns], payout_policy="none")
    opening = _marks(0, 25_000_000_000, open_ns=close_ns - MIN, close_ns=close_ns)
    assert overlay.begin_bar(0, opening) is None
    action = overlay.end_bar(
        0, _marks(0, 26_000_000_000, open_ns=close_ns - MIN, close_ns=close_ns)
    )
    assert action is not None
    assert action.kind == "close_account"
    assert overlay.forfeited == 900_000_000
    assert overlay.outcome == "fail"
    assert overlay.breached_rule == "mll"
    assert overlay.breach_time_ns == close_ns


def test_a_payout_below_the_locked_threshold_fails_and_still_counts() -> None:
    """Start 25,000; first-payout lock at 25,100; close 25,600 pays 600 -> balance 25,000 <= 25,100.

    The payout is recorded and the account fails at that close.
    """
    ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "trailing_drawdown",
                    "rule_id": "mll",
                    "amount_usd": "2000",
                    "mode": "eod",
                    "evaluated": "intraday",
                    "basis": "equity",
                    "hwm_basis": "balance",
                    "comparison": "<=",
                    "action": "fail",
                    "lock": {"on": ["first_payout"], "locked_offset_usd": "100"},
                }
            ),
            _payout_rule(buffer_usd="0", max_usd="600", split="1"),
        ],
        starting="25000",
    )
    close_ns = 1_704_758_460 * NS
    overlay = _overlay(ruleset, close_ns=[close_ns])
    opening = _marks(0, 25_000_000_000, open_ns=close_ns - MIN, close_ns=close_ns)
    assert overlay.begin_bar(0, opening) is None
    overlay.fill(0, opening, 1, 20_000, "signal", int(opening.open_time_ns))
    action = overlay.end_bar(
        0, _marks(0, 25_600_000_000, open_ns=close_ns - MIN, close_ns=close_ns)
    )
    assert action is not None
    assert action.kind == "close_account"
    assert overlay.payouts == [(close_ns, 600_000_000, 600_000_000, "pay")]
    assert overlay.outcome == "fail"
    assert overlay.breached_rule == "mll"
    assert overlay.breach_time_ns == close_ns


# --------------------------------------------------------------------------------- B8


def test_a_hard_close_breach_wins_over_a_soft_one_declared_first() -> None:
    """Start 50,000; close 48,000 crosses both the soft DLL (49,000) and the hard static (49,000).

    Declaration order is soft first, but the hard failure is recorded (``static``), no lock event
    is appended, and the breach time is the close's timestamp.
    """
    ruleset = _ruleset(
        [
            _rule(
                {
                    "kind": "daily_loss",
                    "rule_id": "soft_dll",
                    "amount_usd": "1000",
                    "reference": "day_start_balance",
                    "basis": "equity",
                    "evaluated": "eod",
                    "comparison": "<=",
                    "action": "soft_lock_until_reset",
                    "reset": {"time": "17:00:00", "tz": "America/Chicago"},
                }
            ),
            _rule(
                {
                    "kind": "static_drawdown",
                    "rule_id": "static",
                    "amount_usd": "1000",
                    "basis": "equity",
                    "evaluated": "eod",
                    "comparison": "<=",
                    "action": "fail",
                }
            ),
        ],
        starting="50000",
    )
    close_ns = 1_704_758_460 * NS
    overlay = _overlay(ruleset, close_ns=[close_ns], payout_policy="none")
    opening = _marks(0, 50_000_000_000, open_ns=close_ns - MIN, close_ns=close_ns)
    assert overlay.begin_bar(0, opening) is None
    action = overlay.end_bar(
        0, _marks(0, 48_000_000_000, open_ns=close_ns - MIN, close_ns=close_ns)
    )
    assert action is not None
    assert action.kind == "close_account"
    assert overlay.outcome == "fail"
    assert overlay.breached_rule == "static"
    assert overlay.breach_time_ns == close_ns
    assert not [event for event in overlay.events if event.kind == "lock"]
    assert [event.rule_id for event in overlay.events if event.kind == "breach"] == ["static"]


def test_a_withdrawal_is_subtracted_once_in_the_gap_test_of_a_later_open() -> None:
    """Floor 25,000 - 2,000 = 23,000. Ledger 27,500 - 3,000 withdrawn = 24,500 visible, long 1 at
    20,000 ticks: the room is 1,500.00 = 120 ticks of 12.50, so the breach price is 19,880.

    An open at 20,000 must not fail (subtracting the 3,000 twice would read 21,500 < 23,000); an
    open at 19,881 does not fail either, and an open at 19,880 does.
    """
    rules: list[dict[str, object]] = [
        {
            "kind": "static_drawdown",
            "rule_id": "static",
            "amount_usd": "2000",
            "basis": "equity",
            "evaluated": "intraday",
            "comparison": "<=",
            "action": "fail",
        }
    ]
    for withdrawn, forfeited in ((3_000_000_000, 0), (0, 3_000_000_000)):
        for open_ticks, outcome in ((20_000, "running"), (19_881, "running"), (19_880, "fail")):
            overlay = _overlay(_ruleset(rules))
            overlay.withdrawn = withdrawn
            overlay.forfeited = forfeited
            marks = _marks(
                0, 27_500_000_000, position=1, cost_basis_ticks=20_000, open_ticks=open_ticks
            )
            assert [b.price_ticks for b in overlay.breach_prices(0, marks)] == [19_880]
            action = overlay.begin_bar(0, marks)
            assert overlay.outcome == outcome, (withdrawn, forfeited, open_ticks)
            assert (action is None) == (outcome == "running")

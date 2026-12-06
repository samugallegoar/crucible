"""A phase passes only when EVERY pass condition holds where every one of them can be evaluated.

ADR-0106 section 3 step 8 and ADR-0107 section 9: an ``evaluated: eod`` pass condition is a test of
the closed rule-day, so a phase that carries one can pass only at the rule-day's last bar. A pass
condition that declares no frequency (``min_trading_days``) is read at every close, but reading it
early must not allow a pass while the EOD target is unmet -- the defect that made an attempt pass on
the first bar of its Nth rule-day at any balance.

The synthetic $50,000 phase below carries a $1,000 ``evaluated: eod`` target and a two-day minimum
whose day test is one executed trade. The overlay is driven directly (no market data): each rule-day
is two bars, the second one ending at the session's scheduled close. Balances are hand-written
strings, never derived from the engine.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

import numpy as np

from crucible.execution.interfaces import AccountMarks
from crucible.prop import rules as rl
from crucible.prop.overlay import PropAccountOverlay
from crucible.prop.ruleset import Attribution, PropRuleset

NS = 1_000_000_000
MINUTE = 60 * NS
HOUR = 60 * MINUTE
TICK = 12_500_000
CHICAGO = ZoneInfo("America/Chicago")
BARS_PER_DAY = 2
FIRST_OPEN_NS = int(dt.datetime(2024, 1, 8, 12, 0, tzinfo=CHICAGO).timestamp()) * NS
DAY_NS = 24 * HOUR


def _source() -> dict[str, object]:
    return Attribution(
        url="https://example.invalid/synthetic-rules",
        quote="Synthetic rule value invented for a test, not a real firm's rule",
        snapshot_sha256="0" * 64,
        retrieved_at=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
        synthetic=True,
    ).model_dump(mode="json")


def _ruleset(*, evaluated: str | None, minimum_days: bool, target_usd: str = "1000") -> PropRuleset:
    """One evaluation phase: an (optional) target of the given frequency and an optional minimum."""
    source = _source()
    pass_conditions: list[dict[str, object]] = []
    if evaluated is not None:
        pass_conditions.append(
            {
                "kind": "profit_target",
                "rule_id": "target",
                "amount_usd": target_usd,
                "basis": "balance",
                "evaluated": evaluated,
                "comparison": ">=",
                "action": "promote_phase",
                "require_flat": False,
                "source": source,
                "evidence": "official_quote",
            }
        )
    if minimum_days:
        pass_conditions.append(
            {
                "kind": "min_trading_days",
                "rule_id": "min_days",
                "days": 2,
                "unit": "trading_days",
                "day_counts_if": {"min_trades": 1},
                "comparison": ">=",
                "action": "promote_phase",
                "source": source,
                "evidence": "official_quote",
            }
        )
    return PropRuleset.model_validate(
        {
            "schema_version": 2,
            "ruleset_id": "synthetic-pass-every-condition",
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
                    "phase_id": "evaluation",
                    "kind": "evaluation",
                    "starting_balance_usd": "50000",
                    "rules": [],
                    "pass_conditions": pass_conditions,
                    "fees": [],
                }
            ],
        }
    )


EOD_TARGET_AND_MIN_DAYS = _ruleset(evaluated="eod", minimum_days=True)
INTRADAY_TARGET_AND_MIN_DAYS = _ruleset(evaluated="intraday", minimum_days=True)
EOD_TARGET_ONLY = _ruleset(evaluated="eod", minimum_days=False)


class _Drive:
    """Drive an overlay over rule-days of two bars, the second one at the scheduled close."""

    def __init__(self, ruleset: PropRuleset, days: int) -> None:
        self.bars = days * BARS_PER_DAY
        closes = np.zeros(self.bars, dtype=np.int64)
        for day in range(days):
            closes[day * BARS_PER_DAY + BARS_PER_DAY - 1] = (
                FIRST_OPEN_NS + day * DAY_NS + BARS_PER_DAY * HOUR
            )
        self.closes = closes
        self.overlay = PropAccountOverlay(
            ruleset=ruleset,
            phase=ruleset.phases[0],
            root="ES",
            tick_micro=TICK,
            session_close_ns=closes,
            start_day=dt.date(2024, 1, 7),
        )
        self.marks: list[AccountMarks] = []

    def bar(self, day: int, slot: int, balance: str) -> AccountMarks:
        """One bar: the day's first bar books a trade so the day counts; ``slot`` 1 is the close."""
        index = day * BARS_PER_DAY + slot
        open_ns = FIRST_OPEN_NS + day * DAY_NS + slot * HOUR
        close_ns = open_ns + 30 * MINUTE
        if self.closes[index] != 0:
            close_ns = int(self.closes[index])
        marks = AccountMarks(
            bar=index,
            open_time_ns=open_ns,
            close_time_ns=close_ns,
            open_ticks=20_000,
            high_ticks=20_000,
            low_ticks=20_000,
            close_ticks=20_000,
            position=0,
            balance_micro=rl.micro(Decimal(balance)),
            cost_basis_ticks=0,
            tick_micro=TICK,
        )
        self.marks.append(marks)
        assert self.overlay.begin_bar(index, marks) is None
        if slot == 0:
            self.overlay.fill(index, marks, 1, 20_000, "entry", open_ns)
        self.overlay.end_bar(index, marks)
        return marks

    def pass_bars(self) -> list[int]:
        return [event.bar for event in self.overlay.events if event.kind == "pass"]


def test_an_eod_target_is_never_skipped_by_an_intraday_minimum_days_condition() -> None:
    """Below the target at every intraday close: the attempt must not pass, however many days
    have closed. It passes at the close of the first rule-day where both conditions hold."""
    drive = _Drive(EOD_TARGET_AND_MIN_DAYS, days=3)
    drive.bar(0, 0, "49958.50")
    drive.bar(0, 1, "49958.50")  # day 1 closes counting
    drive.bar(1, 0, "49958.50")
    drive.bar(1, 1, "49958.50")  # day 2 closes counting: the minimum now holds
    # the defect: the first bar of day 3 would pass here at a $41.50 LOSS
    drive.bar(2, 0, "49958.50")
    assert drive.overlay.outcome == "running"
    assert drive.pass_bars() == []
    # the close of day 3 reaches $51,000.00: both conditions hold at a point that can read both
    drive.bar(2, 1, "51000.00")
    assert drive.overlay.outcome == "pass"
    assert drive.pass_bars() == [5]


def test_every_intraday_pass_condition_still_passes_intraday() -> None:
    """With no ``evaluated: eod`` condition in the phase, all of them are readable at any close:
    the attempt passes on the first bar of the third rule-day when both hold."""
    drive = _Drive(INTRADAY_TARGET_AND_MIN_DAYS, days=3)
    drive.bar(0, 0, "50000.00")
    drive.bar(0, 1, "50000.00")
    drive.bar(1, 0, "50000.00")
    drive.bar(1, 1, "50000.00")
    drive.bar(2, 0, "51000.00")
    assert drive.overlay.outcome == "pass"
    assert drive.pass_bars() == [4]


def test_an_eod_target_alone_passes_only_at_the_close() -> None:
    """The control: over the target from the first intraday bar, the EOD target passes at the
    rule-day's last bar alone, never on the intraday close."""
    drive = _Drive(EOD_TARGET_ONLY, days=1)
    drive.bar(0, 0, "51000.00")
    assert drive.overlay.outcome == "running"
    assert drive.pass_bars() == []
    drive.bar(0, 1, "51000.00")
    assert drive.overlay.outcome == "pass"
    assert drive.pass_bars() == [1]

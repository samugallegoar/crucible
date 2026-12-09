"""The timed exit's masks at a bar never read a later bar (ADR-0091, ADR-0115; AGENTS.md section 7).

``session_rule_masks`` resolves ``exit_at`` against the CME session's published segments, so the
decision at bar ``t`` is a function of the schedule and the bars up to ``t`` only. The prefix
property pins that: computing the masks on the bars up to any cutoff gives the same per-bar
``force_flat``, ``entry_ok`` and trade date as computing them on the whole session and slicing.
The session used is the two-segment Presidents Day 2024 trade date, whose halt at Monday 12:00 is
the case the timed exit used to cross.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from crucible.data.calendars import chicago_wall_to_utc_ns
from crucible.data.cme_session_table import cme_session_table
from crucible.data.cme_sessions import SessionCalendar, session_rule_masks

pytestmark = pytest.mark.lookahead

ES = SessionCalendar(cme_session_table(), "ES")


def _ends() -> np.ndarray:
    session = ES.session(dt.date(2024, 2, 20))
    return np.asarray(session.bar_ends(60), dtype=np.int64)


def test_the_timed_exit_masks_at_a_bar_do_not_depend_on_later_bars() -> None:
    ends = _ends()
    full = session_rule_masks(ES, ends, exit_at="11:55")
    for cutoff in (1, 120, 720, 1000, len(ends) - 1):
        prefix = session_rule_masks(ES, ends[:cutoff], exit_at="11:55")
        assert prefix.force_flat.tolist() == full.force_flat[:cutoff].tolist()
        assert prefix.entry_ok.tolist() == full.entry_ok[:cutoff].tolist()
        assert prefix.trade_date == full.trade_date[:cutoff]
        assert prefix.on_schedule.tolist() == full.on_schedule[:cutoff].tolist()


def test_the_exit_is_decided_inside_the_pre_halt_segment_not_after_the_halt() -> None:
    ends = _ends()
    masks = session_rule_masks(ES, ends, exit_at="11:55")
    flat = np.flatnonzero(masks.force_flat)
    assert (
        ends[flat[0]] == chicago_wall_to_utc_ns([dt.datetime.fromisoformat("2024-02-19 11:55")])[0]
    )
    assert not masks.entry_ok[flat[0] :].any()

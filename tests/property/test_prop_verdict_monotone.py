"""Property: more blockers never raise a prop verdict (C7e, invariant I17).

The model is the rule itself: the verdict computes a base level from the numbers, then caps it at
``not_conclusive`` when any blocker fires, with ``no_edge_detected`` as the floor. Hypothesis draws
a verdict's numbers, a set of guards that already fail, and one MORE guard, and asserts the level
of the second is never stronger than the first -- the direction a bug in the cap would take.

A second test feeds the registered identity a fabricated inversion and proves it RAISES rather than
returning a boolean (AGENTS.md section 1: the engine enforces, conventions do not).
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from crucible.core.errors import InvariantViolation
from crucible.core.invariants import VerdictMonotonicity, VerdictObservation
from crucible.core.types import verdict_rank
from crucible.prop.null_reference import (
    NullReference,
    NullReferenceCell,
    NullReferenceKeys,
    NullReferenceRuleset,
    NullReferenceWindow,
)
from crucible.prop.verdict import PropVerdictInputs, prop_verdict

_BLOCKERS = (
    "ruleset_unverified",
    "material_rule_unmodeled",
    "eligibility",
    "few_attempts",
    "short_window",
    "stress",
    "cuts",
    "estimate",
)
"""The guards the strategy can switch on, one by one."""


def _reference(bar: float) -> NullReference:
    keys = _keys()
    return NullReference(
        kind="prop_null_reference",
        schema_version=2,
        ruleset=NullReferenceRuleset(
            ruleset_id=keys.ruleset_id, version=1, sha256=keys.ruleset_sha256
        ),
        window=NullReferenceWindow(start=keys.window_start, end=keys.window_end),
        horizon_trading_days=keys.horizon_trading_days,
        execution_mode=keys.execution_mode,
        payout_policy=keys.payout_policy,
        cost_assumption_sha256=None,
        participant_profile_sha256=None,
        data_fingerprint=keys.data_fingerprint,
        risks=["0.005"],
        seeds=[1],
        cells=[
            NullReferenceCell(
                risk_fraction="0.005",
                seed=1,
                pass_probability=bar,
                starts=100,
                complete_starts=100,
            )
        ],
        null_bar=bar,
        null_bar_cell={"risk_fraction": "0.005", "seed": 1},
        source_note="synthetic",
    )


def _keys() -> NullReferenceKeys:
    return NullReferenceKeys(
        ruleset_id="synthetic-firm",
        ruleset_sha256="a" * 64,
        window_start="2022-01-03",
        window_end="2024-01-03",
        horizon_trading_days=20,
        execution_mode="manual",
        payout_policy="max_eligible",
        cost_assumption_sha256=None,
        participant_profile_sha256=None,
        data_fingerprint="f" * 64,
    )


def _inputs(active: frozenset[str], *, sample: float, bar: float) -> PropVerdictInputs:
    """A verdict input whose guards are exactly ``active``; the rest pass."""
    return PropVerdictInputs(
        samples=np.full(100, sample, dtype=np.float64),
        probability=sample,
        raw_low=sample,
        raw_high=sample,
        effective_trials=1,
        trials_source="one",
        effective_independent_attempts=100.0 if "few_attempts" not in active else 1.0,
        estimate_status="partial" if "estimate" in active else "conditional",
        evaluation_status=(
            "conditional_on_modeled_rules" if "material_rule_unmodeled" in active else "complete"
        ),
        unmodeled_materialities=("material",) if "material_rule_unmodeled" in active else (),
        eligibility_status="unknown" if "eligibility" in active else "eligible",
        ruleset_unverified="ruleset_unverified" in active,
        counterfactual_starts=0,
        cost_bound=None,
        cash_status="exact",
        window_start=dt.date(2022, 1, 3),
        window_end=dt.date(2022, 6, 3) if "short_window" in active else dt.date(2024, 1, 3),
        stress_assessed="stress" not in active,
        worst_corner=bar + 0.1,
        stress_to_pass=0,
        stress_to_fail=1,
        stress_flip_cells=(("cost", 0, 1),),
        cuts_assessed="cuts" not in active,
        cuts=(),
        session_fails_eth=0,
        session_fails_total=0,
        match_keys=_keys(),
    )


@settings(max_examples=100, deadline=None)
@given(
    bar=st.floats(min_value=0.0, max_value=0.9),
    sample=st.floats(min_value=0.0, max_value=1.0),
    already=st.sets(st.sampled_from(_BLOCKERS), max_size=len(_BLOCKERS) - 1),
    extra=st.sampled_from(_BLOCKERS),
)
def test_adding_a_blocker_never_raises_the_level(
    bar: float, sample: float, already: set[str], extra: str
) -> None:
    reference = _reference(bar)
    before = prop_verdict(_inputs(frozenset(already), sample=sample, bar=bar), reference)
    after = prop_verdict(_inputs(frozenset(already | {extra}), sample=sample, bar=bar), reference)
    assert set(before.blockers) <= set(after.blockers)
    assert verdict_rank(after.level) <= verdict_rank(before.level)
    VerdictMonotonicity().check(
        (
            VerdictObservation(before.level, tuple(before.blockers)),
            VerdictObservation(after.level, tuple(after.blockers)),
        )
    )


def test_the_identity_raises_on_an_inversion() -> None:
    before = VerdictObservation("not_conclusive", ())
    after = VerdictObservation("some_evidence", ("unverified",))
    with pytest.raises(InvariantViolation, match="never raise"):
        VerdictMonotonicity().check((before, after))

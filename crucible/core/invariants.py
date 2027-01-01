"""Invariant registry: identities the engine must hold at every mark.

Mirrors docs/INVARIANTS.md. Each invariant is registered here by name and
checked by the engine at every mark; a failed check raises
``InvariantViolation`` — it never warns (AGENTS.md §1).

Invariants are registered by the components that can violate them.
docs/INVARIANTS.md tracks which identities are registered and tested.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from crucible.core.errors import InvariantViolation
from crucible.core.types import verdict_rank


class Invariant(Protocol):
    """A named identity checked against engine state.

    ``check`` raises ``InvariantViolation`` with what/where/how-to-fix; it
    never returns a boolean to be ignored.
    """

    @property
    def name(self) -> str: ...

    def check(self, state: object) -> None: ...


_REGISTRY: dict[str, Invariant] = {}


def register(invariant: Invariant) -> None:
    """Register an invariant. Re-registering a name raises: silent replacement
    of a correctness check is exactly the kind of change this repo refuses."""
    if invariant.name in _REGISTRY:
        msg = (
            f"invariant {invariant.name!r} is already registered; "
            "rename it or remove the old one explicitly"
        )
        raise ValueError(msg)
    _REGISTRY[invariant.name] = invariant


def all_invariants() -> dict[str, Invariant]:
    """Snapshot of the registry (name -> invariant)."""
    return dict(_REGISTRY)


# ---------------------------------------------------------------------------------------------
# I15: the C7c cost/slippage stress is monotone (ADR-0110)

COST_STRESS_MONOTONICITY = "I15.cost_stress_monotonicity"
"""The name of the C7c identity in the registry and in ``docs/INVARIANTS.md``."""


@dataclass(frozen=True, slots=True)
class StressOutcomePair:
    """One attempt's outcome at the baseline of a stress grid and under a costlier cell.

    ``baseline``/``stressed`` are the evaluation classes of ``docs/INVARIANTS.md``
    (``pass | fail | timeout | horizon | censored``); ``start`` is the Globex trade date the
    attempt began at, so a violation names the attempt a reader can look up.
    """

    cell_id: str
    start: str
    baseline: str
    stressed: str


class CostStressMonotonicity:
    """I15: raising a per-side cost or an adverse slippage never turns a failure into a pass.

    On the SAME path, a threshold rule (a drawdown, a daily loss limit, a profit target) is
    monotone in cost: more cost means less equity, so an attempt that breached cannot instead
    reach a target. ``check`` therefore refuses a pair whose baseline is ``fail`` and whose
    stressed outcome is ``pass``. The rulesets that make the identity false on purpose (a
    consistency share, a payout cap) are excluded by the runner BEFORE the check and reported in
    the artifact (``stress.monotonicity.excluded_rules``), so the identity never speaks for a rule
    it cannot defend.

    ``state`` is a sequence of :class:`StressOutcomePair`. Nothing is returned: a violation raises.
    """

    @property
    def name(self) -> str:
        return COST_STRESS_MONOTONICITY

    def check(self, state: object) -> None:
        if not isinstance(state, (list, tuple)):
            msg = (
                f"{self.name} expects a sequence of StressOutcomePair, got "
                f"{type(state).__name__}: pass the baseline and stressed outcomes of every "
                "attempt, or do not check the identity"
            )
            raise InvariantViolation(msg)
        offenders = [
            item
            for item in state
            if isinstance(item, StressOutcomePair)
            and item.baseline == "fail"
            and item.stressed == "pass"
        ]
        if not offenders:
            return
        first = offenders[0]
        msg = (
            f"{self.name}: {len(offenders)} attempt(s) breach a threshold at the baseline and "
            "PASS under a costier cell, which a monotone threshold rule cannot do. First: attempt "
            f"starting {first.start} is fail at the baseline and pass in cell "
            f"{first.cell_id!r}. Raising cost or slippage can only lower equity, so the stress "
            "cell, the baseline's rule evaluation `as_of`, or the cell's parameter bindings is "
            "wrong; if the ruleset has a share-shaped or cap-shaped pass condition, exclude it "
            "from the check instead of weakening it"
        )
        raise InvariantViolation(msg)


_COST_STRESS_INVARIANT = CostStressMonotonicity()
register(_COST_STRESS_INVARIANT)


# ---------------------------------------------------------------------------------------------
# I16: the C7d prop cuts are a partition of the baseline's attempts (ADR-0113)

CUT_PARTITION = "I16.prop_cut_partition"
"""The name of the C7d identity in the registry and in ``docs/INVARIANTS.md``."""


@dataclass(frozen=True, slots=True)
class CutPartitionRow:
    """One cut's outcome counts, for the partition identity (I16).

    ``dimension`` names the cut axis (``calendar_year``, ``regime``, ``roll_days``, ...);
    ``label`` is the value of that axis (``2024``, ``low``, ``0-5``, ...); ``counts`` maps each
    evaluation class of ``docs/INVARIANTS.md`` (``pass | fail | timeout | horizon | censored``) to
    the number of attempts of that class under the cut.
    """

    dimension: str
    label: str
    counts: dict[str, int]


class CutPartitionIdentity:
    """I16: for every cut dimension, the per-cut counts sum to the pooled counts.

    Every attempt carries exactly one label per dimension, so the cuts are a partition of the
    baseline's attempts: the sum of each outcome's count over a dimension's labels must equal the
    pooled count of that outcome. ``state`` is ``(pooled, rows, dimensions)`` — the pooled
    ``{outcome: count}`` of the baseline, the :class:`CutPartitionRow` per cut, and the dimensions
    to check. A dimension that is entirely absent from ``rows`` is a violation, never a silent
    skip. Nothing is returned: a violation raises.
    """

    @property
    def name(self) -> str:
        return CUT_PARTITION

    def check(self, state: object) -> None:
        if not isinstance(state, tuple) or len(state) != 3:
            msg = (
                f"{self.name} expects (pooled, rows, dimensions): the baseline's pooled counts, "
                "the per-cut CutPartitionRow sequence and the dimensions, not "
                f"{type(state).__name__}"
            )
            raise InvariantViolation(msg)
        pooled, rows, dimensions = state
        if not isinstance(pooled, dict) or not isinstance(dimensions, (tuple, list)):
            msg = (
                f"{self.name} expects pooled counts as a dict and dimensions as a sequence, got "
                f"{type(pooled).__name__} and {type(dimensions).__name__}"
            )
            raise InvariantViolation(msg)
        by_dimension: dict[str, list[CutPartitionRow]] = {}
        for row in rows:
            if not isinstance(row, CutPartitionRow):
                msg = f"{self.name} expects CutPartitionRow entries, got {type(row).__name__}"
                raise InvariantViolation(msg)
            by_dimension.setdefault(row.dimension, []).append(row)
        for dimension in dimensions:
            if dimension not in by_dimension:
                msg = (
                    f"{self.name}: dimension {dimension!r} has no cuts at all; every attempt "
                    "must carry exactly one label per dimension"
                )
                raise InvariantViolation(msg)
            summed: dict[str, int] = {}
            for row in by_dimension[dimension]:
                for outcome, count in row.counts.items():
                    summed[outcome] = summed.get(outcome, 0) + count
            for outcome, expected in pooled.items():
                got = summed.get(outcome, 0)
                if got != expected:
                    msg = (
                        f"{self.name}: dimension {dimension!r} sums to {summed}, but the pooled "
                        f"counts are {pooled}: outcome {outcome!r} is {got}, expected {expected}. "
                        "A cut lost or duplicated an attempt, or a label was assigned twice; "
                        "every attempt must carry exactly one label per dimension"
                    )
                    raise InvariantViolation(msg)


_CUT_PARTITION_INVARIANT = CutPartitionIdentity()
register(_CUT_PARTITION_INVARIANT)


# ---------------------------------------------------------------------------------------------
# I17: a blocker never raises a prop verdict (C7e, ADR-0114)

PROP_VERDICT_MONOTONE = "I17.prop_verdict_monotone"
"""The name of the C7e identity in the registry and in ``docs/INVARIANTS.md``."""


@dataclass(frozen=True, slots=True)
class VerdictObservation:
    """One computed verdict, for the monotonicity identity (I17).

    ``level`` is a value of ``crucible.core.types.VERDICT_LEVELS``; ``blockers`` is the sorted
    tuple of blocker codes that capped it. ``before``/``after`` observations of the same
    evaluation are what the identity compares: adding a blocker may keep or lower the level,
    never raise it.
    """

    level: str
    blockers: tuple[str, ...] = ()


class VerdictMonotonicity:
    """I17: more blockers never raise a verdict level.

    The prop verdict (``crucible/prop/verdict.py``) and the general futures verdict
    (``crucible/experiments/futures_verdict.py``) compute a base level from the numbers and then
    cap it at ``not_conclusive`` when any blocker fires, and ``no_edge_detected`` is the floor.
    ``check`` refuses an ``after`` observation whose level is stronger than its ``before``
    and whose blocker set contains the before set: that is exactly the direction a bug in the cap
    would take, and it would let a caveat turn into evidence.
    """

    @property
    def name(self) -> str:
        return PROP_VERDICT_MONOTONE

    def check(self, state: object) -> None:
        if not isinstance(state, tuple) or len(state) != 2:
            msg = (
                f"{self.name} expects (before, after) VerdictObservation values, not "
                f"{type(state).__name__}"
            )
            raise InvariantViolation(msg)
        before, after = state
        if not isinstance(before, VerdictObservation) or not isinstance(after, VerdictObservation):
            msg = (
                f"{self.name} expects VerdictObservation values, got "
                f"{type(before).__name__} and {type(after).__name__}"
            )
            raise InvariantViolation(msg)
        if not set(before.blockers) <= set(after.blockers):
            msg = (
                f"{self.name}: the compared blockers are not nested ({before.blockers} vs "
                f"{after.blockers}); the identity speaks only about ADDING a blocker"
            )
            raise InvariantViolation(msg)
        if verdict_rank(after.level) > verdict_rank(before.level):
            msg = (
                f"{self.name}: the verdict rose from {before.level!r} to {after.level!r} while "
                f"blockers went from {before.blockers} to {after.blockers}. A blocker may keep "
                "the level or lower it, never raise it: the cap at not_conclusive was skipped "
                "or inverted"
            )
            raise InvariantViolation(msg)


_PROP_VERDICT_INVARIANT = VerdictMonotonicity()
register(_PROP_VERDICT_INVARIANT)

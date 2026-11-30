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

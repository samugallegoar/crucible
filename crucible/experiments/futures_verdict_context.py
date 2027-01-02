"""Context helpers for the general futures verdict (ADR-0124).

The verdict itself is pure (``crucible.experiments.futures_verdict``); this module computes the
two context pieces a carrier supplies from the artifact store and the trial registry:

- the home-wide DSR over the home's distinct futures candidates, on the carrier's same returns,
  refusing to pool different return frequencies (ADR-0071) and reporting a reason instead of a
  number when it cannot be computed;
- the vault evaluation context persisted with an authorized evaluation's sealed run.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from crucible.core.errors import CrucibleError
from crucible.validation.dsr import deflated_sharpe_ratio
from crucible.validation.trial_registry import (
    DuckDBTrialRegistry,
    frequency_mismatch,
)

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray


@dataclass(frozen=True, slots=True)
class HomeWideResult:
    """The home-wide futures trial count, its DSR on the carrier's returns, and any null reason."""

    home_trials: int
    home_dsr: float | None
    reason: str | None


def home_wide_dsr(
    returns: NDArray[np.float64],
    registry: DuckDBTrialRegistry,
) -> HomeWideResult:
    """The home-wide DSR over the home's distinct futures candidates (ADR-0124 decision 2).

    The candidate count and Sharpes come from ``home_futures_candidates()`` (registry trials only;
    other families' declarations are not stored, a known limit). The periods are checked with
    ``frequency_mismatch`` before pooling, as the product backtest does (ADR-0071). A home with
    fewer than two candidate Sharpes, incompatible frequencies or a refused return series gives a
    null DSR with the reason; it is never premise-free or silently skipped.
    """
    candidates = registry.home_futures_candidates()
    home_trials = len(candidates)
    sharpes = [candidate.sharpe for candidate in candidates if candidate.sharpe is not None]
    periods = [candidate.period_ns for candidate in candidates if candidate.period_ns is not None]
    mismatch = frequency_mismatch(periods)
    if mismatch is not None:
        return HomeWideResult(home_trials=home_trials, home_dsr=None, reason=mismatch)
    if len(sharpes) < 2:
        reason = (
            "the home-wide DSR needs at least 2 distinct futures candidate Sharpe ratios to "
            f"estimate the cross-trial dispersion; this home has {len(sharpes)} over "
            f"{home_trials} candidate(s). It is never computed from an invented variance"
        )
        return HomeWideResult(home_trials=home_trials, home_dsr=None, reason=reason)
    try:
        result = deflated_sharpe_ratio(returns, sharpes, n_trials=home_trials)
    except CrucibleError as exc:  # a refused series (degenerate, non-finite) is null with reason
        return HomeWideResult(home_trials=home_trials, home_dsr=None, reason=str(exc))
    return HomeWideResult(home_trials=home_trials, home_dsr=float(result.dsr), reason=None)


@dataclass(frozen=True, slots=True)
class VaultEvaluationContext:
    """The authorized vault evaluation's context for the sealed manifest and its verdict.

    ``cutoff_seq`` is captured before the evaluation's run is recorded (the vault evaluation is
    single-use and cannot be reproduced or resumed, so this cutoff does not need persisting); the
    earlier-overlap tuples are the registry check of the same candidate at that cutoff.
    """

    vr_id: str
    vault_id: str
    window_start: str
    window_end: str
    declared_total_trials: int | None
    cutoff_seq: int
    same_candidate: tuple[str, ...]
    family_candidates: tuple[str, ...]
    not_checkable: tuple[str, ...]

    def contamination_document(self) -> dict[str, object]:
        return {
            "cutoff_seq": self.cutoff_seq,
            "same_candidate": list(self.same_candidate),
            "family_candidates": list(self.family_candidates),
            "not_checkable": list(self.not_checkable),
        }


__all__ = ["HomeWideResult", "VaultEvaluationContext", "home_wide_dsr"]

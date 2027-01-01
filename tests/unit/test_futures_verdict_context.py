"""Context helpers for the general futures verdict (ADR-0124): the home-wide DSR."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from crucible.experiments.futures_verdict_context import home_wide_dsr
from crucible.validation.trial_registry import DuckDBTrialRegistry

_DAY = 86_400 * 10**9
RETURNS = np.array([0.01, 0.02, -0.01, 0.015, 0.005, 0.02, -0.005, 0.01, 0.015, 0.0])


def test_home_wide_dsr_uses_the_home_futures_candidates_and_their_sharpes(
    tmp_path: Path,
) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "r.duckdb")
    registry.record_trial(
        "fam-a",
        "A1",
        sharpe=0.5,
        mode="futures",
        period_ns=_DAY,
        candidate_id="CND-A",
        n_obs=10,
    )
    registry.record_trial(
        "fam-b",
        "B1",
        sharpe=0.2,
        mode="futures",
        period_ns=_DAY,
        candidate_id="CND-B",
        n_obs=10,
    )
    registry.record_trial(
        "fam-b",
        "P1",
        sharpe=0.1,
        mode="pbo_panel",
        period_ns=_DAY,
        candidate_id="CND-A",
        n_obs=20,
    )
    result = home_wide_dsr(RETURNS, registry)
    assert result.home_trials == 2
    assert result.home_dsr is not None
    assert result.reason is None


def test_home_wide_dsr_refuses_to_pool_different_return_frequencies(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "r.duckdb")
    registry.record_trial(
        "fam",
        "A",
        sharpe=0.5,
        mode="futures",
        period_ns=_DAY,
        candidate_id="CND-A",
        n_obs=10,
    )
    registry.record_trial(
        "fam",
        "B",
        sharpe=0.2,
        mode="futures",
        period_ns=7 * _DAY,
        candidate_id="CND-B",
        n_obs=10,
    )
    result = home_wide_dsr(RETURNS, registry)
    assert result.home_trials == 2
    assert result.home_dsr is None
    assert result.reason is not None
    assert "different return frequencies" in result.reason


def test_home_wide_dsr_is_null_with_a_reason_below_two_candidate_sharpes(
    tmp_path: Path,
) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "r.duckdb")
    registry.record_trial(
        "fam",
        "A",
        sharpe=0.5,
        mode="futures",
        period_ns=_DAY,
        candidate_id="CND-A",
        n_obs=10,
    )
    registry.record_trial(
        "fam",
        "B",
        sharpe=None,
        mode="futures",
        period_ns=_DAY,
        candidate_id="CND-B",
        n_obs=10,
    )
    result = home_wide_dsr(RETURNS, registry)
    assert result.home_trials == 2
    assert result.home_dsr is None
    assert result.reason is not None
    assert "at least 2 distinct futures candidate Sharpe ratios" in result.reason

"""The C7d cuts over a prop evaluation: the labels, the tally and the additive artifact (ADR-0113).

The synthetic store is the 16-session one of ``test_futures_prop`` (prices ``4800, 4830, 4780, ...``
with a +30-point pass and a -50-point fail every few dates), so the attempt outcomes are known; the
cuts are run with a small warm-up and lookback so the regime and trend labels are non-trivial. The
invariant under test is that the cuts are a partition: for every dimension the per-cut counts sum
to the pooled counts, and a cut below ``min_attempts`` complete attempts reports ``insufficient``,
never a thin-sample number.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from crucible.experiments.futures_prop import (
    CUTS_RESULT_FILE,
    PROP_ATTEMPTS_TERMINAL_SCHEMA,
    PROP_CUTS_SCHEMA,
    evaluation_basis,
    run_prop_evaluation,
)
from crucible.prop.cuts import (
    PROBABILITY_DIMENSIONS,
    PropCuts,
    RegimeCut,
    TrendCut,
    prop_cuts_sha256,
)
from tests.integration.test_futures_prop import (
    build_store as _shared_store,
)
from tests.integration.test_futures_prop import (
    config,
    ruleset,
    write_ruleset,
)

DRAWDOWN = {
    "kind": "static_drawdown",
    "rule_id": "loss_limit",
    "amount_usd": "2000",
    "basis": "equity",
    "evaluated": "intraday",
    "comparison": "<=",
    "action": "fail",
}
TARGET = {
    "kind": "profit_target",
    "rule_id": "target",
    "amount_usd": "1000",
    "basis": "equity",
    "evaluated": "eod",
    "comparison": ">=",
    "action": "promote_phase",
    "require_flat": False,
}


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _shared_store(tmp_path_factory.mktemp("prop_cuts_store") / "store")


def _cuts(*, min_attempts: int = 2, regime_warmup: int = 2, vol_lookback: int = 2) -> PropCuts:
    return PropCuts(
        min_attempts=min_attempts,
        regime_warmup=regime_warmup,
        regime=RegimeCut(vol_lookback=vol_lookback),
        trend=TrendCut(trend_lookback=2, trend_flat_bps=10.0),
    )


def _evaluate(artifacts: Path, store: Path, cuts: PropCuts | None):
    path = write_ruleset(artifacts / "ruleset.yaml", ruleset((DRAWDOWN,), (TARGET,)))
    return run_prop_evaluation(
        config(),
        ruleset_path=path,
        horizon_trading_days=2,
        execution_mode="manual",
        store_root=store,
        artifacts_root=artifacts,
        overwrite=True,
        cuts=cuts,
    )


def test_cuts_write_the_artifact_and_the_terminal_column(store: Path, tmp_path: Path) -> None:
    result = _evaluate(tmp_path / "artifacts", store, _cuts())
    assert (result.evaluation_dir / CUTS_RESULT_FILE).is_file()
    cuts = result.summary["cuts"]
    assert isinstance(cuts, dict)
    assert cuts["min_attempts"] == 2
    # attempts.parquet gains the terminal column only with --cuts
    attempts = pl.read_parquet(result.evaluation_dir / "attempts.parquet")
    assert "terminal_trade_date" in attempts.columns
    frame = pl.read_parquet(result.evaluation_dir / CUTS_RESULT_FILE)
    assert set(frame.columns) == set(PROP_CUTS_SCHEMA)


def test_the_per_cut_counts_sum_to_the_pooled_counts(store: Path, tmp_path: Path) -> None:
    result = _evaluate(tmp_path / "artifacts", store, _cuts())
    pooled = result.summary["scenarios"][0]["counts"]
    frame = pl.read_parquet(result.evaluation_dir / CUTS_RESULT_FILE)
    for dimension in PROBABILITY_DIMENSIONS:
        dim = frame.filter(pl.col("dimension") == dimension)
        columns = {"pass": "passes", "fail": "fails", "timeout": "timeouts", "horizon": "horizons"}
        for outcome in ("pass", "fail", "timeout", "horizon", "censored"):
            column = columns.get(outcome, outcome)
            assert dim[column].sum() == pooled[outcome], dimension


def test_a_cut_below_min_attempts_reports_insufficient_never_a_number(
    store: Path, tmp_path: Path
) -> None:
    result = _evaluate(tmp_path / "artifacts", store, _cuts(min_attempts=10_000))
    frame = pl.read_parquet(result.evaluation_dir / CUTS_RESULT_FILE)
    assert frame.height > 0
    assert (frame["pass_probability"].is_null()).all()
    assert (frame["interval_status"] == "insufficient").all()
    for entry in result.summary["cuts"]["dimensions"]:
        for cut in entry["cuts"]:
            assert cut["conditional_pass_probability"] is None
            assert cut["interval"]["status"] == "insufficient"


def test_the_session_cut_reports_the_fails_by_session(store: Path, tmp_path: Path) -> None:
    result = _evaluate(tmp_path / "artifacts", store, _cuts())
    session = result.summary["cuts"]["session_fails"]
    total_fails = result.summary["scenarios"][0]["counts"]["fail"]
    assert session["rth"] + session["eth"] == total_fails
    assert session["non_fails"] + total_fails == result.summary["scenarios"][0]["starts"]
    assert session["total_fails"] == total_fails


def test_without_cuts_the_artifact_is_unchanged(store: Path, tmp_path: Path) -> None:
    plain = _evaluate(tmp_path / "plain", store, None)
    assert "cuts" not in plain.summary
    # the terminal column is absent from the no-cuts attempts frame (the PR #42 golden)
    plain_attempts = pl.read_parquet(plain.evaluation_dir / "attempts.parquet")
    assert "terminal_trade_date" not in plain_attempts.columns
    with_cuts = _evaluate(tmp_path / "with-cuts", store, _cuts())
    with_attempts = pl.read_parquet(with_cuts.evaluation_dir / "attempts.parquet")
    assert set(with_attempts.columns) == set(PROP_ATTEMPTS_TERMINAL_SCHEMA)
    assert "cuts" in with_cuts.summary


def test_the_evaluation_basis_only_grows_when_cuts_are_given() -> None:
    cuts = _cuts()
    before = evaluation_basis(
        run_basis="r",
        ruleset_sha256="s",
        horizon_trading_days=2,
        execution_mode="manual",
        payout_policy="max_eligible",
        cost_assumption=None,
        scenarios_requested="primary",
        news_dataset="econ_events_v2",
        news_hash="",
        exchange_fees_dataset="exchange_fees_v1",
        exchange_fees_hash="",
    )
    after = evaluation_basis(
        run_basis="r",
        ruleset_sha256="s",
        horizon_trading_days=2,
        execution_mode="manual",
        payout_policy="max_eligible",
        cost_assumption=None,
        scenarios_requested="primary",
        news_dataset="econ_events_v2",
        news_hash="",
        exchange_fees_dataset="exchange_fees_v1",
        exchange_fees_hash="",
        cuts_hash=prop_cuts_sha256(cuts),
    )
    assert after == f"{before}|cuts={prop_cuts_sha256(cuts)}"

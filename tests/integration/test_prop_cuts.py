"""The C7d cuts over a prop evaluation: the labels, the tally and the additive artifact (ADR-0113).

The synthetic store is the 16-session one of ``test_futures_prop`` (prices ``4800, 4830, 4780, ...``
with a +30-point pass and a -50-point fail every few dates), so the attempt outcomes are known; the
cuts are run with a small warm-up and lookback so the regime and trend labels are non-trivial. The
invariant under test is that the cuts are a partition: for every dimension the per-cut counts sum
to the pooled counts, and a cut below ``min_attempts`` complete attempts reports ``insufficient``,
never a thin-sample number.
"""

from __future__ import annotations

import json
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
    CalendarCut,
    PropCuts,
    RegimeCut,
    RollCut,
    SessionCut,
    TrendCut,
    prop_cuts_sha256,
)
from crucible.prop.report import prop_report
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


def _cuts(
    *,
    min_attempts: int = 2,
    regime_warmup: int = 2,
    vol_lookback: int = 2,
    calendar: CalendarCut | None = None,
    regime: RegimeCut | None = None,
    trend: TrendCut | None = None,
    session: SessionCut | None = None,
    roll: RollCut | None = None,
) -> PropCuts:
    return PropCuts(
        min_attempts=min_attempts,
        regime_warmup=regime_warmup,
        calendar=calendar or CalendarCut(),
        regime=regime or RegimeCut(vol_lookback=vol_lookback),
        trend=trend or TrendCut(trend_lookback=2, trend_flat_bps=10.0),
        session=session or SessionCut(),
        roll=roll or RollCut(),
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


def test_disabled_dimensions_are_removed_from_the_artifact_and_the_report(
    store: Path, tmp_path: Path
) -> None:
    """Every ``enabled: false`` removes its dimension from the artifact and the report."""
    cuts = PropCuts(
        min_attempts=2,
        regime_warmup=2,
        calendar=CalendarCut(enabled=False),
        regime=RegimeCut(enabled=False, vol_lookback=2),
        trend=TrendCut(enabled=False, trend_lookback=2, trend_flat_bps=10.0),
        session=SessionCut(enabled=False),
        roll=RollCut(enabled=False),
    )
    result = _evaluate(tmp_path / "off", store, cuts)
    block = result.summary["cuts"]
    assert isinstance(block, dict)
    assert block["dimensions"] == []
    assert "session_fails" not in block
    frame = pl.read_parquet(result.evaluation_dir / CUTS_RESULT_FILE)
    assert frame.height == 0
    assert set(frame.columns) == set(PROP_CUTS_SCHEMA)
    report = prop_report(result.summary, None)
    for heading in (
        "### calendar_year",
        "### calendar_quarter",
        "### regime",
        "### trend",
        "### roll_spans",
        "### roll_days",
        "### Session of fails",
    ):
        assert heading not in report
    manifest = json.loads((result.evaluation_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["cuts"]["dimensions"] == []


def test_disabling_one_dimension_leaves_the_other_enabled_dimensions(
    store: Path, tmp_path: Path
) -> None:
    """Disabling the session cut removes only the session block; calendar off removes both
    calendar dimensions and keeps the other four probability dimensions."""
    session_off = PropCuts(
        min_attempts=2,
        regime_warmup=2,
        regime=RegimeCut(vol_lookback=2),
        trend=TrendCut(trend_lookback=2, trend_flat_bps=10.0),
        session=SessionCut(enabled=False),
    )
    result = _evaluate(tmp_path / "session-off", store, session_off)
    block = result.summary["cuts"]
    assert [entry["dimension"] for entry in block["dimensions"]] == list(PROBABILITY_DIMENSIONS)
    assert "session_fails" not in block
    report = prop_report(result.summary, None)
    assert "### Session of fails" not in report
    assert "### regime" in report

    calendar_off = PropCuts(
        min_attempts=2,
        regime_warmup=2,
        calendar=CalendarCut(enabled=False),
        regime=RegimeCut(vol_lookback=2),
        trend=TrendCut(trend_lookback=2, trend_flat_bps=10.0),
    )
    other = _evaluate(tmp_path / "calendar-off", store, calendar_off)
    block = other.summary["cuts"]
    assert [entry["dimension"] for entry in block["dimensions"]] == [
        "regime",
        "trend",
        "roll_spans",
        "roll_days",
    ]
    assert block["session_fails"]["total_fails"] == other.summary["scenarios"][0]["counts"]["fail"]
    report = prop_report(other.summary, None)
    assert "### calendar_year" not in report
    assert "### regime" in report


def test_all_dimensions_enabled_reports_every_dimension_and_session(
    store: Path, tmp_path: Path
) -> None:
    """The default file (all enabled) keeps all six probability dimensions and session block."""
    result = _evaluate(tmp_path / "on", store, _cuts())
    block = result.summary["cuts"]
    assert [entry["dimension"] for entry in block["dimensions"]] == list(PROBABILITY_DIMENSIONS)
    assert not block.get("disabled_dimensions", [])
    assert block["session_fails"]["total_fails"] == result.summary["scenarios"][0]["counts"]["fail"]
    report = prop_report(result.summary, None)
    assert "### Session of fails" in report
    assert "Not assessed (disabled in the cuts file):" not in report
    for dimension in PROBABILITY_DIMENSIONS:
        assert f"### {dimension}" in report


@pytest.mark.parametrize(
    ("override", "cuts_not_assessed", "disabled", "flags"),
    [
        (
            {"calendar": CalendarCut(enabled=False)},
            True,
            ("calendar_year", "calendar_quarter"),
            (),
        ),
        (
            {"regime": RegimeCut(enabled=False, vol_lookback=2)},
            False,
            ("regime",),
            ("regime_not_assessed",),
        ),
        (
            {"trend": TrendCut(enabled=False, trend_lookback=2, trend_flat_bps=10.0)},
            False,
            ("trend",),
            (),
        ),
        ({"roll": RollCut(enabled=False)}, False, ("roll_spans", "roll_days"), ()),
        (
            {"session": SessionCut(enabled=False)},
            False,
            ("session",),
            ("session_not_assessed",),
        ),
    ],
)
def test_a_disabled_cuts_dimension_never_reads_as_assessed(
    store: Path,
    tmp_path: Path,
    override: dict[str, object],
    cuts_not_assessed: bool,
    disabled: tuple[str, ...],
    flags: tuple[str, ...],
) -> None:
    """Only a tallied calendar_year assesses the year check; other disabled cuts do not.

    With ``calendar.enabled: false`` the calendar_year dimension is absent and the verdict must
    fire ``cuts_not_assessed`` (turning a check off cannot remove a blocker). Disabling regime,
    trend, roll or session leaves the year check assessed, but a disabled regime or session cut
    flags that its caveat was not assessed and the summary/report names every disabled dimension.
    """
    result = _evaluate(tmp_path / "disabled", store, _cuts(**override))
    verdict = result.summary["verdict"]
    assert ("cuts_not_assessed" in verdict["blockers"]) is cuts_not_assessed
    codes = [flag["code"] for flag in verdict["flags"]]
    for code in flags:
        assert code in codes
    block = result.summary["cuts"]
    assert block["disabled_dimensions"] == list(disabled)
    report = prop_report(result.summary, None)
    assert "Not assessed (disabled in the cuts file):" in report
    for dimension in disabled:
        assert f"`{dimension}`" in report


def test_the_report_prints_insufficient_with_its_reason_and_status(
    store: Path, tmp_path: Path
) -> None:
    """A cut below ``min_attempts`` keeps the artifact's own status word, never ``unavailable``."""
    result = _evaluate(tmp_path / "thin", store, _cuts(min_attempts=10_000))
    report = prop_report(result.summary, None)
    lines = [line for line in report.splitlines() if line.startswith("| 2024 |")]
    assert len(lines) == 1
    assert "| n/a | insufficient (" in lines[0]
    assert "min_attempts = 10000" in lines[0]
    assert "unavailable (" not in lines[0]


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

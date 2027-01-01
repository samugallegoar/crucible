"""The C7e wiring (ADR-0114): null reference, verdict in the summary, and the report.

Everything runs on the synthetic store of ``tests.integration.test_futures_prop`` (16 ES trade
dates of 2024-06): nothing reads the real store, the real home or the repository. The cells use the
test's always-long signal instead of the null probe because the synthetic bars close at midnight,
where the probe's 10:00 New York entry never occurs; the reference machinery is the same.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from crucible.core.errors import ConfigurationError
from crucible.experiments.futures_prop import (
    NullProbeCell,
    run_prop_evaluation,
    run_prop_null_reference,
)
from crucible.prop.null_reference import load_null_reference, write_null_reference
from crucible.prop.report import prop_report, write_prop_report
from tests.integration.test_futures_prop import (
    DRAWDOWN,
    TARGET,
    build_store,
    config,
    ruleset,
    write_ruleset,
)

_HORIZON = 5


@pytest.fixture
def store(tmp_path: Path) -> Path:
    return build_store(tmp_path / "store")


@pytest.fixture
def ruleset_path(tmp_path: Path) -> Path:
    return write_ruleset(tmp_path / "ruleset.yaml", ruleset([DRAWDOWN], [TARGET]))


def _cells() -> list[NullProbeCell]:
    return [
        NullProbeCell(
            risk_fraction=risk,
            seed=seed,
            config=config(**{"run.name": f"cell-rf{risk}-s{seed}"}),
        )
        for risk in ("0.005", "0.01")
        for seed in (1, 2)
    ]


def test_the_reference_is_the_max_over_its_cells_and_round_trips(
    tmp_path: Path, store: Path, ruleset_path: Path
) -> None:
    reference = run_prop_null_reference(
        _cells(),
        ruleset_path=ruleset_path,
        horizon_trading_days=_HORIZON,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
    )
    measured = [
        cell.pass_probability for cell in reference.cells if cell.pass_probability is not None
    ]
    assert measured
    assert reference.null_bar == max(measured)
    best = next(cell for cell in reference.cells if cell.pass_probability == reference.null_bar)
    assert reference.null_bar_cell == {
        "risk_fraction": best.risk_fraction,
        "seed": best.seed,
    }
    path = tmp_path / "reference.json"
    write_null_reference(path, reference)
    assert load_null_reference(path) == reference
    assert path.read_text(encoding="utf-8").startswith('{\n  "cells": [')


def test_the_evaluation_carries_the_verdict_and_the_reference_marks_it_matched(
    tmp_path: Path, store: Path, ruleset_path: Path
) -> None:
    reference = run_prop_null_reference(
        _cells(),
        ruleset_path=ruleset_path,
        horizon_trading_days=_HORIZON,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
    )
    path = tmp_path / "reference.json"
    write_null_reference(path, reference)
    result = run_prop_evaluation(
        config(),
        ruleset_path=ruleset_path,
        horizon_trading_days=_HORIZON,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
        null_reference=path,
    )
    verdict = result.summary["verdict"]
    assert isinstance(verdict, dict)
    assert verdict["null_bar"] == reference.null_bar
    assert verdict["level"] in ("not_conclusive", "no_edge_detected")
    assert "ruleset_unverified" in verdict["blockers"]
    assert verdict["null_reference"]["data_fingerprint"] == reference.data_fingerprint
    written = json.loads((result.evaluation_dir / "summary.json").read_text(encoding="utf-8"))
    assert written["verdict"] == verdict


def test_the_verdict_window_is_the_effective_window_not_the_requested_one(
    tmp_path: Path, store: Path, ruleset_path: Path
) -> None:
    """The request crosses one year; the data is 2024-06-03..2024-06-25 (23 inclusive days).

    Hand calculation: the verdict measures the EFFECTIVE window 2024-06-03..2024-06-25, 23
    inclusive calendar days of the 365-day anniversary year 2024-06-03..2025-06-03, so
    window_years = 23 / 365 = 0.0630... < 1 and ``very_short_sample`` must fire. The requested
    window 2023-06-01..2024-06-28 is over a year (1 + 28/365 = 1.0767) and would hide it.
    """
    requested: dict[str, object] = {"window.start": "2023-06-01", "window.end": "2024-06-28"}
    result = run_prop_evaluation(
        config(**requested),
        ruleset_path=ruleset_path,
        horizon_trading_days=_HORIZON,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
    )
    assert result.summary["window"]["start"] == "2023-06-01"  # the request is still recorded
    assert result.summary["start_dates"]["first"] == "2024-06-03"
    assert result.summary["window"]["last_trade_date"] == "2024-06-25"
    verdict = result.summary["verdict"]
    assert verdict["compared"]["window_years"] == pytest.approx(23.0 / 365.0)
    assert "very_short_sample" in verdict["blockers"]


def test_the_report_never_prints_cash_beside_an_unavailable_status(
    tmp_path: Path, store: Path, ruleset_path: Path
) -> None:
    """A number beside ``status: unavailable`` is not rendered, even in a bad document."""
    import copy

    result = run_prop_evaluation(
        config(),
        ruleset_path=ruleset_path,
        horizon_trading_days=_HORIZON,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
    )
    summary = copy.deepcopy(result.summary)
    cash = summary["scenarios"][0]["cash"]  # type: ignore[index]
    assert isinstance(cash, dict)
    cash["status"] = "unavailable"
    cash["mean_net_cash_usd"] = "12.000000"
    report = prop_report(summary, None)
    assert "$12.00" not in report
    assert "Mean net cash per attempt: **not reported" in report


def test_the_reference_and_the_evaluation_record_the_same_effective_window(
    tmp_path: Path, store: Path, ruleset_path: Path
) -> None:
    """A request wider than the data is recorded by both as the window the data allowed.

    The synthetic store holds only 2024-06-03..2024-06-25; a config asking for 2024-05-01..07-31
    runs attempts from the first data date to the last. The reference must record that same
    effective window, or the exact match would refuse the evaluation it was built for.
    """
    requested: dict[str, object] = {"window.start": "2024-05-01", "window.end": "2024-07-31"}
    reference = run_prop_null_reference(
        [NullProbeCell(risk_fraction="0.005", seed=1, config=config(**requested))],
        ruleset_path=ruleset_path,
        horizon_trading_days=_HORIZON,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
    )
    path = tmp_path / "reference.json"
    write_null_reference(path, reference)
    result = run_prop_evaluation(
        config(**requested),
        ruleset_path=ruleset_path,
        horizon_trading_days=_HORIZON,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
        null_reference=path,
    )
    assert (reference.window.start, reference.window.end) == ("2024-06-03", "2024-06-25")
    assert result.summary["start_dates"]["first"] == "2024-06-03"
    assert result.summary["window"]["last_trade_date"] == "2024-06-25"
    assert result.summary["window"]["start"] == "2024-05-01"  # the request is still recorded


def test_an_evaluation_without_a_reference_is_null_not_assessed(
    tmp_path: Path, store: Path, ruleset_path: Path
) -> None:
    result = run_prop_evaluation(
        config(),
        ruleset_path=ruleset_path,
        horizon_trading_days=_HORIZON,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
    )
    verdict = result.summary["verdict"]
    assert verdict["level"] == "not_conclusive"
    assert "null_not_assessed" in verdict["blockers"]
    assert verdict["null_bar"] is None


def test_a_reference_for_another_ruleset_is_refused(
    tmp_path: Path, store: Path, ruleset_path: Path
) -> None:
    reference = run_prop_null_reference(
        _cells(),
        ruleset_path=ruleset_path,
        horizon_trading_days=_HORIZON,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
    )
    path = tmp_path / "reference.json"
    write_null_reference(path, reference)
    other = write_ruleset(
        tmp_path / "other.yaml",
        ruleset([{**DRAWDOWN, "amount_usd": "2500"}], [TARGET]),
    )
    with pytest.raises(ConfigurationError, match="ruleset"):
        run_prop_evaluation(
            config(),
            ruleset_path=other,
            horizon_trading_days=_HORIZON,
            execution_mode="manual",
            store_root=store,
            artifacts_root=tmp_path / "artifacts",
            null_reference=path,
        )


def test_the_report_is_deterministic_and_renders_every_section(
    tmp_path: Path, store: Path, ruleset_path: Path
) -> None:
    result = run_prop_evaluation(
        config(),
        ruleset_path=ruleset_path,
        horizon_trading_days=_HORIZON,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
    )
    summary = json.loads((result.evaluation_dir / "summary.json").read_text(encoding="utf-8"))
    manifest = json.loads((result.evaluation_dir / "manifest.json").read_text(encoding="utf-8"))
    first = prop_report(summary, manifest)
    assert first == prop_report(summary, manifest)
    for section in (
        "## Verdict",
        "## Pass probability versus the null bar",
        "## Labels",
        "## Stress",
        "## Cuts",
        "## Cash per attempt",
        "## Provenance",
    ):
        assert section in first
    assert "not a recommendation" in first
    written = write_prop_report(result.evaluation_dir)
    assert written.read_text(encoding="utf-8") == first


def test_the_cli_writes_a_reference_and_renders_the_report(tmp_path: Path, store: Path) -> None:
    from crucible.cli.main import main

    probe = _probe_config(tmp_path / "probe.yaml")
    out = tmp_path / "reference.json"
    code = main(
        [
            "futures",
            "prop-null",
            "--config",
            str(probe),
            "--ruleset",
            str(write_ruleset(tmp_path / "ruleset.yaml", ruleset([DRAWDOWN], [TARGET]))),
            "--horizon",
            str(_HORIZON),
            "--execution-mode",
            "manual",
            "--seeds",
            "1",
            "--risks",
            "0.005",
            "--store",
            str(store),
            "--artifacts",
            str(tmp_path / "artifacts"),
            "--out",
            str(out),
            "--json",
        ]
    )
    assert code == 0
    reference = load_null_reference(out)
    assert reference.cells
    assert reference.seeds == [1]
    assert reference.risks == ["0.005"]

    result = run_prop_evaluation(
        config(),
        ruleset_path=tmp_path / "ruleset.yaml",
        horizon_trading_days=_HORIZON,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
        null_reference=out,
    )
    assert main(["futures", "prop-report", str(result.evaluation_dir)]) == 0
    assert (result.evaluation_dir / "prop_report.md").is_file()


def _probe_config(path: Path) -> Path:
    """A futures-run YAML of the null probe on the synthetic window, written to ``tmp_path``."""
    payload = {
        "kind": "futures_run",
        "run": {"name": "null-probe", "family": "null-probe-test"},
        "root": "ES",
        "window": {"start": "2024-06-03", "end": "2024-06-25"},
        "strategy": {
            "entrypoint": "examples.null_probe.futures_signal:null_probe_signal",
            "params": {"seed": 1, "entry_time": "10:00"},
        },
        "capital": "50000",
        "costs": {"commission": "2.00", "spread_ticks": "0", "slippage_ticks": "0"},
        "statistics": {"resamples": 200},
        "execution": {"stop_ticks": 20, "target_ticks": 20},
        "session": {"exit_at": "11:55", "allow_unverified_sessions": True},
    }
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8", newline="\n")
    return path

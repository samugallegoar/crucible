"""Several rulesets in one call share one preparation and one pool (ADR-0123).

Everything here runs on the synthetic store of ``tests.integration.test_futures_prop`` (16 ES
trade dates of 2024-06): nothing reads the real store, the real home or the repository. The
identity under test is that N rulesets evaluated in one ``run_prop_evaluations`` call write the
same sealed artifacts, byte for byte (only the seal's ``created_at`` is a clock), as N separate
``run_prop_evaluation`` calls, for one worker and for two, with stress, cuts, a null reference and
a refused ruleset; and that the run is prepared once rather than once per ruleset.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import yaml

from crucible.experiments import futures_prop
from crucible.experiments.artifact_id import verify_artifact
from crucible.experiments.futures_prop import (
    NullProbeCell,
    run_prop_evaluation,
    run_prop_evaluations,
    run_prop_null_reference,
)
from crucible.prop.cuts import (
    PropCuts,
    RegimeCut,
    TrendCut,
)
from crucible.prop.null_reference import write_null_reference
from crucible.prop.stress import StressGrid
from tests.integration.test_futures_prop import (
    DRAWDOWN,
    TARGET,
    build_store,
    config,
    mapping,
    ruleset,
    write_ruleset,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from crucible.experiments.futures_prop import PropEvaluationResult


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_store(tmp_path_factory.mktemp("prop_batch_store") / "store")


def _ruleset_files(root: Path, count: int = 3) -> list[Path]:
    """``count`` valid rulesets that differ in their drawdown amount (hence their content hash)."""
    root.mkdir(parents=True, exist_ok=True)
    out: list[Path] = []
    for index, amount in enumerate(("2000", "2100", "2200", "2300")[:count]):
        rule = {**DRAWDOWN, "rule_id": f"loss_{index}", "amount_usd": amount}
        out.append(write_ruleset(root / f"ruleset_{index}.yaml", ruleset((rule,), (TARGET,))))
    return out


def _tree(directory: Path) -> dict[str, bytes]:
    """Every result file of a sealed evaluation, with the seal's ``created_at`` taken out."""
    out: dict[str, bytes] = {}
    for path in sorted(directory.iterdir()):
        if not path.is_file():
            continue
        data = path.read_bytes()
        if path.name == "manifest.json":
            manifest = json.loads(data.decode("utf-8"))
            manifest.pop("created_at", None)
            data = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode("utf-8")
        out[path.name] = data
    return out


def _compare(result: PropEvaluationResult, single: PropEvaluationResult) -> None:
    assert result.evaluation_id == single.evaluation_id
    assert result.artifact_id == single.artifact_id
    assert result.summary == single.summary
    assert _tree(result.evaluation_dir) == _tree(single.evaluation_dir)
    assert verify_artifact(result.evaluation_dir) == result.artifact_id


def _single(
    store: Path,
    artifacts: Path,
    ruleset_path: Path,
    *,
    max_workers: int,
    horizon: int = 5,
    **options: object,
) -> PropEvaluationResult:
    return run_prop_evaluation(
        config(),
        ruleset_path=ruleset_path,
        horizon_trading_days=horizon,
        execution_mode="manual",
        payout_policy="max_eligible",
        store_root=store,
        artifacts_root=artifacts,
        overwrite=True,
        max_workers=max_workers,
        **options,  # type: ignore[arg-type]
    )


def _batch(
    store: Path,
    artifacts: Path,
    ruleset_paths: Sequence[Path],
    *,
    max_workers: int,
    horizon: int = 5,
    **options: object,
):
    return run_prop_evaluations(
        config(),
        ruleset_paths=ruleset_paths,
        horizon_trading_days=horizon,
        execution_mode="manual",
        payout_policy="max_eligible",
        store_root=store,
        artifacts_root=artifacts,
        overwrite=True,
        max_workers=max_workers,
        **options,  # type: ignore[arg-type]
    )


@pytest.mark.parametrize("max_workers", [1, 2])
def test_n_in_one_call_writes_the_same_bytes_as_n_single_calls_and_prepares_once(
    store: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    max_workers: int,
) -> None:
    paths = _ruleset_files(tmp_path / "rulesets")
    calls = 0
    real_import = futures_prop.import_prepared_run

    def counted(*args: object, **kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return real_import(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(futures_prop, "import_prepared_run", counted)
    singles = [_single(store, tmp_path / "single", path, max_workers=max_workers) for path in paths]
    assert calls == len(paths)
    calls = 0
    batch = _batch(store, tmp_path / "batch", paths, max_workers=max_workers)
    assert calls == 1
    assert batch.ok
    assert [outcome.status for outcome in batch.outcomes] == ["evaluated"] * len(paths)
    for outcome, single in zip(batch.outcomes, singles, strict=True):
        assert outcome.result is not None
        _compare(outcome.result, single)


@pytest.mark.parametrize("max_workers", [1, 2])
def test_a_stress_grid_is_byte_identical_in_one_call(
    store: Path, tmp_path: Path, max_workers: int
) -> None:
    paths = _ruleset_files(tmp_path / "rulesets", count=2)
    stress = StressGrid(
        name="small",
        cost_multipliers=["1", "1.25"],
        slippage_ticks=[0, 1],
        execution_delay_bars=[0],
        joint_worst_corner=False,
    )
    singles = [
        _single(store, tmp_path / "single", path, max_workers=max_workers, stress=stress)
        for path in paths
    ]
    batch = _batch(store, tmp_path / "batch", paths, max_workers=max_workers, stress=stress)
    assert batch.ok
    for outcome, single in zip(batch.outcomes, singles, strict=True):
        assert outcome.result is not None
        assert (outcome.result.evaluation_dir / "prop_stress.parquet").is_file()
        _compare(outcome.result, single)


@pytest.mark.parametrize("max_workers", [1, 2])
def test_cuts_are_byte_identical_in_one_call(store: Path, tmp_path: Path, max_workers: int) -> None:
    paths = _ruleset_files(tmp_path / "rulesets", count=2)
    cuts = PropCuts(
        min_attempts=2,
        regime_warmup=2,
        regime=RegimeCut(vol_lookback=2),
        trend=TrendCut(trend_lookback=2, trend_flat_bps=10.0),
    )
    singles = [
        _single(store, tmp_path / "single", path, max_workers=max_workers, horizon=2, cuts=cuts)
        for path in paths
    ]
    batch = _batch(store, tmp_path / "batch", paths, max_workers=max_workers, horizon=2, cuts=cuts)
    assert batch.ok
    for outcome, single in zip(batch.outcomes, singles, strict=True):
        assert outcome.result is not None
        assert (outcome.result.evaluation_dir / "prop_cuts.parquet").is_file()
        _compare(outcome.result, single)


@pytest.mark.parametrize("max_workers", [1, 2])
def test_a_null_reference_matches_its_ruleset_and_refuses_the_other_in_one_call(
    store: Path, tmp_path: Path, max_workers: int
) -> None:
    paths = _ruleset_files(tmp_path / "rulesets", count=2)
    reference = run_prop_null_reference(
        [
            NullProbeCell(
                risk_fraction="0.005",
                seed=1,
                config=config(**{"run.name": "null-cell"}),
            )
        ],
        ruleset_path=paths[0],
        horizon_trading_days=5,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "reference",
        max_workers=1,
    )
    reference_file = tmp_path / "reference.json"
    write_null_reference(reference_file, reference)
    single = _single(
        store,
        tmp_path / "single",
        paths[0],
        max_workers=max_workers,
        null_reference=reference_file,
    )
    batch = _batch(
        store,
        tmp_path / "batch",
        paths,
        max_workers=max_workers,
        null_reference=reference_file,
    )
    evaluated, refused = batch.outcomes
    assert evaluated.status == "evaluated"
    assert evaluated.result is not None
    _compare(evaluated.result, single)
    verdict = evaluated.result.summary["verdict"]
    assert isinstance(verdict, dict)
    assert verdict["null_bar"] == reference.null_bar
    assert refused.status == "refused"
    assert refused.refusal is not None
    assert refused.refusal.code == "configuration_error"
    assert "null reference" in refused.refusal.message
    assert not batch.ok
    document = batch.document()
    assert document["refused"] == 1
    assert isinstance(document["error"], dict)
    assert document["error"]["code"] == "rulesets_refused"


TEN_DAY_LIMIT = {
    "rule_id": "limit",
    "kind": "time_limit",
    "max_trading_days": 10,
    "unit": "trading_days",
    "comparison": ">=",
    "action": "timeout",
}
"""A limit longer than the batch's horizon: the evaluation refuses it."""


@pytest.mark.parametrize("max_workers", [1, 2])
def test_a_refused_ruleset_does_not_lose_the_others(
    store: Path, tmp_path: Path, max_workers: int
) -> None:
    paths = _ruleset_files(tmp_path / "rulesets", count=2)
    too_long = write_ruleset(
        tmp_path / "too_long" / "ruleset.yaml",
        ruleset((DRAWDOWN, TEN_DAY_LIMIT), (TARGET,)),
    )
    batch = _batch(
        store,
        tmp_path / "batch",
        [paths[0], too_long, paths[1]],
        max_workers=max_workers,
    )
    assert [outcome.status for outcome in batch.outcomes] == [
        "evaluated",
        "refused",
        "evaluated",
    ]
    assert batch.outcomes[1].refusal is not None
    assert batch.outcomes[1].refusal.code == "configuration_error"
    assert "shorter than phase" in batch.outcomes[1].refusal.message
    for outcome, path in ((batch.outcomes[0], paths[0]), (batch.outcomes[2], paths[1])):
        assert outcome.result is not None
        single = _single(store, tmp_path / f"single-{path.stem}", path, max_workers=max_workers)
        _compare(outcome.result, single)
    assert not batch.ok


def test_the_null_reference_prepares_each_distinct_seed_once(
    store: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The probe's risk cells share a seed's prepared run; the reference keeps caller order."""
    calls = 0
    real_import = futures_prop.import_prepared_run

    def counted(*args: object, **kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return real_import(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(futures_prop, "import_prepared_run", counted)
    cells = [
        NullProbeCell(
            risk_fraction=risk,
            seed=seed,
            config=config(
                **{
                    "run.name": f"cell-rf{risk}-s{seed}",
                    "strategy.params": {"seed": seed},
                }
            ),
        )
        for risk in ("0.005", "0.01")
        for seed in (1, 2)
    ]
    ruleset_file = _ruleset_files(tmp_path / "rulesets", count=1)[0]
    reference = run_prop_null_reference(
        cells,
        ruleset_path=ruleset_file,
        horizon_trading_days=5,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "reference",
        max_workers=1,
    )
    assert calls == 2  # one per distinct seed, not one per (risk, seed) cell
    assert [(cell.risk_fraction, cell.seed) for cell in reference.cells] == [
        (cell.risk_fraction, cell.seed) for cell in cells
    ]


def test_the_cli_batch_form_reports_each_ruleset_and_exits_non_zero_on_refusal(
    store: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from crucible.cli.main import main

    paths = _ruleset_files(tmp_path / "rulesets", count=2)
    too_long = write_ruleset(
        tmp_path / "too_long.yaml", ruleset((DRAWDOWN, TEN_DAY_LIMIT), (TARGET,))
    )
    config_file = tmp_path / "config.yaml"
    config_file.write_text(
        yaml.safe_dump(mapping(), sort_keys=True),
        encoding="utf-8",
        newline="\n",
    )
    argv = [
        "futures",
        "prop",
        "--config",
        str(config_file),
        "--ruleset",
        str(paths[0]),
        str(too_long),
        str(paths[1]),
        "--horizon",
        "5",
        "--execution-mode",
        "manual",
        "--max-workers",
        "1",
        "--store",
        str(store),
        "--artifacts",
        str(tmp_path / "cli-artifacts"),
        "--json",
    ]
    assert main(argv) == 1
    document = json.loads(capsys.readouterr().out)
    assert document["evaluated"] == 2
    assert document["refused"] == 1
    assert [entry["status"] for entry in document["evaluations"]] == [
        "evaluated",
        "refused",
        "evaluated",
    ]
    assert document["error"]["code"] == "rulesets_refused"
    assert document["evaluations"][1]["error"]["code"] == "configuration_error"
    for entry in (document["evaluations"][0], document["evaluations"][2]):
        assert entry["summary"]["kind"] == "prop_evaluation"
        assert verify_artifact(Path(entry["evaluation_dir"])) == entry["artifact_id"]

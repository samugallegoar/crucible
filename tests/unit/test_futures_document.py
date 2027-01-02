"""The futures-run document: one versioned shape, a null verdict with a reason, descriptive metrics
(Fathom C3c, ADR-0097).

The run is the synthetic ES run of ``tests/integration/test_futures_run_artifact.py`` (two Globex
trade dates, one contract switch): what is under test is the document built from its sealed
directory — the keys and the version, the null verdict, the descriptive-only metrics with null
intervals, the refusals (a non-futures manifest, a tampered seal, a metric that claims an
interval) and the registered schema.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import cast

import polars as pl
import pytest

from crucible.core.errors import ExperimentError, InvariantViolation
from crucible.experiments.artifact_id import read_seal, seal_artifact
from crucible.experiments.futures_document import (
    FUTURES_DOCUMENT_SCHEMA_VERSION,
    HEADLINE_METRICS,
    METRIC_ASSESSMENTS,
    METRIC_UNIT_NAMES,
    METRIC_UNITS,
    NOT_ASSESSED_MESSAGE,
    PLAIN_RUN_NOT_ASSESSED_MESSAGE,
    REASON_ASSESSED_BY,
    VERDICT_REASON_CODES,
    VERDICT_VOCABULARY,
    FuturesRunDocument,
    futures_document,
    futures_document_json_schema,
    metric_document,
    plain_run_verdict_document,
    verdict_document,
)
from crucible.experiments.futures_run import run_futures
from tests.integration.test_futures_run_artifact import build_store, config

DOCUMENT_KEYS = {
    "schema_version",
    "kind",
    "artifact_id",
    "experiment_id",
    "run_name",
    "trial_family",
    "trial_count",
    "root",
    "window",
    "fidelity",
    "run_dir",
    "datasets",
    "approximations",
    "strict_execution",
    "verdict",
    "evaluation",
    "headline",
    "metrics",
    "statistics",
    "files",
}
"""The document's keys, exactly (an added or renamed key fails the test with the schema)."""


@pytest.fixture(scope="module")
def run_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One sealed synthetic futures run (its own store and artifacts root)."""
    root = tmp_path_factory.mktemp("document")
    store = build_store(root / "store")
    result = run_futures(config(), store_root=store, artifacts_root=root / "artifacts")
    return result.run_dir


def _copy(run_dir: Path, target: Path) -> Path:
    shutil.copytree(run_dir, target)
    return target


def _tampered_metrics(run_dir: Path, target: Path) -> Path:
    """A copy with an interval added to a descriptive metric, re-sealed (a plausible edit)."""
    copy = _copy(run_dir, target)
    metrics = json.loads((copy / "metrics.json").read_text(encoding="utf-8"))
    metrics["net_pnl_usd"]["ci_low"] = -10.0
    metrics["net_pnl_usd"]["ci_high"] = 10.0
    (copy / "metrics.json").write_text(json.dumps(metrics, sort_keys=True), encoding="utf-8")
    seal_artifact(copy)
    return copy


def _relabelled(run_dir: Path, target: Path) -> Path:
    """A copy whose manifest says it is an equity run, re-sealed so only the kind is wrong."""
    copy = _copy(run_dir, target)
    manifest = json.loads((copy / "manifest.json").read_text(encoding="utf-8"))
    manifest["kind"] = "run"
    (copy / "manifest.json").write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
    seal_artifact(copy)
    return copy


def _keys(value: object) -> list[str]:
    """Every key of every object in the document (recursively)."""
    if isinstance(value, dict):
        keys = [str(key) for key in value]
        for item in value.values():
            keys.extend(_keys(item))
        return keys
    if isinstance(value, list):
        return [key for item in value for key in _keys(item)]
    return []


STATISTICS = (
    "sharpe_per_period",
    "sharpe_annualized",
    "mean_daily_return",
    "psr",
    "dsr",
    "ic_mean",
)
"""The statistics C6a adds (ADR-0103): inferential metrics next to the descriptive totals."""

SUPPLEMENTARY = ("dsr_effective_trials",)
"""The SUPPLEMENTARY reading C6b adds (ADR-0104 decision 4): an inferential metric that sits
beside the primary `dsr` and is never one of the C6a statistics."""


# ---------------------------------------------------------------------------------------------
# the shape


def test_the_document_has_the_versioned_shape(run_dir: Path) -> None:
    doc = futures_document(run_dir)
    datasets = cast("dict[str, dict[str, object]]", doc["datasets"])
    assert set(doc) == DOCUMENT_KEYS
    assert doc["schema_version"] == FUTURES_DOCUMENT_SCHEMA_VERSION == 2
    assert doc["evaluation"] is None
    assert doc["kind"] == "futures_run"
    assert str(doc["artifact_id"]).startswith("ART-")
    assert doc["experiment_id"] == run_dir.name
    assert str(doc["experiment_id"]).startswith("FUT-")
    assert doc["run_name"] == "es-sma-demo"
    assert doc["trial_family"] == "es-intraday-sma"
    assert doc["trial_count"] == 1
    assert doc["root"] == "ES"
    assert doc["window"] == {"start": "2024-03-05", "end": "2024-03-06"}
    assert doc["fidelity"] == {
        "resolution": "1m",
        "cost_detail": "full",
        "preset": None,
        "table_version": "1",
        "resampled": False,
        "dropped_off_schedule": 0,
        "partial_buckets": 0,
    }
    assert doc["run_dir"] == run_dir.resolve().as_posix()
    assert "/" in str(doc["run_dir"])  # posix-style, even on Windows
    assert "\\" not in str(doc["run_dir"])
    assert sorted(datasets) == ["execution", "raw", "rolls", "signal"]
    assert set(datasets["execution"]) == {
        "dataset",
        "content_hash",
        "price_basis",
        "adjustment",
    }
    assert doc["strict_execution"] is True
    files = cast("list[str]", doc["files"])
    assert files == sorted(files)
    assert "metrics.json" in files
    assert cast("list[str]", doc["approximations"])  # uncalibrated costs are recorded
    assert doc["headline"] == list(HEADLINE_METRICS)


# ---------------------------------------------------------------------------------------------
# the verdict: null, with a reason


def test_the_verdict_is_null_with_a_reason(run_dir: Path) -> None:
    verdict = cast("dict[str, object]", futures_document(run_dir)["verdict"])
    assert verdict["verdict_level"] is None  # no level: robustness is C7
    assert verdict["vocabulary"] == list(VERDICT_VOCABULARY)
    reason = cast("dict[str, object]", verdict["verdict_reason"])
    assert reason["code"] == "robustness_not_assessed"
    assert reason["code"] in VERDICT_REASON_CODES
    assert reason["assessed_by"] == []
    assert reason["message"] == PLAIN_RUN_NOT_ASSESSED_MESSAGE
    assert "absence of a verdict, not evidence of no edge" in str(reason["message"])
    # the restriction of ADR-0103 decision 8: statistics are reported, no VERDICT is assigned --
    # the vocabulary lists the levels a later milestone may set, and this document sets none
    document = futures_document(run_dir)
    assert "verdict_level" in _keys(document)
    assert verdict["verdict_level"] is None
    assert set(verdict) == {"verdict_level", "verdict_reason", "vocabulary"}
    assert plain_run_verdict_document().model_dump(mode="json") == verdict


def test_a_verdict_level_without_its_reason_is_refused() -> None:
    assert verdict_document().verdict_level is None  # the futures verdict: null + a reason
    assert verdict_document(None, "robustness_not_assessed").verdict_level is None
    with pytest.raises(InvariantViolation, match="reason code"):
        verdict_document("not_conclusive", "robustness_not_assessed")  # a level next to a reason
    with pytest.raises(InvariantViolation, match="reason code"):
        verdict_document(None, None)  # a null level with nothing to explain it
    with pytest.raises(InvariantViolation, match="verdict level"):
        verdict_document("not_conclusive", None)  # the futures path assigns no level
    with pytest.raises(InvariantViolation, match="vocabulary"):
        verdict_document("probably_fine", None)
    with pytest.raises(InvariantViolation, match="reason code"):
        verdict_document(None, "unheard_of")
    assert verdict_document().verdict_reason is not None
    assert verdict_document().verdict_reason.message == NOT_ASSESSED_MESSAGE
    assert REASON_ASSESSED_BY["robustness_not_assessed"] == ["C7"]


# ---------------------------------------------------------------------------------------------
# the metrics: descriptive, no intervals


def test_the_metrics_are_descriptive_or_inferential_and_carry_their_units(run_dir: Path) -> None:
    metrics = cast("dict[str, dict[str, object]]", futures_document(run_dir)["metrics"])
    assert set(metrics) == set(METRIC_UNITS)
    for name, metric in metrics.items():
        assert metric["assessment"] in METRIC_ASSESSMENTS
        assert metric["unit"] == METRIC_UNITS[name]
        assert metric["unit"] in METRIC_UNIT_NAMES
        if metric["assessment"] == "descriptive":
            # a descriptive metric states what the run did: no interval, always a number
            assert metric["ci_low"] is None
            assert metric["ci_high"] is None
            assert isinstance(metric["value"], float)
        else:
            assert name in STATISTICS + SUPPLEMENTARY
        if metric["value"] is None:  # a null is a missing number and says why
            assert metric["reason"]
    for name in HEADLINE_METRICS:
        assert name in metrics
    # this synthetic run is two trade dates long: the intervals exist as fields but the series is
    # too short to compute a Sharpe, so the statistics are null WITH reasons rather than zeros
    assert metrics["sharpe_per_period"]["value"] is None
    assert "at least 3 daily return observations" in str(metrics["sharpe_per_period"]["reason"])
    assert metrics["round_trips"]["value"] == 1.0
    assert metrics["round_trips"]["reason"] is None
    raw_metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert "round_trips" not in raw_metrics


def test_a_descriptive_metric_may_not_claim_an_interval() -> None:
    with pytest.raises(InvariantViolation, match="descriptive but carries an interval"):
        metric_document("net_pnl_usd", {"value": 1.0, "ci_low": -1.0, "ci_high": 3.0})
    # an inferential metric may carry one, and a null one must say why it is missing
    intervaled = metric_document(
        "sharpe_per_period",
        {
            "value": 1.0,
            "ci_low": 0.5,
            "ci_high": 1.5,
            "assessment": "inferential",
            "unit": "sharpe",
        },
    )
    assert (intervaled.ci_low, intervaled.ci_high) == (0.5, 1.5)
    with pytest.raises(InvariantViolation, match="null with no reason"):
        metric_document(
            "dsr",
            {"value": None, "ci_low": None, "ci_high": None, "assessment": "inferential"},
        )
    with pytest.raises(InvariantViolation, match="null with no reason"):
        metric_document("round_trips", {"value": None, "ci_low": None, "ci_high": None})
    descriptive_null = metric_document(
        "round_trips",
        {"value": None, "ci_low": None, "ci_high": None, "reason": "fills unavailable"},
    )
    assert descriptive_null.value is None
    assert descriptive_null.reason == "fills unavailable"
    with pytest.raises(InvariantViolation, match="half an interval"):
        metric_document(
            "psr",
            {"value": 0.5, "ci_low": 0.4, "ci_high": None, "assessment": "inferential"},
        )
    with pytest.raises(InvariantViolation, match="no unit"):
        metric_document("not_a_metric", {"value": 1.0, "ci_low": None, "ci_high": None})
    with pytest.raises(InvariantViolation, match="not a number"):
        metric_document("fills", {"value": "4", "ci_low": None, "ci_high": None})
    metric = metric_document("fills", {"value": 4, "ci_low": None, "ci_high": None})
    assert metric.value == 4.0
    assert metric.assessment == "descriptive"
    assert metric.unit == "count"


def test_a_tampered_metrics_file_is_refused_by_the_builder(run_dir: Path, tmp_path: Path) -> None:
    tampered = _tampered_metrics(run_dir, tmp_path / "with_interval")
    with pytest.raises(InvariantViolation, match="descriptive but carries an interval"):
        futures_document(tampered)


def test_round_trips_is_derived_from_sealed_fills_and_can_be_null_with_a_reason(
    run_dir: Path, tmp_path: Path
) -> None:
    copy = _copy(run_dir, tmp_path / "bad_fills")
    pl.DataFrame({"kind": pl.Series(["signal"], dtype=pl.String)}).write_parquet(
        copy / "fills.parquet"
    )
    seal_artifact(copy)
    doc = futures_document(copy)
    metric = cast("dict[str, dict[str, object]]", doc["metrics"])["round_trips"]
    assert metric["value"] is None
    assert "kind" in str(metric["reason"])
    assert FuturesRunDocument.model_validate(doc)


# ---------------------------------------------------------------------------------------------
# the refusals


def test_a_non_futures_manifest_is_refused(run_dir: Path, tmp_path: Path) -> None:
    equity = _relabelled(run_dir, tmp_path / "equity")
    with pytest.raises(ExperimentError, match="not a futures run"):
        futures_document(equity)


def test_a_tampered_seal_is_refused(run_dir: Path, tmp_path: Path) -> None:
    edited = _copy(run_dir, tmp_path / "edited")
    metrics = json.loads((edited / "metrics.json").read_text(encoding="utf-8"))
    metrics["net_pnl_usd"]["value"] = 1_000_000.0  # an edit after the seal
    (edited / "metrics.json").write_text(json.dumps(metrics, sort_keys=True), encoding="utf-8")
    assert read_seal(edited) is not None  # it still carries the old seal
    with pytest.raises(ExperimentError, match="does not match its artifact_id"):
        futures_document(edited)


def test_a_directory_without_a_manifest_is_refused(tmp_path: Path) -> None:
    empty = tmp_path / "not_a_run"
    empty.mkdir()
    with pytest.raises(ExperimentError, match="not a finished"):
        futures_document(empty)


# ---------------------------------------------------------------------------------------------
# the schema


def test_the_registered_schema_describes_the_document(run_dir: Path) -> None:
    from crucible.experiments.contracts import OUTPUT_SCHEMAS, output_json_schema

    assert "futures-run-document" in OUTPUT_SCHEMAS
    schema = output_json_schema("futures-run-document")
    assert schema == futures_document_json_schema() == FuturesRunDocument.model_json_schema()
    assert schema["title"] == "FuturesRunDocument"
    assert set(cast("dict[str, object]", schema["properties"])) == DOCUMENT_KEYS
    assert sorted(cast("list[str]", schema["required"])) == sorted(DOCUMENT_KEYS)
    definitions = cast("dict[str, dict[str, object]]", schema["$defs"])
    verdict = cast(
        "dict[str, dict[str, object]]", definitions["FuturesVerdictDocument"]["properties"]
    )
    assert {variant.get("type") for variant in verdict["verdict_level"]["anyOf"]} == {
        "string",
        "null",
    }
    assert "FuturesEvaluationDocument" in definitions
    assert "FuturesVerdictFlagDocument" in definitions
    reason = cast(
        "dict[str, dict[str, object]]",
        definitions["FuturesVerdictReasonDocument"]["properties"],
    )
    assert reason["code"]["enum"] == list(VERDICT_REASON_CODES)
    metric = cast(
        "dict[str, dict[str, object]]", definitions["FuturesMetricDocument"]["properties"]
    )
    assert metric["assessment"]["enum"] == list(METRIC_ASSESSMENTS)
    assert metric["unit"]["enum"] == list(METRIC_UNIT_NAMES)
    # a metric's interval is a number or null: descriptive metrics are refused a number by
    # metric_document, and an inferential one carries the bootstrap interval
    assert {variant.get("type") for variant in metric["ci_low"]["anyOf"]} == {"number", "null"}
    assert {variant.get("type") for variant in metric["ci_high"]["anyOf"]} == {"number", "null"}
    assert definitions["FuturesMetricDocument"]["additionalProperties"] is False

    # the document is exactly what the schema's model accepts (jsonschema is not a dependency,
    # so the model the schema is generated from is the validator)
    assert FuturesRunDocument.model_validate(futures_document(run_dir))

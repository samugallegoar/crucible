"""``crucible dsl analyze``: structural metrics and similarity as one JSON document.

Every expected metric and similarity below is counted by hand from the expression trees; nothing
is read back from the engine. The document's schema is generated from the pydantic model the
command builds, so validating an output against that model proves the schema accepts it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from crucible.cli.dsl_commands import DslAnalysisDocument, dsl_analysis_json_schema
from crucible.cli.main import main


def _json_file(path: Path, payload: object) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _analyze(
    capsys: pytest.CaptureFixture[str], *arguments: str
) -> tuple[int, dict[str, object], str]:
    code = main(["dsl", "analyze", *arguments, "--json"])
    captured = capsys.readouterr()
    return code, json.loads(captured.out), captured.err


# ------------------------------------------------------------------- hand-computed metrics/pool


def test_hand_computed_metrics_and_pool_similarity(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Query: close > ts_mean(close, 5)
    #   > (1) close (1) ts_mean (1) close (1) literal 5 (1) = 5 nodes
    #   depth: leaves 1, ts_mean 2, > 3; warm-up 5 - 1 = 4
    # Pool:
    #   same     close > ts_mean(close, 5)                          5 nodes, common 5 -> 1.0
    #   partial  ts_mean(close, 5) > ts_std(close, 5)               7 nodes, common 3
    #            (the shared ts_mean(close, 5) subtree)             -> 6 / 12 = 0.5
    #   disjoint volume > 1000                                      3 nodes, common 0 -> 0.0
    pool = _json_file(
        tmp_path / "pool.json",
        {
            "same": "close > ts_mean(close, 5)",
            "partial": "ts_mean(close, 5) > ts_std(close, 5)",
            "disjoint": "volume > 1000",
        },
    )
    code, doc, err = _analyze(
        capsys,
        "--expression",
        "close > ts_mean(close, 5)",
        "--pool",
        str(pool),
    )
    assert code == 0, err
    assert doc["schema_version"] == 1
    assert doc["kind"] == "dsl_analysis"
    assert doc["expression"] == "close > ts_mean(close, 5)"
    assert doc["canonical_text"] == "close > ts_mean(close, 5)"
    assert doc["signal_input"] == "ratio_adjusted"
    assert doc["warmup_bars"] == 4
    assert str(doc["structure_id"]).startswith("DSX-")
    assert str(doc["parameterization_id"]).startswith("DSP-")
    assert str(doc["compiled_id"]).startswith("DSC-")
    assert doc["metrics"] == {
        "nodes": 5,
        "depth": 3,
        "operators": {"ts_mean": 1, ">": 1},
        "features": ["close"],
        "fixed_literals": 1,
        "free_parameters": 0,
        "parameter_references": 0,
        "optimizable_parameters": 0,
        "result": "bool",
    }
    hits = doc["similarity"]
    assert isinstance(hits, list)
    assert [hit["key"] for hit in hits] == ["same", "partial", "disjoint"]
    assert hits[0] == {
        "key": "same",
        "structure_id": doc["structure_id"],
        "similarity": 1.0,
        "common_nodes": 5,
    }
    assert hits[1]["similarity"] == 0.5
    assert hits[1]["common_nodes"] == 3
    assert str(hits[1]["structure_id"]).startswith("DSX-")
    assert hits[1]["structure_id"] != doc["structure_id"]
    assert hits[2]["similarity"] == 0.0
    assert hits[2]["common_nodes"] == 0


def test_no_pool_is_null_and_an_empty_pool_is_an_empty_list(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, without_pool, err = _analyze(capsys, "--expression", "close > ts_mean(close, 5)")
    assert code == 0, err
    assert without_pool["similarity"] is None

    empty = _json_file(tmp_path / "empty_pool.json", {})
    code, with_empty, err = _analyze(
        capsys, "--expression", "close > ts_mean(close, 5)", "--pool", str(empty)
    )
    assert code == 0, err
    assert with_empty["similarity"] == []


def test_params_bind_before_ids_and_metrics(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # ts_mean(close, $n) > close: 5 nodes (>, ts_mean, close, $n, close), depth 3; with n=10 the
    # warm-up is 10 - 1 = 9 and there is no fixed literal; the parameter is free and optimizable.
    expression = "ts_mean(close, $n:int[5,200]=20) > close"
    params_10 = _json_file(tmp_path / "params_10.json", {"n": 10})
    params_20 = _json_file(tmp_path / "params_20.json", {"n": 20})
    code, bound, err = _analyze(capsys, "--expression", expression, "--params", str(params_10))
    assert code == 0, err
    code, default, err = _analyze(capsys, "--expression", expression, "--params", str(params_20))
    assert code == 0, err

    assert bound["canonical_text"] == "ts_mean(close, $n:int[5,200]=10) > close"
    assert bound["warmup_bars"] == 9
    assert bound["metrics"] == {
        "nodes": 5,
        "depth": 3,
        "operators": {"ts_mean": 1, ">": 1},
        "features": ["close"],
        "fixed_literals": 0,
        "free_parameters": 1,
        "parameter_references": 1,
        "optimizable_parameters": 1,
        "result": "bool",
    }
    # the structure ignores a parameter's value; the parameterization and compiled ids include it
    assert bound["structure_id"] == default["structure_id"]
    assert bound["parameterization_id"] != default["parameterization_id"]
    assert bound["compiled_id"] != default["compiled_id"]


def test_commutative_operands_have_one_structure_id(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # volume + 1 > 2 and 1 + volume > 2 canonicalize to the same sorted sum
    code, left, err = _analyze(capsys, "--expression", "volume + 1 > 2")
    assert code == 0, err
    code, right, err = _analyze(capsys, "--expression", "1 + volume > 2")
    assert code == 0, err
    assert left["structure_id"] == right["structure_id"]
    assert left["canonical_text"] == right["canonical_text"]


def test_unadjusted_signal_input_accepts_a_price_level_score(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # close: one leaf at depth 1, type series(price^1), zero warm-up
    code, doc, err = _analyze(capsys, "--expression", "close", "--signal-input", "unadjusted")
    assert code == 0, err
    assert doc["signal_input"] == "unadjusted"
    assert doc["warmup_bars"] == 0
    assert doc["metrics"] == {
        "nodes": 1,
        "depth": 1,
        "operators": {},
        "features": ["close"],
        "fixed_literals": 0,
        "free_parameters": 0,
        "parameter_references": 0,
        "optimizable_parameters": 0,
        "result": "series(price^1)",
    }


# ---------------------------------------------------------------------------------- refusals


def test_unknown_signal_input_is_a_structured_refusal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, doc, err = _analyze(capsys, "--expression", "close", "--signal-input", "adjusted")
    assert code == 1
    assert "refused" in err
    error = doc["error"]
    assert isinstance(error, dict)
    assert error["code"] == "configuration_error"
    assert "signal_input" in str(error["message"])
    assert error["location"]["command"] == "dsl"


def test_a_price_level_score_is_refused_on_the_default_signal_input(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, doc, err = _analyze(capsys, "--expression", "close")
    assert code == 1
    assert "refused" in err
    assert doc["error"]["code"] == "expression_error"


def test_bad_params_files_are_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    expression = "ts_mean(close, $n:int[5,200]=20) > close"

    not_object = _json_file(tmp_path / "list.json", [1, 2])
    code, doc, err = _analyze(capsys, "--expression", expression, "--params", str(not_object))
    assert code == 1
    assert doc["error"]["code"] == "configuration_error"
    assert "params" in doc["error"]["message"]
    assert "JSON object" in doc["error"]["message"]
    assert "refused" in err

    code, doc, err = _analyze(
        capsys, "--expression", expression, "--params", str(tmp_path / "missing.json")
    )
    assert code == 1
    assert doc["error"]["code"] == "configuration_error"
    assert "missing.json" in doc["error"]["message"]

    invalid_json = tmp_path / "broken.json"
    invalid_json.write_text("{", encoding="utf-8")
    code, doc, err = _analyze(capsys, "--expression", expression, "--params", str(invalid_json))
    assert code == 1
    assert doc["error"]["code"] == "configuration_error"
    assert "not valid JSON" in doc["error"]["message"]

    unknown = _json_file(tmp_path / "unknown.json", {"nope": 10})
    code, doc, err = _analyze(capsys, "--expression", expression, "--params", str(unknown))
    assert code == 1
    assert doc["error"]["code"] == "expression_error"
    assert "nope" in doc["error"]["message"]

    wrong_type = _json_file(tmp_path / "wrong.json", {"n": "ten"})
    code, doc, err = _analyze(capsys, "--expression", expression, "--params", str(wrong_type))
    assert code == 1
    assert doc["error"]["code"] == "expression_error"
    assert "$n" in doc["error"]["message"]


def test_bad_pool_files_are_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    not_object = _json_file(tmp_path / "list.json", ["close"])
    code, doc, err = _analyze(
        capsys, "--expression", "close > ts_mean(close, 5)", "--pool", str(not_object)
    )
    assert code == 1
    assert doc["error"]["code"] == "configuration_error"
    assert "pool" in doc["error"]["message"]
    assert "JSON object" in doc["error"]["message"]
    assert "refused" in err

    unparsable = _json_file(tmp_path / "bad_expression.json", {"bad_key": "close >"})
    code, doc, err = _analyze(
        capsys, "--expression", "close > ts_mean(close, 5)", "--pool", str(unparsable)
    )
    assert code == 1
    assert doc["error"]["code"] == "expression_error"
    assert "bad_key" in doc["error"]["message"]
    assert doc["error"]["location"]["key"] == "bad_key"

    non_string = _json_file(tmp_path / "non_string.json", {"bad_key": 3})
    code, doc, err = _analyze(
        capsys, "--expression", "close > ts_mean(close, 5)", "--pool", str(non_string)
    )
    assert code == 1
    assert doc["error"]["code"] == "configuration_error"
    assert "bad_key" in doc["error"]["message"]
    assert doc["error"]["location"]["key"] == "bad_key"

    invalid_json = tmp_path / "broken.json"
    invalid_json.write_text("[", encoding="utf-8")
    code, doc, err = _analyze(
        capsys, "--expression", "close > ts_mean(close, 5)", "--pool", str(invalid_json)
    )
    assert code == 1
    assert doc["error"]["code"] == "configuration_error"
    assert "not valid JSON" in doc["error"]["message"]


# -------------------------------------------------------------------- schema and text output


def test_the_schema_command_serves_the_document_schema(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["schema", "--kind", "dsl-analysis"]) == 0
    schema = json.loads(capsys.readouterr().out)
    assert schema == dsl_analysis_json_schema()

    pool = _json_file(tmp_path / "pool.json", {"same": "close > ts_mean(close, 5)"})
    code, document, err = _analyze(
        capsys, "--expression", "close > ts_mean(close, 5)", "--pool", str(pool)
    )
    assert code == 0, err
    model = DslAnalysisDocument.model_validate(document)
    assert model.kind == "dsl_analysis"
    assert model.similarity is not None
    assert model.metrics.result == "bool"
    assert set(schema["properties"]) == set(document)
    assert schema["properties"]["kind"]["const"] == "dsl_analysis"
    assert schema["properties"]["schema_version"]["const"] == 1


def test_text_output_renders_the_analysis(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pool = _json_file(tmp_path / "pool.json", {"same": "close > ts_mean(close, 5)"})
    code = main(
        [
            "dsl",
            "analyze",
            "--expression",
            "close > ts_mean(close, 5)",
            "--pool",
            str(pool),
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "close > ts_mean(close, 5)" in out
    assert "nodes=5" in out
    assert "similarity" in out
    assert "same" in out

    code = main(["dsl", "analyze", "--expression", "close > ts_mean(close, 5)"])
    assert code == 0
    assert "not computed" in capsys.readouterr().out

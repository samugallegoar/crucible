"""The ``dsl`` command: ``crucible dsl analyze`` (structural metrics and similarity as JSON).

Thin CLI over ``compile_expression``, ``structural_metrics`` and ``pool_similarity``: it reads
one expression, optional parameter bindings and an optional pool of expressions, prints one
JSON-able document (``dsl_analysis``, schema version 1) with ``--json`` or a short text summary
otherwise. It computes no formula of its own, reads no market data, records no trial and makes no
judgement about an edge.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from pydantic import BaseModel, ConfigDict, Field

from crucible.cli import machine
from crucible.core.errors import ConfigurationError
from crucible.dsl import (
    ExpressionError,
    compile_expression,
    describe_type,
    parse,
    pool_similarity,
    structural_metrics,
)

if TYPE_CHECKING:
    from crucible.dsl.ast import Expression
    from crucible.dsl.compile import SignalInput

DSL_ANALYSIS_SCHEMA_VERSION: Literal[1] = 1
"""Version of the ``dsl_analysis`` document (docs/COMPATIBILITY.md section 3)."""


class _Document(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StructuralMetricsDocument(_Document):
    """Every field of ``StructuralMetrics``, with the root type as a readable string."""

    nodes: int = Field(
        description="Every node: operators, features, literals and parameter references."
    )
    depth: int = Field(description="Tree depth; a leaf has depth 1.")
    operators: dict[str, int] = Field(
        description="Operator applications by name (`neg` for unary minus), sorted by name."
    )
    features: list[str] = Field(description="Distinct features used, sorted.")
    fixed_literals: int = Field(description="Fixed literals (a free parameter is not one).")
    free_parameters: int = Field(description="Distinct free parameters.")
    parameter_references: int = Field(description="Total `$name` occurrences.")
    optimizable_parameters: int = Field(description="Free parameters that carry bounds.")
    result: str = Field(
        description="Readable type of the canonical root, e.g. `bool`, `literal` or "
        "`series(price^1)`."
    )


class SimilarityEntryDocument(_Document):
    """One pool member compared to the analyzed expression."""

    key: str = Field(description="The pool's own key for the member.")
    structure_id: str = Field(description="The member's `DSX-` structure id.")
    similarity: float = Field(description="`2 * common_nodes / (nodes_a + nodes_b)` in [0, 1].")
    common_nodes: int = Field(
        description="Nodes of the largest complete subtree the two expressions share."
    )


class DslAnalysisDocument(_Document):
    """``crucible dsl analyze --json``: one expression's identities, metrics and pool similarity."""

    schema_version: Literal[1] = Field(description="Document schema version (1).")
    kind: Literal["dsl_analysis"] = Field(description="Document kind (`dsl_analysis`).")
    expression: str = Field(description="The expression text as given.")
    canonical_text: str = Field(
        description="The canonical text after binding and canonicalization."
    )
    structure_id: str = Field(description="`DSX-` structure id of the canonical form.")
    parameterization_id: str = Field(description="`DSP-` parameterization id.")
    compiled_id: str = Field(description="`DSC-` compiled id for `signal_input`.")
    signal_input: str = Field(
        description="The input role compiled for: `ratio_adjusted` or `unadjusted`."
    )
    warmup_bars: int = Field(
        description="Leading bars of a gap-free stream that are null by construction."
    )
    metrics: StructuralMetricsDocument = Field(description="Structural metrics of the expression.")
    similarity: list[SimilarityEntryDocument] | None = Field(
        description="Pool hits in `pool_similarity` order (most similar first, ties by key); "
        "`null` when no `--pool` was given and `[]` for an empty pool."
    )


def dsl_analysis_json_schema() -> dict[str, object]:
    """JSON Schema (draft 2020-12) of the ``dsl_analysis`` document.

    Served by ``crucible schema --kind dsl-analysis``.
    """
    return DslAnalysisDocument.model_json_schema()


def add_parsers(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``crucible dsl analyze``."""
    dsl = subparsers.add_parser("dsl", help="Expression DSL tools: analyze")
    dsl_sub = dsl.add_subparsers(dest="dsl_command", required=True)
    analyze = dsl_sub.add_parser(
        "analyze",
        help="Structural metrics and pool similarity of one DSL expression (no market data)",
    )
    analyze.add_argument("--expression", required=True, help="The expression text to analyze")
    analyze.add_argument(
        "--params",
        default=None,
        metavar="FILE",
        help="JSON object of parameter bindings {name: number} to bind before analyzing",
    )
    analyze.add_argument(
        "--signal-input",
        default="ratio_adjusted",
        dest="signal_input",
        metavar="{ratio_adjusted,unadjusted}",
        help="The series the signal would read: ratio_adjusted (default) or unadjusted",
    )
    analyze.add_argument(
        "--pool",
        default=None,
        metavar="FILE",
        help="JSON object {key: expression text} to compare the expression against",
    )
    analyze.add_argument(
        "--json",
        action="store_true",
        help='Print the dsl_analysis JSON document; a refusal prints {"error": {...}} (ADR-0059)',
    )


def _load_json_object(path_text: str, what: str, shape: str) -> dict[str, object]:
    """Read one JSON file that must be an object; a bad shape names the file and what was got."""
    path = Path(path_text)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        msg = f"cannot read the {what} file {path}: {exc}"
        raise ConfigurationError(msg).at(path=str(path)) from exc
    try:
        raw: object = json.loads(text)
    except json.JSONDecodeError as exc:
        msg = f"the {what} file {path} is not valid JSON: {exc}"
        raise ConfigurationError(msg).at(path=str(path)) from exc
    if not isinstance(raw, dict):
        msg = f"the {what} file {path} must be a JSON object {shape}, got {type(raw).__name__}"
        raise ConfigurationError(msg).at(path=str(path))
    return cast("dict[str, object]", raw)


def _load_params(path_text: str) -> dict[str, int | float]:
    """The parameter bindings of a JSON object; ``bind`` validates names, types and bounds."""
    raw = _load_json_object(path_text, "params", "{name: number}")
    return cast("dict[str, int | float]", raw)


def _load_pool(path_text: str) -> dict[str, Expression]:
    """Parse every pool member, naming the offending key when an entry is not valid."""
    raw = _load_json_object(path_text, "pool", "{key: expression text}")
    members: dict[str, Expression] = {}
    for key, value in raw.items():
        if not isinstance(value, str):
            msg = (
                f"pool entry {key!r} must be an expression text (a JSON string), got "
                f"{type(value).__name__}"
            )
            raise ConfigurationError(msg).at(key=key)
        try:
            members[key] = parse(value)
        except ExpressionError as exc:
            msg = f"pool entry {key!r} is not a valid expression: {exc}"
            error = ExpressionError(msg)
            where: dict[str, object] = {"key": key}
            if exc.column is not None:
                where["column"] = exc.column
            if exc.token is not None:
                where["token"] = exc.token
            raise error.at(**where) from exc
    return members


def _run_analyze(args: argparse.Namespace) -> int:
    expression_text = str(args.expression)
    params = None if args.params is None else _load_params(str(args.params))
    pool = None if args.pool is None else _load_pool(str(args.pool))
    compiled = compile_expression(
        expression_text,
        params=params,
        signal_input=cast("SignalInput", args.signal_input),
    )
    structural = structural_metrics(compiled.expression)
    similarity: list[SimilarityEntryDocument] | None = None
    if pool is not None:
        similarity = [
            SimilarityEntryDocument(
                key=hit.key,
                structure_id=hit.structure_id,
                similarity=hit.similarity,
                common_nodes=hit.common_nodes,
            )
            for hit in pool_similarity(compiled, pool)
        ]
    document = DslAnalysisDocument(
        schema_version=DSL_ANALYSIS_SCHEMA_VERSION,
        kind="dsl_analysis",
        expression=expression_text,
        canonical_text=compiled.canonical_text,
        structure_id=compiled.structure_id,
        parameterization_id=compiled.parameterization_id,
        compiled_id=compiled.compiled_id,
        signal_input=compiled.signal_input,
        warmup_bars=compiled.warmup_bars,
        metrics=StructuralMetricsDocument(
            nodes=structural.nodes,
            depth=structural.depth,
            operators=dict(structural.operators),
            features=list(structural.features),
            fixed_literals=structural.fixed_literals,
            free_parameters=structural.free_parameters,
            parameter_references=structural.parameter_references,
            optimizable_parameters=structural.optimizable_parameters,
            result=describe_type(structural.result),
        ),
        similarity=similarity,
    )
    if args.json:
        machine.emit(document.model_dump(mode="json"))
        return 0
    sys.stdout.write(_text(document))
    return 0


def _text(document: DslAnalysisDocument) -> str:
    metrics = document.metrics
    operators = ", ".join(f"{name}:{count}" for name, count in metrics.operators.items()) or "-"
    features = ", ".join(metrics.features) or "-"
    lines = [
        f"expression: {document.expression}",
        f"canonical:  {document.canonical_text}",
        f"ids:        structure={document.structure_id} "
        f"parameterization={document.parameterization_id} compiled={document.compiled_id}",
        f"signal:     {document.signal_input}, warmup {document.warmup_bars} bar(s)",
        f"metrics:    nodes={metrics.nodes} depth={metrics.depth} result={metrics.result} "
        f"operators=[{operators}] features=[{features}] "
        f"fixed_literals={metrics.fixed_literals} free_parameters={metrics.free_parameters} "
        f"references={metrics.parameter_references} "
        f"optimizable={metrics.optimizable_parameters}",
    ]
    if document.similarity is None:
        lines.append("similarity: not computed (no --pool given)")
    elif not document.similarity:
        lines.append("similarity: empty pool")
    else:
        lines.append("similarity:")
        for hit in document.similarity:
            lines.append(
                f"  {hit.key}  {hit.similarity:.6g}  common={hit.common_nodes}  {hit.structure_id}"
            )
    return "\n".join(lines) + "\n"


def dispatch(args: argparse.Namespace) -> int:
    """Run the ``dsl`` subcommand named on ``args``."""
    if args.dsl_command == "analyze":
        return _run_analyze(args)
    msg = f"unknown dsl command {args.dsl_command!r}"
    raise ConfigurationError(msg)


__all__ = [
    "DSL_ANALYSIS_SCHEMA_VERSION",
    "DslAnalysisDocument",
    "SimilarityEntryDocument",
    "StructuralMetricsDocument",
    "add_parsers",
    "dispatch",
    "dsl_analysis_json_schema",
]

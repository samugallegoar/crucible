# ADR-0123: `crucible dsl analyze` exposes structural metrics and similarity

- **Status**: accepted
- **Date**: 2027-01-01

## Context

Fathom must reject structurally duplicate hypotheses before any backtest, using only numbers
Crucible computes. ADR-0099 already defines the structural metrics (`crucible/dsl/metrics.py`)
and the Sørensen-Dice subtree similarity (`crucible/dsl/similarity.py`), but no command exposes
them: a caller would have to import the library and assemble the identities, metrics and pool
ranking itself. The same numbers should be available as one deterministic CLI document so an
agent can compute them without market data, without recording a trial and without inventing a
threshold or a verdict.

## Decision

**1. Add `crucible dsl analyze` as a thin CLI command.**

```
crucible dsl analyze --expression TEXT [--params FILE] [--signal-input ratio_adjusted|unadjusted]
                     [--pool FILE] [--json]
```

The handler lives in its own small module, `crucible/cli/dsl_commands.py`, and calls
`compile_expression`, `structural_metrics` and `pool_similarity` as they are. It adds no formula,
no threshold, no judgement, reads no market data and records no trial. `--params` is a JSON object
of `{name: number}` bindings passed to `compile_expression`; `--pool` is a JSON object of
`{key: expression text}` whose entries are parsed and passed to `pool_similarity`. Anything else
is refused with the existing structured `{"error": ...}` CLI path and exit code 1 (ADR-0059),
naming the offending pool key when a pool entry is not valid.

**2. The `--json` document is `schema_version: 1`, `kind: "dsl_analysis"`.**

Its keys are `expression` (as given), `canonical_text`, `structure_id`, `parameterization_id`,
`compiled_id`, `signal_input`, `warmup_bars`, `metrics` and `similarity`. `metrics` carries every
field of `StructuralMetrics`, with `result` rendered by the now-public
`crucible.dsl.types.describe_type` (`bool`, `literal`, `series(price^1)`, ...). `similarity` is
the `pool_similarity` hits in the library's order (`-similarity`, then `key`), each
`{key, structure_id, similarity, common_nodes}`; it is `null` when no `--pool` was given and `[]`
for an empty pool. Without `--json` the command prints a short human-readable rendering of the
same fields.

**3. Describe the document with a JSON Schema.**

`crucible schema --kind dsl-analysis` prints the pydantic model's schema, like the other
document kinds (`futures-compare`, `prop-evaluation`). The command builds the document through
that same model, so the emitted JSON and the schema cannot drift. There is deliberately no MCP
tool: the command is for the CLI/research path, and adding a tool was not asked for.

**4. `describe_type` becomes public.**

`crucible/dsl/types.py` already formatted a type as `bool`, `literal` or `series(...)` for refusal
messages. That one formatter is renamed from `_describe` to `describe_type` and exported, rather
than duplicating a second spelling of the root type in the CLI.

## Alternatives considered

- **Put the analysis in a new library module and have the CLI just print it.** Rejected for now:
  the task is to expose existing numbers as a command, and keeping the document shape next to the
  command avoids adding a fourth structural API that nobody else calls. `compile_expression`,
  `structural_metrics` and `pool_similarity` remain the library entry points.
- **Emit the raw `ExprType` dataclass (or its dict) as `metrics.result`.** Rejected: it is not a
  stable readable value; the existing readable formatter is what refusal messages already use.
- **Try each pool expression with `compile_expression`.** Rejected: a pool member is compared by
  structure, not compiled for a run; `parse` validates grammar and typing without imposing a
  signal-input root rule (a price-level expression is a legitimate structure to compare), and the
  task says to name the key when a pool expression does not parse.
- **Use `argparse` `choices` for `--signal-input`.** Rejected: that exits 2 with usage text instead
  of the structured error envelope; passing the value to `compile_expression` reuses its existing
  refusal and keeps exit code 1 under `--json`.
- **Sort or threshold the similarity list.** Rejected: the library's own order is the contract;
  the command reports it, chooses no cutoff and makes no duplicate/keep decision.

## Consequences

- `crucible dsl analyze --json` gives Fathom one deterministic document with the three identities,
  warm-up, structural metrics and optional pool similarity, computed with no data or trial.
- `dsl_analysis` becomes a versioned output document (`schema_version` 1) with its JSON Schema at
  `crucible schema --kind dsl-analysis`; adding a key is additive, removing/renaming one bumps the
  version.
- `describe_type` joins the public `crucible.dsl` surface without changing any calculation.
- No golden fixture, artifact schema, config hash or MCP tool changes.

"""The compact prop robustness report (C7e, ADR-0114): ``prop_report.md``.

It is a fixed order of sections built from ``summary.json`` (and the sealed ``manifest.json`` for
provenance), so it holds NO new number: every value it prints is already in the artifact. It is
deterministic -- the same inputs give the same bytes, with no wall-clock values -- and its first
sentence says the result is not a recommendation. It is a PRESENTATION file: the seal's digest
covers the result names and ``*.parquet`` only, so writing ``prop_report.md`` inside a sealed
artifact cannot change its ``artifact_id`` (``crucible artifact verify`` still passes).

The sections, in order (ADR-0114 section 6):

1. the header with the not-a-recommendation sentence;
2. the verdict: level, text, blockers and flags;
3. the pass probability against the null bar, raw and Bonferroni-adjusted;
4. the labels: unverified, counterfactual, the cost bound, eligibility, unmodelled rules;
5. the stress table;
6. the cuts tables, the session of fails and the multiple-comparisons note;
7. the cash per attempt with its label;
8. provenance: ruleset hash, data fingerprint, code identity and the null-reference match keys.

Reading files is ``write_prop_report``; the rendering itself is a pure function of two mappings.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from crucible.core.errors import ConfigurationError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

__all__ = ["NOT_A_RECOMMENDATION", "prop_report", "write_prop_report"]

NOT_A_RECOMMENDATION = (
    "This is a historical simulation of one prop firm's rules, costs and window, not a prediction "
    "and not a recommendation. It is evidence about a pass probability, and it can be wrong."
)

_REPORT_FILE = "prop_report.md"

_CUT_DIMENSIONS = (
    "calendar_year",
    "calendar_quarter",
    "regime",
    "trend",
    "roll_spans",
    "roll_days",
    "session",
)
"""Every cuts dimension in report order: the ones a disabled flag can remove."""


def _mapping(value: object, what: str) -> Mapping[str, object]:
    if not isinstance(value, dict):
        msg = f"summary.json: {what} is not an object (got {type(value).__name__})"
        raise ConfigurationError(msg)
    return value


def _sequence(value: object, what: str) -> Sequence[object]:
    if not isinstance(value, list):
        msg = f"summary.json: {what} is not a list (got {type(value).__name__})"
        raise ConfigurationError(msg)
    return value


def _strings(value: object, what: str) -> list[str]:
    items = _sequence(value, what)
    for item in items:
        if not isinstance(item, str):
            msg = f"summary.json: {what} holds a non-string entry"
            raise ConfigurationError(msg)
    return [item for item in items if isinstance(item, str)]


def _pct(value: object) -> str:
    return "n/a" if not isinstance(value, (int, float)) else f"{value * 100:.1f}%"


def _interval_text(interval: Mapping[str, object]) -> str:
    status = interval.get("status")
    if status != "available":
        shown = status if isinstance(status, str) and status else "unavailable"
        return f"{shown} ({interval.get('reason') or 'no reason recorded'})"
    return f"{_pct(interval.get('low'))} .. {_pct(interval.get('high'))}"


def _verdict_section(summary: Mapping[str, object]) -> list[str]:
    verdict = summary.get("verdict")
    if not isinstance(verdict, dict):
        msg = (
            "summary.json carries no 'verdict': it was written before C7e (schema_version 1). "
            "Re-run the evaluation with this version to get one"
        )
        raise ConfigurationError(msg)
    lines = [
        "## Verdict",
        "",
        f"**{_level_name(str(verdict['level']))}** (`{verdict['level']}`)",
        "",
    ]
    lines.append(str(verdict["text"]))
    blockers = _sequence(verdict.get("blockers"), "verdict.blockers")
    lines.append("")
    lines.append(
        "**Blockers:** " + (", ".join(f"`{code}`" for code in blockers) if blockers else "none")
    )
    flags = _sequence(verdict.get("flags"), "verdict.flags")
    if flags:
        lines.append("")
        lines.append("**Flags:**")
        for entry in flags:
            flag = _mapping(entry, "verdict.flags[]")
            lines.append(f"- `{flag['code']}`: {flag['text']}")
    return lines


def _level_name(level: str) -> str:
    return {
        "some_evidence": "Some evidence",
        "not_conclusive": "Not conclusive",
        "no_edge_detected": "No edge detected",
    }.get(level, level)


def _probability_section(summary: Mapping[str, object], primary: Mapping[str, object]) -> list[str]:
    verdict = _mapping(summary["verdict"], "verdict")
    interval = _mapping(verdict["interval"], "verdict.interval")
    probability = _mapping(primary["probability"], "scenarios[0].probability")
    reported = _mapping(probability["interval"], "scenarios[0].probability.interval")
    confidence = interval.get("confidence")
    bootstrap = primary.get("bootstrap")
    reported_confidence: object = None
    if isinstance(bootstrap, dict):
        record = bootstrap.get("pass_probability")
        if isinstance(record, dict):
            reported_confidence = record.get("confidence")
    trials = _mapping(verdict.get("compared"), "verdict.compared")
    lines = [
        "## Pass probability versus the null bar",
        "",
        "| Quantity | Value |",
        "|---|---|",
        f"| `{probability['field']}` | {_pct(probability.get('value'))} "
        f"({probability.get('passes_complete')} of {probability.get('complete_starts')} complete "
        "starts) |",
        "| Reported interval"
        + (f" ({_pct(reported_confidence)} two-sided)" if reported_confidence is not None else "")
        + f" | {_interval_text(reported)} |",
        f"| Compared interval (Bonferroni, {trials.get('effective_trials')} effective trial(s), "
        f"{_pct(confidence)}) | {_interval_text(interval)} |",
        f"| Null bar (max over the null reference's cells) | {_pct(verdict.get('null_bar'))} |",
    ]
    if interval.get("raw_low") is not None:
        lines.append(
            f"| Compared interval, unadjusted | {_pct(interval.get('raw_low'))} .. "
            f"{_pct(interval.get('raw_high'))} |"
        )
    lines.append(
        "| Effective independent attempts | "
        f"{trials.get('effective_independent_attempts') or 'n/a'} |"
    )
    return lines


def _labels_section(summary: Mapping[str, object], primary: Mapping[str, object]) -> list[str]:
    ruleset = _mapping(summary["ruleset"], "ruleset")
    eligibility = _mapping(primary["practical_eligibility"], "scenarios[0].practical_eligibility")
    unmodeled = _sequence(primary.get("unmodeled_rules"), "scenarios[0].unmodeled_rules")
    superseded = summary.get("superseded")
    lines = [
        "## Labels",
        "",
        f"- Ruleset `{ruleset['ruleset_id']}` v{ruleset['version']}: "
        f"**{ruleset['verification_status']}**.",
    ]
    if isinstance(superseded, dict):
        newer = superseded.get("superseded_by_version")
        file = superseded.get("superseded_by_file")
        lines.append(
            f"- Superseded: v{superseded.get('version')} is superseded by `{file}` (v{newer}); "
            "the evaluation still ran because an account may have been bought under these rules."
        )
    lines.extend(
        [
            f"- Practical eligibility: **{eligibility['status']}**"
            + (
                f" ({', '.join(_strings(eligibility['conditions'], 'eligibility.conditions'))})"
                if eligibility.get("conditions")
                else ""
            )
            + ".",
            f"- Cost bound: **{summary.get('cost_bound') or 'none'}**.",
            f"- Estimate status: **{primary.get('estimate_status')}**"
            + (
                " (" + "; ".join(_strings(primary["estimate_reasons"], "estimate_reasons")) + ")"
                if primary.get("estimate_reasons")
                else ""
            )
            + ".",
        ]
    )
    if unmodeled:
        lines.append("- Unmodelled firm rules:")
        for entry in unmodeled:
            rule = _mapping(entry, "scenarios[0].unmodeled_rules[]")
            lines.append(f"  - `{rule['rule']}` ({rule['materiality']})")
    else:
        lines.append("- Unmodelled firm rules: none declared.")
    return lines


def _stress_section(summary: Mapping[str, object]) -> list[str]:
    stress = summary.get("stress")
    if not isinstance(stress, dict):
        return ["## Stress", "", "Not assessed: the evaluation ran without a stress grid."]
    lines = [
        "## Stress",
        "",
        "| Scenario | Cell | Pass probability | Change | Flips to pass / to fail |",
        "|---|---|---|---|---|",
    ]
    for scenario_entry in _sequence(stress["scenarios"], "stress.scenarios"):
        scenario = _mapping(scenario_entry, "stress.scenarios[]")
        for cell_entry in _sequence(scenario["cells"], "stress.cells"):
            cell = _mapping(cell_entry, "stress.cells[]")
            flips = _mapping(cell["flips"], "stress.cells[].flips")
            change = cell.get("pass_probability_change")
            change_text = (
                "baseline"
                if cell.get("is_baseline")
                else ("n/a" if not isinstance(change, (int, float)) else f"{change * 100:+.1f} pp")
            )
            lines.append(
                f"| {scenario['scenario_id']} | {cell['cell_id']} | "
                f"{_pct(_mapping(cell['probability'], 'stress.cells[].probability').get('value'))} "
                f"| {change_text} | "
                f"{flips['to_pass']} / {flips['to_fail']} |"
            )
    return lines


def _disabled_cuts(cuts: Mapping[str, object]) -> list[str]:
    """The dimensions a cuts block did not assess (disabled in the cuts file or absent)."""
    recorded = cuts.get("disabled_dimensions")
    disabled: set[str] = set()
    if isinstance(recorded, list) and all(isinstance(item, str) for item in recorded):
        disabled.update(item for item in recorded if isinstance(item, str))
    else:
        present: set[str] = set()
        for entry in _sequence(cuts.get("dimensions", []), "cuts.dimensions"):
            dimension = _mapping(entry, "cuts.dimensions[]")
            name = dimension.get("dimension")
            if isinstance(name, str):
                present.add(name)
        disabled.update(
            item for item in _CUT_DIMENSIONS if item != "session" and item not in present
        )
    if not isinstance(cuts.get("session_fails"), dict):
        # an absent session block is never a passed session check
        disabled.add("session")
    return [item for item in _CUT_DIMENSIONS if item in disabled]


def _cuts_section(summary: Mapping[str, object]) -> list[str]:
    cuts = summary.get("cuts")
    if not isinstance(cuts, dict):
        return ["## Cuts", "", "Not assessed: the evaluation ran without a cuts definition."]
    lines = ["## Cuts", ""]
    disabled = _disabled_cuts(cuts)
    if disabled:
        lines.append(
            "Not assessed (disabled in the cuts file): "
            + ", ".join(f"`{item}`" for item in disabled)
            + "."
        )
        lines.append("")
    for dimension_entry in _sequence(cuts["dimensions"], "cuts.dimensions"):
        dimension = _mapping(dimension_entry, "cuts.dimensions[]")
        lines.append(f"### {dimension['dimension']}")
        lines.append("")
        lines.append("| Label | Complete | Pass probability | Interval | Dominant fail rule |")
        lines.append("|---|---|---|---|---|")
        for cut_entry in _sequence(dimension["cuts"], "cuts.dimensions[].cuts"):
            cut = _mapping(cut_entry, "cuts.dimensions[].cuts[]")
            value = cut.get("conditional_pass_probability")
            lines.append(
                f"| {cut['label']} | {cut['complete_starts']} | {_pct(value)} | "
                f"{_interval_text(_mapping(cut['interval'], 'cuts.interval'))} | "
                f"{cut.get('dominant_failure_rule') or '-'} |"
            )
        lines.append("")
    session_entry = cuts.get("session_fails")
    if isinstance(session_entry, dict):
        session = _mapping(session_entry, "cuts.session_fails")
        lines.extend(
            [
                "### Session of fails",
                "",
                f"RTH {session['rth']} · ETH {session['eth']} · non-fails "
                f"{session['non_fails']} · total fails {session['total_fails']}.",
                "",
            ]
        )
    lines.extend(
        [
            "These cuts are multiple comparisons and overlapping attempts make neighbouring cuts "
            "dependent; every cut inherits the baseline's labels and none of them is a separate "
            "result.",
        ]
    )
    return lines


def _cash_section(primary: Mapping[str, object]) -> list[str]:
    cash = _mapping(primary["cash"], "scenarios[0].cash")
    value = cash.get("mean_net_cash_usd")
    if cash.get("status") == "unavailable" or value is None:
        shown = "not reported (no complete start or an unpriced cost)"
    else:
        shown = f"${float(str(value)):,.2f}"
    return [
        "## Cash per attempt",
        "",
        f"Mean net cash per attempt: **{shown}** (label: `{cash['status']}`).",
    ]


def _provenance_section(
    summary: Mapping[str, object], manifest: Mapping[str, object] | None
) -> list[str]:
    ruleset = _mapping(summary["ruleset"], "ruleset")
    verdict = _mapping(summary["verdict"], "verdict")
    reference = verdict.get("null_reference")
    lines = [
        "## Provenance",
        "",
        f"- Ruleset: `{ruleset['ruleset_id']}` v{ruleset['version']}, sha256 "
        f"`{ruleset['ruleset_sha256']}`",
        f"- Window: {_mapping(summary['window'], 'window')['start']} .. "
        f"{_mapping(summary['window'], 'window')['end']}",
        f"- Evaluation: `{summary['evaluation_id']}`",
    ]
    if manifest is not None:
        datasets = manifest.get("datasets")
        if isinstance(datasets, dict):
            lines.append(
                "- Data: "
                + ", ".join(
                    f"{role}={_mapping(ref, 'datasets[]').get('content_hash')}"
                    for role, ref in sorted(datasets.items())
                )
            )
        lines.append(f"- Artifact: `{manifest.get('artifact_id', 'unsealed')}`")
        lines.append(f"- Evaluation version: `{manifest.get('evaluation_version')}`")
    if isinstance(reference, dict):
        lines.append(
            "- Null reference: measured on "
            f"{_mapping(reference['window'], 'null_reference.window')['start']} .. "
            f"{_mapping(reference['window'], 'null_reference.window')['end']}, ruleset sha256 "
            f"`{_mapping(reference['ruleset'], 'null_reference.ruleset')['sha256']}`, "
            f"data `{reference.get('data_fingerprint')}`"
        )
    else:
        lines.append("- Null reference: none (the verdict carries `null_not_assessed`).")
    return lines


def prop_report(summary: Mapping[str, object], manifest: Mapping[str, object] | None = None) -> str:
    """Render ``prop_report.md`` from one evaluation's blocks (a pure, deterministic function)."""
    scenarios = _sequence(summary.get("scenarios"), "scenarios")
    if not scenarios:
        msg = "summary.json holds no scenarios: there is nothing to report"
        raise ConfigurationError(msg)
    primary = _mapping(scenarios[0], "scenarios[0]")
    lines: list[str] = [
        f"# Prop robustness report — {summary['evaluation_id']}",
        "",
        f"> {NOT_A_RECOMMENDATION}",
        "",
        f"Ruleset `{_mapping(summary['ruleset'], 'ruleset')['ruleset_id']}` · window "
        f"{_mapping(summary['window'], 'window')['start']} .. "
        f"{_mapping(summary['window'], 'window')['end']} · H = "
        f"{summary['horizon_trading_days']} trading days · {summary['execution_mode']} execution",
        "",
    ]
    lines.extend(_verdict_section(summary))
    lines.append("")
    lines.extend(_probability_section(summary, primary))
    lines.append("")
    lines.extend(_labels_section(summary, primary))
    lines.append("")
    lines.extend(_stress_section(summary))
    lines.append("")
    lines.extend(_cuts_section(summary))
    lines.append("")
    lines.extend(_cash_section(primary))
    lines.append("")
    lines.extend(_provenance_section(summary, manifest))
    return "\n".join(lines) + "\n"


def _read_json(path: Path, what: str) -> dict[str, object]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"cannot read {what} {path}: {exc}"
        raise ConfigurationError(msg) from exc
    if not isinstance(payload, dict):
        msg = f"{what} {path} is not a JSON object"
        raise ConfigurationError(msg)
    return payload


def write_prop_report(evaluation_dir: Path, out: Path | None = None) -> Path:
    """Read ``summary.json`` (and ``manifest.json`` when sealed) and write the report.

    ``out`` defaults to ``prop_report.md`` inside the evaluation directory.
    """
    summary = _read_json(evaluation_dir / "summary.json", "summary.json")
    manifest_path = evaluation_dir / "manifest.json"
    manifest = _read_json(manifest_path, "manifest.json") if manifest_path.is_file() else None
    target = evaluation_dir / _REPORT_FILE if out is None else out
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(prop_report(summary, manifest), encoding="utf-8", newline="\n")
    return target

"""Prop-firm entry points: ruleset validation and the two JSON Schemas (ADR-0106 section 6).

``crucible prop validate <ruleset.yaml>`` and ``crucible schema --kind prop-ruleset|prop-attempt``
are thin wrappers over ``validate_ruleset_document``, ``ruleset_json_schema`` and
``attempt_json_schema``. Validating changes no file: it reports the ruleset's identity, its content
hash, its verification status, its rule coverage and the warnings that coverage implies.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import TypeAdapter

from crucible.core.errors import ConfigurationError
from crucible.prop.attempt import AttemptResult
from crucible.prop.coverage import (
    coverage_warnings,
    evaluation_status,
    material_unmodeled,
    rule_coverage,
)
from crucible.prop.rules_schema import COST_COMPONENTS
from crucible.prop.ruleset import Attribution, PropRuleset, Verification, load_ruleset
from crucible.prop.scenarios import scenarios

_ATTEMPT_ADAPTER: TypeAdapter[AttemptResult] = TypeAdapter(AttemptResult)


def attribution_document(source: Attribution) -> dict[str, object]:
    """One attribution as JSON-ready values (the snapshot hash is the evidence).

    An image attribution carries its own block: the image's sha256, its path under the private
    snapshots root, the transcription and who made it when. The transcription is the evidence for
    a value that is printed only in the image, so a report that dropped it would drop the value.
    """
    return {
        "url": source.url,
        "provided_by": source.provided_by,
        "quote": source.quote,
        "snapshot_sha256": source.snapshot_sha256,
        "retrieved_at": source.retrieved_at.isoformat(),
        "section": source.section,
        "synthetic": source.synthetic,
        "image_snapshot_sha256": source.image_snapshot_sha256,
        "image_path": source.image_path,
        "transcription": source.transcription,
        "transcribed_by": source.transcribed_by,
        "transcribed_at": (
            None if source.transcribed_at is None else source.transcribed_at.isoformat()
        ),
    }


def verification_document(verification: Verification) -> dict[str, object]:
    return {
        "status": verification.status,
        "confirmed_by": verification.confirmed_by,
        "confirmed_at": (
            None if verification.confirmed_at is None else verification.confirmed_at.isoformat()
        ),
        "confirmation_note": verification.confirmation_note,
        "rules_checked": list(verification.rules_checked),
    }


def ruleset_document(ruleset: PropRuleset) -> dict[str, object]:
    """Everything ``crucible prop validate`` reports about one ruleset; changes nothing."""
    rows = rule_coverage(ruleset)
    return {
        "ruleset_id": ruleset.ruleset_id,
        "version": ruleset.version,
        "ruleset_sha256": ruleset.ruleset_sha256,
        "schema_version": ruleset.schema_version,
        "firm": ruleset.firm,
        "program": ruleset.program,
        "account_size_usd": str(ruleset.account_size_usd),
        "platform": ruleset.platform,
        "addons": list(ruleset.addons),
        "jurisdiction": ruleset.jurisdiction,
        "as_of": ruleset.as_of.isoformat(),
        "effective_from": ruleset.effective_from.isoformat(),
        "effective_to": (
            None if ruleset.effective_to is None else ruleset.effective_to.isoformat()
        ),
        "instruments": [
            {"root": item.root, "contract_weight": str(item.contract_weight)}
            for item in ruleset.instruments
        ],
        "verification": verification_document(ruleset.verification),
        "verified": ruleset.verified,
        "reset": {"time": ruleset.reset.time.isoformat(), "tz": ruleset.reset.tz},
        "commissions": {
            "status": ruleset.commissions.status,
            "evidence": ruleset.commissions.evidence,
            "components": {
                name: {
                    "status": declaration.status,
                    "evidence": declaration.evidence,
                    "text": declaration.text,
                }
                for name in COST_COMPONENTS
                for declaration in (ruleset.commissions.components.declaration(name),)
            },
            "all_in": ruleset.commissions.all_in,
            "excluded_components": list(ruleset.commissions.excluded_components),
            "unknown_components": list(ruleset.commissions.unknown_components),
            "per_side_usd": {
                root: str(value) for root, value in ruleset.commissions.per_side_usd.items()
            },
            "platform": ruleset.commissions.platform,
        },
        "conflicts": [
            {
                "conflict_id": conflict.conflict_id,
                "rule_id": conflict.rule_id,
                "field": conflict.field,
                "selected_value": conflict.selected_value,
                "alternatives": [
                    {"value": alt.value, "source": attribution_document(alt.source)}
                    for alt in conflict.alternatives
                ],
                "rationale": conflict.rationale,
            }
            for conflict in ruleset.conflicts
        ],
        "evidence_counts": _evidence_counts(ruleset),
        "not_modeled_by_materiality": _not_modeled_counts(ruleset),
        "scenarios": [item.scenario_id for item in scenarios(ruleset)],
        "phases": [
            {
                "phase_id": phase.phase_id,
                "kind": phase.kind,
                "starting_balance_usd": str(phase.starting_balance_usd),
                "rules": [rule.rule_id for rule in (*phase.rules, *phase.pass_conditions)],
                "fees_usd": [str(fee.amount_usd) for fee in phase.fees],
            }
            for phase in ruleset.phases
        ],
        "rules": [
            {
                "phase_id": phase.phase_id,
                "group": group,
                "rule_id": rule.rule_id,
                "kind": rule.kind,
                "fields": rule.model_dump(mode="json"),
            }
            for phase in ruleset.phases
            for group, items in (
                ("rule", phase.rules),
                ("pass_condition", phase.pass_conditions),
                ("fee", phase.fees),
            )
            for rule in items
        ],
        "rule_coverage": [
            {
                "rule": row.rule,
                "description": row.description,
                "modeled": row.modeled,
                "materiality": row.materiality,
                "source": attribution_document(row.source),
            }
            for row in rows
        ],
        "evaluation_status": evaluation_status(rows),
        "material_unmodeled": list(material_unmodeled(rows)),
        "warnings": list(coverage_warnings(rows, ruleset)),
    }


def _evidence_counts(ruleset: PropRuleset) -> dict[str, int]:
    counts: dict[str, int] = {}
    for phase in ruleset.phases:
        for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
            counts[rule.evidence] = counts.get(rule.evidence, 0) + 1
    return dict(sorted(counts.items()))


def _not_modeled_counts(ruleset: PropRuleset) -> dict[str, int]:
    counts: dict[str, int] = {}
    for entry in ruleset.not_modeled:
        counts[entry.materiality] = counts.get(entry.materiality, 0) + 1
    return dict(sorted(counts.items()))


def listing_document(ruleset: PropRuleset) -> dict[str, object]:
    """One row of ``crucible prop list --json``."""
    rows = rule_coverage(ruleset)
    return {
        "ruleset_id": ruleset.ruleset_id,
        "version": ruleset.version,
        "firm": ruleset.firm,
        "program": ruleset.program,
        "ruleset_sha256": ruleset.ruleset_sha256,
        "verified": ruleset.verified,
        "verification_status": ruleset.verification.status,
        "evidence_counts": _evidence_counts(ruleset),
        "conflicts": len(ruleset.conflicts),
        "not_modeled_by_materiality": _not_modeled_counts(ruleset),
        "evaluation_status": evaluation_status(rows),
    }


def validate_ruleset_document(
    path: str | Path, snapshots_root: str | Path | None = None
) -> dict[str, object]:
    """Load and report one ruleset file. A file that does not validate is refused.

    With ``snapshots_root`` the evidence self-check runs too (``crucible.prop.sources``): every
    citation must resolve to the saved bytes under that folder, and an image transcription's file
    must hash to its declared sha256. A citation that does not resolve refuses the validation.
    """
    ruleset = load_ruleset(Path(path))
    document = ruleset_document(ruleset)
    if snapshots_root is not None:
        from crucible.prop.sources import verify_sources

        check = verify_sources(ruleset, snapshots_root)
        document["evidence_check"] = {
            "root": check.root,
            "attributions": check.attributions,
            "images": check.images,
            "synthetic": check.synthetic,
            "snapshots": check.snapshots,
            "summary": check.summary(),
        }
    return document


def ruleset_json_schema() -> dict[str, object]:
    """The JSON Schema of a ruleset file (``PropRuleset``)."""
    return PropRuleset.model_json_schema()


def attempt_json_schema() -> dict[str, object]:
    """The JSON Schema of an ``AttemptResult`` document."""
    return _ATTEMPT_ADAPTER.json_schema()


def schema_document(kind: str) -> dict[str, object]:
    """``crucible schema --kind prop-ruleset|prop-attempt``."""
    if kind == "prop-ruleset":
        return ruleset_json_schema()
    if kind == "prop-attempt":
        return attempt_json_schema()
    msg = f"unknown prop schema {kind!r}; use prop-ruleset or prop-attempt"
    raise ConfigurationError(msg)

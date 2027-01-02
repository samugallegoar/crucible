"""Scenario rule coverage from the attempts (ADR-0106): a rule is modeled only if every attempt
modeled it.

Each row is built by hand so the aggregation rule is visible: the scenario's coverage is the
intersection of the attempts' coverage rows. A news rule covered by every attempt stays modeled;
one attempt without coverage makes the rule unmodeled (material) with that attempt's reason. The
order is the first attempt's order, so the summary and the verdict stay deterministic.
"""

from __future__ import annotations

import datetime as dt

from crucible.prop.coverage import (
    RuleCoverageRow,
    attempt_coverage,
    evaluation_status,
    material_unmodeled,
)
from crucible.prop.ruleset import Attribution

SOURCE = Attribution(
    url="https://example.invalid/synthetic-rules",
    quote="Synthetic rule value invented for a test, not a real firm's rule",
    snapshot_sha256="0" * 64,
    retrieved_at=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
    synthetic=True,
)

COVERED = RuleCoverageRow(
    rule="evaluation.cpi_window",
    description="A news window around CPI releases",
    materiality="immaterial",
    modeled=True,
    source=SOURCE,
)
UNCOVERED = RuleCoverageRow(
    rule="evaluation.cpi_window",
    description=(
        "A news window around CPI releases: the economic calendar does not cover the attempt period"
    ),
    materiality="material",
    modeled=False,
    source=SOURCE,
)
DECLARED = RuleCoverageRow(
    rule="two_percent_price_limit_restriction",
    description="A declared unmodeled restriction",
    materiality="material",
    modeled=False,
    source=SOURCE,
    becomes_immaterial_if="an audit shows it never affected a trade",
)


def test_a_rule_modeled_in_every_attempt_is_modeled_in_the_scenario() -> None:
    coverage = attempt_coverage([[COVERED, DECLARED], [COVERED, DECLARED]])
    assert [(row.rule, row.modeled, row.materiality) for row in coverage] == [
        ("evaluation.cpi_window", True, "immaterial"),
        ("two_percent_price_limit_restriction", False, "material"),
    ]
    assert coverage[0].description == COVERED.description
    assert coverage[1].becomes_immaterial_if == "an audit shows it never affected a trade"
    assert material_unmodeled(coverage) == ("two_percent_price_limit_restriction",)
    assert evaluation_status(coverage) == "conditional_on_modeled_rules"


def test_a_rule_uncovered_in_any_attempt_is_unmodeled_with_its_reason() -> None:
    coverage = attempt_coverage([[COVERED], [UNCOVERED], [COVERED]])
    assert len(coverage) == 1
    row = coverage[0]
    assert row.rule == "evaluation.cpi_window"
    assert row.modeled is False
    assert row.materiality == "material"
    assert "the economic calendar does not cover the attempt period" in row.description
    assert material_unmodeled(coverage) == ("evaluation.cpi_window",)
    assert evaluation_status(coverage) == "conditional_on_modeled_rules"


def test_distinct_reasons_are_kept_and_the_worst_materiality_wins() -> None:
    missing_type = RuleCoverageRow(
        rule="evaluation.news",
        description="News rule: event type(s) NFP are not in the economic calendar",
        materiality="critical",
        modeled=False,
        source=SOURCE,
    )
    unreached = RuleCoverageRow(
        rule="evaluation.news",
        description="News rule: the economic calendar does not cover the attempt period",
        materiality="material",
        modeled=False,
        source=SOURCE,
    )
    coverage = attempt_coverage([[missing_type], [unreached], [unreached]])
    assert len(coverage) == 1
    assert coverage[0].materiality == "critical"
    assert "event type(s) NFP" in coverage[0].description
    assert "does not cover the attempt period" in coverage[0].description
    assert evaluation_status(coverage) == "blocked"

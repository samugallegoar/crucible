"""Batch mode of ``crucible prop confirm`` (ADR-0118), on copies under ``tmp_path`` only."""

from __future__ import annotations

import asyncio
import json
import sys
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
import yaml

from crucible.cli.main import main
from crucible.core.errors import ConfigurationError
from crucible.prop.confirm import (
    batch_digest,
    confirm_batch,
    confirm_ruleset,
    manifest_lines,
    prepare_batch,
    review_lines,
)
from crucible.prop.list import default_root
from crucible.prop.ruleset import (
    PropRuleset,
    load_ruleset,
    write_verification_sidecar,
)

_COMPONENTS = {
    name: {"status": "included", "evidence": "official_quote", "text": "included in commission"}
    for name in ("exchange", "clearing", "nfa", "other")
}


def _source(
    quote: str = "Synthetic rule value invented for a test", *, synthetic: bool = False
) -> dict[str, Any]:
    return {
        "url": "https://example.invalid/synthetic-rules",
        "quote": quote,
        "snapshot_sha256": "a" * 64,
        "retrieved_at": "2024-01-01T00:00:00+00:00",
        "section": "1",
        "synthetic": synthetic,
    }


def _ruleset(
    ruleset_id: str,
    *,
    firm: str = "SyntheticFirm A",
    program: str = "Synthetic Evaluation",
    account_size: str = "50000",
    drawdown: str = "2500",
    version: int = 1,
    synthetic: bool = False,
    with_assumption: bool = True,
    with_conflict: bool = True,
    include_target: bool = True,
    with_immaterial_not_modeled: bool = False,
) -> PropRuleset:
    source = _source(synthetic=synthetic)
    drawdown_rule: dict[str, Any] = {
        "kind": "static_drawdown",
        "rule_id": "max_drawdown",
        "description": f"Static drawdown of {drawdown} USD",
        "amount_usd": drawdown,
        "basis": "equity",
        "evaluated": "intraday",
        "comparison": "<=",
        "action": "fail",
        "source": source,
        "evidence": "official_quote",
    }
    if with_assumption:
        drawdown_rule["evidence"] = "assumption"
        drawdown_rule["assumption"] = {
            "name": "drawdown_is_equity_based",
            "rationale": "The page is silent on basis; conservative equity basis.",
            "assumption_kind": "section7_default",
        }
    pass_condition = {
        "kind": "profit_target",
        "rule_id": "target",
        "description": "Reach the profit target on closed balance",
        "amount_usd": "5000",
        "basis": "balance",
        "evaluated": "eod",
        "comparison": ">=",
        "action": "promote_phase",
        "source": source,
        "evidence": "official_quote",
    }
    fee = {
        "kind": "fee",
        "rule_id": "monthly_fee",
        "description": "Monthly activation fee",
        "fee_kind": "monthly",
        "when": "per_month",
        "amount_usd": "100",
        "comparison": ">=",
        "action": "charge",
        "source": source,
        "evidence": "official_quote",
    }
    raw: dict[str, Any] = {
        "schema_version": 2,
        "ruleset_id": ruleset_id,
        "version": version,
        "firm": firm,
        "program": program,
        "account_size_usd": account_size,
        "as_of": "2024-01-01",
        "effective_from": "2024-01-01",
        "instruments": [{"root": "ES", "contract_weight": "1"}],
        "reset": {"time": "17:00:00", "tz": "America/Chicago"},
        "commissions": {
            "status": "known",
            "components": _COMPONENTS,
            "per_side_usd": {"ES": "2.00"},
            "platform": None,
            "source": source,
        },
        "conflicts": [],
        "not_modeled": [
            {
                "rule": "news_trading",
                "description": "News windows are not modeled",
                "materiality": "material",
                "source": _source("Synthetic unmodeled rule", synthetic=synthetic),
            }
        ],
        "phases": [
            {
                "phase_id": "evaluation",
                "kind": "evaluation",
                "starting_balance_usd": account_size,
                "rules": [drawdown_rule],
                "pass_conditions": [pass_condition] if include_target else [],
                "fees": [fee],
            }
        ],
    }
    if with_immaterial_not_modeled:
        raw["not_modeled"].append(
            {
                "rule": "conduct_note",
                "description": "An immaterial conduct note",
                "materiality": "immaterial",
                "source": _source("Synthetic immaterial note", synthetic=synthetic),
            }
        )
    if with_conflict:
        raw["conflicts"] = [
            {
                "conflict_id": "drawdown-conflict",
                "rule_id": "max_drawdown",
                "field": "amount_usd",
                "selected_value": drawdown,
                "alternatives": [
                    {"value": "3000", "source": _source("Alternative synthetic quote")}
                ],
                "selected_source": _source("Selected synthetic quote"),
                "rationale": "More restrictive reading selected",
                "applicability_checked": True,
            }
        ]
    return PropRuleset.model_validate(raw)


def _write_ruleset(directory: Path, ruleset: PropRuleset, name: str | None = None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (name or f"{ruleset.ruleset_id}.v{ruleset.version}.yaml")
    path.write_text(
        yaml.safe_dump(ruleset.model_dump(mode="json"), sort_keys=False), encoding="utf-8"
    )
    return path


class _TTY:
    def __init__(self, lines: list[str] | None = None) -> None:
        self.lines = list(lines or [])

    def isatty(self) -> bool:
        return True

    def readline(self) -> str:
        return self.lines.pop(0) if self.lines else ""


def _make_reader(count: str, digest: str, prompts: list[str] | None = None) -> Any:
    answers = [count, digest]

    def read(prompt: str) -> str:
        if prompts is not None:
            prompts.append(prompt)
        return answers.pop(0)

    return read


# --------------------------------------------------------------------- selection & validation


def test_selection_refuses_empty_files_plus_firm_and_unmatched_exclude(tmp_path: Path) -> None:
    from io import StringIO

    root = tmp_path / "prop"
    a = _write_ruleset(root / "alpha", _ruleset("alpha-a"))
    b = _write_ruleset(root / "alpha", _ruleset("alpha-b"))
    with pytest.raises(ConfigurationError, match="either FILE arguments or --firm"):
        confirm_batch([a], firm="alpha", root=root, stdin=_TTY(), stdout=StringIO())
    with pytest.raises(ConfigurationError, match="no rulesets selected"):
        confirm_batch([], firm=None, root=None, stdin=_TTY(), stdout=StringIO())
    with pytest.raises(ConfigurationError, match="matched no selected ruleset file name"):
        confirm_batch([a, b], excludes=["*-nope-*"], stdin=_TTY(), stdout=StringIO())
    with pytest.raises(ConfigurationError, match="empty after --exclude"):
        confirm_batch([a], excludes=["alpha-a*"], stdin=_TTY(), stdout=StringIO())
    with pytest.raises(ConfigurationError, match="--root selects under --firm"):
        confirm_batch([a], root=root, stdin=_TTY(), stdout=StringIO())


def test_firm_selection_and_exclude_match_the_file_name(tmp_path: Path) -> None:
    root = tmp_path / "prop"
    _write_ruleset(root / "alpha", _ruleset("alpha-50k"), "alpha-50k.yaml")
    _write_ruleset(root / "alpha", _ruleset("alpha-150k"), "alpha-150k.yaml")
    _write_ruleset(root / "beta", _ruleset("beta-50k", firm="Other Firm"), "beta-50k.yaml")
    out_path = tmp_path / "review.txt"
    with out_path.open("w", encoding="utf-8") as handle:
        result = confirm_batch(
            firm="alpha",
            root=root,
            excludes=["*-150k.yaml"],
            stdin=_TTY(),
            stdout=handle,
            review_only=True,
        )
    text = out_path.read_text(encoding="utf-8")
    assert result.written == ()
    assert "alpha-50k" in text
    assert "alpha-150k" not in text
    assert "beta-50k" not in text
    assert not list(root.rglob("*.verification.yaml"))


def test_multiple_files_in_several_firms_are_refused_naming_them(tmp_path: Path) -> None:
    a = _write_ruleset(tmp_path / "a", _ruleset("alpha", firm="Firm A"))
    b = _write_ruleset(tmp_path / "b", _ruleset("beta", firm="Firm B"))
    with pytest.raises(ConfigurationError, match="ONE firm") as info:
        prepare_batch([a, b])
    assert "Firm A" in str(info.value)
    assert "Firm B" in str(info.value)


def test_one_invalid_or_synthetic_file_refuses_the_batch_before_printing(tmp_path: Path) -> None:
    good = _write_ruleset(tmp_path / "a", _ruleset("good"))
    bad = tmp_path / "bad.yaml"
    bad.write_text("schema_version: 1\nruleset_id: old\nversion: 1\n", encoding="utf-8")
    from io import StringIO

    out = StringIO()
    with pytest.raises(ConfigurationError, match=r"bad\.yaml"):
        confirm_batch([good, bad], stdin=_TTY(), stdout=out, review_only=True)
    assert out.getvalue() == ""
    assert not list(tmp_path.rglob("*.verification.yaml"))

    synthetic = _write_ruleset(tmp_path / "c", _ruleset("synthetic-one", synthetic=True))
    with pytest.raises(ConfigurationError, match="synthetic-one") as info:
        prepare_batch([good, synthetic])
    assert "synthetic attribution" in str(info.value)
    assert not list(tmp_path.rglob("*.verification.yaml"))


def test_already_verified_rulesets_are_skipped_and_listed(tmp_path: Path) -> None:
    verified = _write_ruleset(tmp_path / "a", _ruleset("already"))
    pending = _write_ruleset(tmp_path / "a", _ruleset("waiting", drawdown="3500"))
    ruleset = load_ruleset(verified)
    write_verification_sidecar(
        verified, ruleset, confirmed_by="owner", confirmation_note="previous single confirmation"
    )
    out = tmp_path / "review.txt"
    with out.open("w", encoding="utf-8") as handle:
        result = confirm_batch(
            [verified, pending],
            stdin=_TTY(),
            stdout=handle,
            review_only=True,
        )
    text = out.read_text(encoding="utf-8")
    assert result.skipped == (verified,)
    assert "Skipped (already verified): 1" in text
    assert "already" in text
    assert "waiting" in text
    assert result.batch_digest == batch_digest([load_ruleset(pending)])


# --------------------------------------------------------------------------------- review


def _compact(text: str) -> str:
    return "".join(text.split())


def test_review_groups_by_identity_flattens_variants_and_prints_summary() -> None:
    from crucible.prop.confirm import build_review_model, render_review

    first = _ruleset("one", account_size="50000", drawdown="2500")
    second = _ruleset("two", account_size="50000", drawdown="2500")
    different = _ruleset("three", account_size="100000", drawdown="4000")
    model = build_review_model([first, second, different])
    lines = render_review(model)
    text = "\n".join(lines)
    flat = _compact(text)
    assert lines[0] == "batch review: firm SyntheticFirm A, 3 ruleset(s)"
    assert "#n refers to the ruleset numbered n in the Per ruleset list" in text
    assert "fields not shown are not set" in text
    assert f"batch digest: {batch_digest([first, second, different])}" in text
    assert (
        sum(1 for line in lines if line.strip() == "rule evaluation.max_drawdown: static_drawdown")
        == 1
    )
    assert "Phase evaluation - all 3" in text
    assert "starting_balance_usd:" in text
    # sorted order is one (#1), three (#2), two (#3): the two 50k files are #1 and #3
    assert _compact("50000 -> #1, #3") in flat
    assert _compact("100000 -> #2") in flat
    assert "amount_usd:" in text
    assert _compact("2500 -> #1, #3") in flat
    assert _compact("4000 -> #2") in flat
    assert "basis: equity" in text
    assert "applies to: all 3" in text
    assert "assumption: drawdown_is_equity_based" in text
    assert "Assumptions to accept (1 distinct):" in text
    assert "drawdown_is_equity_based (section7_default)" in text
    assert _compact("touches: rule evaluation.max_drawdown (static_drawdown) -> all 3") in flat
    assert '"amount_usd"' not in text
    assert '"lock"' not in text
    assert "per_side_usd.ES: 2.00" in text
    for number, ruleset in enumerate((first, different, second), start=1):
        expected = _compact(
            f"#{number} {ruleset.ruleset_id} v{ruleset.version} "
            f"size={ruleset.account_size_usd} sha256={ruleset.ruleset_sha256} "
            f"conflicts=1 assumptions=1 material_not_modeled=1"
        )
        assert expected in flat
    assert "Conflicts (1 distinct):" in text
    assert "conflict drawdown-conflict" in text
    assert "Material not_modeled (1 distinct):" in text
    assert "not_modeled news_trading" in text
    assert all(len(line) <= 100 for line in lines)


def test_review_numbers_rulesets_and_compresses_ranges_only_elsewhere() -> None:
    from crucible.prop.confirm import build_review_model, render_review

    ids = ["rs-a", "rs-b", "rs-c", "rs-d", "rs-e"]
    rulesets = [
        _ruleset(ids[0], drawdown="1000", include_target=True, with_conflict=False),
        _ruleset(ids[1], drawdown="1000", include_target=True, with_conflict=False),
        _ruleset(ids[2], drawdown="1000", include_target=False, with_conflict=False),
        _ruleset(ids[3], drawdown="2000", include_target=False, with_conflict=False),
        _ruleset(ids[4], drawdown="1000", include_target=False, with_conflict=False),
    ]
    model = build_review_model(rulesets)
    lines = render_review(model)
    text = "\n".join(lines)
    flat = _compact(text)
    assert "#n refers to the ruleset numbered n in the Per ruleset list" in text
    for number, ruleset_id in enumerate(ids, start=1):
        assert f"#{number} {ruleset_id} v1" in text
    # a non-consecutive set compresses as #1-3, #5
    assert _compact("1000 -> #1-3, #5") in flat
    assert _compact("2000 -> #4") in flat
    # target only in #1 and #2: only in is shorter than all but
    assert _compact("only in #1-2") in flat
    assert "applies to: all 5" in text
    # only the Per ruleset list uses the ruleset ids; everywhere else is #n
    list_start = text.index("Per ruleset (")
    list_end = text.index("\n\n", list_start)
    rest = text[list_end:]
    assert "rs-" not in rest
    # missing #1-2 is shorter than listing the three rulesets that have the target
    other = [
        _ruleset(ids[0], include_target=False, with_conflict=False),
        _ruleset(ids[1], include_target=False, with_conflict=False),
        _ruleset(ids[2], include_target=True, with_conflict=False),
        _ruleset(ids[3], include_target=True, with_conflict=False),
        _ruleset(ids[4], include_target=True, with_conflict=False),
    ]
    other_flat = _compact("\n".join(render_review(build_review_model(other))))
    assert _compact("all but #1-2") in other_flat


def test_review_prints_quote_url_under_one_source_line_and_dedupes_url_per_phase() -> None:
    from crucible.prop.confirm import build_review_model, render_review

    ruleset = _ruleset("one", with_conflict=False)
    lines = render_review(build_review_model([ruleset]))
    text = "\n".join(lines)
    phase_start = text.index("Rules by phase:")
    phase_end = text.index("Ruleset context:")
    phase = text[phase_start:phase_end]
    phase_lines = phase.splitlines()
    source_lines = [line.strip() for line in phase_lines if line.strip().startswith("source [S")]
    assert len(source_lines) == 3  # drawdown rule, target pass condition, monthly fee
    assert all("->" not in line for line in source_lines)
    # the same source is repeated in this phase: quote every time, url only the first time
    assert sum(1 for line in phase_lines if line.strip().startswith("quote:")) == 3
    assert sum(1 for line in phase_lines if line.strip().startswith("url:")) == 1
    # the Sources appendix still has the URL
    appendix = text[text.index("Sources (") :]
    source_entry = appendix.splitlines()
    assert any(line.strip().startswith("url:") for line in source_entry)
    assert all(len(line) <= 100 for line in lines)


def test_review_source_variants_carry_compressed_membership() -> None:
    from crucible.prop.confirm import build_review_model, render_review

    raw_a = _ruleset("alpha", with_conflict=False).model_dump(mode="json")
    raw_b = _ruleset("beta", with_conflict=False).model_dump(mode="json")
    raw_b["phases"][0]["rules"][0]["source"]["quote"] = "A different quote for beta"
    a = PropRuleset.model_validate(raw_a)
    b = PropRuleset.model_validate(raw_b)
    lines = render_review(build_review_model([a, b]))
    # both source variants are shown with their own membership
    rule_lines = [
        line.strip()
        for line in lines
        if line.strip().startswith("source [S") and line.strip().endswith(("-> #1", "-> #2"))
    ]
    assert len(rule_lines) == 2
    assert all(len(line) <= 100 for line in lines)


def test_review_shows_scope_and_not_set_variants() -> None:
    from crucible.prop.confirm import build_review_model, render_review

    raw_a = _ruleset("one", include_target=True, with_conflict=False).model_dump(mode="json")
    raw_a["not_modeled"][0]["description"] = "Edited description"
    a = PropRuleset.model_validate(raw_a)
    b = _ruleset("two", include_target=False, with_conflict=False, with_assumption=False)
    c = _ruleset("three", include_target=True, with_conflict=False)
    d = _ruleset("four", include_target=True, with_conflict=False)
    model = build_review_model([a, b, c, d])
    text = "\n".join(render_review(model))
    flat = _compact(text)
    assert "pass condition evaluation.target: profit_target" in text
    assert _compact("all but #4") in flat
    raw_b = _ruleset("two", include_target=True, with_conflict=False).model_dump(mode="json")
    del raw_b["phases"][0]["rules"][0]["description"]
    b_without = PropRuleset.model_validate(raw_b)
    model2 = build_review_model([a, b_without])
    text2 = "\n".join(render_review(model2))
    flat2 = _compact(text2)
    assert "description:" in text2
    assert _compact("(not set) -> #2") in flat2
    assert _compact("Edited description -> #1") in flat2


def test_review_section_order_is_per_ruleset_judgement_rules_context_sources() -> None:
    from crucible.prop.confirm import build_review_model, render_review

    ruleset = _ruleset("one", with_immaterial_not_modeled=True)
    lines = render_review(build_review_model([ruleset]))
    text = "\n".join(lines)
    headings = [
        "Per ruleset (1):",
        "Assumptions to accept (1 distinct):",
        "Material not_modeled (1 distinct):",
        "Rules by phase:",
        "Immaterial not_modeled (1 distinct):",
        "Ruleset context:",
        "Sources (",
    ]
    positions = [text.index(heading) for heading in headings]
    assert positions == sorted(positions)
    assert text.index("Conflicts (1 distinct):") < text.index(headings[1])


# ----------------------------------------------------------------- structural completeness


def _test_display(value: object) -> str | None:
    import datetime as dt
    from decimal import Decimal

    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else None
    if isinstance(value, str):
        return value if value else None
    if isinstance(value, dt.datetime):
        return value.isoformat().replace("+00:00", "Z")
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, (int, float, Decimal)):
        return str(value)
    return str(value)


def _source_expected(attribution: Any) -> dict[str, str]:
    raw = attribution.model_dump(mode="json")
    out: dict[str, str] = {}
    for key, value in raw.items():
        if value is None or value is False or value == "" or value == []:
            continue
        out[key] = "true" if value is True else str(value)
    return out


def _raw_flatten(
    value: object, prefix: str = "", *, skip: frozenset[str] = frozenset()
) -> dict[str, object]:
    from pydantic import BaseModel

    from crucible.prop.rules_schema import Assumption, Attribution

    out: dict[str, object] = {}

    def walk(item: object, path: str, top: bool = False) -> None:
        if isinstance(item, Attribution):
            out[path] = item
            return
        if isinstance(item, Assumption):
            out[path] = item
            return
        if isinstance(item, BaseModel):
            for name in type(item).model_fields:
                if top and name in skip:
                    continue
                walk(getattr(item, name), f"{path}.{name}" if path else name)
            return
        if isinstance(item, (list, tuple)):
            if not item:
                return
            if all(isinstance(entry, Attribution) for entry in item):
                out[path] = tuple(item)
                return
            if all(isinstance(entry, Assumption) for entry in item):
                out[path] = tuple(item)
                return
            if all(not isinstance(entry, (BaseModel, list, tuple, dict)) for entry in item):
                kept = [
                    display
                    for display in (_test_display(entry) for entry in item)
                    if display is not None
                ]
                if kept:
                    out[path] = ", ".join(kept)
                return
            for index, entry in enumerate(item):
                walk(entry, f"{path}.{index}" if path else str(index))
            return
        if isinstance(item, dict):
            for key in sorted(item):
                walk(item[key], f"{path}.{key}" if path else str(key))
            return
        display = _test_display(item)
        if display is not None and path:
            out[path] = display

    walk(value, prefix, True)
    return out


def _assert_fields_match(
    fields: Any,
    label: str,
    raw_fields: dict[str, object],
    sources: dict[str, Any],
) -> None:
    from crucible.prop.rules_schema import Assumption, Attribution

    actual: dict[str, str] = {}
    for field in fields:
        value = field.value_for(label)
        if value is not None:
            actual[field.path] = value
    assert set(actual) == set(raw_fields), (
        f"field paths differ for {label}: missing "
        f"{sorted(set(raw_fields) - set(actual))}, extra "
        f"{sorted(set(actual) - set(raw_fields))}"
    )
    for path, raw in raw_fields.items():
        got = actual[path]
        if isinstance(raw, Attribution):
            assert got.startswith("[S"), f"{path}: expected a source ref, got {got!r}"
            entry = sources[got]
            assert dict(entry.fields) == _source_expected(raw)
        elif isinstance(raw, tuple) and all(isinstance(item, Attribution) for item in raw):
            refs = [ref.strip() for ref in got.split(",")]
            assert len(refs) == len(raw)
            for ref, attribution in zip(refs, raw, strict=True):
                assert dict(sources[ref].fields) == _source_expected(attribution)
        elif isinstance(raw, Assumption):
            assert got == raw.name
        elif isinstance(raw, tuple) and all(isinstance(item, Assumption) for item in raw):
            assert got == ", ".join(item.name for item in raw)
        else:
            assert got == raw, f"{path}: expected {raw!r}, got {got!r}"


def test_review_model_is_complete_and_rendered_on_every_real_firm_ruleset() -> None:
    """READ ONLY on ``rulesets/prop``: structural model reconstructs every value and renders."""
    from crucible.prop.confirm import build_review_model, render_review

    root = default_root()
    by_firm: dict[str, list[PropRuleset]] = {}
    total = 0
    for path in sorted(root.rglob("*.yaml")):
        if path.name.endswith(".verification.yaml") or "cost_assumptions" in path.parts:
            continue
        ruleset = load_ruleset(path)
        by_firm.setdefault(ruleset.firm, []).append(ruleset)
        total += 1
    assert len(by_firm) == 6
    assert total == 374
    for firm, rulesets in by_firm.items():
        model = build_review_model(rulesets)
        lines = render_review(model)
        assert all(len(line) <= 100 for line in lines), f"{firm}: a rendered line exceeds 100"
        text = "\n".join(lines)
        compact = _compact(text)
        assert "fields not shown are not set" in text
        assert model.firm == firm
        assert model.total == len(rulesets)
        sorted_rulesets = sorted(
            rulesets, key=lambda item: (item.ruleset_id, item.version, item.ruleset_sha256)
        )
        assert len(model.summaries) == len(sorted_rulesets)
        blocks: dict[tuple[str, ...], Any] = {}
        for phase in model.phases:
            for block in phase.blocks:
                blocks[block.identity] = block
        for block in model.conflicts:
            blocks[block.identity] = block
        for block in (*model.material_not_modeled, *model.immaterial_not_modeled):
            blocks[block.identity] = block
        sources = {entry.ref: entry for entry in model.sources}
        phases_by_id = {phase.phase_id: phase for phase in model.phases}

        for ruleset, summary in zip(sorted_rulesets, model.summaries, strict=True):
            label = summary.label
            assert summary.ruleset_id == ruleset.ruleset_id
            assert summary.version == ruleset.version
            assert summary.sha256 == ruleset.ruleset_sha256
            assert summary.account_size_usd == str(ruleset.account_size_usd)
            assert summary.conflicts == len(ruleset.conflicts)
            rule_objects = [
                rule
                for phase in ruleset.phases
                for rule in (*phase.rules, *phase.pass_conditions, *phase.fees)
            ]
            assert summary.assumptions == sum(len(rule.all_assumptions()) for rule in rule_objects)
            assert summary.material_not_modeled == sum(
                1 for entry in ruleset.not_modeled if entry.materiality != "immaterial"
            )
            assert summary.number in range(1, len(model.summaries) + 1)
            assert summary.label == f"#{summary.number}"
            assert (
                _compact(
                    f"#{summary.number} {summary.ruleset_id} v{summary.version} "
                    f"size={summary.account_size_usd} sha256={summary.sha256} "
                    f"conflicts={summary.conflicts} assumptions={summary.assumptions} "
                    f"material_not_modeled={summary.material_not_modeled}"
                )
                in compact
            )
            context_raw = _raw_flatten(
                ruleset,
                skip=frozenset(
                    {
                        "ruleset_id",
                        "version",
                        "account_size_usd",
                        "phases",
                        "conflicts",
                        "not_modeled",
                        "verification",
                    }
                ),
            )
            _assert_fields_match(model.context, label, context_raw, sources)
            for phase in ruleset.phases:
                phase_model = phases_by_id[phase.phase_id]
                assert label in phase_model.members
                phase_raw = _raw_flatten(
                    phase,
                    skip=frozenset({"phase_id", "rules", "pass_conditions", "fees"}),
                )
                _assert_fields_match(phase_model.fields, label, phase_raw, sources)
                for group, items in (
                    ("rule", phase.rules),
                    ("pass condition", phase.pass_conditions),
                    ("fee", phase.fees),
                ):
                    for item in items:
                        identity = (
                            "rule",
                            phase.phase_id,
                            group,
                            item.rule_id,
                            item.kind,
                        )
                        block = blocks[identity]
                        assert label in block.members
                        raw_rule = _raw_flatten(item, skip=frozenset({"rule_id", "kind"}))
                        _assert_fields_match(block.fields, label, raw_rule, sources)
                        touch = f"{group} {phase.phase_id}.{item.rule_id} ({item.kind})"
                        for assumption in item.all_assumptions():
                            matches = [
                                entry
                                for entry in model.assumptions
                                if entry.name == assumption.name
                                and entry.kind == assumption.assumption_kind
                                and entry.rationale == assumption.rationale
                            ]
                            assert matches, f"{firm}: missing assumption {assumption.name}"
                            assert any(
                                any(t == touch and label in labels for t, labels in entry.touches)
                                for entry in matches
                            )
            for entry in ruleset.not_modeled:
                block = blocks[("not_modeled", entry.rule)]
                assert label in block.members
                _assert_fields_match(
                    block.fields,
                    label,
                    _raw_flatten(entry, skip=frozenset({"rule"})),
                    sources,
                )
            for conflict in ruleset.conflicts:
                block = blocks[("conflict", conflict.conflict_id)]
                assert label in block.members
                _assert_fields_match(
                    block.fields,
                    label,
                    _raw_flatten(conflict, skip=frozenset({"conflict_id"})),
                    sources,
                )

        # every model entry is rendered
        all_field_groups = [model.context]
        all_field_groups.extend(phase.fields for phase in model.phases)
        for phase in model.phases:
            assert _compact(f"Phase {phase.phase_id} -") in compact
            for block in phase.blocks:
                assert _compact(block.identity[2]) in compact
                assert _compact(f"{phase.phase_id}.{block.rule_id}") in compact
                all_field_groups.append(block.fields)
        for block in model.conflicts:
            assert _compact(f"conflict {block.identity[1]}") in compact
            all_field_groups.append(block.fields)
        for block in (*model.material_not_modeled, *model.immaterial_not_modeled):
            assert _compact(f"not_modeled {block.rule_id}") in compact
            all_field_groups.append(block.fields)
        for fields in all_field_groups:
            for field in fields:
                assert _compact(field.path) in compact
                for value, labels in field.values:
                    assert _compact(value) in compact
                    for member in labels:
                        assert _compact(member) in compact
        for phase in model.phases:
            for block in phase.blocks:
                for ref in block.source_refs:
                    assert _compact(ref) in compact
        for entry in model.assumptions:
            assert _compact(entry.name) in compact
            assert _compact(entry.kind) in compact
            assert _compact(entry.rationale) in compact
            for touch, labels in entry.touches:
                assert _compact(touch) in compact
                for member in labels:
                    assert _compact(member) in compact
        assert model.sources
        for source in model.sources:
            assert _compact(source.ref) in compact
            assert source.fields
            for path, value in source.fields:
                assert _compact(path) in compact
                assert _compact(value) in compact


# ------------------------------------------------------------------------- mutation test


def _set_path(raw: dict[str, Any], path: tuple[object, ...], value: object) -> None:
    current: Any = raw
    for key in path[:-1]:
        current = current[key]
    current[path[-1]] = value


_RULESET_WITH_OBSERVATIONS = Path("rulesets/prop/apex/apex-eod-100k-5pack.v1.yaml")

_MUTATIONS: list[tuple[tuple[object, ...], object]] = [
    (("program",), "Changed Program"),
    (("account_size_usd",), "100001"),
    (("platform",), "Changed Platform"),
    (("instruments", 0, "contract_weight"), "2"),
    (("reset", "time"), "16:30:00"),
    (("commissions", "per_side_usd", "ES"), "2.50"),
    (("commissions", "source", "quote"), "Changed commission quote"),
    (("commissions", "source", "snapshot_sha256"), "b" * 64),
    (("phases", 0, "starting_balance_usd"), "100001"),
    (("phases", 0, "rules", 0, "description"), "Changed rule description"),
    (("phases", 0, "rules", 0, "amount_usd"), "777"),
    (("phases", 0, "rules", 0, "lock", "at_balance_usd"), "110000"),
    (("phases", 0, "rules", 0, "source", "quote"), "Changed rule quote"),
    (("phases", 0, "rules", 0, "source", "snapshot_sha256"), "c" * 64),
    (("phases", 0, "rules", 0, "source", "retrieved_at"), "2024-02-01T00:00:00Z"),
    (("phases", 0, "pass_conditions", 0, "assumption", "rationale"), "Changed rationale"),
    (
        ("phases", 0, "pass_conditions", 0, "assumption", "assumption_kind"),
        "owner_decision",
    ),
    (
        ("phases", 0, "pass_conditions", 1, "assumptions", 0, "name"),
        "changed_assumption_name",
    ),
    (("not_modeled", 0, "description"), "Changed not modeled description"),
    (("not_modeled", 0, "materiality"), "immaterial"),
    (("not_modeled", 0, "source", "section"), "changed-section"),
    (("not_modeled", 0, "source", "quote"), "Changed not modeled quote"),
    (("conflicts", 0, "rationale"), "Changed rationale"),
    (("conflicts", 0, "selected_value"), "0.35"),
    (("conflicts", 0, "alternatives", 0, "source", "quote"), "Changed alternative quote"),
    (("conflicts", 0, "selected_source", "quote"), "Changed selected source quote"),
]


def test_swapping_the_values_of_two_rulesets_changes_the_text() -> None:
    from crucible.prop.confirm import build_review_model, render_review

    first = _ruleset("alpha", drawdown="2500", with_conflict=False)
    second = _ruleset("beta", drawdown="3500", with_conflict=False)
    before = "\n".join(render_review(build_review_model([first, second])))
    raw_first = first.model_dump(mode="json")
    raw_second = second.model_dump(mode="json")
    raw_first["phases"][0]["rules"][0], raw_second["phases"][0]["rules"][0] = (
        raw_second["phases"][0]["rules"][0],
        raw_first["phases"][0]["rules"][0],
    )
    swapped_first = PropRuleset.model_validate(raw_first)
    swapped_second = PropRuleset.model_validate(raw_second)
    after = "\n".join(render_review(build_review_model([swapped_first, swapped_second])))
    assert before != after
    assert _compact("2500 -> #1") in _compact(before)
    assert _compact("2500 -> #2") in _compact(after)


@pytest.mark.parametrize(("path", "new_value"), _MUTATIONS)
def test_mutating_any_single_value_changes_the_review_text(
    path: tuple[object, ...], new_value: object
) -> None:
    """READ ONLY: mutate one in-memory field of a real ruleset and the text must change."""
    base = load_ruleset(_RULESET_WITH_OBSERVATIONS)
    raw = base.model_dump(mode="json")
    _set_path(raw, path, new_value)
    if path == ("reset", "time"):
        # every daily_loss clock must equal the ruleset's reset (ADR-0125); move it with the
        # ruleset reset so the mutation stays a valid ruleset
        for phase in raw["phases"]:
            for rule in (*phase["rules"], *phase["pass_conditions"]):
                if rule.get("kind") == "daily_loss":
                    rule["reset"]["time"] = new_value
    mutated = PropRuleset.model_validate(raw)
    before = "\n".join(review_lines([base]))
    after = "\n".join(review_lines([mutated]))
    assert before != after, f"mutating {path} left the review text unchanged"


# --------------------------------------------------------------------- review-only & prompts


def test_review_without_a_tty_writes_nothing_and_asks_nothing(tmp_path: Path) -> None:
    from io import StringIO

    p1 = _write_ruleset(tmp_path / "a", _ruleset("one"))
    p2 = _write_ruleset(tmp_path / "a", _ruleset("two", drawdown="3500"))
    out = StringIO()
    from crucible.prop.confirm import confirm_batch as batch

    result = batch([p1, p2], stdin=StringIO(), stdout=out, review_only=True)
    assert result.written == ()
    assert "batch review: firm SyntheticFirm A, 2 ruleset(s)" in out.getvalue()
    assert not list(tmp_path.rglob("*.verification.yaml"))


def test_confirm_batch_refuses_without_a_tty(tmp_path: Path) -> None:
    from io import StringIO

    p1 = _write_ruleset(tmp_path / "a", _ruleset("one"))
    out = StringIO()
    with pytest.raises(ConfigurationError, match="TTY"):
        confirm_batch([p1], stdin=StringIO(), stdout=out)
    assert not list(tmp_path.rglob("*.verification.yaml"))


def test_wrong_count_or_wrong_digest_writes_nothing(tmp_path: Path) -> None:
    from io import StringIO

    p1 = _write_ruleset(tmp_path / "a", _ruleset("one"))
    p2 = _write_ruleset(tmp_path / "a", _ruleset("two", drawdown="3500"))
    rulesets = [load_ruleset(p1), load_ruleset(p2)]
    digest = batch_digest(rulesets)
    prompts: list[str] = []
    with pytest.raises(ConfigurationError, match="does not equal the batch count"):
        confirm_batch(
            [p1, p2],
            stdin=_TTY(),
            stdout=StringIO(),
            reader=_make_reader("3", digest[:12], prompts),
        )
    assert prompts
    assert "number of rulesets" in prompts[0]
    assert not list(tmp_path.rglob("*.verification.yaml"))
    prompts.clear()
    with pytest.raises(ConfigurationError, match="does not match"):
        confirm_batch(
            [p1, p2],
            stdin=_TTY(),
            stdout=StringIO(),
            reader=_make_reader("2", "0" * 12, prompts),
        )
    assert len(prompts) == 2
    assert "batch digest" in prompts[1]
    assert not list(tmp_path.rglob("*.verification.yaml"))


def test_confirm_batch_prints_recap_before_prompts(tmp_path: Path) -> None:
    from io import StringIO

    p1 = _write_ruleset(tmp_path / "a", _ruleset("one"))
    p2 = _write_ruleset(tmp_path / "a", _ruleset("two", drawdown="3500"))
    digest = batch_digest([load_ruleset(p1), load_ruleset(p2)])
    out = StringIO()
    seen: list[str] = []

    def reader(prompt: str) -> str:
        if not seen:
            seen.append(out.getvalue())
        if "number of rulesets" in prompt:
            return "2"
        return digest[:12]

    result = confirm_batch([p1, p2], stdin=_TTY(), stdout=out, reader=reader)
    assert result.written
    recap = _compact(seen[0])
    assert (
        _compact(
            f"recap: 2 ruleset(s), firm SyntheticFirm A, 1 conflict(s), 1 assumption(s), "
            f"1 material not_modeled item(s); batch digest {digest}"
        )
        in recap
    )


def test_confirm_batch_writes_sidecars_and_tampering_unverifies(tmp_path: Path) -> None:
    from io import StringIO

    p1 = _write_ruleset(tmp_path / "a", _ruleset("one"))
    p2 = _write_ruleset(tmp_path / "a", _ruleset("two", drawdown="3500"))
    rulesets = [load_ruleset(p1), load_ruleset(p2)]
    digest = batch_digest(rulesets)
    prompts: list[str] = []
    result = confirm_batch(
        [p1, p2],
        stdin=_TTY(),
        stdout=StringIO(),
        reader=_make_reader("2", digest[:12].upper(), prompts),
    )
    assert len(prompts) == 2
    assert result.batch_digest == digest
    assert result.written == (
        p1.with_name(p1.name + ".verification.yaml"),
        p2.with_name(p2.name + ".verification.yaml"),
    )
    assert result.skipped == ()
    for path, sidecar in zip((p1, p2), result.written, strict=True):
        assert load_ruleset(path).verified is True
        record = yaml.safe_load(sidecar.read_text(encoding="utf-8"))
        assert record["status"] == "verified"
        assert record["ruleset_sha256"] == load_ruleset(path).ruleset_sha256
        assert "batch" in record["confirmation_note"]
        assert "2" in record["confirmation_note"]
        assert digest in record["confirmation_note"]
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        raw["program"] = "Tampered After Confirmation"
        path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
        assert load_ruleset(path).verified is False


def test_a_content_hash_change_between_review_and_write_refuses_everything(tmp_path: Path) -> None:
    from io import StringIO

    p1 = _write_ruleset(tmp_path / "a", _ruleset("one"))
    p2 = _write_ruleset(tmp_path / "a", _ruleset("two", drawdown="3500"))
    digest = batch_digest([load_ruleset(p1), load_ruleset(p2)])
    state = {"calls": 0}

    def reader(prompt: str) -> str:
        state["calls"] += 1
        if state["calls"] == 2:
            raw = yaml.safe_load(p2.read_text(encoding="utf-8"))
            raw["program"] = "Changed Between Review And Write"
            p2.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
            return digest[:12]
        return "2"

    with pytest.raises(ConfigurationError, match="changed between review and confirmation"):
        confirm_batch([p1, p2], stdin=_TTY(), stdout=StringIO(), reader=reader)
    assert not list(tmp_path.rglob("*.verification.yaml"))


def test_a_mid_write_failure_names_written_and_not_written_and_rerun_skips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import crucible.prop.confirm as confirm_module

    p1 = _write_ruleset(tmp_path / "a", _ruleset("one"))
    p2 = _write_ruleset(tmp_path / "a", _ruleset("two", drawdown="3500"))
    p3 = _write_ruleset(tmp_path / "a", _ruleset("three", drawdown="4500"))
    pending = [load_ruleset(p) for p in (p1, p2, p3)]
    digest = batch_digest(pending)
    original = confirm_module.write_verification_sidecar
    calls = {"n": 0}

    def flaky(path: Any, ruleset: PropRuleset, **kwargs: Any) -> Path:
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk full")
        return original(path, ruleset, **kwargs)

    monkeypatch.setattr(confirm_module, "write_verification_sidecar", flaky)
    from io import StringIO

    with pytest.raises(ConfigurationError) as info:
        confirm_batch(
            [p1, p2, p3],
            stdin=_TTY(),
            stdout=StringIO(),
            reader=_make_reader("3", digest[:12]),
        )
    message = str(info.value)
    assert "wrote 1 of 3" in message
    assert str(p1.with_name(p1.name + ".verification.yaml")) in message
    assert str(p2.with_name(p2.name + ".verification.yaml")) in message
    assert str(p3.with_name(p3.name + ".verification.yaml")) in message
    assert "disk full" in message
    assert load_ruleset(p1).verified is True
    assert load_ruleset(p2).verified is False

    monkeypatch.setattr(confirm_module, "write_verification_sidecar", original)
    plan = prepare_batch([p1, p2, p3])
    assert {entry.path for entry in plan.pending} == {p2, p3}
    assert [entry.path for entry in plan.skipped] == [p1]
    result = confirm_batch(
        [p1, p2, p3],
        stdin=_TTY(),
        stdout=StringIO(),
        reader=_make_reader(str(len(plan.pending)), plan.batch_digest[:12]),
    )
    assert result.skipped == (p1,)
    assert all(load_ruleset(p).verified for p in (p1, p2, p3))


# ------------------------------------------------------------------------------- CLI & MCP


def test_cli_single_file_mode_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_ruleset(tmp_path / "a", _ruleset("single"))
    ruleset = load_ruleset(path)
    monkeypatch.setattr(sys, "stdin", _TTY())
    monkeypatch.setattr("builtins.input", lambda prompt="": ruleset.ruleset_sha256[:12])
    assert main(["prop", "confirm", str(path)]) == 0
    out = capsys.readouterr().out
    assert "batch review" not in out
    expected = "\n".join(manifest_lines(ruleset)) + "\n"
    expected += f"wrote {path.with_name(path.name + '.verification.yaml')}\n"
    assert out == expected
    assert load_ruleset(path).verified is True


def test_cli_batch_json_reports_written_skipped_and_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    p1 = _write_ruleset(tmp_path / "a", _ruleset("one"))
    p2 = _write_ruleset(tmp_path / "a", _ruleset("two", drawdown="3500"))
    p3 = _write_ruleset(tmp_path / "a", _ruleset("already"))
    write_verification_sidecar(
        p3, load_ruleset(p3), confirmed_by="owner", confirmation_note="already verified"
    )
    digest = batch_digest([load_ruleset(p1), load_ruleset(p2)])
    monkeypatch.setattr(sys, "stdin", _TTY([str(2) + "\n", digest[:12] + "\n"]))
    assert main(["prop", "confirm", str(p1), str(p2), str(p3), "--json"]) == 0
    captured = capsys.readouterr()
    document = json.loads(captured.out)
    assert document["batch_digest"] == digest
    assert document["written"] == [
        str(p1.with_name(p1.name + ".verification.yaml")),
        str(p2.with_name(p2.name + ".verification.yaml")),
    ]
    assert document["skipped"] == [str(p3)]
    assert "batch review" in captured.err


def test_cli_review_needs_no_tty_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    p1 = _write_ruleset(tmp_path / "a", _ruleset("one"))
    p2 = _write_ruleset(tmp_path / "a", _ruleset("two", drawdown="3500"))
    # main runs with the test process stdin (not a TTY); --review must still work.
    assert main(["prop", "confirm", str(p1), str(p2), "--review"]) == 0
    out = capsys.readouterr().out
    assert "batch review: firm SyntheticFirm A, 2 ruleset(s)" in out
    assert "no rulesets selected" not in out
    assert not list(tmp_path.rglob("*.verification.yaml"))


# ------------------------------------------------------------------ superseded versions (ADR-0119)


def test_prop_list_derives_superseded_by_from_the_versions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """v1 is shown as superseded by v2; the newest version is not; nothing is written in YAML."""
    from crucible.prop.list import list_document

    root = tmp_path / "prop"
    firm = root / "syntheticfirm"
    v1 = _write_ruleset(firm, _ruleset("alpha", version=1))
    _write_ruleset(firm, _ruleset("alpha", version=2))
    _write_ruleset(firm, _ruleset("beta", version=1))
    document = list_document(root)
    by_name = {str(row["path"]): row for row in document["rulesets"]}
    assert by_name[f"syntheticfirm/{v1.name}"]["superseded"] is True
    assert by_name[f"syntheticfirm/{v1.name}"]["superseded_by"] == 2
    assert by_name["syntheticfirm/alpha.v2.yaml"]["superseded"] is False
    assert by_name["syntheticfirm/alpha.v2.yaml"]["superseded_by"] is None
    assert by_name["syntheticfirm/beta.v1.yaml"]["superseded"] is False
    # the YAML itself carries no superseded field: it is derived only
    assert "superseded" not in v1.read_text(encoding="utf-8")

    assert main(["prop", "list", "--firm", "syntheticfirm", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "alpha v1" in out
    assert "superseded by v2" in out
    assert "beta v1" in out


def test_confirm_firm_selects_the_latest_version_and_prints_what_it_left_out(
    tmp_path: Path,
) -> None:
    root = tmp_path / "prop"
    firm = root / "syntheticfirm"
    alpha_v1 = _write_ruleset(firm, _ruleset("alpha", version=1))
    alpha_v2 = _write_ruleset(firm, _ruleset("alpha", version=2))
    beta_v1 = _write_ruleset(firm, _ruleset("beta", version=1))
    out = StringIO()
    plan = prepare_batch(firm="syntheticfirm", root=root)
    assert [entry.path for entry in plan.pending] == [alpha_v2, beta_v1]
    assert [item.path for item in plan.left_out] == [alpha_v1]
    assert plan.left_out[0].superseded_by == alpha_v2
    assert plan.left_out[0].superseded_by_version == 2

    result = confirm_batch(firm="syntheticfirm", root=root, stdout=out, review_only=True)
    text = out.getvalue()
    assert "#1 alpha v2" in text
    assert "beta v1" in text
    assert "alpha v1" not in text
    assert "Left out (superseded): 1 file(s)" in text
    assert f"{alpha_v1} -> {alpha_v2} (v2)" in text
    assert result.left_out == (alpha_v1,)


def test_naming_a_superseded_file_explicitly_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "prop"
    firm = root / "syntheticfirm"
    alpha_v1 = _write_ruleset(firm, _ruleset("alpha", version=1))
    alpha_v2 = _write_ruleset(firm, _ruleset("alpha", version=2))
    out = StringIO()
    with pytest.raises(ConfigurationError, match="superseded by"):
        confirm_batch([alpha_v1], stdout=out, review_only=True)
    with pytest.raises(ConfigurationError, match="superseded by"):
        prepare_batch([alpha_v1])
    with pytest.raises(ConfigurationError, match="firm syntheticfirm"):
        confirm_ruleset(alpha_v1, stdin=_TTY(), stdout=out)
    # the latest version is accepted
    review = confirm_batch([alpha_v2], stdout=StringIO(), review_only=True)
    assert review.written == ()


def test_mcp_server_exposes_no_confirm_tool() -> None:
    pytest.importorskip("mcp")
    from mcp import Client

    from crucible.mcp_server.server import build_server

    async def go() -> list[str]:
        async with Client(build_server()) as client:
            return [tool.name for tool in (await client.list_tools()).tools]

    names = asyncio.run(go())
    assert not [name for name in names if "confirm" in name]

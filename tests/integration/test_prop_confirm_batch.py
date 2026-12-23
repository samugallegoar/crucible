"""Batch mode of ``crucible prop confirm`` (ADR-0118), on copies under ``tmp_path`` only."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from crucible.cli.main import main
from crucible.core.errors import ConfigurationError
from crucible.prop.confirm import (
    batch_digest,
    confirm_batch,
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
                "pass_conditions": [pass_condition],
                "fees": [fee],
            }
        ],
    }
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
    assert "skipped (already verified): 1" in text
    assert "already" in text
    assert "waiting" in text
    assert result.batch_digest == batch_digest([load_ruleset(pending)])


# --------------------------------------------------------------------------------- review


def test_review_groups_identical_items_and_shows_values_and_summary(tmp_path: Path) -> None:
    first = _ruleset("one", account_size="50000", drawdown="2500")
    second = _ruleset("two", account_size="50000", drawdown="2500")
    different = _ruleset("three", account_size="100000", drawdown="4000")
    lines = review_lines([first, second, different])
    text = "\n".join(lines)
    assert "batch review: 3 ruleset(s) to confirm" in text
    assert f"batch digest: {batch_digest([first, second, different])}" in text
    # the identical drawdown rule is printed once, followed by "all N" or the ids
    header = "rule evaluation.max_drawdown: static_drawdown [assumption]"
    assert text.count(header) == 2  # one for 50k (shared by one+two) and one for 100k
    assert "applies to: one, two" in text
    assert "applies to: three" in text
    # actual values, not just the description
    assert '"amount_usd":"2500"' in text
    assert '"amount_usd":"4000"' in text
    assert "amount_usd" in text
    assert "per_side_usd" in text
    assert '"ES":"2.00"' in text
    # per-ruleset list: id, version, size, full hash, counts
    for ruleset in (first, second, different):
        assert (
            f"{ruleset.ruleset_id} v{ruleset.version} size={ruleset.account_size_usd} "
            f"sha256={ruleset.ruleset_sha256} conflicts=1 assumptions=1 material_not_modeled=1"
        ) in text
    # not_modeled and conflict items are present too
    assert "not_modeled news_trading (material)" in text
    assert "conflict drawdown-conflict on max_drawdown.amount_usd" in text


def test_review_is_complete_on_every_real_firm_ruleset() -> None:
    """READ ONLY on ``rulesets/prop``: every distinct item of every ruleset appears once."""
    root = default_root()
    by_firm: dict[str, list[PropRuleset]] = {}
    for path in sorted(root.rglob("*.yaml")):
        if path.name.endswith(".verification.yaml") or "cost_assumptions" in path.parts:
            continue
        ruleset = load_ruleset(path)
        by_firm.setdefault(ruleset.firm, []).append(ruleset)
    assert len(by_firm) == 6
    for firm, rulesets in by_firm.items():
        text = "\n".join(review_lines(rulesets))
        assert f"batch review: {len(rulesets)} ruleset(s) to confirm" in text
        contexts = set()
        rules: dict[str, list[str]] = {}
        not_modeled: set[str] = set()
        conflicts: set[str] = set()
        for ruleset in rulesets:
            context = ruleset.model_dump(
                mode="json",
                exclude={
                    "ruleset_id",
                    "version",
                    "account_size_usd",
                    "phases",
                    "conflicts",
                    "not_modeled",
                    "verification",
                },
            )
            contexts.add(json.dumps(context, sort_keys=True, separators=(",", ":")))
            for phase in ruleset.phases:
                phase_dump = phase.model_dump(
                    mode="json", exclude={"rules", "pass_conditions", "fees"}
                )
                for group, items in (
                    ("rule", phase.rules),
                    ("pass condition", phase.pass_conditions),
                    ("fee", phase.fees),
                ):
                    for item in items:
                        dump = item.model_dump(mode="json")
                        key = json.dumps(
                            {"group": group, "phase": phase_dump, "rule": dump},
                            sort_keys=True,
                            separators=(",", ":"),
                        )
                        header = (
                            f"  {group} {phase.phase_id}.{item.rule_id}: "
                            f"{item.kind} [{item.evidence}]"
                        )
                        rules.setdefault(key, [header, dump])
            for entry in ruleset.not_modeled:
                not_modeled.add(
                    f"  not_modeled {entry.rule} ({entry.materiality}): {entry.description}"
                )
            for conflict in ruleset.conflicts:
                conflicts.add(
                    f"  conflict {conflict.conflict_id} on "
                    f"{conflict.rule_id}.{conflict.field}: selected {conflict.selected_value!r}"
                )
        for context in contexts:
            assert f"fields: {context}" in text
        for header, dump in rules.values():
            assert header in text, f"{firm}: missing rule header {header}"
            assert (
                "description" not in dump
                or dump["description"] is None
                or dump["description"] in text
            )
            assert dump["source"]["quote"] in text
        for line in not_modeled:
            assert line in text
        for line in conflicts:
            assert line in text


# --------------------------------------------------------------------- review-only & prompts


def test_review_without_a_tty_writes_nothing_and_asks_nothing(tmp_path: Path) -> None:
    from io import StringIO

    p1 = _write_ruleset(tmp_path / "a", _ruleset("one"))
    p2 = _write_ruleset(tmp_path / "a", _ruleset("two", drawdown="3500"))
    out = StringIO()
    from crucible.prop.confirm import confirm_batch as batch

    result = batch([p1, p2], stdin=StringIO(), stdout=out, review_only=True)
    assert result.written == ()
    assert "batch review: 2 ruleset(s) to confirm" in out.getvalue()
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
    assert f"content hash: {ruleset.ruleset_sha256}" in out
    assert f"wrote {path.with_name(path.name + '.verification.yaml')}" in out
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
    assert "batch review: 2 ruleset(s) to confirm" in out
    assert "no rulesets selected" not in out
    assert not list(tmp_path.rglob("*.verification.yaml"))


def test_mcp_server_exposes_no_confirm_tool() -> None:
    pytest.importorskip("mcp")
    from mcp import Client

    from crucible.mcp_server.server import build_server

    async def go() -> list[str]:
        async with Client(build_server()) as client:
            return [tool.name for tool in (await client.list_tools()).tools]

    names = asyncio.run(go())
    assert not [name for name in names if "confirm" in name]

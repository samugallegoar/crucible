"""The prop engine-selection seam and the field-by-field comparison harness (ADR-0122)."""

from __future__ import annotations

import importlib
from decimal import Decimal
from types import SimpleNamespace

import pytest

from crucible.core.errors import ConfigurationError
from crucible.prop import engine as engine_module
from crucible.prop.engine import (
    NATIVE_INTERFACE_VERSION,
    EngineResolution,
    engine_choice,
    engine_choice_context,
    engine_line,
    last_resolution,
    record_resolution,
    resolve_engine,
    rule_variants_of,
    set_engine_announcements_enabled,
    set_engine_choice,
)
from crucible.prop.equivalence import assert_attempts_identical, attempt_differences
from crucible.prop.ruleset import PropRuleset, load_ruleset

RULESET_PATH = "rulesets/prop/topstep/topstep-trading-combine-50k.v2.yaml"


@pytest.fixture(scope="module")
def ruleset() -> PropRuleset:
    return load_ruleset(RULESET_PATH)


@pytest.fixture(autouse=True)
def _clear_engine_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    engine_module.clear_native_module_cache()
    engine_module.clear_rule_variant_cache()
    monkeypatch.setattr(engine_module, "_ANNOUNCED_LINE", None)
    monkeypatch.setattr(engine_module, "_ANNOUNCE_ENABLED", True)
    yield
    engine_module.clear_native_module_cache()
    engine_module.clear_rule_variant_cache()


def _fake_native(
    *,
    version: int = NATIVE_INTERFACE_VERSION,
    ready: bool = True,
    variants: tuple[tuple[str, str, str], ...] = (),
) -> SimpleNamespace:
    return SimpleNamespace(
        interface_version=lambda: version,
        simulation_ready=lambda: ready,
        supported_rule_variants=lambda: [list(variant) for variant in variants],
    )


def test_auto_uses_python_when_native_is_not_installed(
    monkeypatch: pytest.MonkeyPatch, ruleset: PropRuleset
) -> None:
    monkeypatch.setattr(engine_module, "_native_module", lambda: None)
    resolution = resolve_engine("auto", ruleset)
    assert resolution == EngineResolution(
        "python",
        "auto",
        "crucible_native is not installed; using the Python reference engine (install the "
        "optional native wheel to enable it)",
        None,
    )


def test_explicit_native_refuses_when_not_installed(
    monkeypatch: pytest.MonkeyPatch, ruleset: PropRuleset
) -> None:
    monkeypatch.setattr(engine_module, "_native_module", lambda: None)
    with pytest.raises(ConfigurationError, match="crucible_native is not installed"):
        resolve_engine("native", ruleset)


def test_auto_falls_back_on_interface_version_mismatch(
    monkeypatch: pytest.MonkeyPatch, ruleset: PropRuleset
) -> None:
    monkeypatch.setattr(engine_module, "_native_module", lambda: _fake_native(version=99))
    resolution = resolve_engine("auto", ruleset)
    assert resolution.engine == "python"
    assert "interface version 99" in resolution.reason
    with pytest.raises(ConfigurationError, match="interface version 99"):
        resolve_engine("native", ruleset)


def test_auto_falls_back_when_simulation_is_not_ready(
    monkeypatch: pytest.MonkeyPatch, ruleset: PropRuleset
) -> None:
    monkeypatch.setattr(engine_module, "_native_module", lambda: _fake_native(ready=False))
    resolution = resolve_engine("auto", ruleset)
    assert resolution.engine == "python"
    assert "simulation loop" in resolution.reason
    with pytest.raises(ConfigurationError, match="simulation_ready"):
        resolve_engine("native", ruleset)


def test_auto_falls_back_on_an_unsupported_rule_field_or_value(
    monkeypatch: pytest.MonkeyPatch, ruleset: PropRuleset
) -> None:
    variants = rule_variants_of(ruleset)
    dropped = variants[0]
    monkeypatch.setattr(
        engine_module,
        "_native_module",
        lambda: _fake_native(variants=variants[1:]),
    )
    resolution = resolve_engine("auto", ruleset)
    assert resolution.engine == "python"
    assert resolution.unsupported_rule_variants == (dropped,)
    kind, field, value = dropped
    assert f"{kind}.{field}={value}" in resolution.reason
    with pytest.raises(ConfigurationError, match=f"{kind}\\.{field}"):
        resolve_engine("native", ruleset)

    changed = (dropped[0], dropped[1], '"a-value-the-native-side-never-saw"')
    monkeypatch.setattr(
        engine_module,
        "_native_module",
        lambda: _fake_native(variants=(changed, *variants[1:])),
    )
    resolution = resolve_engine("auto", ruleset)
    assert resolution.engine == "python"
    assert dropped in resolution.unsupported_rule_variants


def test_auto_selects_native_only_when_every_variant_is_whitelisted(
    monkeypatch: pytest.MonkeyPatch, ruleset: PropRuleset
) -> None:
    variants = rule_variants_of(ruleset)
    monkeypatch.setattr(engine_module, "_native_module", lambda: _fake_native(variants=variants))
    resolution = resolve_engine("auto", ruleset)
    assert resolution.engine == "native"
    assert resolution.reason.startswith("crucible_native interface 1 supports every rule variant")
    assert resolve_engine("native", ruleset).engine == "native"


def test_python_choice_does_not_touch_the_native_module(
    monkeypatch: pytest.MonkeyPatch, ruleset: PropRuleset
) -> None:
    def explode() -> None:
        raise AssertionError("python choice must not import the native module")

    monkeypatch.setattr(engine_module, "_native_module", explode)
    assert resolve_engine("python", ruleset).engine == "python"


def test_a_malformed_native_module_is_refused_or_skipped(
    monkeypatch: pytest.MonkeyPatch, ruleset: PropRuleset
) -> None:
    monkeypatch.setattr(
        engine_module,
        "_native_module",
        lambda: SimpleNamespace(
            interface_version=lambda: "one",
            simulation_ready=lambda: True,
            supported_rule_variants=lambda: [],
        ),
    )
    resolution = resolve_engine("auto", ruleset)
    assert resolution.engine == "python"
    assert "not an int" in resolution.reason
    with pytest.raises(ConfigurationError, match="not an int"):
        resolve_engine("native", ruleset)

    bad_variants = SimpleNamespace(
        interface_version=lambda: NATIVE_INTERFACE_VERSION,
        simulation_ready=lambda: True,
        supported_rule_variants=lambda: [("only", "two")],
    )
    monkeypatch.setattr(engine_module, "_native_module", lambda: bad_variants)
    resolution = resolve_engine("auto", ruleset)
    assert resolution.engine == "python"
    assert "malformed entry" in resolution.reason
    with pytest.raises(ConfigurationError, match="malformed entry"):
        resolve_engine("native", ruleset)


def test_unknown_engine_choice_is_refused(ruleset: PropRuleset) -> None:
    with pytest.raises(ConfigurationError, match="not one of"):
        set_engine_choice("rust")  # type: ignore[arg-type]
    with pytest.raises(ConfigurationError, match="not one of"):
        resolve_engine("rust", ruleset)  # type: ignore[arg-type]


def test_engine_choice_context_restores_the_previous_choice() -> None:
    assert engine_choice() == "auto"
    with engine_choice_context("python"):
        assert engine_choice() == "python"
    assert engine_choice() == "auto"


def test_rule_variants_cover_fields_values_and_fees_but_not_metadata(
    ruleset: PropRuleset,
) -> None:
    variants = rule_variants_of(ruleset)
    assert list(variants) == sorted(variants)
    kinds = {kind for kind, _field, _value in variants}
    assert "fee" in kinds
    assert "profit_target" in kinds
    assert "trailing_drawdown" in kinds
    assert "consistency" in kinds
    fields = {field for _kind, field, _value in variants}
    assert "amount_usd" in fields
    assert "source" not in fields
    assert "description" not in fields
    payout = [variant for variant in variants if variant[0] == "payout"]
    assert payout
    assert any(field == "split" and value == "0.9" for _kind, field, value in payout)
    assert all(isinstance(part, str) for variant in variants for part in variant)


def test_missing_native_module_is_imported_once_per_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    original = importlib.import_module

    def counting_import(name: str, package: str | None = None) -> object:
        nonlocal calls
        calls += 1
        assert name == engine_module.NATIVE_MODULE_NAME
        raise ModuleNotFoundError(name)

    monkeypatch.setattr(engine_module.importlib, "import_module", counting_import)
    try:
        assert engine_module.native_capabilities() is None
        assert engine_module.native_capabilities() is None
        assert calls == 1
    finally:
        engine_module.clear_native_module_cache()
        monkeypatch.setattr(engine_module.importlib, "import_module", original)


def test_default_auto_without_native_is_silent_but_records_the_resolution(
    monkeypatch: pytest.MonkeyPatch,
    ruleset: PropRuleset,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(engine_module, "_native_module", lambda: None)
    resolution = resolve_engine("auto", ruleset)
    record_resolution(resolution)
    record_resolution(resolution)
    assert last_resolution() == resolution
    captured = capfd.readouterr()
    assert "prop engine:" not in captured.err


def test_visibility_emits_one_line_for_an_explicit_choice_or_installed_native(
    monkeypatch: pytest.MonkeyPatch,
    ruleset: PropRuleset,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(engine_module, "_native_module", lambda: None)
    resolution = resolve_engine("python", ruleset)
    record_resolution(resolution)
    record_resolution(resolution)
    assert last_resolution() == resolution
    lines = [
        line for line in capfd.readouterr().err.splitlines() if line.startswith("prop engine:")
    ]
    assert lines == [engine_line(resolution)]

    native_resolution = resolve_engine("auto", ruleset)
    monkeypatch.setattr(engine_module, "_native_module", lambda: _fake_native(ready=False))
    record_resolution(native_resolution)
    record_resolution(native_resolution)
    # the choice line was already announced; changing resolution prints the new one once
    lines = [
        line for line in capfd.readouterr().err.splitlines() if line.startswith("prop engine:")
    ]
    assert len(lines) == 1


def test_visibility_can_be_suppressed_in_a_pool_worker_but_last_resolution_moves(
    monkeypatch: pytest.MonkeyPatch,
    ruleset: PropRuleset,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(engine_module, "_native_module", lambda: None)
    set_engine_announcements_enabled(False)
    resolution = resolve_engine("python", ruleset)
    record_resolution(resolution)
    assert last_resolution() == resolution
    assert "prop engine:" not in capfd.readouterr().err
    set_engine_announcements_enabled(True)


def test_numeric_wildcard_is_honoured_for_another_numeric_value(
    monkeypatch: pytest.MonkeyPatch, ruleset: PropRuleset
) -> None:
    document = ruleset.model_dump(mode="python")
    document.pop("verification", None)
    old_value = None
    new_value = None
    for phase in document["phases"]:
        for rule in (*phase["rules"], *phase["pass_conditions"], *phase["fees"]):
            if str(rule.get("kind")) == "profit_target":
                old_value = rule["amount_usd"]
                new_value = old_value + Decimal("1234.5")
                rule["amount_usd"] = new_value
                break
        if new_value is not None:
            break
    assert old_value is not None
    assert new_value is not None
    other = PropRuleset.model_validate(document)
    variants = rule_variants_of(ruleset)
    old_variant = ("profit_target", "amount_usd", engine_module._canonical(old_value))
    assert old_variant in variants
    supported = (
        *[variant for variant in variants if variant != old_variant],
        ("profit_target", "amount_usd", "*"),
    )
    monkeypatch.setattr(engine_module, "_native_module", lambda: _fake_native(variants=supported))
    resolution = resolve_engine("auto", other)
    assert resolution.engine == "native"
    assert resolve_engine("native", other).engine == "native"


@pytest.mark.parametrize(
    "field",
    ["basis", "payout_group", "require_flat", "lock", "steps"],
)
def test_wildcard_for_a_non_numeric_field_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    ruleset: PropRuleset,
    field: str,
) -> None:
    variants = rule_variants_of(ruleset)
    matching = [variant for variant in variants if variant[1] == field]
    assert matching, field
    kind = matching[0][0]
    supported = tuple({*variants, (kind, field, "*")})
    monkeypatch.setattr(engine_module, "_native_module", lambda: _fake_native(variants=supported))
    resolution = resolve_engine("auto", ruleset)
    assert resolution.engine == "python"
    assert "non-numeric" in resolution.reason
    assert f"{kind}.{field}" in resolution.reason
    with pytest.raises(ConfigurationError, match="non-numeric"):
        resolve_engine("native", ruleset)


def test_an_undeclared_field_is_still_refused_with_numeric_wildcards(
    monkeypatch: pytest.MonkeyPatch, ruleset: PropRuleset
) -> None:
    variants = rule_variants_of(ruleset)
    numeric = engine_module._cached_variants_and_numeric(ruleset)[1]
    numeric_field = next(
        (kind, field) for kind, field, _value in variants if (kind, field) in numeric
    )
    other = next(variant for variant in variants if variant[1] == "basis")
    supported = (
        *[
            variant
            for variant in variants
            if variant != other and (variant[0], variant[1]) != numeric_field
        ],
        (numeric_field[0], numeric_field[1], "*"),
    )
    monkeypatch.setattr(engine_module, "_native_module", lambda: _fake_native(variants=supported))
    resolution = resolve_engine("auto", ruleset)
    assert resolution.engine == "python"
    assert other in resolution.unsupported_rule_variants
    with pytest.raises(ConfigurationError, match="basis"):
        resolve_engine("native", ruleset)


def test_rule_variants_are_cached_per_ruleset(
    monkeypatch: pytest.MonkeyPatch, ruleset: PropRuleset
) -> None:
    variants = rule_variants_of(ruleset)
    monkeypatch.setattr(
        engine_module,
        "rule_variant_fields",
        lambda rule: (_ for _ in ()).throw(AssertionError("variant recomputation")),
    )
    assert rule_variants_of(ruleset) == variants
    monkeypatch.setattr(engine_module, "_native_module", lambda: None)
    assert resolve_engine("auto", ruleset).engine == "python"


def test_comparison_harness_reports_nested_and_decimal_differences() -> None:
    from crucible.prop.attempt import FeeBreakdown

    left = FeeBreakdown(
        evaluation_usd=Decimal("1.00"),
        activation_usd=Decimal("0"),
        monthly_usd=Decimal("0"),
        reset_usd=Decimal("0"),
        total_usd=Decimal("1.00"),
    )
    right = FeeBreakdown(
        evaluation_usd=Decimal("1.0"),
        activation_usd=Decimal("0"),
        monthly_usd=Decimal("0"),
        reset_usd=Decimal("0"),
        total_usd=Decimal("1.0"),
    )
    differences = attempt_differences(left, right)
    assert differences
    assert any("total_usd" in line for line in differences)
    with pytest.raises(AssertionError, match="total_usd"):
        assert_attempts_identical(left, right)

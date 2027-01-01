"""The prop engine-selection seam and the field-by-field comparison harness (ADR-0122)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from crucible.core.errors import ConfigurationError
from crucible.prop import engine as engine_module
from crucible.prop.engine import (
    NATIVE_INTERFACE_VERSION,
    EngineResolution,
    engine_choice,
    engine_choice_context,
    resolve_engine,
    rule_kinds_of,
    set_engine_choice,
)
from crucible.prop.equivalence import assert_attempts_identical, attempt_differences
from crucible.prop.ruleset import load_ruleset


def _fake_native(
    version: int = NATIVE_INTERFACE_VERSION,
    ready: bool = True,
    kinds: tuple[str, ...] = ("profit_target",),
) -> SimpleNamespace:
    return SimpleNamespace(
        interface_version=lambda: version,
        simulation_ready=lambda: ready,
        supported_rule_kinds=lambda: list(kinds),
    )


def test_auto_uses_python_when_native_is_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_module, "_native_module", lambda: None)
    resolution = resolve_engine("auto", ["profit_target", "static_drawdown"])
    assert resolution == EngineResolution(
        "python",
        "auto",
        "crucible_native is not installed; using the Python reference engine (install the "
        "optional native wheel to enable it)",
        None,
    )


def test_explicit_native_refuses_when_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_module, "_native_module", lambda: None)
    with pytest.raises(ConfigurationError, match="crucible_native is not installed"):
        resolve_engine("native", ["profit_target"])


def test_auto_falls_back_on_interface_version_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_module, "_native_module", lambda: _fake_native(version=99))
    resolution = resolve_engine("auto", ["profit_target"])
    assert resolution.engine == "python"
    assert "interface version 99" in resolution.reason
    with pytest.raises(ConfigurationError, match="interface version 99"):
        resolve_engine("native", ["profit_target"])


def test_auto_falls_back_when_simulation_is_not_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_module, "_native_module", lambda: _fake_native(ready=False))
    resolution = resolve_engine("auto", ["profit_target"])
    assert resolution.engine == "python"
    assert "simulation loop" in resolution.reason
    with pytest.raises(ConfigurationError, match="simulation_ready"):
        resolve_engine("native", ["profit_target"])


def test_auto_falls_back_on_an_unsupported_rule_kind(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        engine_module,
        "_native_module",
        lambda: _fake_native(kinds=("profit_target", "fees")),
    )
    resolution = resolve_engine("auto", ["profit_target", "payout", "fee"])
    assert resolution.engine == "python"
    assert resolution.unsupported_rule_kinds == ("fee", "payout")
    assert "fee, payout" in resolution.reason
    with pytest.raises(ConfigurationError, match="fee, payout"):
        resolve_engine("native", ["profit_target", "payout", "fee"])


def test_auto_selects_native_only_when_every_condition_holds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        engine_module,
        "_native_module",
        lambda: _fake_native(kinds=("profit_target", "static_drawdown")),
    )
    resolution = resolve_engine("auto", ["profit_target"])
    assert resolution.engine == "native"
    assert resolution.reason.startswith("crucible_native interface 1 supports every rule kind")
    assert resolve_engine("native", ["profit_target"]).engine == "native"


def test_python_choice_does_not_touch_the_native_module(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode() -> None:
        raise AssertionError("python choice must not import the native module")

    monkeypatch.setattr(engine_module, "_native_module", explode)
    assert resolve_engine("python", ["profit_target"]).engine == "python"


def test_a_malformed_native_module_is_refused_or_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        engine_module,
        "_native_module",
        lambda: SimpleNamespace(
            interface_version=lambda: "one",
            simulation_ready=lambda: True,
            supported_rule_kinds=lambda: [],
        ),
    )
    resolution = resolve_engine("auto", ["profit_target"])
    assert resolution.engine == "python"
    assert "not an int" in resolution.reason
    with pytest.raises(ConfigurationError, match="not an int"):
        resolve_engine("native", ["profit_target"])


def test_unknown_engine_choice_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="not one of"):
        set_engine_choice("rust")  # type: ignore[arg-type]
    with pytest.raises(ConfigurationError, match="not one of"):
        resolve_engine("rust", [])  # type: ignore[arg-type]


def test_engine_choice_context_restores_the_previous_choice() -> None:
    assert engine_choice() == "auto"
    with engine_choice_context("python"):
        assert engine_choice() == "python"
    assert engine_choice() == "auto"


def test_rule_kinds_include_fees_and_pass_conditions() -> None:
    ruleset = load_ruleset("rulesets/prop/topstep/topstep-trading-combine-50k.v2.yaml")
    kinds = rule_kinds_of(ruleset)
    assert "fee" in kinds
    assert "profit_target" in kinds
    assert "trailing_drawdown" in kinds
    assert "consistency" in kinds
    assert list(kinds) == sorted(kinds)


def test_comparison_harness_reports_nested_and_decimal_differences() -> None:
    from decimal import Decimal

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

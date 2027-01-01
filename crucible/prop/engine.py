"""The internal engine-selection seam for prop attempts (ADR-0122).

Python is the reference engine. The optional ``crucible-native`` distribution is an extension
module: ``auto`` selects it only when it is installed, its interface version matches, it declares
the simulation loop ready and it supports every rule kind of the phase; otherwise Python runs the
attempt. ``python`` forces the reference and ``native`` refuses with an actionable error when the
native engine cannot run the attempt.

The choice is internal process state, not a config field: it never enters a config hash, a
manifest or any artifact byte. :func:`resolve_engine` returns the decision and the reason, which
is how a caller or a test can see which engine would run (or ran).
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from types import ModuleType
from typing import TYPE_CHECKING, Literal, cast

from crucible.core.errors import ConfigurationError

if TYPE_CHECKING:
    from crucible.prop.ruleset import PropRuleset

EngineName = Literal["python", "native"]
EngineChoice = Literal["auto", "python", "native"]
NATIVE_MODULE_NAME = "crucible_native"
"""The import name of the optional native extension module."""
NATIVE_INTERFACE_VERSION = 1
"""The interface version this Python seam understands; bump on any boundary change."""
_CHOICES: tuple[EngineChoice, ...] = ("auto", "python", "native")
_CHOICE: EngineChoice = "auto"


@dataclass(frozen=True, slots=True)
class NativeCapabilities:
    """What an installed native module declares about itself."""

    interface_version: int
    simulation_ready: bool
    supported_rule_kinds: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EngineResolution:
    """The engine selected for one attempt and the reason for the decision."""

    engine: EngineName
    choice: EngineChoice
    reason: str
    native: NativeCapabilities | None = None
    unsupported_rule_kinds: tuple[str, ...] = ()


def engine_choice() -> EngineChoice:
    """The process-level engine choice (internal, default ``auto``)."""
    return _CHOICE


def set_engine_choice(choice: EngineChoice) -> None:
    """Set the process-level engine choice; refuses an unknown value."""
    global _CHOICE
    if choice not in _CHOICES:
        msg = f"engine choice {choice!r} is not one of {list(_CHOICES)}"
        raise ConfigurationError(msg)
    _CHOICE = choice


@contextmanager
def engine_choice_context(choice: EngineChoice) -> Iterator[None]:
    """Temporarily select an engine choice for the duration of the context (tests/debugging)."""
    previous = engine_choice()
    set_engine_choice(choice)
    try:
        yield
    finally:
        set_engine_choice(previous)


def _native_module() -> ModuleType | None:
    try:
        return importlib.import_module(NATIVE_MODULE_NAME)
    except ImportError:
        return None


def _call(module: ModuleType, name: str) -> object:
    member: object = getattr(module, name, None)
    if not callable(member):
        msg = f"installed {NATIVE_MODULE_NAME} has no callable {name}()"
        raise ConfigurationError(msg)
    return cast(Callable[[], object], member)()


def native_capabilities() -> NativeCapabilities | None:
    """The installed native module's declaration, or ``None`` when it is not installed."""
    module = _native_module()
    if module is None:
        return None
    version = _call(module, "interface_version")
    ready = _call(module, "simulation_ready")
    kinds = _call(module, "supported_rule_kinds")
    if type(version) is not int:
        msg = f"{NATIVE_MODULE_NAME}.interface_version() returned {version!r}, not an int"
        raise ConfigurationError(msg)
    if type(ready) is not bool:
        msg = f"{NATIVE_MODULE_NAME}.simulation_ready() returned {ready!r}, not a bool"
        raise ConfigurationError(msg)
    if not isinstance(kinds, (list, tuple)) or not all(isinstance(kind, str) for kind in kinds):
        msg = f"{NATIVE_MODULE_NAME}.supported_rule_kinds() returned {kinds!r}, not a list of str"
        raise ConfigurationError(msg)
    return NativeCapabilities(
        interface_version=version,
        simulation_ready=ready,
        supported_rule_kinds=tuple(sorted(set(kinds))),
    )


def rule_kinds_of(ruleset: PropRuleset) -> tuple[str, ...]:
    """Every rule kind declared by a ruleset, fees and pass conditions included."""
    kinds = {
        rule.kind
        for phase in ruleset.phases
        for rule in (*phase.rules, *phase.pass_conditions, *phase.fees)
    }
    return tuple(sorted(kinds))


def resolve_engine(choice: EngineChoice, rule_kinds: Collection[str] = ()) -> EngineResolution:
    """Select the engine for one attempt, refusing an explicit ``native`` that cannot run it.

    ``auto`` falls back to Python for any missing or incompatible native module, naming the reason.
    A missing rule kind in the native whitelist is ``unsupported``: the explicit whitelist is what
    keeps a newly added Python rule from being silently ignored by the native engine.
    """
    if choice not in _CHOICES:
        msg = f"engine choice {choice!r} is not one of {list(_CHOICES)}"
        raise ConfigurationError(msg)
    if choice == "python":
        return EngineResolution("python", choice, "the Python reference engine was chosen")
    try:
        capabilities = native_capabilities()
    except ConfigurationError as exc:
        if choice == "native":
            raise ConfigurationError(
                f"cannot use engine 'native': {exc}; fix or reinstall {NATIVE_MODULE_NAME}, or "
                "choose engine 'python' or 'auto'"
            ) from exc
        return EngineResolution(
            "python", choice, f"native module rejected ({exc}); using the Python engine"
        )
    if capabilities is None:
        reason = (
            f"{NATIVE_MODULE_NAME} is not installed; using the Python reference engine "
            "(install the optional native wheel to enable it)"
        )
        if choice == "native":
            raise ConfigurationError(
                f"cannot use engine 'native': {reason}; install the optional crucible-native "
                "distribution or choose engine 'python' or 'auto'"
            )
        return EngineResolution("python", choice, reason, capabilities)
    if capabilities.interface_version != NATIVE_INTERFACE_VERSION:
        reason = (
            f"{NATIVE_MODULE_NAME} interface version {capabilities.interface_version} does not "
            f"match the Python seam's version {NATIVE_INTERFACE_VERSION}; using the Python engine"
        )
        if choice == "native":
            raise ConfigurationError(f"cannot use engine 'native': {reason}")
        return EngineResolution("python", choice, reason, capabilities)
    if not capabilities.simulation_ready:
        reason = (
            f"{NATIVE_MODULE_NAME} version {capabilities.interface_version} does not implement "
            "the simulation loop in this build; using the Python engine"
        )
        if choice == "native":
            raise ConfigurationError(
                f"cannot use engine 'native': {NATIVE_MODULE_NAME} is an interface-compatible "
                "skeleton with simulation_ready() == False; rebuild it with the simulation loop "
                "or choose engine 'python' or 'auto'"
            )
        return EngineResolution("python", choice, reason, capabilities)
    unsupported = tuple(sorted(set(rule_kinds) - set(capabilities.supported_rule_kinds)))
    if unsupported:
        reason = (
            f"{NATIVE_MODULE_NAME} does not support rule kind(s) {', '.join(unsupported)}; "
            "using the Python engine"
        )
        if choice == "native":
            raise ConfigurationError(
                f"cannot use engine 'native': {reason}; the unsupported rule kind(s) have no "
                "native implementation, so refusing beats approximating them"
            )
        return EngineResolution(
            "python", choice, reason, capabilities, unsupported_rule_kinds=unsupported
        )
    return EngineResolution(
        "native",
        choice,
        f"{NATIVE_MODULE_NAME} interface {capabilities.interface_version} supports every rule "
        "kind of this attempt",
        capabilities,
    )

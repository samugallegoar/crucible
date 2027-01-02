"""The internal engine-selection seam for prop attempts (ADR-0122).

Python is the reference engine. The optional ``crucible-native`` distribution is an extension
module: ``auto`` selects it only when it is installed, its interface version matches, it declares
the simulation loop ready and its explicit whitelist covers every rule kind, field and value of
the ruleset; otherwise Python runs the attempt. ``python`` forces the reference and ``native``
refuses with an actionable error when the native engine cannot run the attempt.

The whitelist is intentionally three-dimensional: a rule kind alone is not enough, because a new
field or a new value of an existing field could otherwise be silently ignored by a native engine
that only knew the kind. ``rule_variants_of`` produces ``(kind, field, canonical value)`` triples
for every behavioral field of every rule (fees and pass conditions included; evidence, sources,
descriptions, assumptions and promotions metadata are excluded). ``resolve_engine`` receives the
whole ruleset, not only its kinds, and refuses any triple the installed module does not declare.

The choice is internal process state, not a config field: it never enters a config hash, a
manifest or any artifact byte. :func:`resolve_engine` returns the decision and the reason;
:func:`last_resolution` returns the decision the calling process last used, and the attempt
boundary writes one line to stderr when a new decision is announced. The choice is carried into
spawn workers by the pool initializer, exactly like the reference-path switch.
"""

from __future__ import annotations

import datetime as dt
import importlib
import json
import sys
import types
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from functools import lru_cache
from types import ModuleType
from typing import TYPE_CHECKING, Annotated, Literal, Protocol, Union, cast, get_args, get_origin

from crucible.core.errors import ConfigurationError

if TYPE_CHECKING:
    from crucible.prop.ruleset import PropRuleset

EngineName = Literal["python", "native"]
EngineChoice = Literal["auto", "python", "native"]
RuleVariant = tuple[str, str, str]
"""``(kind, field, canonical value)`` of one behavioral field of one rule."""
NATIVE_MODULE_NAME = "crucible_native"
"""The import name of the optional native extension module."""
NATIVE_INTERFACE_VERSION = 1
"""The interface version this Python seam understands; bump on any boundary change."""
_CHOICES: tuple[EngineChoice, ...] = ("auto", "python", "native")
_CHOICE: EngineChoice = "auto"
_LAST_RESOLUTION: EngineResolution | None = None
_ANNOUNCED_LINE: str | None = None
_ANNOUNCE_ENABLED: bool = True
_VARIANT_CACHE: dict[int, tuple[object, tuple[RuleVariant, ...], frozenset[tuple[str, str]]]] = {}
_METADATA_FIELDS = frozenset(
    {
        "kind",
        "rule_id",
        "description",
        "source",
        "evidence",
        "assumption",
        "assumptions",
        "supporting_sources",
        "promotions",
        "effective_from",
        "effective_to",
    }
)


@dataclass(frozen=True, slots=True)
class NativeCapabilities:
    """What an installed native module declares about itself."""

    interface_version: int
    simulation_ready: bool
    supported_rule_variants: tuple[RuleVariant, ...]


@dataclass(frozen=True, slots=True)
class EngineResolution:
    """The engine selected for one attempt and the reason for the decision."""

    engine: EngineName
    choice: EngineChoice
    reason: str
    native: NativeCapabilities | None = None
    unsupported_rule_variants: tuple[RuleVariant, ...] = ()


def engine_choice() -> EngineChoice:
    """The process-level engine choice (internal, default ``auto``)."""
    return _CHOICE


def set_engine_choice(choice: EngineChoice) -> None:
    """Set the process-level engine choice; refuses an unknown value."""
    global _CHOICE, _ANNOUNCED_LINE
    if choice not in _CHOICES:
        msg = f"engine choice {choice!r} is not one of {list(_CHOICES)}"
        raise ConfigurationError(msg)
    if choice != _CHOICE:
        _ANNOUNCED_LINE = None
    _CHOICE = choice


def set_engine_announcements_enabled(enabled: bool) -> None:
    """Enable or suppress the one-line stderr engine notice (pool workers suppress it)."""
    global _ANNOUNCE_ENABLED
    _ANNOUNCE_ENABLED = enabled


def engine_announcements_enabled() -> bool:
    """Whether this process may print the engine notice."""
    return _ANNOUNCE_ENABLED


@contextmanager
def engine_choice_context(choice: EngineChoice) -> Iterator[None]:
    """Temporarily select an engine choice for the duration of the context (tests/debugging)."""
    previous = engine_choice()
    set_engine_choice(choice)
    try:
        yield
    finally:
        set_engine_choice(previous)


@lru_cache(maxsize=1)
def _import_native_module() -> ModuleType | None:
    """Import the optional module once per process (a missing module is not retried per attempt)."""
    try:
        return importlib.import_module(NATIVE_MODULE_NAME)
    except ImportError:
        return None


def _native_module() -> ModuleType | None:
    return _import_native_module()


def clear_native_module_cache() -> None:
    """Forget the cached import (tests that install or uninstall the optional wheel)."""
    _import_native_module.cache_clear()


def _call(module: ModuleType, name: str) -> object:
    member: object = getattr(module, name, None)
    if not callable(member):
        msg = f"installed {NATIVE_MODULE_NAME} has no callable {name}()"
        raise ConfigurationError(msg)
    return cast(Callable[[], object], member)()


def _canonical(value: object) -> str:
    """A deterministic, unambiguous string for a rule field value or nested structure."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        normalized = value.normalize()
        if normalized == 0:
            return "0"
        return format(normalized, "f")
    if isinstance(value, Enum):
        return _canonical(value.value)
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if hasattr(value, "model_dump"):
        dumped = value.model_dump()
        return _canonical(dumped)
    if isinstance(value, dict):
        items = sorted(((str(key), item) for key, item in value.items()), key=lambda pair: pair[0])
        return "{" + ",".join(f"{json.dumps(key)}:{_canonical(item)}" for key, item in items) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_canonical(item) for item in value) + "]"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value))


def native_capabilities() -> NativeCapabilities | None:
    """The installed native module's declaration, or ``None`` when it is not installed."""
    module = _native_module()
    if module is None:
        return None
    version = _call(module, "interface_version")
    ready = _call(module, "simulation_ready")
    raw_variants = _call(module, "supported_rule_variants")
    if type(version) is not int:
        msg = f"{NATIVE_MODULE_NAME}.interface_version() returned {version!r}, not an int"
        raise ConfigurationError(msg)
    if type(ready) is not bool:
        msg = f"{NATIVE_MODULE_NAME}.simulation_ready() returned {ready!r}, not a bool"
        raise ConfigurationError(msg)
    if not isinstance(raw_variants, (list, tuple)):
        msg = (
            f"{NATIVE_MODULE_NAME}.supported_rule_variants() returned {raw_variants!r}, "
            "not a list of (kind, field, value) triples"
        )
        raise ConfigurationError(msg)
    variants: list[RuleVariant] = []
    for item in raw_variants:
        if (
            not isinstance(item, (list, tuple))
            or len(item) != 3
            or not all(isinstance(part, str) for part in item)
        ):
            msg = (
                f"{NATIVE_MODULE_NAME}.supported_rule_variants() has malformed entry "
                f"{item!r}; every entry must be (kind, field, value) strings"
            )
            raise ConfigurationError(msg)
        variants.append((item[0], item[1], item[2]))
    return NativeCapabilities(
        interface_version=version,
        simulation_ready=ready,
        supported_rule_variants=tuple(sorted(set(variants))),
    )


class _HasRuleKind(Protocol):
    kind: str


def rule_variant_fields(rule: object) -> tuple[RuleVariant, ...]:
    """The behavioral ``(kind, field, canonical value)`` triples of one rule instance."""
    kind = str(cast(_HasRuleKind, rule).kind)
    model_fields = getattr(type(rule), "model_fields", {})
    return tuple(
        sorted(
            (kind, name, _canonical(getattr(rule, name)))
            for name in model_fields
            if name not in _METADATA_FIELDS
        )
    )


def _is_numeric_annotation(annotation: object) -> bool:
    """Whether a Pydantic field annotation is numeric/Decimal (Optional allowed)."""
    origin = get_origin(annotation)
    if origin is Annotated:
        return _is_numeric_annotation(get_args(annotation)[0])
    if origin in (Union, types.UnionType):
        args = [arg for arg in get_args(annotation) if arg is not type(None)]
        return len(args) == 1 and _is_numeric_annotation(args[0])
    if origin is not None:
        return False
    if annotation is bool:
        return False
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return False
    return isinstance(annotation, type) and issubclass(annotation, (int, float, Decimal))


def _drop_variant_cache(key: int, token: object) -> None:
    entry = _VARIANT_CACHE.get(key)
    if entry is not None and entry[0] is token:
        _VARIANT_CACHE.pop(key, None)


def _compute_variants_and_numeric(
    ruleset: PropRuleset,
) -> tuple[tuple[RuleVariant, ...], frozenset[tuple[str, str]]]:
    variants: set[RuleVariant] = set()
    numeric_fields: set[tuple[str, str]] = set()
    for phase in ruleset.phases:
        for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
            variants.update(rule_variant_fields(rule))
            kind = str(cast(_HasRuleKind, rule).kind)
            for name, field_info in getattr(type(rule), "model_fields", {}).items():
                if name in _METADATA_FIELDS:
                    continue
                annotation = getattr(field_info, "annotation", None)
                if _is_numeric_annotation(annotation):
                    numeric_fields.add((kind, name))
    return tuple(sorted(variants)), frozenset(numeric_fields)


def _cached_variants_and_numeric(
    ruleset: PropRuleset,
) -> tuple[tuple[RuleVariant, ...], frozenset[tuple[str, str]]]:
    key = id(ruleset)
    entry = _VARIANT_CACHE.get(key)
    if entry is not None:
        return entry[1], entry[2]
    variants, numeric_fields = _compute_variants_and_numeric(ruleset)
    token = object()
    _VARIANT_CACHE[key] = (token, variants, numeric_fields)
    try:
        weakref.finalize(ruleset, _drop_variant_cache, key, token)
    except TypeError:
        _VARIANT_CACHE.pop(key, None)
    return variants, numeric_fields


def clear_rule_variant_cache() -> None:
    """Forget cached ruleset variant sets (tests)."""
    _VARIANT_CACHE.clear()


def rule_variants_of(ruleset: PropRuleset) -> tuple[RuleVariant, ...]:
    """Every behavioral ``(kind, field, canonical value)`` of a ruleset, fees included.

    The result is cached per ruleset object, so the per-attempt engine selection does not rebuild
    the variant set on every attempt.
    """
    return _cached_variants_and_numeric(ruleset)[0]


def _format_variants(variants: tuple[RuleVariant, ...], limit: int = 6) -> str:
    shown = [f"{kind}.{field}={value}" for kind, field, value in variants[:limit]]
    if len(variants) > limit:
        shown.append(f"... (+{len(variants) - limit} more)")
    return ", ".join(shown)


def resolve_engine(
    choice: EngineChoice,
    ruleset: PropRuleset | None = None,
) -> EngineResolution:
    """Select the engine for one attempt, refusing an explicit ``native`` that cannot run it.

    ``auto`` falls back to Python for any missing or incompatible native module, naming the reason.
    A rule field or value outside the native whitelist is ``unsupported``: the explicit whitelist
    is what keeps a newly added Python rule field or value from being silently ignored by the
    native engine. ``ruleset`` is required to prove that every rule variant is supported; when it
    is omitted the resolution can only test module compatibility and never claims native support
    for rules it did not see.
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
    required = rule_variants_of(ruleset) if ruleset is not None else ()
    numeric_fields: frozenset[tuple[str, str]] = (
        _cached_variants_and_numeric(ruleset)[1] if ruleset is not None else frozenset()
    )
    supported = set(capabilities.supported_rule_variants)
    wildcard_fields = {
        (kind, field) for kind, field, value in capabilities.supported_rule_variants if value == "*"
    }
    all_fields = {(kind, field) for kind, field, _value in required}
    invalid_wildcards = sorted(
        (kind, field)
        for kind, field in wildcard_fields
        if (kind, field) in all_fields and (kind, field) not in numeric_fields
    )
    if invalid_wildcards:
        invalid_variants = tuple(
            sorted(
                variant
                for variant in required
                if (variant[0], variant[1]) in set(invalid_wildcards)
            )
        )
        listed = ", ".join(f"{kind}.{field}" for kind, field in invalid_wildcards)
        reason = (
            f"{NATIVE_MODULE_NAME} declares wildcard '*' for non-numeric field(s) {listed}; "
            "wildcards are allowed only for numeric or Decimal fields; using the Python engine"
        )
        if choice == "native":
            raise ConfigurationError(f"cannot use engine 'native': {reason}")
        return EngineResolution(
            "python",
            choice,
            reason,
            capabilities,
            unsupported_rule_variants=invalid_variants,
        )
    unsupported = tuple(
        sorted(
            variant
            for variant in required
            if variant not in supported
            and not (
                (variant[0], variant[1]) in wildcard_fields
                and (variant[0], variant[1]) in numeric_fields
            )
        )
    )
    if unsupported:
        reason = (
            f"{NATIVE_MODULE_NAME} does not support rule variant(s) "
            f"{_format_variants(unsupported)}; using the Python engine"
        )
        if choice == "native":
            raise ConfigurationError(
                f"cannot use engine 'native': {reason}; the unsupported variant(s) have no "
                "native implementation, so refusing beats approximating them"
            )
        return EngineResolution(
            "python",
            choice,
            reason,
            capabilities,
            unsupported_rule_variants=unsupported,
        )
    if ruleset is None:
        reason = (
            f"{NATIVE_MODULE_NAME} interface {capabilities.interface_version} is compatible, "
            "but no ruleset was supplied to prove its rule whitelist; using the Python engine"
        )
        if choice == "native":
            raise ConfigurationError(f"cannot use engine 'native': {reason}")
        return EngineResolution("python", choice, reason, capabilities)
    return EngineResolution(
        "native",
        choice,
        f"{NATIVE_MODULE_NAME} interface {capabilities.interface_version} supports every rule "
        "variant of this attempt",
        capabilities,
    )


def last_resolution() -> EngineResolution | None:
    """The engine resolution the calling process recorded for the most recent attempt."""
    return _LAST_RESOLUTION


def engine_line(resolution: EngineResolution) -> str:
    """The one-line human-readable visibility record for a resolution."""
    return f"prop engine: {resolution.engine} ({resolution.reason})"


def record_resolution(resolution: EngineResolution) -> None:
    """Record the decision for :func:`last_resolution` and print one line on stderr when visible.

    A default ``auto`` run without the native wheel is silent (no new output for existing users);
    an explicit non-``auto`` choice or an installed native module announces the decision once per
    distinct decision. Pool workers suppress the line and only the parent process prints it.
    Nothing here touches any artifact or config hash.
    """
    global _LAST_RESOLUTION, _ANNOUNCED_LINE
    _LAST_RESOLUTION = resolution
    line = engine_line(resolution)
    visible = _ANNOUNCE_ENABLED and (resolution.choice != "auto" or _native_module() is not None)
    if visible and line != _ANNOUNCED_LINE:
        print(line, file=sys.stderr)
        _ANNOUNCED_LINE = line

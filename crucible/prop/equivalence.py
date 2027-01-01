"""Field-by-field comparison harness for prop attempt results (ADR-0122).

The Python engine is the reference. A second engine must produce the same ``AttemptResult`` field
for field, with the same Decimal representation, not merely equal numbers: an artifact is
byte-identical only when the values and their textual forms agree. This module is the proof
harness milestones 2 and 3 use to compare engines; it reports every differing path instead of
stopping at the first one, so a planted fault is easy to locate.
"""

from __future__ import annotations

import dataclasses
from decimal import Decimal

_MAX_REPORTED = 20


def _type_name(value: object) -> str:
    return type(value).__name__


def walk_differences(
    expected: object,
    actual: object,
    path: str,
    out: list[str],
) -> None:
    """Append one line per differing leaf of two dataclass-shaped values to ``out``."""
    if type(expected) is not type(actual):
        out.append(
            f"{path or '<root>'}: type {_type_name(expected)} != {_type_name(actual)} "
            f"({expected!r} != {actual!r})"
        )
        return
    if isinstance(expected, Decimal) and isinstance(actual, Decimal):
        if expected.as_tuple() != actual.as_tuple():
            out.append(f"{path}: {expected!r} != {actual!r}")
        return
    if dataclasses.is_dataclass(expected) and dataclasses.is_dataclass(actual):
        for field in dataclasses.fields(expected):
            child = f"{path}.{field.name}" if path else field.name
            walk_differences(getattr(expected, field.name), getattr(actual, field.name), child, out)
        return
    if isinstance(expected, (tuple, list)) and isinstance(actual, (tuple, list)):
        if len(expected) != len(actual):
            out.append(f"{path}: length {len(expected)} != {len(actual)}")
            return
        for index, (left, right) in enumerate(zip(expected, actual, strict=True)):
            walk_differences(left, right, f"{path}[{index}]", out)
        return
    if isinstance(expected, dict) and isinstance(actual, dict):
        if sorted(expected.keys(), key=repr) != sorted(actual.keys(), key=repr):
            out.append(f"{path}: keys {sorted(expected, key=repr)} != {sorted(actual, key=repr)}")
            return
        for key in sorted(expected, key=repr):
            walk_differences(expected[key], actual[key], f"{path}[{key!r}]", out)
        return
    if expected != actual:
        out.append(f"{path or '<root>'}: {expected!r} != {actual!r}")


def attempt_differences(expected: object, actual: object) -> tuple[str, ...]:
    """Every field of ``expected`` that differs from ``actual``, as readable paths."""
    out: list[str] = []
    walk_differences(expected, actual, "", out)
    return tuple(out)


def assert_attempts_identical(expected: object, actual: object, *, label: str = "") -> None:
    """Raise ``AssertionError`` naming every differing field when two results are not identical."""
    differences = attempt_differences(expected, actual)
    if not differences:
        return
    shown = differences[:_MAX_REPORTED]
    more = "" if len(differences) <= _MAX_REPORTED else f"\n... and {len(differences)} more"
    prefix = f"{label}: " if label else ""
    raise AssertionError(
        f"{prefix}{len(differences)} AttemptResult field(s) differ:\n  " + "\n  ".join(shown) + more
    )

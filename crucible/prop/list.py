"""``crucible prop list``: the rulesets, their hashes and their evidence (ADR-0107 section 6).

The listing is read-only. A file still on schema version 1, and a v2 file that does not validate
yet (missing a declaration this engine now requires), is reported as ``pending_migration`` rather
than refused, so the command keeps working while the migration workers finish. ``crucible prop
validate <file>`` is the command that refuses, and it still does.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

from crucible.core.errors import ConfigurationError, DataQualityError
from crucible.prop._yaml import safe_load
from crucible.prop.index import is_cost_assumption
from crucible.prop.ruleset import RULE_SCHEMA_VERSION, load_ruleset
from crucible.prop.validate import listing_document

LIST_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class SupersededFile:
    """One ruleset file left out because a higher version of the same id exists."""

    path: Path
    version: int
    superseded_by: Path
    superseded_by_version: int


def file_identity(path: Path) -> tuple[str, int, str] | None:
    """``(ruleset_id, version, firm)`` from the YAML's own fields, or None when unreadable.

    The superseded relation is DERIVED from the file versions, never written in the YAML
    (ADR-0119). A malformed file keeps its version out of the derivation and is refused later by
    the loader with its own message.
    """
    try:
        raw = safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(raw, dict):
        return None
    ruleset_id = raw.get("ruleset_id")
    version = raw.get("version")
    if not isinstance(ruleset_id, str) or not isinstance(version, int) or isinstance(version, bool):
        return None
    return ruleset_id, version, path.parent.name


def _siblings(path: Path) -> list[Path]:
    return [item for item in ruleset_files(path.parent) if item.parent == path.parent]


def directory_identities(path: Path) -> dict[Path, tuple[str, int, str] | None]:
    """``(ruleset_id, version, firm)`` of every sibling of ``path``, read ONCE per directory.

    ``superseded_by_path`` scans the directory on every call; a caller that evaluates many files
    of one directory (``futures prop`` with several rulesets) reads the YAML once and passes the
    mapping to :func:`superseded_from_identities`, instead of parsing every sibling per file.
    """
    return {sibling: file_identity(sibling) for sibling in _siblings(path)}


def superseded_from_identities(
    path: Path,
    ruleset_id: str,
    version: int,
    identities: Mapping[Path, tuple[str, int, str] | None],
) -> SupersededFile | None:
    """The highest-version sibling of ``path`` declaring the same ruleset id, if newer."""
    best_version = version
    best_path: Path | None = None
    for sibling, identity in identities.items():
        if sibling.resolve() == path.resolve():
            continue
        if identity is None or identity[0] != ruleset_id:
            continue
        if identity[1] > best_version:
            best_version = identity[1]
            best_path = sibling
    if best_path is None:
        return None
    return SupersededFile(path, version, best_path, best_version)


def superseded_by_path(path: Path, ruleset_id: str, version: int) -> SupersededFile | None:
    """The highest-version sibling of ``path`` declaring the same ruleset id, if newer."""
    return superseded_from_identities(path, ruleset_id, version, directory_identities(path))


def latest_selection(files: Iterable[Path]) -> tuple[list[Path], list[SupersededFile]]:
    """Split ``files`` into the latest version of each id and the superseded ones left out."""
    by_id: dict[str, list[tuple[int, Path]]] = {}
    selected: list[Path] = []
    for path in files:
        identity = file_identity(path)
        if identity is None:
            selected.append(path)
            continue
        ruleset_id, version, _firm = identity
        by_id.setdefault(ruleset_id, []).append((version, path))
    left_out: list[SupersededFile] = []
    for items in by_id.values():
        latest = max(version for version, _path in items)
        latest_paths = sorted((path for version, path in items if version == latest), key=str)
        selected.extend(latest_paths)
        for version, path in items:
            if version < latest:
                left_out.append(SupersededFile(path, version, latest_paths[0], latest))
    selected.sort(key=str)
    left_out.sort(key=lambda item: str(item.path))
    return selected, left_out


def default_root() -> Path:
    """``rulesets/prop`` beside the repository that holds this package."""
    return Path(__file__).resolve().parents[2] / "rulesets" / "prop"


def ruleset_files(root: Path) -> list[Path]:
    """The ruleset files under ``root``: a cost-assumption file is versioned data, not a ruleset."""
    return sorted(
        path
        for path in root.rglob("*.yaml")
        if path.is_file()
        and not path.name.endswith(".verification.yaml")
        and not is_cost_assumption(path, root)
    )


def list_document(root: str | Path | None = None, *, firm: str | None = None) -> dict[str, object]:
    base = default_root() if root is None else Path(root)
    if not base.is_dir():
        msg = (
            f"ruleset root {base} is not a directory: pass --root pointing at rulesets/prop "
            "(the rulesets live outside the installed package)"
        )
        raise ConfigurationError(msg)
    entries: list[dict[str, object]] = []
    for path in ruleset_files(base):
        if firm is not None and path.parent.name != firm:
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        version = raw.get("schema_version") if isinstance(raw, dict) else None
        if version != RULE_SCHEMA_VERSION:
            entries.append(
                {
                    "ruleset_id": raw.get("ruleset_id") if isinstance(raw, dict) else None,
                    "version": raw.get("version") if isinstance(raw, dict) else None,
                    "firm": path.parent.name,
                    "ruleset_sha256": None,
                    "verified": False,
                    "verification_status": "pending_migration",
                    "evidence_counts": {},
                    "conflicts": 0,
                    "not_modeled_by_materiality": {},
                    "evaluation_status": "not_modeled",
                }
            )
            continue
        try:
            row = listing_document(load_ruleset(path))
        except (ConfigurationError, DataQualityError):
            entries.append(
                {
                    "ruleset_id": raw.get("ruleset_id") if isinstance(raw, dict) else None,
                    "version": raw.get("version") if isinstance(raw, dict) else None,
                    "firm": path.parent.name,
                    "path": path.relative_to(base).as_posix(),
                    "ruleset_sha256": None,
                    "verified": False,
                    "verification_status": "pending_migration",
                    "evidence_counts": {},
                    "conflicts": 0,
                    "not_modeled_by_materiality": {},
                    "evaluation_status": "not_modeled",
                }
            )
            continue
        row["path"] = path.relative_to(base).as_posix()
        entries.append(row)
    entries.sort(key=lambda item: (str(item["firm"]), str(item["ruleset_id"]), item["version"]))
    latest: dict[tuple[str, str], int] = {}
    for entry in entries:
        ruleset_id = entry.get("ruleset_id")
        version = entry.get("version")
        if isinstance(ruleset_id, str) and isinstance(version, int):
            key = (str(entry["firm"]), ruleset_id)
            latest[key] = max(latest.get(key, 0), version)
    for entry in entries:
        ruleset_id = entry.get("ruleset_id")
        version = entry.get("version")
        newer = None
        if isinstance(ruleset_id, str) and isinstance(version, int):
            newest = latest.get((str(entry["firm"]), ruleset_id))
            if newest is not None and newest > version:
                newer = newest
        entry["superseded"] = newer is not None
        entry["superseded_by"] = newer
    return {
        "schema_version": LIST_SCHEMA_VERSION,
        "rulesets": entries,
        "count": len(entries),
    }

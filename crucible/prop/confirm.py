"""``crucible prop confirm <file>``: the owner's interactive verification step (ADR-0107 s2).

Verification is a HUMAN step and never an agent's. Like ``crucible vault set-admin`` (ADR-0105),
the command refuses when standard input is not a TTY: a sidecar written from a pipe, a script or
an environment variable could only come from the agent that the protocol is meant to exclude.

The command prints every rule with its evidence, quotation, URL, conflicts and assumptions, then
asks the owner to type the first 12 hexadecimal characters of the content hash. Only then does it
write ``<file>.verification.yaml``. It is never exposed over MCP.

A **batch** (ADR-0118) confirms several rulesets of one firm in one interactive session without
lowering that barrier: the owner reviews every grouped identity once, with the fields that differ
shown as variants and the rulesets they apply to, then types the exact number of rulesets AND the
first 12 hex characters of the batch digest. If any file changes between display and write,
nothing is written. ``--review`` prints the same review without a TTY and writes nothing.
"""

from __future__ import annotations

import datetime as dt
import fnmatch
import hashlib
import re
import sys
import textwrap
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import TextIO

from pydantic import BaseModel

from crucible.core.canonical import canonical_json
from crucible.core.errors import ConfigurationError, CrucibleError
from crucible.prop.list import (
    SupersededFile,
    default_root,
    file_identity,
    latest_selection,
    ruleset_files,
    superseded_by_path,
)
from crucible.prop.rules_schema import Assumption, Attribution
from crucible.prop.ruleset import (
    PropRuleset,
    attribution_problems,
    load_ruleset,
    sidecar_path,
    write_verification_sidecar,
)

_BATCH_NOTE_PREFIX = "batch confirmation"
_REVIEW_WIDTH = 100
_UNSET = "(not set)"
_SOURCE_REF_RE = re.compile(r"\[S\d+\]")
_SOURCE_FIELD_ORDER = (
    "url",
    "quote",
    "snapshot_sha256",
    "retrieved_at",
    "section",
    "provided_by",
    "synthetic",
    "image_snapshot_sha256",
    "image_path",
    "transcription",
    "transcribed_by",
    "transcribed_at",
)
_RULE_FIELD_ORDER = (
    "description",
    "evidence",
    "assumption",
    "assumptions",
    "source",
    "supporting_sources",
    "effective_from",
    "effective_to",
)
_PHASE_FIELD_ORDER = ("kind", "starting_balance_usd", "max_calendar_days", "max_trading_days")
_NOT_MODELED_FIELD_ORDER = ("materiality", "description", "becomes_immaterial_if", "source")
_CONFLICT_FIELD_ORDER = (
    "rule_id",
    "field",
    "selected_value",
    "selected_source",
    "rationale",
    "applicability_checked",
)
_CONTEXT_SKIP_FIELDS = frozenset(
    {
        "ruleset_id",
        "version",
        "account_size_usd",
        "phases",
        "conflicts",
        "not_modeled",
        "verification",
    }
)


def _attribution_line(source: Attribution) -> str:
    url = source.url or f"provided by {source.provided_by}"
    return f"    source: {url}\n    quote:  {source.quote}"


def manifest_lines(ruleset: PropRuleset) -> list[str]:
    """Every rule, its evidence and source, then conflicts and assumptions (ADR-0107 section 2)."""
    lines = [
        f"ruleset {ruleset.ruleset_id} v{ruleset.version} ({ruleset.firm} / {ruleset.program})",
        f"content hash: {ruleset.ruleset_sha256}",
        "",
    ]
    for phase in ruleset.phases:
        lines.append(f"phase {phase.phase_id} ({phase.kind})")
        for group, rules in (
            ("rule", phase.rules),
            ("pass condition", phase.pass_conditions),
            ("fee", phase.fees),
        ):
            for rule in rules:
                lines.append(f"  {group} {rule.rule_id}: {rule.kind} [{rule.evidence}]")
                lines.append(f"    {rule.description or ''}".rstrip())
                lines.append(_attribution_line(rule.source))
                assumption = getattr(rule, "assumption", None)
                if assumption is not None:
                    lines.append(f"    assumption {assumption.name}: {assumption.rationale}")
    for entry in ruleset.not_modeled:
        lines.append(f"  not_modeled {entry.rule} ({entry.materiality}): {entry.description}")
        lines.append(_attribution_line(entry.source))
    for conflict in ruleset.conflicts:
        lines.append(
            f"  conflict {conflict.conflict_id} on {conflict.rule_id}.{conflict.field}: "
            f"selected {conflict.selected_value!r}"
        )
        for index, alternative in enumerate(conflict.alternatives):
            lines.append(f"    alternative {index}: {alternative.value!r}")
            lines.append(_attribution_line(alternative.source))
        lines.append(f"    rationale: {conflict.rationale}")
    return lines


def _read_line(prompt: str) -> str:
    return input(prompt)


def _require_tty(stream: TextIO) -> None:
    if not getattr(stream, "isatty", lambda: False)():
        msg = (
            "`crucible prop confirm` needs an interactive TTY: verification is the OWNER's step "
            "and must not run from a pipe, a script or an agent (ADR-0107 section 2, like "
            "`crucible vault set-admin`)"
        )
        raise ConfigurationError(msg)


def confirm_ruleset(
    path: str | Path,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    reader: Callable[[str], str] | None = None,
    confirmed_by: str | None = None,
    confirmation_note: str = "owner confirmed every rule in an interactive session",
) -> Path:
    """Print the ruleset and, after the owner types the hash prefix, write the sidecar."""
    stream = sys.stdin if stdin is None else stdin
    out = sys.stdout if stdout is None else stdout
    _require_tty(stream)
    ruleset_path = Path(path)
    ruleset = load_ruleset(ruleset_path)
    _refuse_if_superseded(ruleset_path, ruleset.ruleset_id, ruleset.version)
    if ruleset.verified:
        raise ConfigurationError(
            f"ruleset {ruleset.ruleset_id} v{ruleset.version} is already verified by "
            f"{ruleset.verification.confirmed_by}; a change is a new version"
        )
    for line in manifest_lines(ruleset):
        out.write(line + "\n")
    prefix = ruleset.ruleset_sha256[:12]
    ask = reader or _read_line
    typed = ask(f"Type the first 12 hex characters of the content hash ({prefix}) to confirm: ")
    if typed.strip().lower() != prefix:
        msg = (
            f"the typed value does not match {prefix}: nothing was verified, no sidecar was written"
        )
        raise ConfigurationError(msg)
    owner = confirmed_by or _owner(stdin)
    return write_verification_sidecar(
        ruleset_path,
        ruleset,
        confirmed_by=owner,
        confirmation_note=confirmation_note,
    )


# ------------------------------------------------------------------------------- batch mode


@dataclass(frozen=True)
class BatchEntry:
    """One selected ruleset file paired with its loaded content."""

    path: Path
    ruleset: PropRuleset


@dataclass(frozen=True)
class BatchPlan:
    """A validated selection: what will be confirmed, what is already verified, and its digest."""

    pending: tuple[BatchEntry, ...]
    skipped: tuple[BatchEntry, ...]
    batch_digest: str
    left_out: tuple[SupersededFile, ...] = ()


@dataclass(frozen=True)
class BatchResult:
    """What a batch confirmation (or a ``--review``) did."""

    written: tuple[Path, ...]
    skipped: tuple[Path, ...]
    batch_digest: str
    left_out: tuple[Path, ...] = ()


def _superseded_message(path: Path, ruleset_id: str, version: int, info: SupersededFile) -> str:
    return (
        f"ruleset file {path} ({ruleset_id} v{version}) is superseded by "
        f"{info.superseded_by} (v{info.superseded_by_version}): name the latest version "
        f"explicitly, or use `crucible prop confirm --firm {path.parent.name}` to select the "
        "latest version of every ruleset id (v1 files are immutable and stay on disk)"
    )


def _refuse_if_superseded(path: Path, ruleset_id: str, version: int) -> None:
    info = superseded_by_path(path, ruleset_id, version)
    if info is not None:
        raise ConfigurationError(_superseded_message(path, ruleset_id, version, info))


def batch_digest(rulesets: Iterable[PropRuleset]) -> str:
    """SHA-256 of the canonical sorted list of ``(ruleset_id, version, ruleset_sha256)``."""
    rows = sorted(
        [ruleset.ruleset_id, ruleset.version, ruleset.ruleset_sha256] for ruleset in rulesets
    )
    return hashlib.sha256(canonical_json(rows).encode("utf-8")).hexdigest()


def select_batch(
    paths: Iterable[str | Path] | None = None,
    *,
    firm: str | None = None,
    root: str | Path | None = None,
    excludes: Sequence[str] = (),
) -> tuple[tuple[Path, ...], tuple[SupersededFile, ...]]:
    """The selected files and the superseded files left out of a one-firm batch (ADR-0119)."""
    listed = [Path(path) for path in (paths or ())]
    if listed and firm is not None:
        msg = (
            "give either FILE arguments or --firm, not both: a batch holds one firm's rulesets "
            "(ADR-0118)"
        )
        raise ConfigurationError(msg)
    left_out: list[SupersededFile] = []
    if firm is None:
        if root is not None:
            msg = "--root selects under --firm: pass --firm FIRM with --root DIR"
            raise ConfigurationError(msg)
        if not listed:
            msg = (
                "no rulesets selected: pass one or more FILE arguments or --firm FIRM "
                "[--root DIR] [--exclude GLOB ...]"
            )
            raise ConfigurationError(msg)
        candidates = listed
        for path in candidates:
            identity = file_identity(path)
            if identity is None:
                continue
            ruleset_id, version, _firm = identity
            _refuse_if_superseded(path, ruleset_id, version)
    else:
        base = default_root() if root is None else Path(root)
        if not base.is_dir():
            msg = (
                f"ruleset root {base} is not a directory: pass --root pointing at rulesets/prop "
                "(the rulesets live outside the installed package)"
            )
            raise ConfigurationError(msg)
        files = ruleset_files(base)
        candidates = [path for path in files if path.parent.name == firm]
        if not candidates:
            available = sorted({path.parent.name for path in files})
            msg = (
                f"firm {firm!r} has no ruleset files under {base}; firm directories are {available}"
            )
            raise ConfigurationError(msg)
        candidates, left_out = latest_selection(candidates)
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in candidates:
        resolved = path.resolve()
        if resolved in seen:
            msg = f"ruleset file {path} is listed twice in the batch; list each file once"
            raise ConfigurationError(msg)
        seen.add(resolved)
        unique.append(path)
    selected = list(unique)
    for pattern in excludes:
        matched = [path for path in selected if fnmatch.fnmatch(path.name, pattern)]
        if not matched:
            names = sorted(path.name for path in selected)
            msg = (
                f"--exclude {pattern!r} matched no selected ruleset file name; selected files "
                f"are {names}"
            )
            raise ConfigurationError(msg)
        selected = [path for path in selected if path not in matched]
    if not selected:
        msg = "the selection is empty after --exclude; a batch needs at least one ruleset"
        raise ConfigurationError(msg)
    return tuple(selected), tuple(left_out)


def select_batch_files(
    paths: Iterable[str | Path] | None = None,
    *,
    firm: str | None = None,
    root: str | Path | None = None,
    excludes: Sequence[str] = (),
) -> tuple[Path, ...]:
    """The ruleset files selected by FILE arguments or by ``--firm`` (the latest of each id)."""
    selected, _left_out = select_batch(paths, firm=firm, root=root, excludes=excludes)
    return selected


def _load_batch(paths: Sequence[Path], left_out: Sequence[SupersededFile] = ()) -> BatchPlan:
    entries: list[BatchEntry] = []
    seen: dict[tuple[str, int], Path] = {}
    for path in paths:
        try:
            ruleset = load_ruleset(path)
        except CrucibleError as exc:
            msg = f"ruleset {path} cannot be loaded for a batch confirmation: {exc}"
            raise ConfigurationError(msg) from exc
        key = (ruleset.ruleset_id, ruleset.version)
        if key in seen:
            msg = (
                f"ruleset {key[0]} v{key[1]} appears twice in the batch: {seen[key]} and {path}; "
                "a version is immutable, confirm one file per version"
            )
            raise ConfigurationError(msg)
        seen[key] = path
        entries.append(BatchEntry(path=path, ruleset=ruleset))
    firms = sorted({entry.ruleset.firm for entry in entries})
    if len(firms) > 1:
        msg = (
            f"a batch holds ONE firm; the selection mixes {len(firms)} firms: {', '.join(firms)}. "
            "Confirm one firm per batch (ADR-0118)"
        )
        raise ConfigurationError(msg)
    pending: list[BatchEntry] = []
    skipped: list[BatchEntry] = []
    for entry in entries:
        ruleset = entry.ruleset
        if ruleset.verified:
            skipped.append(entry)
            continue
        problems = attribution_problems(ruleset)
        if problems:
            msg = (
                f"ruleset {entry.path} ({ruleset.ruleset_id} v{ruleset.version}) cannot be "
                f"verified and refuses the whole batch: {'; '.join(problems)}"
            )
            raise ConfigurationError(msg)
        pending.append(entry)
    pending.sort(key=lambda item: (item.ruleset.ruleset_id, item.ruleset.version, str(item.path)))
    skipped.sort(key=lambda item: (item.ruleset.ruleset_id, item.ruleset.version, str(item.path)))
    pending_tuple = tuple(pending)
    skipped_tuple = tuple(skipped)
    digest = batch_digest(entry.ruleset for entry in pending_tuple)
    return BatchPlan(
        pending=pending_tuple,
        skipped=skipped_tuple,
        batch_digest=digest,
        left_out=tuple(left_out),
    )


def prepare_batch(
    paths: Iterable[str | Path] | None = None,
    *,
    firm: str | None = None,
    root: str | Path | None = None,
    excludes: Sequence[str] = (),
) -> BatchPlan:
    """Select, load and validate the whole batch before anything is printed or written."""
    selected, left_out = select_batch(paths, firm=firm, root=root, excludes=excludes)
    return _load_batch(selected, left_out)


# ------------------------------------------------------------------------ review model


@dataclass(frozen=True)
class RulesetSummary:
    """One ruleset line of the per-ruleset list (``number`` is its ``#n`` reference)."""

    number: int
    ruleset_id: str
    version: int
    label: str
    account_size_usd: str
    sha256: str
    conflicts: int
    assumptions: int
    material_not_modeled: int


@dataclass(frozen=True)
class FieldValues:
    """One flattened field and its distinct values (each with the rulesets it applies to)."""

    path: str
    values: tuple[tuple[str, tuple[str, ...]], ...]

    def value_for(self, label: str) -> str | None:
        """The field's display value for one member ruleset, or None when it is not set."""
        for value, labels in self.values:
            if label in labels:
                return None if value == _UNSET else value
        raise KeyError(label)

    @property
    def shared(self) -> bool:
        """Whether every member carries the same non-empty value."""
        return len(self.values) == 1 and self.values[0][0] != _UNSET


@dataclass(frozen=True)
class ReviewBlock:
    """One grouped identity: a rule, pass condition, fee, conflict or not_modeled entry."""

    identity: tuple[str, ...]
    section: str
    phase_id: str | None
    rule_id: str | None
    kind: str | None
    members: tuple[str, ...]
    fields: tuple[FieldValues, ...]
    source_refs: tuple[str, ...]

    def field(self, path: str) -> FieldValues | None:
        for item in self.fields:
            if item.path == path:
                return item
        return None


@dataclass(frozen=True)
class PhaseReview:
    """One phase's short starting-balance/limits block and its grouped rules."""

    phase_id: str
    members: tuple[str, ...]
    fields: tuple[FieldValues, ...]
    blocks: tuple[ReviewBlock, ...]


@dataclass(frozen=True)
class AssumptionEntry:
    """One distinct assumption, its text and the rules/rulesets it touches."""

    name: str
    kind: str
    rationale: str
    touches: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class SourceEntry:
    """One distinct attribution in the numbered Sources appendix."""

    ref: str
    fields: tuple[tuple[str, str], ...]

    def field(self, path: str) -> str | None:
        """The display value of one source field, or None when it is not set."""
        for key, value in self.fields:
            if key == path:
                return value
        return None


@dataclass(frozen=True)
class ReviewModel:
    """The complete grouped, lossless model behind the rendered batch review."""

    firm: str | None
    total: int
    digest: str
    summaries: tuple[RulesetSummary, ...]
    skipped: tuple[RulesetSummary, ...]
    conflicts: tuple[ReviewBlock, ...]
    assumptions: tuple[AssumptionEntry, ...]
    material_not_modeled: tuple[ReviewBlock, ...]
    phases: tuple[PhaseReview, ...]
    immaterial_not_modeled: tuple[ReviewBlock, ...]
    context: tuple[FieldValues, ...]
    sources: tuple[SourceEntry, ...]


class _SourceRegistry:
    def __init__(self, attributions: Iterable[Attribution]) -> None:
        unique: dict[str, Attribution] = {}
        for attribution in attributions:
            unique[canonical_json(attribution.model_dump(mode="json"))] = attribution
        self._refs = {key: f"[S{index}]" for index, key in enumerate(sorted(unique), start=1)}
        self.entries: tuple[SourceEntry, ...] = tuple(
            SourceEntry(ref=self._refs[key], fields=_source_fields(unique[key]))
            for key in sorted(unique)
        )

    def ref(self, attribution: Attribution) -> str:
        return self._refs[canonical_json(attribution.model_dump(mode="json"))]


def _display_scalar(value: object) -> str | None:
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


def _source_fields(attribution: Attribution) -> tuple[tuple[str, str], ...]:
    flat: dict[str, str] = {}
    raw: dict[str, object] = attribution.model_dump(mode="json")
    _flatten_plain(raw, "", flat)
    return tuple((key, flat[key]) for key in _SOURCE_FIELD_ORDER if key in flat)


def _flatten_plain(value: object, prefix: str, out: dict[str, str]) -> None:
    if isinstance(value, dict):
        for key in sorted(value):
            child = f"{prefix}.{key}" if prefix else str(key)
            _flatten_plain(value[key], child, out)
        return
    if isinstance(value, (list, tuple)):
        rendered = [_display_scalar(item) for item in value]
        kept = [item for item in rendered if item is not None]
        if kept and prefix:
            out[prefix] = ", ".join(kept)
        return
    if isinstance(value, BaseModel):
        for name in type(value).model_fields:
            child = f"{prefix}.{name}" if prefix else name
            _flatten_plain(getattr(value, name), child, out)
        return
    display = _display_scalar(value)
    if display is not None and prefix:
        out[prefix] = display


def _flatten_value(
    value: object,
    prefix: str,
    out: dict[str, str],
    sources: _SourceRegistry,
    *,
    skip_top: frozenset[str] = frozenset(),
) -> None:
    if isinstance(value, Attribution):
        if prefix:
            out[prefix] = sources.ref(value)
        return
    if isinstance(value, Assumption):
        if prefix:
            out[prefix] = value.name
        return
    if isinstance(value, BaseModel):
        for name in type(value).model_fields:
            if not prefix and name in skip_top:
                continue
            child = f"{prefix}.{name}" if prefix else name
            _flatten_value(getattr(value, name), child, out, sources, skip_top=skip_top)
        return
    if isinstance(value, (list, tuple)):
        if not value:
            return
        if all(isinstance(item, Attribution) for item in value):
            out[prefix] = ", ".join(
                sources.ref(item) for item in value if isinstance(item, Attribution)
            )
            return
        if all(isinstance(item, Assumption) for item in value):
            out[prefix] = ", ".join(item.name for item in value if isinstance(item, Assumption))
            return
        if all(not isinstance(item, (BaseModel, list, tuple, dict)) for item in value):
            kept = [item for item in (_display_scalar(v) for v in value) if item is not None]
            if kept:
                out[prefix] = ", ".join(kept)
            return
        for index, item in enumerate(value):
            child = f"{prefix}.{index}" if prefix else str(index)
            _flatten_value(item, child, out, sources, skip_top=skip_top)
        return
    if isinstance(value, dict):
        if not value:
            return
        for key in sorted(value):
            child = f"{prefix}.{key}" if prefix else str(key)
            _flatten_value(value[key], child, out, sources, skip_top=skip_top)
        return
    display = _display_scalar(value)
    if display is not None and prefix:
        out[prefix] = display


def _iter_attributions(ruleset: PropRuleset) -> Iterable[Attribution]:
    yield ruleset.commissions.source
    for phase in ruleset.phases:
        for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
            yield rule.source
            yield from rule.supporting_sources
            for promotion in rule.promotions:
                if promotion.source is not None:
                    yield promotion.source
    for entry in ruleset.not_modeled:
        yield entry.source
    for conflict in ruleset.conflicts:
        yield conflict.selected_source
        for alternative in conflict.alternatives:
            yield alternative.source


def _assumption_count(ruleset: PropRuleset) -> int:
    count = 0
    for phase in ruleset.phases:
        for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
            count += len(rule.all_assumptions())
    return count


def _summary(number: int, label: str, ruleset: PropRuleset) -> RulesetSummary:
    material = sum(1 for entry in ruleset.not_modeled if entry.materiality != "immaterial")
    return RulesetSummary(
        number=number,
        ruleset_id=ruleset.ruleset_id,
        version=ruleset.version,
        label=label,
        account_size_usd=str(ruleset.account_size_usd),
        sha256=ruleset.ruleset_sha256,
        conflicts=len(ruleset.conflicts),
        assumptions=_assumption_count(ruleset),
        material_not_modeled=material,
    )


def _ordered_paths(paths: set[str], preferred: Sequence[str]) -> list[str]:
    ordered = [path for path in preferred if path in paths]
    ordered.extend(sorted(path for path in paths if path not in ordered))
    return ordered


def _field_values(
    member_labels: Sequence[str],
    member_flats: dict[str, dict[str, str]],
    preferred: Sequence[str] = (),
) -> tuple[FieldValues, ...]:
    all_paths: set[str] = set()
    for flat in member_flats.values():
        all_paths.update(flat)
    fields: list[FieldValues] = []
    for path in _ordered_paths(all_paths, preferred):
        buckets: dict[str, list[str]] = {}
        for label in member_labels:
            value = member_flats[label].get(path, _UNSET)
            buckets.setdefault(value, []).append(label)
        ordered_values = [value for value in buckets if value != _UNSET]
        if _UNSET in buckets:
            ordered_values.append(_UNSET)
        fields.append(
            FieldValues(
                path=path,
                values=tuple((value, tuple(buckets[value])) for value in ordered_values),
            )
        )
    return tuple(fields)


def _refs_in_fields(fields: Iterable[FieldValues]) -> tuple[str, ...]:
    refs: set[str] = set()
    for field in fields:
        for value, _labels in field.values:
            refs.update(_SOURCE_REF_RE.findall(value))
    return tuple(sorted(refs, key=_ref_number))


def _ref_number(ref: str) -> int:
    return int(ref[2:-1])


def _make_block(
    identity: tuple[str, ...],
    section: str,
    phase_id: str | None,
    rule_id: str | None,
    kind: str | None,
    members: list[tuple[str, dict[str, str]]],
    preferred: Sequence[str],
) -> ReviewBlock:
    labels: list[str] = []
    flats: dict[str, dict[str, str]] = {}
    for label, flat in members:
        if label not in flats:
            labels.append(label)
        flats[label] = flat
    fields = _field_values(labels, flats, preferred)
    return ReviewBlock(
        identity=identity,
        section=section,
        phase_id=phase_id,
        rule_id=rule_id,
        kind=kind,
        members=tuple(labels),
        fields=fields,
        source_refs=_refs_in_fields(fields),
    )


def build_review_model(
    rulesets: Iterable[PropRuleset],
    *,
    skipped: Iterable[PropRuleset] = (),
    digest: str | None = None,
) -> ReviewModel:
    """Build the grouped review model from the loaded rulesets (pure, read-only)."""
    pending = sorted(
        rulesets, key=lambda item: (item.ruleset_id, item.version, item.ruleset_sha256)
    )
    skipped_list = sorted(
        skipped, key=lambda item: (item.ruleset_id, item.version, item.ruleset_sha256)
    )
    labels = {id(ruleset): f"#{number}" for number, ruleset in enumerate(pending, start=1)}
    all_labels = tuple(labels[id(ruleset)] for ruleset in pending)
    summaries = tuple(
        _summary(number, labels[id(ruleset)], ruleset)
        for number, ruleset in enumerate(pending, start=1)
    )
    skipped_summaries = tuple(
        RulesetSummary(
            number=0,
            ruleset_id=ruleset.ruleset_id,
            version=ruleset.version,
            label=ruleset.ruleset_id,
            account_size_usd=str(ruleset.account_size_usd),
            sha256=ruleset.ruleset_sha256,
            conflicts=len(ruleset.conflicts),
            assumptions=_assumption_count(ruleset),
            material_not_modeled=sum(
                1 for entry in ruleset.not_modeled if entry.materiality != "immaterial"
            ),
        )
        for ruleset in skipped_list
    )
    firm: str | None = None
    if pending:
        firm = pending[0].firm
    elif skipped_list:
        firm = skipped_list[0].firm
    sources = _SourceRegistry(
        attribution for ruleset in pending for attribution in _iter_attributions(ruleset)
    )

    context_flats: dict[str, dict[str, str]] = {}
    phase_order: list[str] = []
    phase_members: dict[str, list[str]] = {}
    phase_flats: dict[str, dict[str, dict[str, str]]] = {}
    rule_acc: dict[tuple[str, ...], list[tuple[str, dict[str, str]]]] = {}
    rule_order: list[tuple[str, ...]] = []
    conflict_acc: dict[tuple[str, ...], list[tuple[str, dict[str, str]]]] = {}
    conflict_order: list[tuple[str, ...]] = []
    not_modeled_acc: dict[tuple[str, ...], list[tuple[str, dict[str, str], str]]] = {}
    not_modeled_order: list[tuple[str, ...]] = []
    assumption_models: dict[str, Assumption] = {}
    assumption_touches: dict[str, dict[str, list[str]]] = {}

    for ruleset in pending:
        label = labels[id(ruleset)]
        context_flat: dict[str, str] = {}
        _flatten_value(ruleset, "", context_flat, sources, skip_top=_CONTEXT_SKIP_FIELDS)
        context_flats[label] = context_flat
        for phase in ruleset.phases:
            phase_id = phase.phase_id
            if phase_id not in phase_members:
                phase_order.append(phase_id)
                phase_members[phase_id] = []
                phase_flats[phase_id] = {}
            if label not in phase_members[phase_id]:
                phase_members[phase_id].append(label)
            phase_flat: dict[str, str] = {}
            _flatten_value(
                phase,
                "",
                phase_flat,
                sources,
                skip_top=frozenset({"phase_id", "rules", "pass_conditions", "fees"}),
            )
            phase_flats[phase_id][label] = phase_flat
            for group, items in (
                ("rule", phase.rules),
                ("pass condition", phase.pass_conditions),
                ("fee", phase.fees),
            ):
                for item in items:
                    identity: tuple[str, ...] = (
                        "rule",
                        phase_id,
                        group,
                        item.rule_id,
                        item.kind,
                    )
                    flat: dict[str, str] = {}
                    _flatten_value(item, "", flat, sources, skip_top=frozenset({"rule_id", "kind"}))
                    if identity not in rule_acc:
                        rule_order.append(identity)
                        rule_acc[identity] = []
                    rule_acc[identity].append((label, flat))
                    for assumption in item.all_assumptions():
                        key = canonical_json(assumption.model_dump(mode="json"))
                        assumption_models[key] = assumption
                        touch_label = f"{group} {phase_id}.{item.rule_id} ({item.kind})"
                        touch_map = assumption_touches.setdefault(key, {})
                        touches = touch_map.setdefault(touch_label, [])
                        if label not in touches:
                            touches.append(label)
        for entry in ruleset.not_modeled:
            identity = ("not_modeled", entry.rule)
            flat = {}
            _flatten_value(entry, "", flat, sources, skip_top=frozenset({"rule"}))
            if identity not in not_modeled_acc:
                not_modeled_order.append(identity)
                not_modeled_acc[identity] = []
            not_modeled_acc[identity].append((label, flat, entry.materiality))
        for conflict in ruleset.conflicts:
            identity = ("conflict", conflict.conflict_id)
            flat = {}
            _flatten_value(conflict, "", flat, sources, skip_top=frozenset({"conflict_id"}))
            if identity not in conflict_acc:
                conflict_order.append(identity)
                conflict_acc[identity] = []
            conflict_acc[identity].append((label, flat))

    blocks_by_phase: dict[str, list[ReviewBlock]] = {phase_id: [] for phase_id in phase_order}
    for identity in rule_order:
        _section, phase_id, group, rule_id, kind = identity
        block = _make_block(
            identity,
            "rule",
            phase_id,
            rule_id,
            kind,
            rule_acc[identity],
            _RULE_FIELD_ORDER,
        )
        blocks_by_phase[phase_id].append(block)

    phases: list[PhaseReview] = []
    for phase_id in phase_order:
        members = phase_members[phase_id]
        phases.append(
            PhaseReview(
                phase_id=phase_id,
                members=tuple(members),
                fields=_field_values(members, phase_flats[phase_id], _PHASE_FIELD_ORDER),
                blocks=tuple(blocks_by_phase[phase_id]),
            )
        )

    conflicts = tuple(
        _make_block(
            identity,
            "conflict",
            None,
            None,
            None,
            conflict_acc[identity],
            _CONFLICT_FIELD_ORDER,
        )
        for identity in sorted(conflict_order, key=lambda item: item[1])
    )

    material_blocks: list[ReviewBlock] = []
    immaterial_blocks: list[ReviewBlock] = []
    for identity in sorted(not_modeled_order, key=lambda item: item[1]):
        entries = not_modeled_acc[identity]
        is_material = any(materiality != "immaterial" for _label, _flat, materiality in entries)
        block = _make_block(
            identity,
            "not_modeled",
            None,
            identity[1],
            None,
            [(label, flat) for label, flat, _materiality in entries],
            _NOT_MODELED_FIELD_ORDER,
        )
        if is_material:
            material_blocks.append(block)
        else:
            immaterial_blocks.append(block)

    assumptions = tuple(
        AssumptionEntry(
            name=assumption.name,
            kind=assumption.assumption_kind,
            rationale=assumption.rationale,
            touches=tuple(
                (touch_label, tuple(touch_map[touch_label])) for touch_label in sorted(touch_map)
            ),
        )
        for _key, assumption in sorted(
            assumption_models.items(),
            key=lambda item: (
                item[1].name,
                item[1].assumption_kind,
                item[1].rationale,
                item[0],
            ),
        )
        for touch_map in (assumption_touches[_key],)
    )
    context = _field_values(all_labels, context_flats)
    return ReviewModel(
        firm=firm,
        total=len(pending),
        digest=batch_digest(pending) if digest is None else digest,
        summaries=summaries,
        skipped=skipped_summaries,
        conflicts=conflicts,
        assumptions=assumptions,
        material_not_modeled=tuple(material_blocks),
        phases=tuple(phases),
        immaterial_not_modeled=tuple(immaterial_blocks),
        context=context,
        sources=sources.entries,
    )


# ------------------------------------------------------------------------ review text


def _compress_labels(labels: Sequence[str]) -> str:
    numbers = sorted({int(label[1:]) for label in labels})
    if not numbers:
        return ""
    ranges: list[str] = []
    start = previous = numbers[0]
    for number in numbers[1:]:
        if number == previous + 1:
            previous = number
            continue
        ranges.append(f"#{start}-{previous}" if start != previous else f"#{start}")
        start = previous = number
    ranges.append(f"#{start}-{previous}" if start != previous else f"#{start}")
    return ", ".join(ranges)


def _member_text(labels: Sequence[str], all_labels: Sequence[str]) -> str:
    if len(labels) == len(all_labels) and len(all_labels) > 1:
        return f"all {len(all_labels)}"
    return _compress_labels(labels)


def _scope_text(members: Sequence[str], all_labels: Sequence[str]) -> str:
    member_set = set(members)
    all_set = set(all_labels)
    if member_set >= all_set:
        return f"all {len(all_labels)}"
    missing = [label for label in all_labels if label not in member_set]
    if len(missing) < len(members):
        return f"all but {_compress_labels(missing)}"
    return f"only in {_compress_labels(members)}"


def _render_field_lines(
    field: FieldValues,
    indent: str,
    all_labels: Sequence[str],
) -> list[str]:
    if field.shared:
        value, _labels = field.values[0]
        return [f"{indent}{field.path}: {value}"]
    lines = [f"{indent}{field.path}:"]
    for value, labels in field.values:
        lines.append(f"{indent}  {value} -> {_member_text(labels, all_labels)}")
    return lines


def _ref_memberships(fields: Iterable[FieldValues]) -> dict[str, tuple[str, ...]]:
    memberships: dict[str, list[str]] = {}
    for field in fields:
        for value, labels in field.values:
            for ref in _SOURCE_REF_RE.findall(value):
                bucket = memberships.setdefault(ref, [])
                for label in labels:
                    if label not in bucket:
                        bucket.append(label)
    return {ref: tuple(labels) for ref, labels in memberships.items()}


def _render_quotes(
    refs: Sequence[str],
    sources: dict[str, SourceEntry],
    indent: str,
    *,
    memberships: dict[str, tuple[str, ...]] | None = None,
    block_members: Sequence[str] = (),
    all_labels: Sequence[str] = (),
    seen: set[tuple[str, str | None, str | None]] | None = None,
) -> list[str]:
    lines: list[str] = []
    ordered = sorted(refs, key=_ref_number)
    for ref in ordered:
        entry = sources[ref]
        quote = entry.field("quote")
        url = entry.field("url")
        if url is None:
            provided_by = entry.field("provided_by")
            url = f"provided by {provided_by}" if provided_by else "(not set)"
        labels = memberships.get(ref, tuple(block_members)) if memberships else tuple(block_members)
        header = f"source {ref}"
        if set(labels) != set(block_members):
            header += f" -> {_member_text(labels, all_labels)}"
        lines.append(f"{indent}{header}")
        if quote is not None:
            lines.append(f"{indent}  quote: {quote}")
        pair = (ref, quote, url)
        repeated = seen is not None and pair in seen
        if not repeated:
            lines.append(f"{indent}  url: {url}")
        if seen is not None:
            seen.add(pair)
    return lines


def _block_header(block: ReviewBlock) -> str:
    if block.section == "rule":
        return f"{block.identity[2]} {block.phase_id}.{block.rule_id}: {block.kind}"
    if block.section == "not_modeled":
        return f"not_modeled {block.rule_id}"
    return f"conflict {block.identity[1]}"


def _render_block(
    block: ReviewBlock,
    all_labels: Sequence[str],
    sources: dict[str, SourceEntry],
    indent: str = "  ",
    *,
    seen: set[tuple[str, str | None, str | None]] | None = None,
) -> list[str]:
    lines = [
        f"{indent}{_block_header(block)}",
        f"{indent}  applies to: {_scope_text(block.members, all_labels)}",
    ]
    for field in block.fields:
        lines.extend(_render_field_lines(field, indent + "  ", all_labels))
    lines.extend(
        _render_quotes(
            block.source_refs,
            sources,
            indent + "  ",
            memberships=_ref_memberships(block.fields),
            block_members=block.members,
            all_labels=all_labels,
            seen=seen,
        )
    )
    return lines


def _wrap_text_line(line: str, width: int = _REVIEW_WIDTH) -> list[str]:
    if len(line) <= width:
        return [line]
    indent = line[: len(line) - len(line.lstrip(" "))]
    subsequent = indent + "  "
    wrapped = textwrap.wrap(
        line,
        width=width,
        subsequent_indent=subsequent,
        break_long_words=True,
        break_on_hyphens=False,
        replace_whitespace=False,
        drop_whitespace=True,
    )
    return wrapped or [line[:width]]


def render_review(model: ReviewModel) -> list[str]:
    """Render the grouped review model as text wrapped to 100 columns."""
    all_labels = tuple(summary.label for summary in model.summaries)
    sources = {entry.ref: entry for entry in model.sources}
    lines: list[str] = [
        f"batch review: firm {model.firm or '(none)'}, {model.total} ruleset(s)",
        f"batch digest: {model.digest}",
        "fields not shown are not set (null, empty, false, or absent)",
        "#n refers to the ruleset numbered n in the Per ruleset list below.",
        "",
        f"Per ruleset ({model.total}):",
    ]
    for summary in model.summaries:
        lines.append(
            f"  #{summary.number} {summary.ruleset_id} v{summary.version} "
            f"size={summary.account_size_usd} sha256={summary.sha256} "
            f"conflicts={summary.conflicts} assumptions={summary.assumptions} "
            f"material_not_modeled={summary.material_not_modeled}"
        )
    if model.total == 0:
        lines.append("  (nothing to confirm: every selected ruleset is already verified)")
    if model.skipped:
        lines.append(f"Skipped (already verified): {len(model.skipped)}")
        for summary in model.skipped:
            lines.append(f"  {summary.ruleset_id} v{summary.version} sha256={summary.sha256}")
    lines.append("")

    if model.conflicts:
        lines.append(f"Conflicts ({len(model.conflicts)} distinct):")
        for block in model.conflicts:
            lines.extend(_render_block(block, all_labels, sources))
        lines.append("")

    if model.assumptions:
        lines.append(f"Assumptions to accept ({len(model.assumptions)} distinct):")
        for entry in model.assumptions:
            lines.append(f"  {entry.name} ({entry.kind})")
            lines.append(f"    rationale: {entry.rationale}")
            for touch_label, labels in entry.touches:
                lines.append(f"    touches: {touch_label} -> {_scope_text(labels, all_labels)}")
        lines.append("")

    if model.material_not_modeled:
        lines.append(f"Material not_modeled ({len(model.material_not_modeled)} distinct):")
        for block in model.material_not_modeled:
            lines.extend(_render_block(block, all_labels, sources))
        lines.append("")

    if model.phases:
        lines.append("Rules by phase:")
        for phase in model.phases:
            lines.append(f"  Phase {phase.phase_id} - {_scope_text(phase.members, all_labels)}")
            for field in phase.fields:
                lines.extend(_render_field_lines(field, "    ", all_labels))
            seen_in_phase: set[tuple[str, str | None, str | None]] = set()
            for block in phase.blocks:
                lines.extend(
                    _render_block(
                        block,
                        all_labels,
                        sources,
                        indent="    ",
                        seen=seen_in_phase,
                    )
                )
            lines.append("")

    if model.immaterial_not_modeled:
        lines.append(f"Immaterial not_modeled ({len(model.immaterial_not_modeled)} distinct):")
        for block in model.immaterial_not_modeled:
            lines.extend(_render_block(block, all_labels, sources))
        lines.append("")

    if model.context:
        lines.append("Ruleset context:")
        for field in model.context:
            lines.extend(_render_field_lines(field, "  ", all_labels))
            refs = _refs_in_fields([field])
            if refs:
                lines.extend(
                    _render_quotes(
                        refs,
                        sources,
                        "    ",
                        memberships=_ref_memberships([field]),
                        block_members=all_labels,
                        all_labels=all_labels,
                    )
                )
        lines.append("")

    lines.append(f"Sources ({len(model.sources)} distinct):")
    for source_entry in model.sources:
        lines.append(f"  {source_entry.ref}")
        for path, value in source_entry.fields:
            lines.append(f"    {path}: {value}")

    wrapped: list[str] = []
    for line in lines:
        wrapped.extend(_wrap_text_line(line))
    return wrapped


def review_lines(
    rulesets: Iterable[PropRuleset],
    *,
    skipped: Iterable[PropRuleset] = (),
    digest: str | None = None,
) -> list[str]:
    """The batch review (ADR-0118): grouped identities, variants, appendices, wrapped at 100."""
    return render_review(build_review_model(rulesets, skipped=skipped, digest=digest))


def confirm_batch(
    paths: Iterable[str | Path] | None = None,
    *,
    firm: str | None = None,
    root: str | Path | None = None,
    excludes: Sequence[str] = (),
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    reader: Callable[[str], str] | None = None,
    confirmed_by: str | None = None,
    review_only: bool = False,
) -> BatchResult:
    """Review and confirm a batch of rulesets from one firm (ADR-0118).

    ``review_only`` writes the review and nothing else: it needs no TTY and asks nothing. A
    confirmation requires a TTY, asks for the count and the batch digest prefix, reloads every
    file and refuses if any content hash changed, then writes one ordinary sidecar per ruleset.
    """
    selected, left_out = select_batch(paths, firm=firm, root=root, excludes=excludes)
    stream = sys.stdin if stdin is None else stdin
    out = sys.stdout if stdout is None else stdout
    if not review_only:
        _require_tty(stream)
    plan = _load_batch(selected, left_out)
    model = build_review_model(
        (entry.ruleset for entry in plan.pending),
        skipped=(entry.ruleset for entry in plan.skipped),
        digest=plan.batch_digest,
    )
    for line in render_review(model):
        out.write(line + "\n")
    if plan.left_out:
        out.write(f"Left out (superseded): {len(plan.left_out)} file(s)" + "\n")
        for item in plan.left_out:
            out.write(
                f"  {item.path} -> {item.superseded_by} (v{item.superseded_by_version})" + "\n"
            )
    skipped_paths = tuple(entry.path for entry in plan.skipped)
    left_out_paths = tuple(item.path for item in plan.left_out)
    if review_only:
        return BatchResult(
            written=(),
            skipped=skipped_paths,
            batch_digest=plan.batch_digest,
            left_out=left_out_paths,
        )
    if not plan.pending:
        return BatchResult(
            written=(),
            skipped=skipped_paths,
            batch_digest=plan.batch_digest,
            left_out=left_out_paths,
        )

    recap = (
        f"recap: {model.total} ruleset(s), firm {model.firm or '(none)'}, "
        f"{len(model.conflicts)} conflict(s), {len(model.assumptions)} assumption(s), "
        f"{len(model.material_not_modeled)} material not_modeled item(s); "
        f"batch digest {model.digest}"
    )
    for line in _wrap_text_line(recap):
        out.write(line + "\n")

    def ask(prompt: str) -> str:
        if reader is not None:
            return reader(prompt)
        out.write(prompt)
        out.flush()
        readline = getattr(stream, "readline", None)
        if readline is None:  # pragma: no cover - a TTY always has readline
            return input(prompt)
        return str(readline())

    count = len(plan.pending)
    typed_count = ask(f"Type the number of rulesets to confirm ({count}): ")
    if typed_count.strip() != str(count):
        msg = (
            f"the typed count {typed_count.strip()!r} does not equal the batch count {count}: "
            "nothing was verified, no sidecar was written"
        )
        raise ConfigurationError(msg)
    prefix = plan.batch_digest[:12]
    typed_digest = ask(
        f"Type the first 12 hex characters of the batch digest ({prefix}) to confirm: "
    )
    if typed_digest.strip().lower() != prefix:
        msg = (
            f"the typed value does not match {prefix}: nothing was verified, no sidecar was written"
        )
        raise ConfigurationError(msg)

    reloaded: list[PropRuleset] = []
    for entry in plan.pending:
        try:
            fresh = load_ruleset(entry.path)
        except CrucibleError as exc:
            msg = (
                f"ruleset {entry.path} cannot be reloaded before confirmation: {exc}; nothing "
                "was verified, no sidecar was written"
            )
            raise ConfigurationError(msg) from exc
        if fresh.ruleset_sha256 != entry.ruleset.ruleset_sha256:
            msg = (
                f"ruleset {entry.path} changed between review and confirmation "
                f"({entry.ruleset.ruleset_sha256[:12]} -> {fresh.ruleset_sha256[:12]}): nothing "
                "was verified, no sidecar was written"
            )
            raise ConfigurationError(msg)
        reloaded.append(fresh)

    owner = confirmed_by or _owner(stdin)
    note = (
        f"{_BATCH_NOTE_PREFIX} of {count} ruleset(s) in one interactive TTY session; "
        f"batch digest {plan.batch_digest}"
    )
    written: list[Path] = []
    try:
        for entry, fresh in zip(plan.pending, reloaded, strict=True):
            sidecar = write_verification_sidecar(
                entry.path,
                fresh,
                confirmed_by=owner,
                confirmation_note=note,
            )
            written.append(sidecar)
    except Exception as exc:
        remaining = [str(sidecar_path(entry.path)) for entry in plan.pending[len(written) :]]
        written_text = ", ".join(str(path) for path in written) or "none"
        not_written_text = ", ".join(remaining) or "none"
        msg = (
            f"batch confirmation wrote {len(written)} of {count} sidecar(s) before failing: "
            f"written [{written_text}]; not written [{not_written_text}]; error: {exc}. Fix the "
            "failure and rerun the same `crucible prop confirm` selection: already verified "
            "rulesets are skipped"
        )
        raise ConfigurationError(msg) from exc
    return BatchResult(
        written=tuple(written),
        skipped=skipped_paths,
        batch_digest=plan.batch_digest,
        left_out=left_out_paths,
    )


def _owner(stdin: TextIO | None) -> str:
    import getpass
    import os

    del stdin
    try:
        return getpass.getuser()
    except (OSError, KeyError):  # pragma: no cover - a platform without a user name
        return os.environ.get("USER", "owner")


def sidecar_for(path: str | Path) -> Path:
    return sidecar_path(path)


def iter_rules(ruleset: PropRuleset) -> Iterable[object]:
    for phase in ruleset.phases:
        yield from phase.rules
        yield from phase.pass_conditions
        yield from phase.fees

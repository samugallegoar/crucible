"""``crucible prop confirm <file>``: the owner's interactive verification step (ADR-0107 s2).

Verification is a HUMAN step and never an agent's. Like ``crucible vault set-admin`` (ADR-0105),
the command refuses when standard input is not a TTY: a sidecar written from a pipe, a script or
an environment variable could only come from the agent that the protocol is meant to exclude.

The command prints every rule with its evidence, quotation, URL, conflicts and assumptions, then
asks the owner to type the first 12 hexadecimal characters of the content hash. Only then does it
write ``<file>.verification.yaml``. It is never exposed over MCP.

A **batch** (ADR-0118) confirms several rulesets of one firm in one interactive session without
lowering that barrier: the owner reviews every distinct rule/item once (grouped with the rulesets
it applies to), the full values of every rule and the ruleset context, then types the exact
number of rulesets AND the first 12 hex characters of the batch digest. If any file changes
between display and write, nothing is written. ``--review`` prints the same review without a TTY
and writes nothing.
"""

from __future__ import annotations

import fnmatch
import hashlib
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from crucible.core.canonical import canonical_json
from crucible.core.errors import ConfigurationError, CrucibleError
from crucible.prop.list import default_root, ruleset_files
from crucible.prop.rules_schema import AnyRule, Attribution, Conflict, NotModeled, Phase
from crucible.prop.ruleset import (
    PropRuleset,
    attribution_problems,
    load_ruleset,
    sidecar_path,
    write_verification_sidecar,
)

_BATCH_NOTE_PREFIX = "batch confirmation"


def _attribution_line(source: Attribution) -> str:
    url = source.url or f"provided by {source.provided_by}"
    return f"    source: {url}\n    quote:  {source.quote}"


def _attribution_record_lines(source: Attribution, *, indent: str = "    ") -> list[str]:
    """The single-mode source/quote lines plus every other attribution field (no info dropped)."""
    base = [indent + line.strip() for line in _attribution_line(source).splitlines()]
    dump: dict[str, object] = source.model_dump(mode="json")
    rest = {key: value for key, value in dump.items() if key not in ("url", "quote")}
    base.append(f"{indent}attribution: {canonical_json(rest)}")
    return base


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


@dataclass(frozen=True)
class BatchResult:
    """What a batch confirmation (or a ``--review``) did."""

    written: tuple[Path, ...]
    skipped: tuple[Path, ...]
    batch_digest: str

    @property
    def digest(self) -> str:
        """Alias for ``batch_digest``."""
        return self.batch_digest


def batch_digest(rulesets: Iterable[PropRuleset]) -> str:
    """SHA-256 of the canonical sorted list of ``(ruleset_id, version, ruleset_sha256)``."""
    rows = sorted(
        [ruleset.ruleset_id, ruleset.version, ruleset.ruleset_sha256] for ruleset in rulesets
    )
    return hashlib.sha256(canonical_json(rows).encode("utf-8")).hexdigest()


def select_batch_files(
    paths: Iterable[str | Path] | None = None,
    *,
    firm: str | None = None,
    root: str | Path | None = None,
    excludes: Sequence[str] = (),
) -> tuple[Path, ...]:
    """The ruleset files selected by FILE arguments or by ``--firm`` (one firm's batch)."""
    listed = [Path(path) for path in (paths or ())]
    if listed and firm is not None:
        msg = (
            "give either FILE arguments or --firm, not both: a batch holds one firm's rulesets "
            "(ADR-0118)"
        )
        raise ConfigurationError(msg)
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
    return tuple(selected)


def _load_batch(paths: Sequence[Path]) -> BatchPlan:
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
    return BatchPlan(pending=pending_tuple, skipped=skipped_tuple, batch_digest=digest)


def prepare_batch(
    paths: Iterable[str | Path] | None = None,
    *,
    firm: str | None = None,
    root: str | Path | None = None,
    excludes: Sequence[str] = (),
) -> BatchPlan:
    """Select, load and validate the whole batch before anything is printed or written."""
    selected = select_batch_files(paths, firm=firm, root=root, excludes=excludes)
    return _load_batch(selected)


def _rule_item_lines(phase: Phase, group: str, rule: AnyRule) -> tuple[str, list[str]]:
    phase_dump: dict[str, object] = phase.model_dump(
        mode="json", exclude={"rules", "pass_conditions", "fees"}
    )
    rule_dump: dict[str, object] = rule.model_dump(mode="json")
    rule_id = rule_dump["rule_id"]
    kind = rule_dump["kind"]
    evidence = rule_dump["evidence"]
    phase_id = phase_dump["phase_id"]
    lines = [
        f"  {group} {phase_id}.{rule_id}: {kind} [{evidence}]",
        f"    phase: {canonical_json(phase_dump)}",
    ]
    description = rule_dump.get("description")
    if description:
        lines.append(f"    {description}")
    displayed = {"rule_id", "kind", "evidence", "description", "source", "assumption"}
    values = {key: value for key, value in rule_dump.items() if key not in displayed}
    lines.append(f"    values: {canonical_json(values)}")
    lines.extend(_attribution_record_lines(rule.source))
    assumption = rule.assumption
    if assumption is not None:
        lines.append(
            f"    assumption {assumption.name} ({assumption.assumption_kind}): "
            f"{assumption.rationale}"
        )
    key = canonical_json({"group": group, "phase": phase_dump, "rule": rule_dump})
    return key, lines


def _not_modeled_item_lines(entry: NotModeled) -> tuple[str, list[str]]:
    dump: dict[str, object] = entry.model_dump(mode="json")
    displayed = {"rule", "description", "materiality", "source"}
    values = {key: value for key, value in dump.items() if key not in displayed}
    lines = [
        f"  not_modeled {dump['rule']} ({dump['materiality']}): {dump['description']}",
        f"    values: {canonical_json(values)}",
        *_attribution_record_lines(entry.source),
    ]
    return canonical_json({"not_modeled": dump}), lines


def _conflict_item_lines(conflict: Conflict) -> tuple[str, list[str]]:
    dump: dict[str, object] = conflict.model_dump(mode="json")
    lines = [
        f"  conflict {conflict.conflict_id} on {conflict.rule_id}.{conflict.field}: "
        f"selected {conflict.selected_value!r}",
        f"    applicability_checked: {conflict.applicability_checked}",
        *_attribution_record_lines(conflict.selected_source, indent="      "),
    ]
    for index, alternative in enumerate(conflict.alternatives):
        lines.append(f"    alternative {index}: {alternative.value!r}")
        lines.extend(_attribution_record_lines(alternative.source, indent="      "))
    lines.append(f"    rationale: {conflict.rationale}")
    return canonical_json({"conflict": dump}), lines


def _context_lines(ruleset: PropRuleset) -> tuple[str, list[str]]:
    context: dict[str, object] = ruleset.model_dump(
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
    lines = [
        f"ruleset context ({ruleset.firm} / {ruleset.program})",
        f"    fields: {canonical_json(context)}",
    ]
    return canonical_json({"context": context}), lines


def _assumption_count(ruleset: PropRuleset) -> int:
    count = 0
    for phase in ruleset.phases:
        for rule in (*phase.rules, *phase.pass_conditions, *phase.fees):
            count += len(rule.all_assumptions())
    return count


def _applies_label(ids: list[str], total: int) -> str:
    unique = list(dict.fromkeys(ids))
    if total > 1 and len(unique) == total:
        return f"all {total}"
    return ", ".join(unique)


def review_lines(
    rulesets: Iterable[PropRuleset],
    *,
    skipped: Iterable[PropRuleset] = (),
    digest: str | None = None,
) -> list[str]:
    """The batch review (ADR-0118): every distinct item once, with the rulesets it applies to.

    Read-only and pure: the same text is printed by ``--review`` and shown before confirmation.
    It contains every rule / pass condition / fee / not_modeled / conflict item (compared on its
    full content including phase, values, evidence, source and assumption), the full values of
    each item and the ruleset context (instruments, commissions, reset), the per-ruleset summary,
    and the skipped (already verified) rulesets.
    """
    pending = sorted(
        rulesets, key=lambda item: (item.ruleset_id, item.version, item.ruleset_sha256)
    )
    skipped_list = sorted(
        skipped, key=lambda item: (item.ruleset_id, item.version, item.ruleset_sha256)
    )
    total = len(pending)
    batch_digest_value = batch_digest(pending) if digest is None else digest
    id_counts = Counter(ruleset.ruleset_id for ruleset in pending)
    labels = {
        id(ruleset): (
            ruleset.ruleset_id
            if id_counts[ruleset.ruleset_id] == 1
            else f"{ruleset.ruleset_id} v{ruleset.version}"
        )
        for ruleset in pending
    }
    lines = [
        f"batch review: {total} ruleset(s) to confirm",
        f"batch digest: {batch_digest_value}",
    ]
    if skipped_list:
        lines.append(f"skipped (already verified): {len(skipped_list)}")
        for ruleset in skipped_list:
            lines.append(f"  {ruleset.ruleset_id} v{ruleset.version} {ruleset.ruleset_sha256}")
    lines.append("")
    contexts: dict[str, tuple[list[str], list[str]]] = {}
    rule_items: dict[str, tuple[list[str], list[str]]] = {}
    not_modeled_items: dict[str, tuple[list[str], list[str]]] = {}
    conflict_items: dict[str, tuple[list[str], list[str]]] = {}

    def add(
        store: dict[str, tuple[list[str], list[str]]],
        key: str,
        body: list[str],
        label: str,
    ) -> None:
        if key not in store:
            store[key] = (body, [label])
        else:
            body_ids = store[key][1]
            if label not in body_ids:
                body_ids.append(label)

    for ruleset in pending:
        label = labels[id(ruleset)]
        key, body = _context_lines(ruleset)
        add(contexts, key, body, label)
        for phase in ruleset.phases:
            for group, rules in (
                ("rule", phase.rules),
                ("pass condition", phase.pass_conditions),
                ("fee", phase.fees),
            ):
                for rule in rules:
                    key, body = _rule_item_lines(phase, group, rule)
                    add(rule_items, key, body, label)
        for entry in ruleset.not_modeled:
            key, body = _not_modeled_item_lines(entry)
            add(not_modeled_items, key, body, label)
        for conflict in ruleset.conflicts:
            key, body = _conflict_item_lines(conflict)
            add(conflict_items, key, body, label)

    for section, store in (
        ("Ruleset context", contexts),
        ("Rules, pass conditions and fees", rule_items),
        ("Not modeled", not_modeled_items),
        ("Conflicts", conflict_items),
    ):
        if not store:
            continue
        lines.append(f"{section}: {len(store)} distinct item(s)")
        for body, ids in store.values():
            lines.extend(body)
            lines.append(f"    applies to: {_applies_label(ids, total)}")
        lines.append("")
    lines.append(f"Per ruleset ({total}):")
    for ruleset in pending:
        material = sum(1 for entry in ruleset.not_modeled if entry.materiality != "immaterial")
        lines.append(
            f"  {ruleset.ruleset_id} v{ruleset.version} size={ruleset.account_size_usd} "
            f"sha256={ruleset.ruleset_sha256} conflicts={len(ruleset.conflicts)} "
            f"assumptions={_assumption_count(ruleset)} material_not_modeled={material}"
        )
    if total == 0:
        lines.append("  (nothing to confirm: every selected ruleset is already verified)")
    return lines


def batch_review_lines(
    rulesets: Iterable[PropRuleset],
    *,
    skipped: Iterable[PropRuleset] = (),
    digest: str | None = None,
) -> list[str]:
    """Alias of :func:`review_lines` for callers that name the batch explicitly."""
    return review_lines(rulesets, skipped=skipped, digest=digest)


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
    selected = select_batch_files(paths, firm=firm, root=root, excludes=excludes)
    stream = sys.stdin if stdin is None else stdin
    out = sys.stdout if stdout is None else stdout
    if not review_only:
        _require_tty(stream)
    plan = _load_batch(selected)
    lines = review_lines(
        (entry.ruleset for entry in plan.pending),
        skipped=(entry.ruleset for entry in plan.skipped),
        digest=plan.batch_digest,
    )
    for line in lines:
        out.write(line + "\n")
    skipped_paths = tuple(entry.path for entry in plan.skipped)
    if review_only:
        return BatchResult(written=(), skipped=skipped_paths, batch_digest=plan.batch_digest)
    if not plan.pending:
        return BatchResult(written=(), skipped=skipped_paths, batch_digest=plan.batch_digest)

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
        written=tuple(written), skipped=skipped_paths, batch_digest=plan.batch_digest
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

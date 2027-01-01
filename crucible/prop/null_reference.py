"""The null reference of a prop evaluation (C7e, ADR-0114).

A pass probability means little on its own: a zero-edge strategy also passes a prop evaluation
sometimes, and how often is a property of the FIRM's rules, costs and the window, not of the
strategy (ADR-0111). The null reference is that number, measured once and reused:

- a risk grid (default ``{0.0025, 0.005, 0.01}``) crossed with N seeds (default 20);
- every cell is one full evaluation of the null probe on the SAME ruleset, window, horizon,
  execution mode, cost assumption, participant profile and data;
- ``null_bar`` is the MAXIMUM pass probability over every cell: the best result a coin flip
  reached at any risk size. A strategy has to beat the luckiest zero-edge configuration, which is
  deliberately conservative -- there is no risk matching and no quantile.

The artifact is the evidence of that measurement, not a result about a strategy. It records every
match key of the evaluation it may be compared with (ruleset id and hash, the window, H, the mode,
the cost assumption, the participant profile and the data fingerprint). ``check_match`` refuses
any other evaluation, so a verdict is never computed against the wrong firm or window.

Matching the window is EXACT: the reference's window and the evaluation's must be the same start
and end. A wider window is not a more conservative bar, because a sub-window's own maximum pass
probability cannot be assumed to be below a full-window maximum (measuring more starts whose
attempts the evaluation does not run can lower the maximum). When the simulator cannot know the
bound, the conservative rule is the narrower claim -- the same window, AGENTS.md section 1.4.
``check_match`` refuses any other window with both dates named.

This module is pure: it defines the document, its match check and its (deterministic) file I/O. The
cells are RUN by ``crucible.experiments.futures_prop.run_prop_null_reference``.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from crucible.core.errors import ConfigurationError

__all__ = [
    "KIND",
    "NULL_REFERENCE_FILE",
    "SCHEMA_VERSION",
    "NullReference",
    "NullReferenceCell",
    "NullReferenceKeys",
    "NullReferenceRuleset",
    "NullReferenceWindow",
    "bracket_ticks",
    "check_match",
    "load_null_reference",
    "null_bar_of",
    "null_reference_schema",
    "usd_amount",
    "write_null_reference",
]

KIND: Literal["prop_null_reference"] = "prop_null_reference"
SCHEMA_VERSION: int = 2
"""Version of the null-reference file: its keys, its cells and its bar.

Version 2 (ADR-0117) is the reference measured with the one-entry-per-session null probe; a
version 1 file was measured by the probe that re-entered in the evening session and is refused
by ``load_null_reference``."""

NULL_REFERENCE_FILE = "prop_null_reference.json"
"""The default file name ``crucible futures prop-null`` writes (``--out`` overrides it)."""


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class NullReferenceWindow(_Strict):
    """The window the cells were run on (a Globex trade-date window)."""

    start: str
    end: str


class NullReferenceRuleset(_Strict):
    """The ruleset the cells measured, by identity and content hash."""

    ruleset_id: str
    version: int
    sha256: str


class NullReferenceCell(_Strict):
    """One (risk, seed) cell: the null probe's pass probability under that risk size."""

    risk_fraction: str
    seed: int
    pass_probability: float | None
    starts: int
    complete_starts: int


class NullReferenceKeys(_Strict):
    """Every input two null-reference-compatible evaluations must share.

    ``cost_assumption_sha256`` and ``participant_profile_sha256`` are ``None`` when the evaluation
    used none, and a reference built with a file therefore refuses one built without it.
    """

    ruleset_id: str
    ruleset_sha256: str
    window_start: str
    window_end: str
    horizon_trading_days: int
    execution_mode: str
    payout_policy: str
    cost_assumption_sha256: str | None
    participant_profile_sha256: str | None
    data_fingerprint: str


class NullReference(_Strict):
    """``prop_null_reference.json``: the measured bar, its cells and its match keys."""

    kind: Literal["prop_null_reference"]
    schema_version: Literal[2]
    ruleset: NullReferenceRuleset
    window: NullReferenceWindow
    horizon_trading_days: int
    execution_mode: str
    payout_policy: str
    cost_assumption_sha256: str | None
    participant_profile_sha256: str | None
    data_fingerprint: str
    risks: list[str]
    seeds: list[int]
    cells: list[NullReferenceCell]
    null_bar: float
    """The maximum pass probability over every cell: the bar a strategy must beat."""
    null_bar_cell: dict[str, str | int]
    """The ``{risk_fraction, seed}`` of the cell that reached the bar."""
    source_note: str

    def keys(self) -> NullReferenceKeys:
        """The match keys, in the shape an evaluation compares."""
        return NullReferenceKeys(
            ruleset_id=self.ruleset.ruleset_id,
            ruleset_sha256=self.ruleset.sha256,
            window_start=self.window.start,
            window_end=self.window.end,
            horizon_trading_days=self.horizon_trading_days,
            execution_mode=self.execution_mode,
            payout_policy=self.payout_policy,
            cost_assumption_sha256=self.cost_assumption_sha256,
            participant_profile_sha256=self.participant_profile_sha256,
            data_fingerprint=self.data_fingerprint,
        )


def null_bar_of(cells: list[NullReferenceCell]) -> tuple[float, NullReferenceCell]:
    """The maximum pass probability over the cells and the cell that reached it.

    Ties go to the first cell in list order (risk grid order, then seed), so the artifact is
    deterministic. A cell whose pass probability is not a number (no complete start) cannot be the
    bar; when no cell has one, the reference is refused: a bar nobody measured is not a bar.
    """
    measured = [cell for cell in cells if cell.pass_probability is not None]
    if not measured:
        msg = (
            "no null-probe cell produced a pass probability (every cell had no complete start): "
            "there is no null bar to compare a strategy with. Widen the window, lower H, or use "
            "a ruleset whose phase can complete inside the data"
        )
        raise ConfigurationError(msg)
    best = measured[0]
    for cell in measured[1:]:
        assert cell.pass_probability is not None  # measured
        assert best.pass_probability is not None
        if cell.pass_probability > best.pass_probability:
            best = cell
    assert best.pass_probability is not None
    return best.pass_probability, best


def _date(text: str, what: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text)
    except ValueError as exc:
        msg = f"the null reference's {what} {text!r} is not an ISO date: {exc}"
        raise ConfigurationError(msg) from exc


def check_match(reference: NullReference, keys: NullReferenceKeys) -> None:
    """Refuse a null reference that was not measured for this evaluation (ADR-0114).

    Every key must be identical, INCLUDING the window: the reference's start and end must equal
    the evaluation's exactly. A wider window is refused, because a sub-window's own maximum pass
    probability cannot be assumed to be below a full-window maximum: the bar over more starts is
    not a conservative bound for fewer. Both windows are named in the refusal.
    """
    expected = reference.keys()
    labels = {
        "ruleset_id": "the ruleset id",
        "ruleset_sha256": "the ruleset's content hash",
        "horizon_trading_days": "the horizon H",
        "execution_mode": "the execution mode",
        "payout_policy": "the payout policy",
        "cost_assumption_sha256": "the cost-assumption hash",
        "participant_profile_sha256": "the participant-profile hash",
        "data_fingerprint": "the data fingerprint",
    }
    for name, label in labels.items():
        got, want = getattr(keys, name), getattr(expected, name)
        if got != want:
            msg = (
                f"the null reference was measured with {label} {want!r}, but this evaluation has "
                f"{got!r}: a pass probability can only be compared with a zero-edge result from "
                "the same ruleset, horizon, mode, costs, profile and data. Rebuild the reference "
                "with `crucible futures prop-null` for this evaluation's inputs"
            )
            raise ConfigurationError(msg)
    ref_start = _date(reference.window.start, "window start")
    ref_end = _date(reference.window.end, "window end")
    start = _date(keys.window_start, "window start")
    end = _date(keys.window_end, "window end")
    if start != ref_start or end != ref_end:
        msg = (
            f"the null reference was measured on {ref_start}..{ref_end}, but this evaluation runs "
            f"on {start}..{end}: a pass probability measured over a different window is not a "
            "bound for this one (a sub-window's maximum is not guaranteed to be below a wider "
            "window's). Rebuild the reference with `crucible futures prop-null` on exactly this "
            "window"
        )
        raise ConfigurationError(msg)


def _check_consistency(reference: NullReference) -> None:
    """Refuse a reference whose stored bar, bar cell, grid or window contradicts its cells.

    The document is its own evidence: ``null_bar`` must be the maximum over its cells, the recorded
    ``null_bar_cell`` must be a cell that reaches that bar, ``risks``/``seeds`` must name exactly
    the distinct values of the cells (in first-seen order, as the builder writes them), and the
    window must be two ISO dates with start <= end. Every refusal names the values and the rebuild
    command.
    """
    bar, best = null_bar_of(reference.cells)
    if reference.null_bar != bar:
        msg = (
            f"null_bar {reference.null_bar!r} is not the maximum pass probability over its cells "
            f"({bar!r} at risk_fraction {best.risk_fraction!r}, seed {best.seed}); a lower stored "
            "bar would make the verdict easier to beat. Rebuild the reference with "
            "`crucible futures prop-null`"
        )
        raise ConfigurationError(msg)
    cell_ref = reference.null_bar_cell
    risk = cell_ref.get("risk_fraction")
    seed = cell_ref.get("seed")
    if not isinstance(risk, str) or isinstance(seed, bool) or not isinstance(seed, int):
        msg = (
            f"null_bar_cell {cell_ref!r} must name a cell as "
            "{'risk_fraction': <string>, 'seed': <integer>}. Rebuild the reference with "
            "`crucible futures prop-null`"
        )
        raise ConfigurationError(msg)
    cell = next(
        (item for item in reference.cells if item.risk_fraction == risk and item.seed == seed),
        None,
    )
    if cell is None:
        msg = (
            f"null_bar_cell risk_fraction={risk!r}, seed={seed} names no cell of this reference; "
            "the cell that reached the bar must be one of its cells. Rebuild the reference with "
            "`crucible futures prop-null`"
        )
        raise ConfigurationError(msg)
    if cell.pass_probability is None or cell.pass_probability != reference.null_bar:
        msg = (
            f"null_bar_cell risk_fraction={risk!r}, seed={seed} has pass_probability "
            f"{cell.pass_probability!r}, which does not reach null_bar {reference.null_bar!r}: "
            "the recorded cell must be a cell that attained the bar. Rebuild the reference with "
            "`crucible futures prop-null`"
        )
        raise ConfigurationError(msg)
    cell_risks = list(dict.fromkeys(item.risk_fraction for item in reference.cells))
    if reference.risks != cell_risks:
        msg = (
            f"risks {reference.risks!r} do not match the cells' risk fractions {cell_risks!r}: "
            "the declared risk grid must name exactly the cells' distinct values in first-seen "
            "order. Rebuild the reference with `crucible futures prop-null`"
        )
        raise ConfigurationError(msg)
    cell_seeds = list(dict.fromkeys(item.seed for item in reference.cells))
    if reference.seeds != cell_seeds:
        msg = (
            f"seeds {reference.seeds!r} do not match the cells' seeds {cell_seeds!r}: the "
            "declared seed grid must name exactly the cells' distinct values in first-seen order. "
            "Rebuild the reference with `crucible futures prop-null`"
        )
        raise ConfigurationError(msg)
    start = _date(reference.window.start, "window start")
    end = _date(reference.window.end, "window end")
    if end < start:
        msg = (
            f"the null reference's window end {end} is before its window start {start}: the "
            "window must be a non-empty inclusive range. Rebuild the reference with "
            "`crucible futures prop-null`"
        )
        raise ConfigurationError(msg)


def write_null_reference(path: Path, reference: NullReference) -> None:
    """Write the reference as canonical JSON (sorted keys, two-space indent, LF)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = reference.model_dump(mode="json")
    path.write_text(
        json.dumps(payload, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def load_null_reference(path: Path) -> NullReference:
    """Read and validate a reference file; anything else is refused by name."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"cannot read the null reference {path}: {exc}"
        raise ConfigurationError(msg) from exc
    if isinstance(raw, dict) and raw.get("schema_version") != SCHEMA_VERSION:
        found = raw.get("schema_version")
        msg = (
            f"{path} is a null reference with schema_version {found!r}, but this build reads "
            f"schema_version {SCHEMA_VERSION} (ADR-0117): version 1 was measured with the null "
            "probe that re-entered in the evening session, so every cell and the null bar are "
            "invalid. Rebuild the reference with `crucible futures prop-null` on the same config, "
            "ruleset, window, horizon, mode and costs"
        )
        raise ConfigurationError(msg)
    try:
        reference = NullReference.model_validate(raw)
    except ValidationError as exc:
        msg = (
            f"{path} is not a null reference (`crucible futures prop-null` writes one; rebuild "
            f"it with that command): {exc}"
        )
        raise ConfigurationError(msg) from exc
    try:
        _check_consistency(reference)
    except ConfigurationError as exc:
        msg = f"{path} is an inconsistent null reference: {exc}"
        raise ConfigurationError(msg) from exc
    return reference


def null_reference_schema() -> dict[str, object]:
    """The JSON Schema of the null reference (``crucible schema --kind prop-null-reference``)."""
    return NullReference.model_json_schema()


def usd_amount(value: object, what: str) -> Decimal:
    """An exact USD decimal from the string a human wrote (a float goes through its ``repr``)."""
    if isinstance(value, bool):
        msg = f"{what}={value!r} is a bool; give a non-negative USD amount as a string"
        raise ConfigurationError(msg)
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        msg = f"{what}={value!r} is not a decimal amount: {exc}"
        raise ConfigurationError(msg) from exc
    if not amount.is_finite():
        msg = f"{what}={value!r} is not a finite amount"
        raise ConfigurationError(msg)
    return amount


def bracket_ticks(
    *,
    risk_fraction: object,
    account_size_usd: object,
    tick_value_usd: object,
) -> int:
    """The 1R bracket in whole ticks: ``round(risk_fraction * account_size_usd / tick_value)``.

    One definition for the null probe's risk cell (ADR-0111) and ``crucible futures prop-null``:
    the example's ``null_probe_config`` imports it from here, so the cell a CLI builds and the cell
    the shipped YAML documents cannot drift apart.

    Half a tick rounds UP (``ROUND_HALF_UP``), the direction that risks the extra half tick rather
    than hiding it. A result below one tick is refused by name: a bracket narrower than the tick
    grid is not a trade the probe can express, and silently trading one tick would misstate R.

    Units: ``risk_fraction`` is a fraction of the account (0.005 is half a percent),
    ``account_size_usd`` and ``tick_value_usd`` are USD. Exactness: Decimal throughout (a float is
    read through its ``repr``), so 50,000 x 0.5 % / 12.50 is 20 ticks, never 19.999999.
    """
    fraction = usd_amount(risk_fraction, "risk_fraction")
    account = usd_amount(account_size_usd, "account_size_usd")
    tick_value = usd_amount(tick_value_usd, "tick_value_usd")
    if fraction <= 0 or account <= 0 or tick_value <= 0:
        msg = (
            f"risk_fraction={risk_fraction!r}, account_size_usd={account_size_usd!r} and "
            f"tick_value_usd={tick_value_usd!r} must all be > 0: a zero or negative risk is not a "
            "bracket (a zero risk would trade a one-tick stop the probe never intended)"
        )
        raise ConfigurationError(msg)
    ticks = (fraction * account / tick_value).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    if ticks < 1:
        msg = (
            f"risk_fraction={risk_fraction!r} x account_size_usd={account_size_usd!r} = "
            f"{fraction * account} USD is less than one tick ({tick_value} USD): the 1R bracket "
            "would be 0 ticks. Raise the risk fraction, the account size, or trade a root whose "
            "tick is smaller (MES is 1.25 USD per tick)"
        )
        raise ConfigurationError(msg)
    return int(ticks)

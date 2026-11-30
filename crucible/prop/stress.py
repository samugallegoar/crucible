"""Stress a prop pass probability against costs, slippage, execution delay and parameters (C7c).

A prop evaluation reports ONE conditional pass probability for ONE configuration: one cost level,
one execution assumption and one parameter set (ADR-0107 section 5). A number that collapses when
any of those moves is an artefact of the configuration, and nothing in C7b shows it. This module
adds the robustness axis (ADR-0110): a grid of stress CELLS around the baseline evaluation, each
cell replaying the SAME start dates through ``simulate_attempt`` with one assumption made worse,
and a per-cell report of what changed.

The grid is data (``examples/futures/prop_stress_grid.yaml``), never a hardcoded table. Every axis
is one-at-a-time around the baseline, plus the joint worst corner; the defaults are the note's:

- **cost multiplier** on the per-side cost the attempt actually pays (the ruleset's commission and
  the components charged on top of it), ``{1.0, 1.25, 1.5, 2.0}``. Fixed fees (evaluation,
  activation, monthly, reset) are NOT multiplied: they are a separate axis, off by default.
- **adverse slippage**, extra whole ticks per side on every market fill, ``{0, 1, 2}``.
- **execution delay**, bars a decided target waits before it may fill, ``{0, 1}``.
- **fixed-fee multiplier**, ``{1.0}`` (the axis exists, off by default).
- **parameter neighbourhood**, off by default: each numeric strategy parameter moved by
  ``{-10%, 0, +10%}``, one at a time. A parameter cell re-prepares the signal, so it is a different
  candidate and it is recorded as a C6 trial (``futures_prop`` does the recording; this module only
  names the cells).

**What is NOT here, on purpose.** There is no threshold and no verdict: the derived values are
descriptive (the change from the baseline, the per-axis change, the worst corner, the per-attempt
flip counts) and judging them belongs to C7e. A stress cell inherits the baseline's labels; a cell
whose cost rests on an upper-bound assumption file stays ``cost_bound: upper``, because multiplying
a ceiling is still a ceiling.

**Determinism.** Every cell reuses the SAME start dates (the baseline's) and the SAME bootstrap
seed, so a difference between cells comes from the stress and not from a different sample: the
common-random-numbers rule of ADR-0110. Cells run in the grid's declared order.

**Monotonicity (invariant I15).** For a ruleset whose pass and fail depend only on equity-threshold
rules, raising the cost multiplier or the adverse slippage on the SAME path can never turn an
attempt-level ``fail`` into a ``pass``. A violation raises ``InvariantViolation``. A ruleset that
also declares a share-shaped or cap-shaped condition (a consistency share, a payout cap, a scaling
plan, an activity requirement) is NOT checked: those rules can make the identity false on purpose,
so they are listed in the artifact as ``excluded_rules`` and the check stays silent about them
rather than being weakened.

Timing: a pure function of its arguments. Money is USD ``Decimal``; dates are Globex trade dates.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, Protocol

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from crucible.core.errors import ConfigurationError
from crucible.core.invariants import CostStressMonotonicity, StressOutcomePair
from crucible.prop import _yaml

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from numpy.typing import NDArray

__all__ = [
    "AXES",
    "BASELINE_CELL_ID",
    "NON_MONOTONE_RULE_KINDS",
    "CellObservation",
    "CellRunner",
    "CellTally",
    "ParameterNeighbourhood",
    "StressCell",
    "StressGrid",
    "WorstCell",
    "check_monotonicity",
    "excluded_rule_ids",
    "grid_cells",
    "grid_sha256",
    "load_stress_grid",
    "tally",
]

SCHEMA_VERSION: Final = 1
"""Version of the stress grid file and of the report it produces."""

KIND: Final = "prop_stress_grid"

BASELINE_CELL_ID: Final = "baseline"

AXES: Final = ("cost", "slippage", "delay", "fixed_fee", "worst_corner", "parameter")
"""The cell kinds, in report order (``worst_corner`` and ``parameter`` are not axes of their own:
they are cells built from the axes, and the neighbourhood)."""

NON_MONOTONE_RULE_KINDS: Final = (
    "consistency",
    "payout",
    "daily_profit_cap",
    "scaling_plan",
    "inactivity",
    "activity_requirement",
)
"""Rule kinds that can make a cost increase turn a fail into a pass on purpose (ADR-0110).

A consistency share looks BETTER when the denominator shrinks faster than the numerator; a payout
cap is a ceiling the attempt may reach only at a lower balance; a scaling plan trades fewer
contracts at a lower balance; an activity requirement counts days that a different P&L qualifies
differently. A ruleset declaring one of these is excluded from the monotonicity check and its rule
ids are reported, so the check never claims a rule it cannot defend. A STATIC ``max_contracts`` cap
is monotone and is therefore NOT in this list.
"""


# ---------------------------------------------------------------------------------------------
# a. the grid file


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ParameterNeighbourhood(_Strict):
    """Move each numeric strategy parameter by a relative delta, one at a time (off by default)."""

    enabled: bool = Field(
        default=False,
        description="Off by default: a moved parameter is a different candidate, so every cell "
        "counts as a trial (C6/ADR-0103) and a reader must ask for it",
    )
    deltas: list[str] = Field(
        default_factory=lambda: ["-0.10", "0", "0.10"],
        description="Relative moves applied to each numeric strategy parameter, one at a time. "
        "'0' is the baseline value and produces no parameter cell",
    )

    @model_validator(mode="after")
    def _deltas_are_moves(self) -> ParameterNeighbourhood:
        if not self.deltas:
            msg = (
                "parameter_neighbourhood.deltas is empty: list the moves to apply, "
                "e.g. -0.10,0,0.10"
            )
            raise ConfigurationError(msg)
        parsed = [_delta(value) for value in self.deltas]
        if Decimal(0) not in parsed:
            msg = (
                f"parameter_neighbourhood.deltas = {self.deltas} has no 0: the baseline value is "
                "the point of comparison, not a second cell"
            )
            raise ConfigurationError(msg)
        if any(value <= Decimal(-1) for value in parsed):
            msg = (
                f"parameter_neighbourhood.deltas = {self.deltas} includes a move of -100% "
                "or worse, which makes the parameter zero or negative: use a smaller move"
            )
            raise ConfigurationError(msg)
        return self

    @property
    def moves(self) -> tuple[Decimal, ...]:
        return tuple(_delta(value) for value in self.deltas)


class StressGrid(_Strict):
    """One stress grid: the values each axis takes, and the cells they imply (ADR-0110).

    Every axis must contain its baseline value (cost ``1``, slippage ``0``, delay ``0``, fixed fee
    ``1``): a grid without a baseline has nothing to compare against, and the baseline cell is the
    evaluation the numbers are derived from.
    """

    kind: Literal["prop_stress_grid"] = KIND
    schema_version: Literal[1] = SCHEMA_VERSION
    name: str = Field(
        min_length=1, description="A human name for the grid, recorded in the artifact"
    )
    cost_multipliers: list[str] = Field(
        default_factory=lambda: ["1", "1.25", "1.5", "2"],
        description="Multipliers on the per-side cost actually charged (sourced components plus "
        "the components an upper bound fills). Fixed fees are not multiplied: see "
        "fixed_fee_multipliers",
    )
    slippage_ticks: list[int] = Field(
        default_factory=lambda: [0, 1, 2],
        description="Adverse ticks per side added to every market fill (entries and exits, "
        "stops and liquidations), clipped to the bar's [low, high]",
    )
    execution_delay_bars: list[int] = Field(
        default_factory=lambda: [0, 1],
        description="Bars a decided target waits before it may fill, at the later bar's open",
    )
    fixed_fee_multipliers: list[str] = Field(
        default_factory=lambda: ["1"],
        description="Multipliers on the attempt's fixed fees (evaluation, activation, monthly, "
        "reset). Off by default: a published subscription is not a sourced market cost",
    )
    parameter_neighbourhood: ParameterNeighbourhood = Field(default_factory=ParameterNeighbourhood)
    joint_worst_corner: bool = Field(
        default=True,
        description="Add the cell that combines the worst cost, slippage and delay (the joint "
        "corner), beside the one-at-a-time cells",
    )

    @model_validator(mode="after")
    def _axes_are_usable(self) -> StressGrid:
        costs = _decimals(self.cost_multipliers, "cost_multipliers")
        fees = _decimals(self.fixed_fee_multipliers, "fixed_fee_multipliers")
        for name, values in (("cost_multipliers", costs), ("fixed_fee_multipliers", fees)):
            if any(value <= 0 for value in values):
                msg = f"{name} must be > 0: a zero would make the account free, got {values}"
                raise ConfigurationError(msg)
            if Decimal(1) not in values:
                msg = (
                    f"{name} = {values} does not contain 1: the grid needs its baseline value so "
                    "the comparison has a point"
                )
                raise ConfigurationError(msg)
            if len(set(values)) != len(values):
                msg = f"{name} = {values} repeats a value: one cell per value"
                raise ConfigurationError(msg)
        if not self.slippage_ticks:
            msg = "slippage_ticks is empty: list at least the baseline 0"
            raise ConfigurationError(msg)
        if 0 not in self.slippage_ticks or len(set(self.slippage_ticks)) != len(
            self.slippage_ticks
        ):
            msg = (
                f"slippage_ticks = {self.slippage_ticks} must contain 0 (the baseline) exactly once"
            )
            raise ConfigurationError(msg)
        if any(type(value) is not int or value < 0 for value in self.slippage_ticks):
            msg = f"slippage_ticks must be whole ticks >= 0, got {self.slippage_ticks}"
            raise ConfigurationError(msg)
        if not self.execution_delay_bars:
            msg = "execution_delay_bars is empty: list at least the baseline 0"
            raise ConfigurationError(msg)
        if 0 not in self.execution_delay_bars or len(set(self.execution_delay_bars)) != len(
            self.execution_delay_bars
        ):
            msg = (
                f"execution_delay_bars = {self.execution_delay_bars} must contain 0 (the baseline) "
                "exactly once"
            )
            raise ConfigurationError(msg)
        if any(type(value) is not int or value < 0 for value in self.execution_delay_bars):
            msg = f"execution_delay_bars must be whole bars >= 0, got {self.execution_delay_bars}"
            raise ConfigurationError(msg)
        return self

    @property
    def costs(self) -> tuple[Decimal, ...]:
        return _decimals(self.cost_multipliers, "cost_multipliers")

    @property
    def fixed_fees(self) -> tuple[Decimal, ...]:
        return _decimals(self.fixed_fee_multipliers, "fixed_fee_multipliers")

    def as_document(self) -> dict[str, object]:
        """The grid as the artifact records it (its inputs, verbatim and in a fixed order)."""
        return {
            "kind": self.kind,
            "schema_version": self.schema_version,
            "name": self.name,
            "cost_multipliers": [str(value) for value in self.costs],
            "slippage_ticks": list(self.slippage_ticks),
            "execution_delay_bars": list(self.execution_delay_bars),
            "fixed_fee_multipliers": [str(value) for value in self.fixed_fees],
            "parameter_neighbourhood": {
                "enabled": self.parameter_neighbourhood.enabled,
                "deltas": [str(value) for value in self.parameter_neighbourhood.moves],
            },
            "joint_worst_corner": self.joint_worst_corner,
        }


def _decimals(values: Iterable[object], what: str) -> tuple[Decimal, ...]:
    """A list of YAML/JSON numbers as exact ``Decimal`` values (``1`` and ``1.0`` both read)."""
    out: list[Decimal] = []
    for value in values:
        try:
            out.append(Decimal(str(value)))
        except InvalidOperation:
            msg = f"{what} holds {value!r}, which is not a number"
            raise ConfigurationError(msg) from None
    return tuple(out)


def _delta(value: str | int | float) -> Decimal:
    return _decimals([value], "parameter_neighbourhood.deltas")[0]


def load_stress_grid(path: Path) -> StressGrid:
    """Read one stress-grid YAML file, refusing anything the axes cannot mean.

    The file is read as data (``crucible.prop._yaml``), validated by the model and returned; a
    schema version this code does not know is refused by name rather than ignored.
    """
    try:
        document = _yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        msg = f"stress grid {path} could not be read: {exc}"
        raise ConfigurationError(msg) from exc
    if not isinstance(document, dict):
        msg = (
            f"stress grid {path} must be a YAML mapping with kind: prop_stress_grid and its axis "
            f"values, got {type(document).__name__}"
        )
        raise ConfigurationError(msg)
    version = document.get("schema_version", SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        msg = (
            f"stress grid {path} declares schema_version {version!r}; this engine reads version "
            f"{SCHEMA_VERSION}. Rewrite the grid, or upgrade Crucible"
        )
        raise ConfigurationError(msg)
    try:
        return StressGrid.model_validate(document)
    except ValidationError as exc:
        msg = f"stress grid {path} is not a valid grid: {exc}"
        raise ConfigurationError(msg) from exc


def grid_sha256(grid: StressGrid) -> str:
    """The grid's content hash: the same axes always name the same stress run (ADR-0110)."""
    basis = json.dumps(grid.as_document(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------------------------
# b. the cells


@dataclass(frozen=True, slots=True)
class StressCell:
    """One point of the grid, as the attempt simulation receives it.

    ``axis`` is the cell's kind (``baseline | cost | slippage | delay | fixed_fee | worst_corner |
    parameter``). ``parameter``/``parameter_delta``/``parameter_value`` are set only for a parameter
    cell. ``costs_at_least_baseline`` is what the monotonicity check needs: a cell whose per-side
    cost and adverse slippage are both at or above the baseline's (and that does not move a
    parameter, which changes the path itself) can never turn a failure into a pass.
    """

    cell_id: str
    axis: str
    cost_multiplier: Decimal
    slippage_ticks: int
    execution_delay_bars: int
    fixed_fee_multiplier: Decimal
    parameter: str | None = None
    parameter_delta: Decimal | None = None
    parameter_value: float | None = None
    is_baseline: bool = False

    @property
    def costs_at_least_baseline(self) -> bool:
        """Whether the cell costs strictly more on the same path (the I15 precondition)."""
        if self.parameter is not None:
            return False
        return (
            self.cost_multiplier >= 1
            and self.slippage_ticks >= 0
            and self.execution_delay_bars == 0
            and self.fixed_fee_multiplier == 1
            and (self.cost_multiplier > 1 or self.slippage_ticks > 0)
        )

    def as_document(self) -> dict[str, object]:
        """The cell as the artifact records it (a string for every exact decimal)."""
        return {
            "cell_id": self.cell_id,
            "axis": self.axis,
            "cost_multiplier": str(self.cost_multiplier),
            "slippage_ticks": self.slippage_ticks,
            "execution_delay_bars": self.execution_delay_bars,
            "fixed_fee_multiplier": str(self.fixed_fee_multiplier),
            "parameter": self.parameter,
            "parameter_delta": None if self.parameter_delta is None else str(self.parameter_delta),
            "parameter_value": self.parameter_value,
            "is_baseline": self.is_baseline,
        }


def _percent(delta: Decimal) -> str:
    """``-0.10`` as ``m10pct`` and ``0.05`` as ``5pct``, so a cell id stays readable."""
    text = f"{(delta * 100).normalize():f}".replace("-", "m").replace(".", "p")
    return f"{text}pct"


def grid_cells(grid: StressGrid, parameter_names: Sequence[str] = ()) -> tuple[StressCell, ...]:
    """Every cell the grid implies, in the declared order, with the baseline first.

    Order: baseline, the cost axis, the slippage axis, the delay axis, the fixed-fee axis, the
    joint worst corner, then one cell per (parameter, non-zero delta) in name order. Every cell is
    one-at-a-time around the baseline except the joint corner, which combines the worst cost, the
    worst slippage and the worst delay -- the three the note asks to cross.
    """
    cells: list[StressCell] = [
        StressCell(
            cell_id=BASELINE_CELL_ID,
            axis="baseline",
            cost_multiplier=Decimal(1),
            slippage_ticks=0,
            execution_delay_bars=0,
            fixed_fee_multiplier=Decimal(1),
            is_baseline=True,
        )
    ]
    for value in grid.costs:
        if value == 1:
            continue
        cells.append(
            StressCell(
                cell_id=f"cost={value.normalize():f}",
                axis="cost",
                cost_multiplier=value,
                slippage_ticks=0,
                execution_delay_bars=0,
                fixed_fee_multiplier=Decimal(1),
            )
        )
    for ticks in grid.slippage_ticks:
        if ticks == 0:
            continue
        cells.append(
            StressCell(
                cell_id=f"slippage={ticks}",
                axis="slippage",
                cost_multiplier=Decimal(1),
                slippage_ticks=ticks,
                execution_delay_bars=0,
                fixed_fee_multiplier=Decimal(1),
            )
        )
    for bars in grid.execution_delay_bars:
        if bars == 0:
            continue
        cells.append(
            StressCell(
                cell_id=f"delay={bars}",
                axis="delay",
                cost_multiplier=Decimal(1),
                slippage_ticks=0,
                execution_delay_bars=bars,
                fixed_fee_multiplier=Decimal(1),
            )
        )
    for value in grid.fixed_fees:
        if value == 1:
            continue
        cells.append(
            StressCell(
                cell_id=f"fixed_fee={value.normalize():f}",
                axis="fixed_fee",
                cost_multiplier=Decimal(1),
                slippage_ticks=0,
                execution_delay_bars=0,
                fixed_fee_multiplier=value,
            )
        )
    worst = (
        max(grid.costs),
        max(grid.slippage_ticks),
        max(grid.execution_delay_bars),
    )
    if grid.joint_worst_corner and worst != (Decimal(1), 0, 0):
        cells.append(
            StressCell(
                cell_id=f"worst_corner:cost={worst[0].normalize():f},slippage={worst[1]},"
                f"delay={worst[2]}",
                axis="worst_corner",
                cost_multiplier=worst[0],
                slippage_ticks=worst[1],
                execution_delay_bars=worst[2],
                fixed_fee_multiplier=Decimal(1),
            )
        )
    neighbourhood = grid.parameter_neighbourhood
    if neighbourhood.enabled:
        for name in sorted(parameter_names):
            for delta in neighbourhood.moves:
                if delta == 0:
                    continue
                cells.append(
                    StressCell(
                        cell_id=f"parameter:{name}:{_percent(delta)}",
                        axis="parameter",
                        cost_multiplier=Decimal(1),
                        slippage_ticks=0,
                        execution_delay_bars=0,
                        fixed_fee_multiplier=Decimal(1),
                        parameter=name,
                        parameter_delta=delta,
                    )
                )
    return tuple(cells)


# ---------------------------------------------------------------------------------------------
# c. one cell's observation and tally


@dataclass(frozen=True, slots=True)
class CellObservation:
    """One attempt under one cell: the evaluation class and the numbers the table reports.

    ``outcome`` is the class of ADR-0107 section 4 (``pass | fail | timeout | horizon |
    censored``); ``complete`` says whether the start's horizon fits in the data; ``breached_rule``
    is the first hard breach (the dominant-failure-rule column); ``net_cash_usd`` is the attempt's
    payouts minus fees. ``slippage_clipped_fills`` is how many market fills had the cell's adverse
    slippage clipped to the bar's extreme (0 outside a slippage cell).
    """

    start: dt.date
    outcome: str
    complete: bool
    breached_rule: str | None
    net_cash_usd: Decimal
    slippage_clipped_fills: int = 0


class CellRunner(Protocol):
    """Runs one cell over every start date and returns one observation per start, in date order.

    The experiment layer supplies it (``crucible.experiments.futures_prop._CellRunner``): this
    module defines the cells and reads their results, never the run that produces them. A runner
    holds the baseline evaluation's prepared run and replays ITS start dates, so a cell can never
    silently choose a different sample.
    """

    def __call__(self, cell: StressCell) -> tuple[CellObservation, ...]: ...


@dataclass(frozen=True, slots=True)
class CellTally:
    """One cell's counts, pass rate, cash, flips and bootstrap inputs (before the intervals).

    ``complete_indicator`` and ``cash_values`` are the two series the caller bootstraps, in start
    order, over the COMPLETE starts only: exactly the series the baseline evaluation bootstraps, so
    the same seed makes every cell's interval comparable (common random numbers, ADR-0110).
    """

    cell: StressCell
    counts: dict[str, int]
    starts: int
    complete_starts: int
    passes: int
    passes_complete: int
    censored: int
    pass_probability: float | None
    complete_indicator: NDArray[np.float64]
    cash_values: NDArray[np.float64]
    mean_net_cash_usd: Decimal | None
    dominant_failure_rule: str | None
    flips_to_fail: int
    flips_to_pass: int
    slippage_clipped_fills: int


def tally(
    cell: StressCell,
    observations: Mapping[dt.date, CellObservation],
    *,
    baseline: Mapping[dt.date, CellObservation] | None = None,
    outcomes: Sequence[str] = ("pass", "fail", "timeout", "horizon", "censored"),
) -> CellTally:
    """Aggregate one cell's observations, with its flips against ``baseline`` (ADR-0110).

    The counts are the five classes of ADR-0107 section 4; ``pass_probability`` is passes over the
    COMPLETE starts (the same denominator the baseline reports); the flips are the attempts whose
    class changed from ``pass`` to ``fail`` (``flips_to_fail``, the one that makes a result an
    artefact) or from ``fail`` to ``pass`` (``flips_to_pass``, which a monotone cost increase cannot
    produce). An attempt missing from either side contributes no flip: a cell always replays the
    baseline's starts, so a missing start is a programming error the caller sees in the counts.
    """
    starts = sorted(observations)
    counts = dict.fromkeys(outcomes, 0)
    for start in starts:
        counts[observations[start].outcome] += 1
    complete = [start for start in starts if observations[start].complete]
    passes_complete = sum(1 for start in complete if observations[start].outcome == "pass")
    indicator = np.array(
        [1.0 if observations[start].outcome == "pass" else 0.0 for start in complete],
        dtype=np.float64,
    )
    cash = np.array(
        [float(observations[start].net_cash_usd) for start in complete], dtype=np.float64
    )
    failures = [
        observations[start].breached_rule
        for start in starts
        if observations[start].outcome == "fail"
    ]
    named = [rule for rule in failures if rule is not None]
    dominant = _dominant(named)
    flips_to_fail = flips_to_pass = 0
    if baseline is not None:
        for start in starts:
            if start not in baseline:
                continue
            before = baseline[start].outcome
            after = observations[start].outcome
            if before == "pass" and after == "fail":
                flips_to_fail += 1
            elif before == "fail" and after == "pass":
                flips_to_pass += 1
    total_cash = sum((observations[start].net_cash_usd for start in complete), Decimal(0))
    mean_cash = None if not complete else (total_cash / len(complete)).quantize(Decimal("0.000001"))
    return CellTally(
        cell=cell,
        counts=counts,
        starts=len(starts),
        complete_starts=len(complete),
        passes=counts["pass"],
        passes_complete=passes_complete,
        censored=counts["censored"],
        pass_probability=(None if not complete else passes_complete / len(complete)),
        complete_indicator=indicator,
        cash_values=cash,
        mean_net_cash_usd=mean_cash,
        dominant_failure_rule=dominant,
        flips_to_fail=flips_to_fail,
        flips_to_pass=flips_to_pass,
        slippage_clipped_fills=sum(o.slippage_clipped_fills for o in observations.values()),
    )


def _dominant(values: Sequence[str]) -> str | None:
    """The most frequent value, ties broken by the lexicographically smallest (deterministic)."""
    if not values:
        return None
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[0][0]


@dataclass(frozen=True, slots=True)
class WorstCell:
    """A cell and the pass probability the report calls the worst corner."""

    cell_id: str
    pass_probability: float | None


# ---------------------------------------------------------------------------------------------
# d. monotonicity (invariant I15)


def excluded_rule_ids(rules: Iterable[tuple[str, str]]) -> tuple[str, ...]:
    """The rule ids among ``rules`` that can make the cost monotonicity false on purpose.

    The caller passes the ruleset's ``(rule_id, kind)`` pairs; a rule whose kind is in
    :data:`NON_MONOTONE_RULE_KINDS` is returned, sorted, so the artifact names exactly what the
    monotonicity check did not speak for.
    """
    return tuple(sorted({rule_id for rule_id, kind in rules if kind in NON_MONOTONE_RULE_KINDS}))


def check_monotonicity(
    baseline: Mapping[dt.date, CellObservation],
    cells: Iterable[tuple[StressCell, Mapping[dt.date, CellObservation]]],
    *,
    excluded_rules: Sequence[str],
) -> int:
    """Raise ``InvariantViolation`` if a costlier cell turns a failure into a pass (I15).

    ``excluded_rules`` is the list :func:`excluded_rule_ids` returned for the ruleset: when it is
    non-empty the ruleset has a share-shaped or cap-shaped condition, the identity is NOT checked
    (the caller reports the exclusion), and 0 cells are reported as checked. Otherwise every cell
    that costs at least the baseline on the same path is checked against the baseline, and the
    number of checked (cell, start) pairs is returned.
    """
    if excluded_rules:
        return 0
    pairs = [
        StressOutcomePair(
            cell_id=cell.cell_id,
            start=start.isoformat(),
            baseline=baseline[start].outcome,
            stressed=observations[start].outcome,
        )
        for cell, observations in cells
        if cell.costs_at_least_baseline
        for start in sorted(observations)
        if start in baseline
    ]
    CostStressMonotonicity().check(pairs)
    return len(pairs)

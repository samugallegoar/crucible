"""The general futures verdict (C7f, ADR-0124): whether a carrier's OOS evidence clears the guards.

``futures_verdict(inputs) -> FuturesVerdict`` is a pure function of sealed numbers. The carriers
(``walkforward.json`` and an authorized vault evaluation) pass their own sealed values; a plain
``futures run`` does not call this module and stays null with its reason.

The strongest level is ``some_evidence``, reachable only when NO blocker fires and the numbers are
positive. Every blocker caps a positive result at ``not_conclusive``; ``no_edge_detected`` is a
negative result (non-positive marked mean daily return or non-positive per-period Sharpe) and is
never raised by a blocker. The verdict is composed through ``VerdictMonotonicity`` (invariant I17):
adding a blocker may keep or lower the level, never raise it.

Thresholds live in ``crucible.core.types`` (``MIN_TRADES``, ``VERY_FEW_TRADES``, ``MIN_YEARS``,
``VERY_SHORT_YEARS``, ``WIDE_SHARPE_INTERVAL``, ``DSR_CONFIDENT``); the product summary re-exports
the same names. A year is 252 daily observations (``ANNUALIZATION_PERIODS_PER_YEAR``).

The wording never says a strategy works, passes or is recommended. The strongest sentence is the
fixed one below; everything else describes the evidence and its blockers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

from crucible.core.errors import ConfigurationError
from crucible.core.invariants import VerdictMonotonicity, VerdictObservation
from crucible.core.types import (
    DSR_CONFIDENT,
    MIN_TRADES,
    MIN_YEARS,
    VERDICT_LEVELS,
    VERY_FEW_TRADES,
    VERY_SHORT_YEARS,
    WIDE_SHARPE_INTERVAL,
    Flag,
    verdict_rank,
)
from crucible.experiments.futures_config import ANNUALIZATION_PERIODS_PER_YEAR

__all__ = [
    "NOT_CONCLUSIVE",
    "NOT_CONCLUSIVE_TEXT",
    "NO_EDGE_DETECTED",
    "NO_EDGE_DETECTED_TEXT",
    "SOME_EVIDENCE",
    "SOME_EVIDENCE_TEXT",
    "FuturesVerdict",
    "FuturesVerdictInputs",
    "futures_verdict",
    "total_trials_for",
]

SOME_EVIDENCE: Final = "some_evidence"
NOT_CONCLUSIVE: Final = "not_conclusive"
NO_EDGE_DETECTED: Final = "no_edge_detected"
"""The levels, from ``crucible.core.types.VERDICT_LEVELS`` (one vocabulary, ADR-0124)."""

SOME_EVIDENCE_TEXT: Final = (
    "Some evidence of an edge: the out-of-sample result clears every statistical guard this "
    "verdict applies. That is a reason to test further; it does not promise future results."
)

NO_EDGE_DETECTED_TEXT: Final = (
    "No edge detected: the marked mean daily return or the per-period Sharpe ratio is not "
    "positive over this sample, so the result does not separate the strategy from a zero-edge "
    "rule."
)

NOT_CONCLUSIVE_TEXT: Final = (
    "Not conclusive: the evidence is incomplete; it is neither a finding of no edge nor evidence "
    "of an edge."
)


@dataclass(frozen=True, slots=True)
class FuturesVerdictInputs:
    """The sealed values the verdict reads, taken from one carrier (ADR-0124 decision 5).

    Nullable numbers are missing statistics with a reason, never zeros: a null ``dsr`` or
    ``sharpe_ci_low``/``sharpe_per_period`` fires its blocker. ``round_trips`` is the completed
    FIFO round-trip count with roll legs excluded. ``registry_total_trials`` is the family's
    registry count; ``declared_total_trials`` is the caller's family count or None when absent.
    ``home_trials`` and ``home_dsr`` are the home-wide futures candidate count and DSR (or None
    with ``home_dsr_reason``).
    """

    sharpe_per_period: float | None
    sharpe_ci_low: float | None
    sharpe_ci_high: float | None
    mean_daily_return: float
    net_pnl_usd: float | None
    round_trips: int | None
    fills: int | None
    dsr: float | None
    dsr_reason: str | None
    observations: int
    registry_total_trials: int
    declared_total_trials: int | None
    home_trials: int
    home_dsr: float | None
    home_dsr_reason: str | None
    same_candidate_overlap: bool
    family_seen_oos_dates: bool
    prior_runs_not_checkable: bool
    bootstrap_confidence: float = 0.95
    trials_with_sharpe: int | None = None
    cost_detail: str = "full"
    fill: str = "next_eligible_bar_open"
    resampled: bool = False
    resolution: str = "1m"
    roll_execution: str = "causal"
    allow_unverified_sessions: bool = False
    cutoff_seq: int | None = None


@dataclass(frozen=True, slots=True)
class FuturesVerdict:
    """The level, fixed wording, sorted blockers, flags and every number the verdict compared."""

    level: str
    text: str
    blockers: list[str]
    flags: list[Flag]
    compared: dict[str, object]

    def document(self) -> dict[str, object]:
        """The JSON-ready verdict block (ADR-0124 decision 7): deterministic, no wall-clock value.

        The key names are the document's: ``verdict_level``, ``verdict_reason`` (null for an
        assigned level), ``vocabulary``, ``text``, ``blockers``, ``flags`` and ``compared``.
        """
        return {
            "verdict_level": self.level,
            "verdict_reason": None,
            "vocabulary": list(VERDICT_LEVELS),
            "text": self.text,
            "blockers": list(self.blockers),
            "flags": [{"code": flag.code, "text": flag.text} for flag in self.flags],
            "compared": dict(self.compared),
        }


def total_trials_for(registry_total_trials: int, declared_total_trials: int | None) -> int:
    """The larger of the registry count and the declared family count (ADR-0124 decision 3).

    ``declared_total_trials`` is None when the caller declared nothing; a declaration below 1 is
    refused (the same floor as ``futures_statistics``'s ``total_trials``). A total below 1 is
    refused: a deflation needs the evaluated trial to be one itself.
    """
    if registry_total_trials < 0:
        msg = f"registry_total_trials = {registry_total_trials}: a trial count cannot be negative"
        raise ConfigurationError(msg)
    if declared_total_trials is not None and declared_total_trials < 1:
        msg = (
            f"declared_total_trials = {declared_total_trials}: a declared family count must be "
            "a positive integer; omit it instead of declaring zero"
        )
        raise ConfigurationError(msg)
    total = (
        registry_total_trials
        if declared_total_trials is None
        else max(registry_total_trials, declared_total_trials)
    )
    if total < 1:
        msg = (
            f"total_trials = {total}: a deflation needs the trial being evaluated to be itself "
            "one, so the count must be at least 1"
        )
        raise ConfigurationError(msg)
    return total


def _flag(code: str, text: str) -> Flag:
    return Flag(code=code, text=text)


def _guard_blockers(i: FuturesVerdictInputs, total_trials: int, years: float) -> set[str]:
    """Every blocker the guards fire, without the floor's non_positive_result."""
    blockers: set[str] = set()
    if i.dsr is None:
        blockers.add("dsr_unavailable")
    elif i.dsr < DSR_CONFIDENT:
        blockers.add("dsr_low")
    if i.home_trials > total_trials and i.home_dsr is not None and i.home_dsr < DSR_CONFIDENT:
        blockers.add("dsr_low_home_wide")
    if i.sharpe_per_period is None or i.sharpe_ci_low is None:
        blockers.add("no_interval")
    if i.sharpe_ci_low is not None and i.sharpe_ci_low <= 0.0:
        blockers.add("ci_includes_zero")
    if i.round_trips is None:
        blockers.add("round_trips_unavailable")
    elif i.round_trips < VERY_FEW_TRADES:
        blockers.add("very_few_round_trips")
    elif i.round_trips < MIN_TRADES:
        blockers.add("few_round_trips")
    if years < VERY_SHORT_YEARS:
        blockers.add("very_short_sample")
    elif years < MIN_YEARS:
        blockers.add("short_sample")
    if i.cost_detail == "commission_only":
        blockers.add("commission_only_costs")
    if i.fill == "signal_bar_close":
        blockers.add("signal_bar_close_fills")
    if i.bootstrap_confidence < DSR_CONFIDENT:
        blockers.add("interval_confidence_too_low")
    if i.same_candidate_overlap:
        blockers.add("contaminated")
    return blockers


def _flags(i: FuturesVerdictInputs, total_trials: int) -> list[Flag]:
    """The reported flags, in the fixed order of ADR-0124 decision 6. Never change the level."""
    flags: list[Flag] = []
    low, high = i.sharpe_ci_low, i.sharpe_ci_high
    if low is not None and high is not None and high - low > WIDE_SHARPE_INTERVAL:
        flags.append(
            _flag(
                "wide_interval",
                f"The bootstrap Sharpe interval is wide ({low:.2f} to {high:.2f}, wider than "
                f"{WIDE_SHARPE_INTERVAL:g}): the sample does not pin the ratio down.",
            )
        )
    if total_trials > 1:
        flags.append(
            _flag(
                "multiple_trials",
                f"{total_trials} trials deflate this result (registry count or declared family "
                "count, whichever is larger).",
            )
        )
    if i.declared_total_trials is not None and i.declared_total_trials < i.registry_total_trials:
        flags.append(
            _flag(
                "declared_trials_below_registry",
                f"The declared family count ({i.declared_total_trials}) is below the registry's "
                f"({i.registry_total_trials}); the registry's larger count was used.",
            )
        )
    if i.home_trials > total_trials and i.home_dsr is None:
        reason = i.home_dsr_reason or "no reason was recorded"
        flags.append(
            _flag(
                "home_wide_not_assessed",
                "The home-wide deflation was not assessed: "
                f"{reason}. Trying one mechanism family after another is also a search, so the "
                "gap is reported; it is a flag, not a blocker.",
            )
        )
    flags.append(
        _flag(
            "null_not_assessed",
            "The permutation null was not assessed: no futures shuffled-bar harness exists, and "
            "reordering daily returns leaves the per-period Sharpe unchanged.",
        )
    )
    if i.family_seen_oos_dates:
        flags.append(
            _flag(
                "family_seen_oos_dates",
                "An earlier run of another candidate of this family overlapped the out-of-sample "
                "dates. The family's trials already deflate the Sharpe; this is a flag, not a "
                "blocker.",
            )
        )
    if i.prior_runs_not_checkable:
        flags.append(
            _flag(
                "prior_runs_not_checkable",
                "One or more prior trials of this family or candidate have no dates or no "
                "candidate id, so whether they overlap the out-of-sample dates could not be "
                "checked.",
            )
        )
    if i.resampled:
        flags.append(
            _flag(
                "resampled_bars",
                f"The run resampled the stored one-minute series to {i.resolution} bars before "
                "simulating; the artifact records the lost source resolution.",
            )
        )
    if i.roll_execution == "reference_approximation":
        flags.append(
            _flag(
                "reference_roll_approximation",
                "Rolls were valued at reference prices rather than executed causally; the "
                "artifact records the approximation.",
            )
        )
    if i.allow_unverified_sessions:
        flags.append(
            _flag(
                "unverified_sessions",
                "The run accepted trade dates whose schedules no transcribed CME source covers; "
                "those session bounds are unconfirmed.",
            )
        )
    return flags


def _text(level: str, blockers: list[str]) -> str:
    """The fixed wording of each level: never says a strategy works, passes or is recommended."""
    if level == SOME_EVIDENCE:
        return SOME_EVIDENCE_TEXT
    if level == NO_EDGE_DETECTED:
        return NO_EDGE_DETECTED_TEXT
    if blockers:
        return (
            "Not conclusive: the result does not clear every statistical guard "
            f"(blockers: {', '.join(blockers)}); it is neither a finding of no edge nor evidence "
            "of an edge."
        )
    return NOT_CONCLUSIVE_TEXT


def _finite(name: str, value: float) -> None:
    if not math.isfinite(value):
        msg = (
            f"{name} = {value!r} is not finite: every numeric verdict input must be a finite "
            "number, because NaN or infinity would make every comparison silently false"
        )
        raise ConfigurationError(msg)


def _validate_finite(inputs: FuturesVerdictInputs) -> None:
    for name, value in (
        ("sharpe_per_period", inputs.sharpe_per_period),
        ("sharpe_ci_low", inputs.sharpe_ci_low),
        ("sharpe_ci_high", inputs.sharpe_ci_high),
        ("mean_daily_return", inputs.mean_daily_return),
        ("net_pnl_usd", inputs.net_pnl_usd),
        ("dsr", inputs.dsr),
        ("home_dsr", inputs.home_dsr),
        ("bootstrap_confidence", inputs.bootstrap_confidence),
    ):
        if value is not None:
            _finite(name, value)


def futures_verdict(inputs: FuturesVerdictInputs) -> FuturesVerdict:
    """The general futures verdict of one carrier (ADR-0124).

    Pure: no market data, no simulation, no wall-clock value, no registry read. Refuses a
    declaration below 1, a total trial count below 1, and any non-finite numeric input
    (``ConfigurationError`` naming the field).
    """
    _validate_finite(inputs)
    total_trials = total_trials_for(inputs.registry_total_trials, inputs.declared_total_trials)
    years = inputs.observations / ANNUALIZATION_PERIODS_PER_YEAR
    negative = inputs.mean_daily_return <= 0.0 or (
        inputs.sharpe_per_period is not None and inputs.sharpe_per_period <= 0.0
    )
    blockers = _guard_blockers(inputs, total_trials, years)
    if negative:
        blockers.add("non_positive_result")
    blockers_sorted = sorted(blockers)
    base = NO_EDGE_DETECTED if negative else SOME_EVIDENCE
    if base == NO_EDGE_DETECTED:
        level = NO_EDGE_DETECTED
    elif blockers_sorted:
        level = NOT_CONCLUSIVE
    else:
        level = SOME_EVIDENCE
    VerdictMonotonicity().check(
        (
            VerdictObservation(level=base, blockers=()),
            VerdictObservation(level=level, blockers=tuple(blockers_sorted)),
        )
    )
    assert level in VERDICT_LEVELS
    assert verdict_rank(level) <= verdict_rank(base)
    flags = _flags(inputs, total_trials)
    compared: dict[str, object] = {
        "sharpe_per_period": inputs.sharpe_per_period,
        "sharpe_ci_low": inputs.sharpe_ci_low,
        "sharpe_ci_high": inputs.sharpe_ci_high,
        "bootstrap_confidence": inputs.bootstrap_confidence,
        "marked_mean_daily_return": inputs.mean_daily_return,
        "net_pnl_usd": inputs.net_pnl_usd,
        "round_trips": inputs.round_trips,
        "fills": inputs.fills,
        "observations": inputs.observations,
        "years": years,
        "dsr": inputs.dsr,
        "dsr_reason": inputs.dsr_reason,
        "trials_with_sharpe": inputs.trials_with_sharpe,
        "registry_total_trials": inputs.registry_total_trials,
        "declared_total_trials": inputs.declared_total_trials,
        "total_trials": total_trials,
        "home_trials": inputs.home_trials,
        "home_dsr": inputs.home_dsr,
        "home_dsr_reason": inputs.home_dsr_reason,
        "same_candidate_overlap": inputs.same_candidate_overlap,
        "family_seen_oos_dates": inputs.family_seen_oos_dates,
        "prior_runs_not_checkable": inputs.prior_runs_not_checkable,
        "cost_detail": inputs.cost_detail,
        "fill": inputs.fill,
        "resampled": inputs.resampled,
        "resolution": inputs.resolution,
        "roll_execution": inputs.roll_execution,
        "allow_unverified_sessions": inputs.allow_unverified_sessions,
        "cutoff_seq": inputs.cutoff_seq,
        "zero_edge_benchmark": (
            "per-period Sharpe against benchmark 0, deflated by total_trials over distinct "
            "candidate Sharpes"
        ),
    }
    return FuturesVerdict(
        level=level,
        text=_text(level, blockers_sorted),
        blockers=blockers_sorted,
        flags=flags,
        compared=compared,
    )

"""The prop verdict (C7e, ADR-0114): what a prop evaluation's numbers add up to.

A prop evaluation reports a pass probability, its labels, a stress grid and cuts. It never says
whether the result is more than what a zero-edge strategy would get under the same firm's rules.
This module is that judgement, as a pure function:

``prop_verdict(inputs, null_reference) -> PropVerdict``

The strongest level is ``some_evidence``, and it is reachable only when NO blocker fires. Every
blocker caps the level at ``not_conclusive``; ``no_edge_detected`` is a NEGATIVE result (the
adjusted interval's upper bound is at or below the null bar) and is therefore never raised by a
blocker. ``ruleset_unverified`` holds for every ruleset without a matching verification sidecar,
so an evaluation on one never reaches ``some_evidence`` -- by design (C7's binding: no definitive
verdict while material rules are unmodelled or unverified).

The wording never says a strategy "passes", "works" or is "recommended". The strongest sentence is
the fixed one below; everything else describes a caveat.

Thresholds (named here so the docs and the tests cite one place):

- ``ALPHA`` 0.05, Bonferroni-adjusted by the effective trial count: the compared interval is at
  ``1 - ALPHA / max(1, effective_trials)``.
- ``MIN_INDEPENDENT_ATTEMPTS`` 30: fewer overlapping-independent attempts is too few starts.
- ``MIN_START_YEARS`` 2.0: a shorter window is a flag; below ``VERY_SHORT_START_YEARS`` 1.0 it is a
  blocker. The window is the evaluation's effective window, measured in inclusive calendar days
  and calendar years (one calendar year is 1.0, two are 2.0; no tolerance).
- ``ETH_FAIL_SHARE`` 2/3 with at least ``MIN_FAILS_FOR_ETH_SESSION`` 20 fails: a fail concentration
  flag, never a blocker.
- The null bar is the maximum over the null reference's cells (``crucible.prop.null_reference``).

The verdict is monotone in its blockers (invariant I17, ``crucible/core/invariants.py``): this
module composes the base level with the blocker cap through ``VerdictMonotonicity``, so a caveat
can only lower the level, never raise it.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Final

import numpy as np

from crucible.core.invariants import VerdictMonotonicity, VerdictObservation
from crucible.core.stats import percentile_interval
from crucible.core.types import VERDICT_LEVELS, Flag, verdict_rank
from crucible.prop.null_reference import NullReference, NullReferenceKeys, check_match

__all__ = [
    "ALPHA",
    "ETH_FAIL_SHARE",
    "MIN_FAILS_FOR_ETH_SESSION",
    "MIN_INDEPENDENT_ATTEMPTS",
    "MIN_START_YEARS",
    "NOT_CONCLUSIVE",
    "NO_EDGE_DETECTED",
    "SOME_EVIDENCE",
    "SOME_EVIDENCE_TEXT",
    "VERY_SHORT_START_YEARS",
    "PropCutObservation",
    "PropVerdict",
    "PropVerdictInputs",
    "prop_verdict",
]

SOME_EVIDENCE: Final = "some_evidence"
NOT_CONCLUSIVE: Final = "not_conclusive"
NO_EDGE_DETECTED: Final = "no_edge_detected"
"""The levels, from ``crucible.core.types.VERDICT_LEVELS`` (one vocabulary, ADR-0068/ADR-0114)."""

ALPHA: Final = 0.05
"""Family-wise error rate; the interval is computed at ``1 - ALPHA / max(1, effective_trials)``."""

MIN_INDEPENDENT_ATTEMPTS: Final = 30.0
"""Fewer effective independent attempts than this is ``few_independent_attempts``."""

MIN_START_YEARS: Final = 2.0
"""A start window shorter than this is ``short_sample`` (a flag)."""

VERY_SHORT_START_YEARS: Final = 1.0
"""A start window shorter than this is ``very_short_sample`` (a blocker)."""

ETH_FAIL_SHARE: Final = 2.0 / 3.0
"""More than this share of fails in the ETH session (with enough fails) is a flag."""

MIN_FAILS_FOR_ETH_SESSION: Final = 20
"""The fail count below which the ETH concentration is not even reported as a flag."""

SOME_EVIDENCE_TEXT: Final = (
    "Under these unverified-or-confirmed rules, costs and window, the pass probability is above "
    "what a zero-edge strategy reached; this is not a guarantee and not a recommendation."
)

_MATERIAL: Final = ("material", "critical")
"""The unmodelled materialities that fire ``material_rule_unmodeled`` (critical is worse)."""

_ESTIMATE_WORSE_THAN_CONDITIONAL: Final = ("partial", "unavailable")
"""``estimate_status`` values worse than ``conditional`` (blocker ``estimate_not_conditional``)."""


@dataclass(frozen=True, slots=True)
class PropCutObservation:
    """One cut's interval, as the verdict reads it (``insufficient`` cuts have no number)."""

    dimension: str
    label: str
    status: str
    low: float | None
    high: float | None


@dataclass(frozen=True, slots=True)
class PropVerdictInputs:
    """Everything the verdict compares, taken from one evaluation's summary pieces.

    ``samples`` is the bootstrap distribution of the pass indicator (the same resamples the
    reported interval came from), so the Bonferroni-adjusted interval is a percentile of the SAME
    sample -- never a second bootstrap. ``None`` means the evaluation could not resample (too few
    complete starts).
    """

    samples: np.ndarray | None
    probability: float | None
    raw_low: float | None
    raw_high: float | None
    effective_trials: int
    trials_source: str
    effective_independent_attempts: float | None
    estimate_status: str
    evaluation_status: str
    unmodeled_materialities: tuple[str, ...]
    eligibility_status: str
    ruleset_unverified: bool
    counterfactual_starts: int
    cost_bound: str | None
    cash_status: str
    window_start: dt.date
    window_end: dt.date
    stress_assessed: bool
    worst_corner: float | None
    stress_to_pass: int
    stress_to_fail: int
    stress_flip_cells: tuple[tuple[str, int, int], ...]
    cuts_assessed: bool
    cuts: tuple[PropCutObservation, ...]
    session_fails_eth: int | None
    session_fails_total: int | None
    match_keys: NullReferenceKeys
    cuts_disabled: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PropVerdict:
    """The verdict and every number it compared, in the fixed order ``summary.json`` uses."""

    level: str
    text: str
    blockers: list[str]
    flags: list[Flag]
    confidence: float
    interval_low: float | None
    interval_high: float | None
    interval_status: str
    interval_reason: str | None
    null_bar: float | None
    reference: NullReference | None
    effective_trials: int
    trials_source: str
    probability: float | None
    raw_low: float | None
    raw_high: float | None
    effective_independent_attempts: float | None
    window_years: float
    worst_corner: float | None
    stress_to_pass: int
    stress_to_fail: int
    uneven_calendar_years: list[str]
    uneven_regimes: list[str]

    def document(self) -> dict[str, object]:
        """The ``summary["verdict"]`` block: JSON-ready, deterministic, no wall-clock values."""
        return {
            "level": self.level,
            "text": self.text,
            "blockers": list(self.blockers),
            "flags": [{"code": flag.code, "text": flag.text} for flag in self.flags],
            "interval": {
                "status": self.interval_status,
                "confidence": self.confidence,
                "low": self.interval_low,
                "high": self.interval_high,
                "raw_low": self.raw_low,
                "raw_high": self.raw_high,
                "reason": self.interval_reason,
            },
            "null_bar": self.null_bar,
            "null_reference": (
                None if self.reference is None else self.reference.model_dump(mode="json")
            ),
            "compared": {
                "probability": self.probability,
                "effective_trials": self.effective_trials,
                "trials_source": self.trials_source,
                "effective_independent_attempts": self.effective_independent_attempts,
                "window_years": self.window_years,
                "worst_corner_pass_probability": self.worst_corner,
                "stress_to_pass": self.stress_to_pass,
                "stress_to_fail": self.stress_to_fail,
                "uneven_calendar_years": list(self.uneven_calendar_years),
                "uneven_regimes": list(self.uneven_regimes),
            },
        }


def _add_calendar_years(day: dt.date, years: int) -> dt.date:
    """The date ``years`` calendar years after ``day``; 29 February clamps to 28 February."""
    year = day.year + years
    try:
        return day.replace(year=year)
    except ValueError:
        return dt.date(year, 2, 28)


def _years(start: dt.date, end: dt.date) -> float:
    """Calendar years spanned by the inclusive window ``[start, end]``.

    One definition in one place: the window includes both endpoints, and a year is a calendar year,
    so exactly one calendar year (``start`` through the day before its anniversary) is ``1.0`` and
    two are ``2.0``, in a leap year or not. The fractional part counts the inclusive days since the
    last anniversary over the days to the next one. No day-count tolerance is added.
    """
    if end < start:
        return 0.0
    end_exclusive = end + dt.timedelta(days=1)
    whole = 0
    while _add_calendar_years(start, whole + 1) <= end_exclusive:
        whole += 1
    base = _add_calendar_years(start, whole)
    nxt = _add_calendar_years(start, whole + 1)
    if end_exclusive == base:
        return float(whole)
    return whole + (end_exclusive - base).days / (nxt - base).days


def _adjusted_interval(
    samples: np.ndarray | None, effective_trials: int
) -> tuple[float, float | None, float | None, str, str | None]:
    """The compared interval at the Bonferroni-adjusted confidence.

    Returns ``(confidence, low, high, status, reason)``. With no resamples the interval is
    ``unavailable`` and both bounds are ``None``; the verdict then cannot claim either direction.
    """
    confidence = 1.0 - ALPHA / max(1, effective_trials)
    if samples is None or len(samples) == 0:
        return (
            confidence,
            None,
            None,
            "unavailable",
            "the evaluation has no bootstrap distribution of the pass probability (too few "
            "complete starts), so no interval can be compared with the null bar",
        )
    low, high = percentile_interval(samples, confidence)
    return confidence, low, high, "available", None


def _flag(code: str, text: str) -> Flag:
    return Flag(code=code, text=text)


def _flags(i: PropVerdictInputs, uneven_regimes: list[str]) -> list[Flag]:
    """The reported caveats, in a fixed order. A flag never changes the level."""
    flags: list[Flag] = []
    if i.counterfactual_starts:
        flags.append(
            _flag(
                "counterfactual_rules",
                f"{i.counterfactual_starts} start(s) apply a ruleset that took effect after the "
                "data: the rules are today's, not the ones the firm had then.",
            )
        )
    if i.cost_bound == "upper":
        flags.append(
            _flag(
                "cost_upper_bound",
                "The cost assumption states ceilings, so the cash statistic is a lower bound: "
                "real costs can only be lower, never higher (the net cash can only rise).",
            )
        )
    if i.cash_status == "unavailable":
        flags.append(
            _flag(
                "cash_unavailable",
                "The net cash per attempt is not a number: a cost component the ruleset charges "
                "is unpriced, and it is reported empty rather than assumed to be zero.",
            )
        )
    elif i.cash_status == "lower_bound":
        flags.append(
            _flag(
                "cash_lower_bound",
                "The mean net cash per attempt is a lower bound: the costs were priced with an "
                "upper-bound assumption file.",
            )
        )
    if i.eligibility_status == "eligible_conditional":
        flags.append(
            _flag(
                "eligible_conditional",
                "Practical eligibility is conditional: no critical rule blocks execution, but a "
                "compliance obligation the simulation cannot prove applies to every mechanically "
                "valid pass.",
            )
        )
    regime_unassessed = "regime" in i.cuts_disabled or (
        i.cuts_assessed and not any(cut.dimension == "regime" for cut in i.cuts)
    )
    if regime_unassessed:
        flags.append(
            _flag(
                "regime_not_assessed",
                "The regime cut was disabled or absent, so the uneven-regime caveat was not "
                "assessed: the verdict does not say the pass probability is even across "
                "volatility regimes.",
            )
        )
    if uneven_regimes:
        flags.append(
            _flag(
                "regime_uneven",
                "The pass probability in these regime cut(s) has an upper bound at or below the "
                "null bar: " + ", ".join(uneven_regimes) + ". That is a caveat, not a blocker.",
            )
        )
    session_unassessed = "session" in i.cuts_disabled or (
        i.cuts_assessed and (i.session_fails_eth is None or i.session_fails_total is None)
    )
    if session_unassessed:
        flags.append(
            _flag(
                "session_not_assessed",
                "The session cut was disabled or absent, so the session-of-fails caveat was not "
                "assessed: the verdict does not say failures are spread across the RTH and ETH "
                "sessions.",
            )
        )
    if (
        i.session_fails_total is not None
        and i.session_fails_eth is not None
        and i.session_fails_total >= MIN_FAILS_FOR_ETH_SESSION
        and i.session_fails_eth > ETH_FAIL_SHARE * i.session_fails_total
    ):
        flags.append(
            _flag(
                "fails_concentrated_eth",
                f"{i.session_fails_eth} of {i.session_fails_total} fails happened in the "
                "overnight (ETH) session: a firm rule outside that window could change the "
                "result substantially.",
            )
        )
    if i.stress_flip_cells:
        worst = max(i.stress_flip_cells, key=lambda cell: (cell[1], cell[0]))
        if worst[1] > worst[2]:
            flags.append(
                _flag(
                    "stress_flips",
                    f"Stress cell {worst[0]!r} turns {worst[1]} fail(s) into a better outcome "
                    f"while only {worst[2]} move the other way: a monotone cost increase cannot "
                    "do that, so the cell's assumptions may not be strictly worse.",
                )
            )
    return flags


def _blockers(
    i: PropVerdictInputs,
    null_bar: float | None,
    interval_low: float | None,
    uneven_years: list[str],
    window_years: float,
) -> list[str]:
    """Every fired blocker, sorted (a blocker caps the level at ``not_conclusive``)."""
    blockers: set[str] = set()
    if null_bar is None:
        blockers.add("null_not_assessed")
    if i.ruleset_unverified:
        blockers.add("ruleset_unverified")
    if any(materiality in _MATERIAL for materiality in i.unmodeled_materialities) or (
        i.evaluation_status in ("conditional_on_modeled_rules", "blocked")
    ):
        blockers.add("material_rule_unmodeled")
    if i.eligibility_status == "blocked_by_compliance":
        blockers.add("blocked_by_compliance")
    elif i.eligibility_status not in ("eligible", "eligible_conditional"):
        blockers.add("eligibility_unknown")
    if (
        i.effective_independent_attempts is None
        or i.effective_independent_attempts < MIN_INDEPENDENT_ATTEMPTS
    ):
        blockers.add("few_independent_attempts")
    if window_years < VERY_SHORT_START_YEARS:
        blockers.add("very_short_sample")
    if null_bar is not None and (interval_low is None or interval_low <= null_bar):
        blockers.add("not_above_null")
    if not i.stress_assessed:
        blockers.add("stress_not_assessed")
    elif null_bar is not None and (i.worst_corner is None or i.worst_corner <= null_bar):
        blockers.add("fragile_to_stress")
    if not i.cuts_assessed:
        blockers.add("cuts_not_assessed")
    elif uneven_years:
        blockers.add("uneven_across_years")
    if i.estimate_status in _ESTIMATE_WORSE_THAN_CONDITIONAL:
        blockers.add("estimate_not_conditional")
    return sorted(blockers)


def _uneven(
    cuts: tuple[PropCutObservation, ...], null_bar: float | None, dimension: str
) -> list[str]:
    """The labels of ``dimension`` whose upper bound is at or below the bar (sorted)."""
    if null_bar is None:
        return []
    return sorted(
        {
            cut.label
            for cut in cuts
            if cut.dimension == dimension
            and cut.status != "insufficient"
            and cut.high is not None
            and cut.high <= null_bar
        }
    )


def _text(level: str, *, blockers: list[str], null_bar: float | None, high: float | None) -> str:
    """The fixed wording of each level: never "passes", "works" or "recommended"."""
    if level == SOME_EVIDENCE:
        return SOME_EVIDENCE_TEXT
    if level == NO_EDGE_DETECTED:
        assert null_bar is not None
        assert high is not None
        return (
            "No edge detected: the upper end of the pass probability's adjusted interval "
            f"({high:.1%}) is at or below the null bar ({null_bar:.1%}), the best result a "
            "zero-edge probe reached under these rules and costs. Nothing here tells the strategy "
            "apart from a coin flip, and it may be worse."
        )
    if blockers == ["null_not_assessed"]:
        return (
            "Not conclusive: no null reference was assessed, so this pass probability has "
            "nothing to be compared against. Build one with `crucible futures prop-null` on the "
            "same firm, window, horizon, mode and costs."
        )
    listed = ", ".join(blockers)
    return (
        "Not conclusive: the evidence is too thin to read a pass probability as more than what a "
        f"zero-edge strategy would get (blockers: {listed}). This is not a guarantee and not a "
        "recommendation."
    )


def prop_verdict(
    inputs: PropVerdictInputs, null_reference: NullReference | None = None
) -> PropVerdict:
    """The conservative verdict of one evaluation (ADR-0114).

    Refuses a null reference whose match keys differ from the evaluation's (``ConfigurationError``
    from :func:`crucible.prop.null_reference.check_match`): the comparison is always against the
    same firm, horizon, mode, costs, profile and data. With no reference the level is
    ``not_conclusive`` with the blocker ``null_not_assessed``.
    """
    if null_reference is not None:
        check_match(null_reference, inputs.match_keys)
        null_bar = null_reference.null_bar
    else:
        null_bar = None

    confidence, low, high, status, reason = _adjusted_interval(
        inputs.samples, inputs.effective_trials
    )
    window_years = _years(inputs.window_start, inputs.window_end)
    uneven_years = _uneven(inputs.cuts, null_bar, "calendar_year")
    uneven_regimes = _uneven(inputs.cuts, null_bar, "regime")
    blockers = _blockers(inputs, null_bar, low, uneven_years, window_years)
    flags = _flags(inputs, uneven_regimes)
    if window_years < MIN_START_YEARS and window_years >= VERY_SHORT_START_YEARS:
        flags.append(
            _flag(
                "short_sample",
                f"The start window spans {window_years:.1f} years; the verdict asks for "
                f"{MIN_START_YEARS:g} or more, because a shorter window can sit entirely inside "
                "one market mood.",
            )
        )

    # the base level from the numbers alone, then the blocker cap: more blockers never raise it
    if null_bar is None:
        base = NOT_CONCLUSIVE
    elif high is not None and high <= null_bar:
        base = NO_EDGE_DETECTED
    elif not blockers:
        base = SOME_EVIDENCE
    else:
        base = NOT_CONCLUSIVE
    level = base if not blockers or base == NO_EDGE_DETECTED else NOT_CONCLUSIVE
    VerdictMonotonicity().check(
        (
            VerdictObservation(level=base, blockers=()),
            VerdictObservation(level=level, blockers=tuple(blockers)),
        )
    )
    assert level in VERDICT_LEVELS
    assert verdict_rank(level) <= verdict_rank(base)
    return PropVerdict(
        level=level,
        text=_text(level, blockers=blockers, null_bar=null_bar, high=high),
        blockers=blockers,
        flags=flags,
        confidence=confidence,
        interval_low=low,
        interval_high=high,
        interval_status=status,
        interval_reason=reason,
        null_bar=null_bar,
        reference=null_reference,
        effective_trials=inputs.effective_trials,
        trials_source=inputs.trials_source,
        probability=inputs.probability,
        raw_low=inputs.raw_low,
        raw_high=inputs.raw_high,
        effective_independent_attempts=inputs.effective_independent_attempts,
        window_years=window_years,
        worst_corner=inputs.worst_corner,
        stress_to_pass=inputs.stress_to_pass,
        stress_to_fail=inputs.stress_to_fail,
        uneven_calendar_years=uneven_years,
        uneven_regimes=uneven_regimes,
    )

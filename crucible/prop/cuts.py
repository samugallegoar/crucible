"""Cut a prop pass probability by calendar, regime, trend, session and roll (C7d, ADR-0113).

A prop evaluation reports ONE conditional pass probability pooled over every start of the window
(ADR-0107 section 5). Nobody can see whether that number is carried by one good quarter, by one
volatility regime, by breaches that cluster overnight, or by attempts that straddle a contract
roll. This module adds the heterogeneity view (ADR-0113): a set of CUT definitions, one label per
dimension for every attempt, and a per-cut tally that reports the same fields as the pooled result
— the starts, the complete attempts, the five outcome counts, the pass probability (which the
experiment layer bootstraps with the SAME method as the pooled estimate), the dominant failure
rule, the median days to the terminal event and the mean net cash.

The cut definitions are data (``examples/futures/prop_cuts.yaml``), never a hardcoded table. Every
parameter comes from the file; the engine hardcodes nothing. The dimensions:

- **calendar** — the start date's year and quarter (``2024``, ``2024Q1``, ...).
- **volatility regime** — the realized volatility of daily settlement-to-settlement log returns
  over the last ``vol_lookback`` trade dates (default 20) of daily settlements ending the day
  BEFORE the start: ``vol_lookback`` closes and therefore ``vol_lookback - 1`` returns, labelled
  a tercile (``low``/``mid``/``high``) against an EXPANDING history of the same statistic computed
  on dates before the start. A full-sample percentile is forbidden: it would look ahead.
- **trend regime** — the sign of the log return over ``trend_lookback`` trade dates (default 20),
  ending the day before the start: ``up``/``down``/``flat`` (``flat`` when the absolute return is
  below ``trend_flat_bps``).
- **session** — for FAILS only, the breach instant's place in the RTH window (a local-time window
  plus a timezone from the file, default 08:30-15:00 America/Chicago): ``rth``/``eth``. A pass,
  timeout, horizon or censored attempt gets ``n/a``. This cut is descriptive and has NO pass
  probability: it reports the count and share of fails by rule and session.
- **roll** — ``spans_roll`` when an executed roll falls in ``[start, terminal]``, else ``no_roll``,
  and the ``days_to_next_roll`` at the start bucketed by ``roll_buckets`` (default 0-5, 6-20 and
  >20 trade dates).

Both regimes share the ``regime_warmup`` floor (default 60): when the expanding history of the
statistic has fewer than that many values before the start, the label is ``warmup`` — never a
silent fill of a value the data cannot support. A cut with fewer than ``min_attempts`` complete
attempts (default 20) reports its counts and ``insufficient`` in place of a probability and an
interval. There are NO thresholds and NO verdict (C7e owns judging the cuts).

**Labels inherited.** A cut inherits every label of the baseline: unverified, counterfactual, cost
bound, estimate status and eligibility. The cuts are descriptive, they are multiple comparisons,
and overlapping attempts make neighbouring cuts dependent: the artifact states all three.

**What is NOT here, on purpose.** The rulesets, the rule engine, ``--stress`` and the single-run
artifacts are untouched; without ``--cuts`` the evaluation is byte-identical to C7b/C7c (the PR #42
golden proves it). Cuts run on the baseline (the primary scenario) only, never crossed with a
stress grid. This module never reads the store: every market-data input (the daily closes, the
rolls frame, the session calendar) is passed in by the experiment layer with ``as_of`` discipline.

Timing: every label at a start date depends only on data available at or before that start — a
causal label. Money is USD ``Decimal``; dates are Globex trade dates; the breach instant is UTC ns.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

import numpy as np
import polars as pl
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from crucible.core.errors import ConfigurationError
from crucible.core.invariants import CutPartitionIdentity, CutPartitionRow
from crucible.data.cme_sessions import SessionCalendar
from crucible.prop import _yaml

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from numpy.typing import NDArray

__all__ = [
    "ALL_DIMENSIONS",
    "INSUFFICIENT",
    "KIND",
    "NA_SESSION",
    "PROBABILITY_DIMENSIONS",
    "SCHEMA_VERSION",
    "CalendarCut",
    "CutObservation",
    "CutTally",
    "CutsTally",
    "PropCuts",
    "RegimeCut",
    "RollCut",
    "SessionCut",
    "SessionFails",
    "TrendCut",
    "check_partition",
    "load_prop_cuts",
    "prop_cuts_sha256",
    "regime_labels",
    "roll_effective_dates",
    "roll_label",
    "session_fails",
    "session_label",
    "tally_cuts",
    "trend_labels",
]

KIND: Final = "prop_cuts"
SCHEMA_VERSION: Final = 1
"""Version of the cuts file and of the report it produces."""

INSUFFICIENT: Final = "insufficient"
"""A cut with fewer than ``min_attempts`` complete attempts reports this instead of a number."""

NA_SESSION: Final = "n/a"
"""The session label of a non-fail attempt (the cut describes WHERE fails happen, only)."""

WARMUP: Final = "warmup"
"""The regime/trend label when the expanding history before the start is too short."""

PROBABILITY_DIMENSIONS: Final = (
    "calendar_year",
    "calendar_quarter",
    "regime",
    "trend",
    "roll_spans",
    "roll_days",
)
"""The dimensions whose cuts report a pass probability and an interval, in report order."""

ALL_DIMENSIONS: Final = (*PROBABILITY_DIMENSIONS, "session")
"""Every dimension, in report order (``session`` has no pass probability)."""

_OUTCOMES: Final = ("pass", "fail", "timeout", "horizon", "censored")
"""The five classes of ADR-0107 section 4, in report order."""

_BPS = 10_000.0
"""One basis point as a fraction (``5`` bps is ``0.0005``)."""


# ---------------------------------------------------------------------------------------------
# a. the cuts file


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CalendarCut(_Strict):
    """The start date's year and quarter (``2024``, ``2024Q1``, ...). No parameters."""

    enabled: bool = Field(default=True, description="Report the calendar (year and quarter) cuts")


class RegimeCut(_Strict):
    """The causal volatility-regime cut: an expanding tercile of realized volatility."""

    enabled: bool = Field(default=True, description="Report the volatility-regime cuts")
    vol_lookback: int = Field(
        default=20,
        ge=2,
        description="Trade dates of daily settlement closes ending the day BEFORE the start: the "
        "realized volatility uses the vol_lookback - 1 settlement-to-settlement log returns "
        "spanning those closes",
    )


class TrendCut(_Strict):
    """The causal trend-regime cut: the sign of a log return ending the day before the start."""

    enabled: bool = Field(default=True, description="Report the trend-regime cuts")
    trend_lookback: int = Field(
        default=20,
        ge=1,
        description="Trade dates of the log return whose sign labels the start, ending the day "
        "BEFORE the start",
    )
    trend_flat_bps: float = Field(
        default=10.0,
        ge=0,
        description="An absolute return below this many basis points is labelled ``flat``",
    )


class SessionCut(_Strict):
    """The session of the terminal event, for fails only (``rth``/``eth``; others ``n/a``)."""

    enabled: bool = Field(default=True, description="Report the session-of-failure cut")
    rth_open: str = Field(
        default="08:30", description="RTH open, local wall time (``HH:MM`` or ``HH:MM:SS``)"
    )
    rth_close: str = Field(
        default="15:00", description="RTH close, local wall time (``HH:MM`` or ``HH:MM:SS``)"
    )
    timezone: str = Field(
        default="America/Chicago",
        description="The timezone the RTH window is expressed in (an IANA name)",
    )

    @model_validator(mode="after")
    def _window_is_a_window(self) -> SessionCut:
        opening = _clock(self.rth_open, "session.rth_open")
        closing = _clock(self.rth_close, "session.rth_close")
        if closing <= opening:
            msg = (
                f"session.rth_close {self.rth_close!r} is not after session.rth_open "
                f"{self.rth_open!r}: the RTH window must be non-empty"
            )
            raise ConfigurationError(msg)
        try:
            _wall([0], self.timezone)
        except Exception as exc:  # polars raises its own untyped ComputeError
            msg = f"session.timezone {self.timezone!r} is not a usable IANA timezone: {exc}"
            raise ConfigurationError(msg) from exc
        return self


class RollCut(_Strict):
    """The roll-exposure cut: spans_roll and days-to-next-roll buckets."""

    enabled: bool = Field(default=True, description="Report the roll-exposure cuts")
    roll_buckets: tuple[int, ...] = Field(
        default=(5, 20),
        description="Upper bounds of the days-to-next-roll buckets, ascending: (5, 20) gives "
        "0-5, 6-20 and >20 trade dates",
    )

    @model_validator(mode="after")
    def _buckets_are_buckets(self) -> RollCut:
        if not self.roll_buckets:
            msg = "roll.roll_buckets is empty: list at least one upper bound"
            raise ConfigurationError(msg)
        if any(type(value) is not int or value < 0 for value in self.roll_buckets):
            msg = f"roll.roll_buckets = {self.roll_buckets}: bounds must be whole trade dates >= 0"
            raise ConfigurationError(msg)
        if list(self.roll_buckets) != sorted(self.roll_buckets):
            msg = f"roll.roll_buckets = {self.roll_buckets} must be ascending"
            raise ConfigurationError(msg)
        if len(set(self.roll_buckets)) != len(self.roll_buckets):
            msg = f"roll.roll_buckets = {self.roll_buckets} repeats a bound"
            raise ConfigurationError(msg)
        return self


class PropCuts(_Strict):
    """One cuts definition: the per-dimension parameters, all of them from the file."""

    kind: Literal["prop_cuts"] = KIND
    schema_version: Literal[1] = SCHEMA_VERSION
    min_attempts: int = Field(
        default=20,
        ge=1,
        description="Fewer COMPLETE attempts than this per cut reports its counts and "
        "``insufficient`` instead of a probability and an interval",
    )
    regime_warmup: int = Field(
        default=60,
        ge=1,
        description="Fewer expanding-history values than this before a start labels it ``warmup`` "
        "(shared by the volatility and trend regimes)",
    )
    calendar: CalendarCut = Field(default_factory=CalendarCut)
    regime: RegimeCut = Field(default_factory=RegimeCut)
    trend: TrendCut = Field(default_factory=TrendCut)
    session: SessionCut = Field(default_factory=SessionCut)
    roll: RollCut = Field(default_factory=RollCut)

    def active_dimensions(self) -> tuple[str, ...]:
        """The probability dimensions whose ``enabled`` flag is true, in report order.

        A disabled dimension is not tallied, written to the artifact or rendered by the report;
        ``session.enabled`` governs the separate session-of-fails block. All-enabled returns
        :data:`PROBABILITY_DIMENSIONS` exactly, so an existing file's output is unchanged.
        """
        active: list[str] = []
        if self.calendar.enabled:
            active.extend(("calendar_year", "calendar_quarter"))
        if self.regime.enabled:
            active.append("regime")
        if self.trend.enabled:
            active.append("trend")
        if self.roll.enabled:
            active.extend(("roll_spans", "roll_days"))
        return tuple(active)

    def disabled_dimensions(self) -> tuple[str, ...]:
        """The dimensions whose ``enabled`` flag is false, in report order.

        The summary, manifest and report name these explicitly so a missing regime or session
        caveat is never read as an assessed, clean result; an absent block never means passed.
        """
        active = set(self.active_dimensions())
        if self.session.enabled:
            active.add("session")
        return tuple(dimension for dimension in ALL_DIMENSIONS if dimension not in active)

    def as_document(self) -> dict[str, object]:
        """The cuts as the artifact records them (its inputs, verbatim, in a fixed order)."""
        return {
            "kind": self.kind,
            "schema_version": self.schema_version,
            "min_attempts": self.min_attempts,
            "regime_warmup": self.regime_warmup,
            "calendar": {"enabled": self.calendar.enabled},
            "regime": {"enabled": self.regime.enabled, "vol_lookback": self.regime.vol_lookback},
            "trend": {
                "enabled": self.trend.enabled,
                "trend_lookback": self.trend.trend_lookback,
                "trend_flat_bps": self.trend.trend_flat_bps,
            },
            "session": {
                "enabled": self.session.enabled,
                "rth_open": self.session.rth_open,
                "rth_close": self.session.rth_close,
                "timezone": self.session.timezone,
            },
            "roll": {
                "enabled": self.roll.enabled,
                "roll_buckets": list(self.roll.roll_buckets),
            },
        }


def _clock(text: str, what: str) -> dt.time:
    """``HH:MM`` or ``HH:MM:SS`` as a wall-clock time; anything else is refused by name."""
    try:
        return dt.time.fromisoformat(text)
    except ValueError:
        msg = f"{what} = {text!r} is not a wall-clock time (HH:MM or HH:MM:SS)"
        raise ConfigurationError(msg) from None


def _wall(values: Sequence[int], timezone: str) -> list[dt.datetime]:
    """Naive wall-clock datetimes of UTC ns instants in ``timezone`` (the I/O boundary)."""
    if not values:
        return []
    return list(
        pl.Series("t", list(values), dtype=pl.Int64)
        .cast(pl.Datetime("ns", "UTC"))
        .dt.convert_time_zone(timezone)
        .dt.replace_time_zone(None)
        .to_list()
    )


def load_prop_cuts(path: Path) -> PropCuts:
    """Read one cuts YAML file, refusing anything the dimensions cannot mean.

    The file is read as data (``crucible.prop._yaml``), validated by the model and returned; a
    schema version this code does not know is refused by name rather than ignored.
    """
    try:
        document = _yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        msg = f"cuts file {path} could not be read: {exc}"
        raise ConfigurationError(msg) from exc
    if not isinstance(document, dict):
        msg = (
            f"cuts file {path} must be a YAML mapping with kind: prop_cuts and its dimension "
            f"parameters, got {type(document).__name__}"
        )
        raise ConfigurationError(msg)
    version = document.get("schema_version", SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        msg = (
            f"cuts file {path} declares schema_version {version!r}; this engine reads version "
            f"{SCHEMA_VERSION}. Rewrite the file, or upgrade Crucible"
        )
        raise ConfigurationError(msg)
    try:
        return PropCuts.model_validate(document)
    except ValidationError as exc:
        msg = f"cuts file {path} is not a valid cuts definition: {exc}"
        raise ConfigurationError(msg) from exc


def prop_cuts_sha256(cuts: PropCuts) -> str:
    """The cuts' content hash: the same parameters always name the same cuts run (ADR-0113)."""
    basis = json.dumps(cuts.as_document(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------------------------
# b. the labels (causal, pure)


def _settle_returns(
    closes: pl.DataFrame,
) -> tuple[list[dt.date], NDArray[np.float64]]:
    """``(dates, returns)``: settlement-to-settlement log returns of daily closes, in date order.

    ``closes`` must have columns ``trade_date`` (Date) and ``close`` (Float64), sorted ascending by
    trade date with no repeats. ``returns[i] = ln(close[i+1]/close[i])``, the return realized at
    ``dates[i+1]``.
    """
    dates = closes["trade_date"].to_list()
    prices = np.log(np.asarray(closes["close"].to_numpy(), dtype=np.float64))
    if len(prices) < 2:
        return dates, np.empty(0, dtype=np.float64)
    return dates, np.diff(prices)


def _tercile(value: float, history: Sequence[float]) -> str:
    """``low``/``mid``/``high``: the fraction of the history strictly below ``value``.

    ``low`` when the fraction is under 1/3, ``mid`` under 2/3, else ``high``. Deterministic and
    hand-computable; ties fall on the ``>=`` side, so an equal value is never called ``low``.
    """
    below = sum(1 for entry in history if entry < value)
    fraction = below / len(history)
    if fraction < 1.0 / 3.0:
        return "low"
    if fraction < 2.0 / 3.0:
        return "mid"
    return "high"


def regime_labels(
    closes: pl.DataFrame, *, vol_lookback: int, regime_warmup: int
) -> dict[dt.date, str]:
    """The causal volatility-regime label of every trade date in ``closes`` (ADR-0113).

    ``vol(d)`` is the realized volatility (the root mean square) of the settlement-to-settlement
    log returns over the ``vol_lookback`` trade dates ENDING at the close of the trade date BEFORE
    ``d`` — ``vol_lookback - 1`` returns spanning ``vol_lookback`` closes, never ``d``'s own close.
    The label is the tercile of ``vol(d)`` against the EXPANDING history ``{vol(d') : d' < d}`` —
    never a full-sample percentile, which would look ahead. When there are fewer than
    ``vol_lookback`` closes before ``d``, or fewer than ``regime_warmup`` history values, the label
    is ``warmup``: no silent fill.
    """
    dates, returns = _settle_returns(closes)
    n = len(dates)
    vol = np.full(n, np.nan, dtype=np.float64)
    for k in range(vol_lookback, n):
        window = returns[k - vol_lookback : k - 1]
        vol[k] = float(np.sqrt(np.mean(window * window)))
    history: list[float] = []
    labels: dict[dt.date, str] = {}
    for k in range(n):
        if k < vol_lookback:
            labels[dates[k]] = WARMUP
            continue
        history = [vol[j] for j in range(vol_lookback, k)]
        if len(history) < regime_warmup:
            labels[dates[k]] = WARMUP
        else:
            labels[dates[k]] = _tercile(vol[k], history)
    return labels


def trend_labels(
    closes: pl.DataFrame, *, trend_lookback: int, trend_flat_bps: float, regime_warmup: int
) -> dict[dt.date, str]:
    """The causal trend-regime label of every trade date in ``closes`` (ADR-0113).

    ``ret(d)`` is the log return over the ``trend_lookback`` trade dates ending at the close of the
    trade date BEFORE ``d``. The label is ``up``/``down``/``flat`` (``flat`` when ``|ret|`` is
    below ``trend_flat_bps``). ``warmup`` applies with the same ``regime_warmup`` floor: the
    expanding history of trend values before ``d`` must have at least that many entries.
    """
    dates = closes["trade_date"].to_list()
    prices = np.log(np.asarray(closes["close"].to_numpy(), dtype=np.float64))
    flat = trend_flat_bps / _BPS
    labels: dict[dt.date, str] = {}
    for k in range(len(prices)):
        if k < trend_lookback + 1:
            labels[dates[k]] = WARMUP
            continue
        # a trend value exists at index j only when j >= trend_lookback + 1, so before k the
        # admissible prior values are j in [trend_lookback + 1, k): k - trend_lookback - 1 of them
        history_count = k - trend_lookback - 1
        if history_count < regime_warmup:
            labels[dates[k]] = WARMUP
            continue
        ret = float(prices[k - 1] - prices[k - 1 - trend_lookback])
        if abs(ret) < flat:
            labels[dates[k]] = "flat"
        elif ret > 0.0:
            labels[dates[k]] = "up"
        else:
            labels[dates[k]] = "down"
    return labels


def session_label(
    breach_time_ns: int | None, *, rth_open: str, rth_close: str, timezone: str
) -> str:
    """The session of a FAIL attempt's breach instant: ``rth``/``eth``, or ``n/a`` for a non-fail.

    The RTH window is ``[rth_open, rth_close)`` in the file's timezone (default 08:30-15:00
    America/Chicago): a breach instant whose wall time falls inside it is ``rth``, anything else is
    ``eth``. A ``None`` breach instant (a pass, timeout, horizon or censored attempt) is ``n/a``.
    """
    if breach_time_ns is None:
        return NA_SESSION
    opening = _clock(rth_open, "session.rth_open")
    closing = _clock(rth_close, "session.rth_close")
    instant = _wall([breach_time_ns], timezone)[0].time()
    return "rth" if opening <= instant < closing else "eth"


def roll_effective_dates(rolls: pl.DataFrame) -> tuple[dt.date, ...]:
    """The sorted, unique effective trade dates of the rolls frame (the days a roll executes)."""
    dates = rolls["effective_trade_date"].str.to_date("%Y-%m-%d").to_list()
    return tuple(sorted({day for day in dates if isinstance(day, dt.date)}))


def _bucket(days: int | None, buckets: tuple[int, ...]) -> str:
    """A days-to-next-roll count as its bucket label: ``0-5``, ``6-20``, ``>20`` for ``(5, 20)``."""
    if days is None:
        return f">{buckets[-1]}"
    lower = 0
    for upper in buckets:
        if days <= upper:
            return f"{lower}-{upper}"
        lower = upper + 1
    return f">{buckets[-1]}"


def roll_label(
    effective: Sequence[dt.date],
    start: dt.date,
    terminal: dt.date | None,
    calendar: SessionCalendar,
    buckets: tuple[int, ...],
) -> tuple[str, str]:
    """``(spans_roll | no_roll, days-to-next-roll bucket)`` for one attempt.

    ``spans_roll`` when an executed roll (an effective trade date) falls in ``[start, terminal]``;
    a censored attempt has no terminal date and therefore never spans a roll. The bucket counts the
    trade dates from ``start`` to the next roll at or after it (``>20`` when there is none).
    """
    spans = (
        "spans_roll"
        if terminal is not None and any(start <= day <= terminal for day in effective)
        else "no_roll"
    )
    nxt = next((day for day in effective if day >= start), None)
    if nxt is None or nxt == start:
        days: int | None = None if nxt is None else 0
    else:
        days = len(calendar.sessions(start, nxt - dt.timedelta(days=1)))
    return spans, _bucket(days, buckets)


# ---------------------------------------------------------------------------------------------
# c. one attempt's observation and the per-cut tally


@dataclass(frozen=True, slots=True)
class CutObservation:
    """One baseline attempt plus its per-dimension labels, as the cut tally reads it.

    ``terminal_trade_date`` is the date of the terminal event (breach, pass, horizon end or
    timeout) and ``days_to_terminal`` its distance in trade dates; both are ``None`` for a censored
    attempt (the data ended before any terminal event). ``labels`` holds exactly one label per
    dimension in :data:`ALL_DIMENSIONS`.
    """

    start: dt.date
    outcome: str
    complete: bool
    breached_rule: str | None
    breach_time_ns: int | None
    terminal_trade_date: dt.date | None
    days_to_terminal: int | None
    net_cash_usd: Decimal
    labels: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class CutTally:
    """One cut's counts, pass rate, cash, dominant rule and median days (before the interval).

    ``complete_indicator`` and ``cash_values`` are the two series the experiment layer bootstraps,
    in start order, over the COMPLETE starts only: exactly the series the baseline evaluation
    bootstraps, so the same method (and a cut-specific seed) builds every cut's interval.
    """

    dimension: str
    label: str
    counts: Mapping[str, int]
    starts: int
    complete_starts: int
    passes: int
    passes_complete: int
    pass_probability: float | None
    complete_indicator: NDArray[np.float64]
    cash_values: NDArray[np.float64]
    mean_net_cash_usd: Decimal | None
    dominant_failure_rule: str | None
    median_days_to_terminal: float | None


@dataclass(frozen=True, slots=True)
class SessionFails:
    """The session cut of fails: where the failures happened, and by which rule."""

    rth: int
    eth: int
    non_fails: int
    by_rule: tuple[tuple[str, str, int], ...]
    """``(session, rule, fails)`` sorted by session then rule; a breach with no rule id is
    ``unnamed``."""


@dataclass(frozen=True, slots=True)
class CutsTally:
    """The per-cut tallies (every dimension, in report order) plus the session-of-fails view."""

    tallies: tuple[CutTally, ...]
    session: SessionFails


def _dominant(values: Sequence[str]) -> str | None:
    """The most frequent value, ties broken by the lexicographically smallest (deterministic)."""
    if not values:
        return None
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[0][0]


def _mean_money(values: Sequence[Decimal]) -> Decimal | None:
    """The exact mean of USD ``Decimal`` amounts at the micro-dollar, or ``None``."""
    if not values:
        return None
    return (sum(values, Decimal(0)) / len(values)).quantize(Decimal("0.000001"))


_ORDERED = {
    "regime": ("low", "mid", "high", WARMUP),
    "trend": ("up", "down", "flat", WARMUP),
    "session": ("rth", "eth", NA_SESSION),
    "roll_spans": ("spans_roll", "no_roll"),
}
"""The canonical label order of the dimensions whose labels do not sort lexicographically."""


def _ordered_labels(dimension: str, labels: set[str]) -> list[str]:
    if dimension in _ORDERED:
        order = {value: index for index, value in enumerate(_ORDERED[dimension])}
        return sorted(labels, key=lambda value: (order.get(value, len(order)), value))
    return sorted(labels)


def tally_cuts(
    observations: Sequence[CutObservation],
    *,
    dimensions: Sequence[str] = ALL_DIMENSIONS,
) -> CutsTally:
    """Aggregate the observations into one tally per (dimension, label), in report order.

    The counts are the five classes of ADR-0107 section 4; ``pass_probability`` is passes over the
    COMPLETE starts (the same denominator the baseline reports; the ``min_attempts`` gate is the
    experiment layer's). The dominant failure rule and the median days to the terminal event are
    descriptive; the mean net cash is exact ``Decimal`` at the micro-dollar.
    """
    ordered = sorted(observations, key=lambda item: item.start)
    by_dim: dict[str, dict[str, list[CutObservation]]] = {}
    for item in ordered:
        for dimension in dimensions:
            by_dim.setdefault(dimension, {}).setdefault(item.labels[dimension], []).append(item)
    tallies: list[CutTally] = []
    for dimension in dimensions:
        for label in _ordered_labels(dimension, set(by_dim.get(dimension, {}))):
            rows = by_dim[dimension][label]
            counts = dict.fromkeys(_OUTCOMES, 0)
            for row in rows:
                counts[row.outcome] += 1
            complete = [row for row in rows if row.complete]
            passes_complete = sum(1 for row in complete if row.outcome == "pass")
            indicator = np.array(
                [1.0 if row.outcome == "pass" else 0.0 for row in complete], dtype=np.float64
            )
            cash = np.array([float(row.net_cash_usd) for row in complete], dtype=np.float64)
            failures = [row.breached_rule for row in rows if row.outcome == "fail"]
            named = [rule for rule in failures if rule is not None]
            terminal_days = [
                row.days_to_terminal for row in rows if row.days_to_terminal is not None
            ]
            tallies.append(
                CutTally(
                    dimension=dimension,
                    label=label,
                    counts=counts,
                    starts=len(rows),
                    complete_starts=len(complete),
                    passes=counts["pass"],
                    passes_complete=passes_complete,
                    pass_probability=(None if not complete else passes_complete / len(complete)),
                    complete_indicator=indicator,
                    cash_values=cash,
                    mean_net_cash_usd=_mean_money([row.net_cash_usd for row in complete]),
                    dominant_failure_rule=_dominant(named),
                    median_days_to_terminal=(
                        None if not terminal_days else float(np.median(terminal_days))
                    ),
                )
            )
    return CutsTally(tallies=tuple(tallies), session=session_fails(ordered))


def session_fails(observations: Sequence[CutObservation]) -> SessionFails:
    """The session cut of fails: the counts by session and by (session, rule)."""
    by_rule: dict[tuple[str, str], int] = {}
    rth = eth = non_fails = 0
    for row in observations:
        if row.outcome != "fail":
            non_fails += 1
            continue
        session = row.labels["session"]
        if session == "rth":
            rth += 1
        elif session == "eth":
            eth += 1
        rule = row.breached_rule if row.breached_rule is not None else "unnamed"
        key = (session, rule)
        by_rule[key] = by_rule.get(key, 0) + 1
    entries = tuple((session, rule, count) for (session, rule), count in sorted(by_rule.items()))
    return SessionFails(rth=rth, eth=eth, non_fails=non_fails, by_rule=entries)


# ---------------------------------------------------------------------------------------------
# d. the partition identity (invariant I16)


def check_partition(
    tallies: Sequence[CutTally], *, pooled: Mapping[str, int], dimensions: Sequence[str]
) -> None:
    """Raise ``InvariantViolation`` if the per-cut counts do not sum to the pooled counts (I16).

    For every dimension the sum of each outcome's count over the dimension's labels must equal the
    pooled count of that outcome: every attempt carries exactly one label per dimension, so the
    cuts are a partition of the baseline's attempts and their counts must add up. The check never
    returns a boolean to be ignored.
    """
    rows = [
        CutPartitionRow(dimension=tally.dimension, label=tally.label, counts=dict(tally.counts))
        for tally in tallies
    ]
    CutPartitionIdentity().check((pooled, rows, tuple(dimensions)))

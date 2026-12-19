"""The null probe: a zero-edge ``FuturesSignalFunction``, a PROBE and never a strategy.

Its purpose is calibration, not trading: a rule with no edge by construction passes a prop firm's
evaluation with a probability that depends only on the firm's rules and costs, so that probability
measures how hard the firm is (the cross-firm null calibration). Nothing here is a trading
recommendation and no result computed from it is a statement about a strategy.

What it does, exactly:

- **one entry per eligible trade-date session**, decided on the first bar of that session that
  CLOSES at ``entry_time`` in ``America/New_York`` (default ``10:00``) — a bar is labelled by its
  end, the futures data convention — and filled by the simulator at the next bar's open, which is
  that same clock instant. A trade-date session with no bar closing at that clock has NO trade:
  the probe never enters on a later bar. On a session spanning two New York dates (a
  Monday-holiday split session, ADR-0115), the first qualifying bar is the entry and the session
  is held through its close. The trade-date sessions are the CME calendar of the signal's
  ``root`` param (default ``ES``; ``null_probe_config`` sets it for another root, and an unknown
  root is refused);
- **one contract**, long or short with probability 1/2, drawn from a ``numpy.random.Generator``
  seeded from ``(seed, trade date)``. The direction reads no market data at all, so it is identical
  for a date whatever window start, instrument price or data vintage the run has; only the seed and
  the date decide it;
- **the position is held** from the entry bar until the end of that trade-date session, and the
  score is 0 outside it (ADR-0117): on a session that opens on the evening of the previous New York
  date, the evening bars before the next entry clock carry 0, so no evening session ever sees a
  non-zero target and the next trade date starts flat whichever side it draws. Inside the session
  the score stays the entry's direction, so a bracket exit cannot re-enter the same session
  (``reentry: require_signal_reset`` sees no target change) and the session's second segment after
  a holiday halt cannot start a second trade. The trade ends at the bracket or at the run's
  declared flat clock, whichever comes first: the shipped cell sets ``session.exit_at`` to
  ``11:55`` Chicago (``12:55`` New York), five minutes before the earliest close the 2024 ES data
  shows, so the trade never spans a close — including the MLK 2024 session whose early close no
  transcribed CME schedule carries (a coverage gap the run reports, ADR-0091). On a session the
  transcribed schedule splits with a halt (a Monday holiday), the clock resolves to the first
  segment's morning and the position is flat before the halt (ADR-0115). A firm's own ``flat_by``
  rule applies on top and is the firm's to enforce.

The bracket is symmetric 1R and belongs to the run's execution policy (brackets are whole ticks of
that policy in the futures path, ADR-0093): ``stop_ticks = target_ticks = round(risk_usd /
tick_value)`` with ``risk_usd = risk_fraction * account_size_usd``. ``bracket_ticks`` computes it
and ``null_probe_config`` writes the whole run cell, so the parameters are never literals a reader
has to trust: the shipped ``examples/futures/null_probe.yaml`` is the output of
``null_probe_config(risk_fraction="0.005", account_size_usd="50000", commission_usd="2.00")``.

Without costs its expectancy is zero up to tick rounding (a 1R win for a 1R loss, 50/50). Costs make
it negative, which is the point of the calibration: the pass probability a run reports is the one a
trader with no skill would see.

Timing: a bar's decision is made at its close from bars up to and including it; the direction and
the clock read ``event_time`` only (never a price), so the signal is trivially scale invariant and
``signal_input: ratio_adjusted`` is safe.
"""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl

from crucible.core.errors import ConfigurationError
from crucible.data.cme_sessions import SessionCalendar, assign_bars
from crucible.data.continuous import calendar_for
from crucible.data.futures_specs import futures_spec
from crucible.prop.null_reference import bracket_ticks, usd_amount
from crucible.strategy_spec.models import check_clock_time

if TYPE_CHECKING:
    from collections.abc import Mapping

ENTRY_ZONE = ZoneInfo("America/New_York")
"""The probe's clock zone: the default entry time is New York's 10:00 (``America/New_York``)."""

DEFAULT_ENTRY_TIME = "10:00"
"""The default entry clock, ``HH:MM`` in ``America/New_York``."""

DEFAULT_EXIT_TIME = "11:55"
"""The default flat clock, ``HH:MM`` in Chicago on the run's session (ADR-0091, ADR-0115).

11:55 Chicago is 12:55 New York, five minutes before the earliest ES close the 2024 data shows (the
MLK session, 12:00 Chicago, whose schedule no transcribed CME table carries): a trade opened at
10:00 New York therefore always ends inside its own session, early closes included, without reading
an unsourced schedule. On a session the transcribed table splits with a halt (a Monday holiday) the
clock resolves to the first segment's morning, so the trade is flat before the halt instead of
crossing it.
"""

DEFAULT_ROOT = "ES"
"""The default root and session calendar: one ES contract is 12.50 USD per tick."""

_CONFIG_FAMILY = "examples-null-probe"
_SEED_LIMIT = 2**32
_NS = 1_000_000_000


def _seed(value: object) -> int:
    """A non-negative whole seed (never a bool, never a float)."""
    if isinstance(value, bool) or not isinstance(value, int):
        msg = (
            f"seed={value!r} ({type(value).__name__}): the probe's seed is a whole number >= 0, "
            "because the direction is drawn from numpy.random.default_rng([seed, trade date])"
        )
        raise ConfigurationError(msg)
    if not 0 <= value < _SEED_LIMIT:
        msg = f"seed={value} is outside [0, {_SEED_LIMIT}): use a non-negative 32-bit whole number"
        raise ConfigurationError(msg)
    return value


def direction_for(seed: int, trade_date: dt.date) -> int:
    """``+1`` (long) or ``-1`` (short), drawn from ``(seed, trade_date)`` and nothing else.

    The generator is a fresh ``numpy.random.default_rng([seed, trade_date.toordinal()])``, so a
    date's direction is reproducible on its own: it does not depend on the window start, on how many
    dates came before it, or on any price. A new ``Generator`` per call is the point, not waste: it
    is what makes the draw a pure function of its two arguments (no global RNG is touched).
    """
    generator = np.random.default_rng([_seed(seed), trade_date.toordinal()])
    return 1 if int(generator.integers(2)) == 1 else -1


def _probe_root(value: object) -> str:
    """The root name, upper-cased; anything but a non-empty string is refused by name."""
    if not isinstance(value, str) or not value.strip():
        msg = (
            f"root={value!r}: the null probe's root must be a non-empty CME root name (e.g. "
            f"{DEFAULT_ROOT!r}); it selects the trade-date session calendar"
        )
        raise ConfigurationError(msg)
    return value.strip().upper()


def _probe_calendar(root: str) -> SessionCalendar:
    """The CME session calendar of ``root``, with a refusal naming the covered roots."""
    try:
        return calendar_for(root)
    except ConfigurationError as exc:
        msg = (
            f"unknown null-probe root {root!r}: {exc}. Pass one of the covered roots, or omit "
            f"root to use {DEFAULT_ROOT!r}"
        )
        raise ConfigurationError(msg) from exc


def _session_entries(
    bars: pl.LazyFrame, *, seed: int, entry_time: dt.time, root: object = DEFAULT_ROOT
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Per-bar session placement and the one entry row of every eligible trade-date session.

    The probe's clock is New York's, but the trading session is the CME Globex trade date's on
    the run's root calendar (``cme_sessions``, ADR-0091; ``root`` defaults to ES and an unknown
    root is refused): a bar belongs to the session whose segment holds it, whatever New York
    calendar date its evening falls on. The bar length is not a signal parameter; 60 seconds
    places every scheduled bar of any grid because a scheduled bar ends strictly after its
    segment's open and at or before its close. Off-schedule prints (``session_index == -1``) never
    score. An eligible session is one with a bar closing at ``entry_time`` in
    ``America/New_York``; its entry is the FIRST such bar in the session. The direction is still
    drawn by ``direction_for`` from that entry bar's New York date (unchanged, ADR-0117).
    """
    root_name = _probe_root(root)
    stamps = bars.select(pl.col("event_time").cast(pl.Int64)).collect().get_column("event_time")
    calendar = _probe_calendar(root_name)
    placed = assign_bars(calendar, stamps.to_numpy(), 60)
    local = (
        pl.DataFrame(
            {
                "_row": pl.Series(np.arange(len(stamps), dtype=np.int64), dtype=pl.Int64),
                "ts": stamps,
            }
        )
        .with_columns(
            local=pl.from_epoch("ts", time_unit="ns")
            .dt.replace_time_zone("UTC")
            .dt.convert_time_zone(str(ENTRY_ZONE))
        )
        .with_columns(
            day=pl.col("local").dt.date(),
            tod=pl.col("local").dt.time(),
            session_index=pl.Series("session_index", placed.session_index, dtype=pl.Int64),
        )
    )
    candidates = (
        local.filter(
            (pl.col("session_index") >= 0) & (pl.col("tod") == pl.lit(entry_time, dtype=pl.Time))
        )
        .sort("ts")
        .unique(subset=["session_index"], keep="first", maintain_order=True)
    )
    days = candidates.get_column("day").to_list()
    entries = pl.DataFrame(
        {
            "session_index": candidates.get_column("session_index"),
            "ts": candidates.get_column("ts"),
            "day": pl.Series(days, dtype=pl.Date),
            "direction": pl.Series([direction_for(seed, day) for day in days], dtype=pl.Int64),
        },
        schema={
            "session_index": pl.Int64,
            "ts": pl.Int64,
            "day": pl.Date,
            "direction": pl.Int64,
        },
    )
    return local, entries


def probe_entries(
    bars: pl.LazyFrame, *, seed: int, entry_time: dt.time, root: object = DEFAULT_ROOT
) -> pl.DataFrame:
    """One row per eligible trade-date session: its entry bar's New York date and direction.

    A trade-date session is eligible when the bar series holds a bar closing exactly at
    ``entry_time`` in ``America/New_York`` (a bar's label is its END, ADR-0091). The session's
    entry is the FIRST such bar in the session (a holiday split session spanning two New York
    dates enters on the first one), and ``day`` is that bar's New York date, the date
    ``direction_for(seed, day)`` is drawn from. A session without such a bar has no row and
    therefore no trade; a later bar never stands in for it. ``root`` selects the CME session
    calendar (default ``ES``; an unknown root is refused).
    """
    _, entries = _session_entries(bars, seed=seed, entry_time=entry_time, root=root)
    return entries.select("day", "direction").sort("day")


def null_probe_signal(bars: pl.LazyFrame, params: Mapping[str, object]) -> pl.LazyFrame:
    """The probe's signed score for every bar (0 outside an entry's trade-date session).

    ``params``: ``seed`` (whole number >= 0, default 1), ``entry_time`` (``HH:MM`` in
    ``America/New_York``, default ``10:00``) and ``root`` (the CME root whose session calendar
    places the bars, default ``ES``; an unknown root is refused). Unknown keys are refused: a
    typo such as ``entrytime`` would otherwise run with the default clock and be reported as the
    probe's result. Returns ``ts`` (Int64, the bar's ``event_time``) and ``score`` (+1, -1 or 0)
    for EVERY bar: 0 is flat, never null. The score is the entry's direction from the session's
    entry bar through the session's close and 0 before it and outside the session (ADR-0117), so
    an evening session opening on the same New York date never sees a non-zero target and a
    bracket exit cannot re-enter the same trade-date session.
    """
    allowed = {"seed", "entry_time", "root"}
    unknown = sorted(set(params) - allowed)
    if unknown:
        msg = (
            f"unknown null-probe parameter(s) {unknown}: the probe takes {sorted(allowed)} (the "
            "risk cell is the execution policy's bracket, written by null_probe_config)"
        )
        raise ConfigurationError(msg)
    seed = _seed(params.get("seed", 1))
    raw_clock = params.get("entry_time", DEFAULT_ENTRY_TIME)
    if not isinstance(raw_clock, str):
        msg = f"entry_time={raw_clock!r} must be a string 'HH:MM' in America/New_York"
        raise ConfigurationError(msg)
    check_clock_time(raw_clock, "entry_time")
    entry_time = dt.time.fromisoformat(raw_clock)
    local, entries = _session_entries(
        bars, seed=seed, entry_time=entry_time, root=params.get("root", DEFAULT_ROOT)
    )
    return (
        local.join(
            entries.select(
                pl.col("session_index"),
                pl.col("ts").alias("entry_ts"),
                "direction",
            ),
            on="session_index",
            how="left",
        )
        .with_columns(
            score=pl.when(pl.col("direction").is_not_null() & (pl.col("ts") >= pl.col("entry_ts")))
            .then(pl.col("direction"))
            .otherwise(pl.lit(0, dtype=pl.Int64))
            .cast(pl.Int64)
        )
        .sort("_row")
        .select(pl.col("ts"), "score")
        .lazy()
    )


null_probe_signal.scale_invariant = True  # type: ignore[attr-defined]
"""The score reads no price at all (only the bar's clock), so it survives any price factor."""


def null_probe_config(
    *,
    risk_fraction: object,
    account_size_usd: object,
    start: dt.date,
    end: dt.date,
    commission_usd: object,
    seed: int = 1,
    entry_time: str = DEFAULT_ENTRY_TIME,
    exit_time: str = DEFAULT_EXIT_TIME,
    root: str = DEFAULT_ROOT,
    name: str = "null-probe",
    family: str = _CONFIG_FAMILY,
) -> dict[str, object]:
    """One whole probe run cell: the account, its 1R bracket, the signal and the session rules.

    The parameters are the probe's: ``risk_fraction`` and ``account_size_usd`` set the bracket
    (``bracket_ticks``), ``seed``/``entry_time`` set the signal, ``exit_time`` is the trade's flat
    clock on the run's session clock (``HH:MM`` Chicago, ADR-0091), ``root`` supplies the tick
    value AND the CME session calendar the signal places the bars on (the signal's ``root``
    param; it is written only when it differs from the default ES, so existing ES configs stay
    byte-identical), and ``commission_usd`` is the run's own per-side commission (a firm's ruleset
    replaces it in a prop evaluation; the run itself needs one because a zero commission is
    silently optimistic).

    ``session.exit_at`` is used instead of ``flat_by_close`` on purpose: a flat-by-close exit reads
    the CME schedule, and the MLK 2024 session's early close (12:00 Chicago in the data) is a window
    no transcribed schedule carries, so the table's 16:00 guess would look for a final bar that does
    not exist. A clock inside every close of the data year needs no such guess; 11:55 Chicago is
    five minutes before the earliest one. The clock resolves on the session's own segments
    (ADR-0115), so on a halt-split holiday session the trade is flat before the halt.
    ``allow_unverified_sessions`` admits that handful of unsourced windows and every attempt reports
    them as a coverage gap.

    Returns a futures-run mapping, ready for ``parse_futures_config`` or YAML.
    """
    spec = futures_spec(root)
    if spec.currency != "USD":
        msg = f"root {spec.root} prices in {spec.currency}: the probe's risk is USD"
        raise ConfigurationError(msg)
    ticks = bracket_ticks(
        risk_fraction=risk_fraction,
        account_size_usd=account_size_usd,
        tick_value_usd=spec.tick_value,
    )
    capital = usd_amount(account_size_usd, "account_size_usd")
    commission = usd_amount(commission_usd, "commission_usd")
    if commission <= 0:
        msg = (
            f"commission_usd={commission_usd!r} must be > 0: a zero per-side commission is a "
            "silently optimistic cost, and a firm's ruleset is what replaces this placeholder"
        )
        raise ConfigurationError(msg)
    check_clock_time(exit_time, "exit_time")
    check_clock_time(entry_time, "entry_time")
    entry, exit_ = dt.time.fromisoformat(entry_time), dt.time.fromisoformat(exit_time)
    # New York is always one hour ahead of Chicago, so the entry on the session clock is entry - 1h
    entry_chicago = (entry.hour * 60 + entry.minute - 60) % (24 * 60)
    if exit_.hour * 60 + exit_.minute <= entry_chicago:
        msg = (
            f"exit_time={exit_time!r} (Chicago) is not after the entry clock "
            f"{entry_time!r} (New York, i.e. {entry_chicago // 60:02d}:{entry_chicago % 60:02d} "
            "Chicago): the probe's trade must span the entry. The shipped cell is 10:00 New York "
            "and 11:55 Chicago (12:55 New York)"
        )
        raise ConfigurationError(msg)
    strategy_params: dict[str, object] = {"seed": _seed(seed), "entry_time": entry_time}
    if spec.root != DEFAULT_ROOT:
        strategy_params["root"] = spec.root
    return {
        "kind": "futures_run",
        "run": {"name": name, "family": family},
        "root": spec.root,
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "strategy": {
            "entrypoint": "examples.null_probe.futures_signal:null_probe_signal",
            "params": strategy_params,
        },
        "capital": str(capital),
        "costs": {"commission": str(commission)},
        "execution": {"stop_ticks": ticks, "target_ticks": ticks},
        "session": {"exit_at": exit_time, "allow_unverified_sessions": True},
    }


__all__ = [
    "DEFAULT_ENTRY_TIME",
    "DEFAULT_EXIT_TIME",
    "ENTRY_ZONE",
    "bracket_ticks",
    "direction_for",
    "null_probe_config",
    "null_probe_signal",
    "probe_entries",
]

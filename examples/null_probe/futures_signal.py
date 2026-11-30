"""The null probe: a zero-edge ``FuturesSignalFunction``, a PROBE and never a strategy.

Its purpose is calibration, not trading: a rule with no edge by construction passes a prop firm's
evaluation with a probability that depends only on the firm's rules and costs, so that probability
measures how hard the firm is (the cross-firm null calibration). Nothing here is a trading
recommendation and no result computed from it is a statement about a strategy.

What it does, exactly:

- **one entry per eligible session**, decided on the bar that CLOSES at ``entry_time`` in
  ``America/New_York`` (default ``10:00``) — a bar is labelled by its end, the futures data
  convention — and filled by the simulator at the next bar's open, which is that same clock
  instant. A session with no bar closing at that clock has NO trade: the probe never enters on a
  later bar;
- **one contract**, long or short with probability 1/2, drawn from a ``numpy.random.Generator``
  seeded from ``(seed, trade date)``. The direction reads no market data at all, so it is identical
  for a date whatever window start, instrument price or data vintage the run has; only the seed and
  the date decide it;
- **the position is held** from the entry bar until the end of that New York calendar date, so a
  bracket exit cannot re-enter the same session (``reentry: require_signal_reset`` sees no target
  change) and the next session starts flat. The trade ends at the bracket or at the run's declared
  flat clock, whichever comes first: the shipped cell sets ``session.exit_at`` to ``11:55``
  Chicago (``12:55`` New York), five minutes before the earliest close the 2024 ES data shows, so
  the trade never spans a close — including the MLK 2024 session whose early close no transcribed
  CME schedule carries (a coverage gap the run reports, ADR-0091). A firm's own ``flat_by`` rule
  applies on top and is the firm's to enforce.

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
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl

from crucible.core.errors import ConfigurationError
from crucible.data.futures_specs import futures_spec
from crucible.strategy_spec.models import check_clock_time

if TYPE_CHECKING:
    from collections.abc import Mapping

ENTRY_ZONE = ZoneInfo("America/New_York")
"""The probe's clock zone: the default entry time is New York's 10:00 (``America/New_York``)."""

DEFAULT_ENTRY_TIME = "10:00"
"""The default entry clock, ``HH:MM`` in ``America/New_York``."""

DEFAULT_EXIT_TIME = "11:55"
"""The default flat clock, ``HH:MM`` on the run's Chicago trade-date clock (ADR-0091).

11:55 Chicago is 12:55 New York, five minutes before the earliest ES close the 2024 data shows (the
MLK session, 12:00 Chicago, whose schedule no transcribed CME table carries): a trade opened at
10:00 New York therefore always ends inside its own session, early closes included, without reading
an unsourced schedule.
"""

DEFAULT_ROOT = "ES"
"""The default root: one ES contract is 12.50 USD per tick."""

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


def _money(value: object, what: str) -> Decimal:
    """An exact decimal from the string a human wrote (a float goes through its ``repr``)."""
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


def direction_for(seed: int, trade_date: dt.date) -> int:
    """``+1`` (long) or ``-1`` (short), drawn from ``(seed, trade_date)`` and nothing else.

    The generator is a fresh ``numpy.random.default_rng([seed, trade_date.toordinal()])``, so a
    date's direction is reproducible on its own: it does not depend on the window start, on how many
    dates came before it, or on any price. A new ``Generator`` per call is the point, not waste: it
    is what makes the draw a pure function of its two arguments (no global RNG is touched).
    """
    generator = np.random.default_rng([_seed(seed), trade_date.toordinal()])
    return 1 if int(generator.integers(2)) == 1 else -1


def bracket_ticks(
    *,
    risk_fraction: object,
    account_size_usd: object,
    tick_value_usd: object,
) -> int:
    """The 1R bracket in whole ticks: ``round(risk_fraction * account_size_usd / tick_value)``.

    Half a tick rounds UP (``ROUND_HALF_UP``), the direction that risks the extra half tick rather
    than hiding it. A result below one tick is refused by name: a bracket narrower than the tick
    grid is not a trade the probe can express, and silently trading one tick would misstate R.

    Units: ``risk_fraction`` is a fraction of the account (0.005 is half a percent),
    ``account_size_usd`` and ``tick_value_usd`` are USD. Exactness: Decimal throughout (a float is
    read through its ``repr``), so 50,000 x 0.5 % / 12.50 is 20 ticks, never 19.999999.
    """
    fraction = _money(risk_fraction, "risk_fraction")
    account = _money(account_size_usd, "account_size_usd")
    tick_value = _money(tick_value_usd, "tick_value_usd")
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


def probe_entries(bars: pl.LazyFrame, *, seed: int, entry_time: dt.time) -> pl.DataFrame:
    """One row per eligible session: its New York date and the direction drawn for it.

    A session is eligible when the bar series holds a bar labelled exactly at ``entry_time`` in
    ``America/New_York``. A bar's label is its END (the futures data convention, ADR-0091), so that
    bar is the one covering ``[entry_time - one bar, entry_time)`` and the simulator fills the
    target at the next bar's open, the ``entry_time`` instant itself. A session without such a bar
    has no row and therefore no trade; a later bar never stands in for it.
    """
    local = (
        bars.select(pl.col("event_time").cast(pl.Int64))
        .with_columns(
            local=pl.from_epoch("event_time", time_unit="ns")
            .dt.replace_time_zone("UTC")
            .dt.convert_time_zone(str(ENTRY_ZONE))
        )
        .with_columns(day=pl.col("local").dt.date(), tod=pl.col("local").dt.time())
        .collect()
    )
    stamps = local.filter(pl.col("tod") == pl.lit(entry_time, dtype=pl.Time)).select("day").unique()
    dates = stamps.get_column("day").to_list()
    return pl.DataFrame(
        {
            "day": pl.Series(dates, dtype=pl.Date),
            "direction": pl.Series([direction_for(seed, day) for day in dates], dtype=pl.Int64),
        },
        schema={"day": pl.Date, "direction": pl.Int64},
    ).sort("day")


def null_probe_signal(bars: pl.LazyFrame, params: Mapping[str, object]) -> pl.LazyFrame:
    """The probe's signed one-contract score for every bar (0 outside an entry's own session).

    ``params``: ``seed`` (whole number >= 0, default 1) and ``entry_time`` (``HH:MM`` in
    ``America/New_York``, default ``10:00``). Unknown keys are refused: a typo such as
    ``entrytime`` would otherwise run with the default clock and be reported as the probe's result.
    Returns ``ts`` (Int64, the bar's ``event_time``) and ``score`` (+1, -1 or 0) for EVERY bar: 0
    is flat, never null.
    """
    allowed = {"seed", "entry_time"}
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
    entries = probe_entries(bars, seed=seed, entry_time=entry_time)
    scored = (
        bars.select(pl.col("event_time").cast(pl.Int64))
        .with_columns(
            local=pl.from_epoch("event_time", time_unit="ns")
            .dt.replace_time_zone("UTC")
            .dt.convert_time_zone(str(ENTRY_ZONE))
        )
        .with_columns(day=pl.col("local").dt.date(), tod=pl.col("local").dt.time())
        .join(entries.lazy(), on="day", how="left")
        .with_columns(
            score=pl.when(
                pl.col("direction").is_not_null()
                & (pl.col("tod") >= pl.lit(entry_time, dtype=pl.Time))
            )
            .then(pl.col("direction"))
            .otherwise(pl.lit(0, dtype=pl.Int64))
            .cast(pl.Int64)
        )
        .select(pl.col("event_time").alias("ts"), "score")
    )
    return scored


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
    value, and ``commission_usd`` is the run's own per-side commission (a firm's ruleset replaces
    it in a prop evaluation; the run itself needs one because a zero commission is silently
    optimistic).

    ``session.exit_at`` is used instead of ``flat_by_close`` on purpose: a flat-by-close exit reads
    the CME schedule, and the MLK 2024 session's early close (12:00 Chicago in the data) is a window
    no transcribed schedule carries, so the table's 16:00 guess would look for a final bar that does
    not exist. A clock inside every close of the data year needs no such guess; 11:55 Chicago is
    five minutes before the earliest one. ``allow_unverified_sessions`` admits that handful of
    unsourced windows and every attempt reports them as a coverage gap.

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
    capital = _money(account_size_usd, "account_size_usd")
    commission = _money(commission_usd, "commission_usd")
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
    return {
        "kind": "futures_run",
        "run": {"name": name, "family": family},
        "root": spec.root,
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "strategy": {
            "entrypoint": "examples.null_probe.futures_signal:null_probe_signal",
            "params": {"seed": _seed(seed), "entry_time": entry_time},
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

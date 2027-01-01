"""The futures run: one config in, one sealed artifact and one registered trial out (ADR-0095).

``run_futures`` is the whole futures pipeline behind one call: read the four datasets of a
continuous build (ADR-0086), cut them to a window of Globex trade dates on the CME session
calendar (ADR-0091), decide signed whole-contract targets with the signal bridge
(``futures_targets``), simulate them with ``simulate_futures`` (ADR-0090), and write the artifact:
per-bar marks, the daily ledger, fills, rolls, ``config.yaml``, ``metrics.json`` and a manifest that
says exactly what was assumed.

Three things are enforced here rather than documented:

- **determinism**: nothing in a result file reads the wall clock (the only time is the seal's
  ``created_at``, added by ``seal_artifact``) and every frame is written in a stable order, so the
  same config and the same datasets reproduce byte-identical Parquet and the same ``artifact_id``;
- **the ledger balances**: ``check_daily_ledger`` runs before anything is written, and a broken
  identity refuses the run instead of shipping a plausible-looking file;
- **the trial is counted**: the run registers itself in the root's trial registry before sealing,
  because a statistic from a run whose siblings are not counted cannot be read (ADR-0008).

``statistics`` (C6a, ADR-0103) makes the run report inferential numbers: after the simulation the
run builds the daily returns on its FIXED capital (``futures_stats.daily_returns``), records its
per-period Sharpe and its `CND-` candidate id in the trial registry, and then reports the Sharpe
(per period and annualized), the mean daily return, PSR, DSR (deflated by the family's
``total_trials``) and — for a DSL expression — the information coefficient, each with its seeded
bootstrap interval or its reason for being null. The manifest's ``statistics`` block records the
returns convention, the annualization, the bootstrap recipe, the trial counts, the candidate id and
the session counts, so no Sharpe travels without the evidence AGENTS.md §9 demands.

``fidelity`` (C5a, ADR-0100) makes the run read a coarser, cheaper version of the same series: a
resolution of ``5m``/``15m`` aggregates both series causally (``crucible.data.resample``) BEFORE
the bridge sees them, so the bar length downstream is 60 x the resolution and a decision at a close
still reads only bars that had closed; ``cost_detail: commission_only`` charges commission and fees
only and records the optimism.

``window.warmup_trade_dates`` (C5b, ADR-0101) makes the run READ the Globex trade dates immediately
before the window to compute the signal and then DROP them (``_prepare`` -> ``_subset``): the run
decides the first window bars with real history instead of starting flat, and the simulated window
stays ``[start, end]``, so no fill, mark, ledger row, position or roll comes from the warm-up. With
``0`` the extended and the window series are the same frame and the run is exactly the one above.

The run id is ``FUT-`` + a SHA-256 over the config hash, the four dataset content hashes, the
session calendar's table hash, the contract-spec table hash and the simulator version: the same
id exactly when the same inputs would be simulated the same way. The run directory is the id, and
an existing one is refused unless ``overwrite`` is set.

Units: ``capital`` and every ``*_usd`` value in USD, prices in points, times UTC int64 ns, the
window in Globex trade dates.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, cast

import numpy as np
import polars as pl

from crucible.core.errors import ConfigurationError, DataQualityError, InvariantViolation
from crucible.core.stats import is_degenerate_returns, per_period_sharpe
from crucible.core.types import NS_PER_S, DatasetId, TimestampNs
from crucible.data.cme_sessions import session_trade_dates, table_summary
from crucible.data.continuous import calendar_for
from crucible.data.contracts import ROLL_SCHEMA
from crucible.data.futures_specs import futures_spec, spec_table_hash
from crucible.data.resample import resample_session_bars
from crucible.data.store import ParquetDataStore, price_basis_of
from crucible.data.vault import refuse_protected_window
from crucible.dsl.compile import CompiledSignal
from crucible.execution.futures_sim import SIMULATOR_VERSION, simulate_futures
from crucible.experiments.artifact_id import read_seal, seal_artifact, write_manifest
from crucible.experiments.futures_artifacts import (
    MARKING_POLICY,
    UNHEDGED_MARK_NOTE,
    build_daily,
    build_fills,
    build_marks,
    build_metrics,
    build_rolls,
    check_daily_ledger,
    count_round_trips,
)
from crucible.experiments.futures_compare import config_comparison_key
from crucible.experiments.futures_config import (
    BAR_SECONDS,
    FuturesRunConfig,
    candidate_id,
    canonical_futures_yaml,
    futures_config_hash,
)
from crucible.experiments.futures_signals import DatasetRef, FuturesSignalFunction, futures_targets
from crucible.experiments.futures_stats import (
    InformationCoefficient,
    daily_returns,
    futures_statistics,
    information_coefficient,
    no_information_coefficient,
)
from crucible.experiments.futures_trials import (
    DailySeries,
    OwnerSeries,
    futures_effective_trials,
    supplementary_block,
)
from crucible.experiments.futures_verdict import (
    FuturesVerdictInputs,
    futures_verdict,
    total_trials_for,
)
from crucible.experiments.futures_verdict_context import (
    VaultEvaluationContext,
    home_wide_dsr,
)
from crucible.experiments.runner import import_entrypoint
from crucible.strategy_spec.models import parse_spec
from crucible.validation.trial_registry import DuckDBTrialRegistry

if TYPE_CHECKING:
    from collections.abc import Mapping

    from numpy.typing import NDArray

    from crucible.data.cme_sessions import SessionCalendar
    from crucible.data.futures_specs import FuturesContractSpec
    from crucible.data.interfaces import DatasetManifest
    from crucible.strategy_spec.models import StrategySpec

RUN_ID_PREFIX = "FUT-"
RUN_ID_HEX = 16
"""Hex digits of the SHA-256 kept in the run id (64 bits: collisions are negligible at this
scale, and the artifact id carries the stricter identity)."""

SCHEMA_VERSION = 1
"""Version of this artifact layout (its file set and column set)."""

MODE = "futures"
"""The trial registry's ``mode`` for a futures run (neither optimization nor evaluation: the run
is one evaluation of one config, and the registry counts it as a trial, ADR-0008)."""

DATASET_ROLES = ("execution", "signal", "rolls", "raw")
"""The four roles, in the fixed order the run id hashes them."""

RESULT_FILES = (
    "config.yaml",
    "daily.parquet",
    "fills.parquet",
    "marks.parquet",
    "metrics.json",
    "rolls.parquet",
)
"""The result files of a run directory (the artifact digest covers exactly these)."""

_NS_PER_DAY = 86_400 * NS_PER_S
"""Nanoseconds in one trade date: the period a futures run's per-period Sharpe is measured
at (its returns are daily, ADR-0103 decision 1), recorded in the registry's ``period_ns``."""

_RAW_COLUMNS = ("symbol", "event_time", "open", "high", "low", "close")


@dataclass(frozen=True, slots=True)
class FuturesRunResult:
    """What a finished run hands back. ``summary`` is JSON-ready (decimals as strings)."""

    run_dir: Path
    run_id: str
    artifact_id: str
    trial_count: int
    summary: dict[str, object]
    verdict: dict[str, object] | None = None


# ---------------------------------------------------------------------------------------------
# a. the datasets


def _manifest(store: ParquetDataStore, store_root: Path, name: str, role: str) -> DatasetManifest:
    """The dataset's manifest, refusing a dataset the store does not hold."""
    if not (store_root / name / "manifest.json").is_file():
        msg = (
            f"dataset {name!r} (role {role}) is not in the store {store_root}: no manifest.json "
            "there. Build the continuous futures datasets with `crucible data build` (ADR-0086), "
            "or point the run at the store that holds them"
        )
        raise DataQualityError(msg)
    return store.manifest(DatasetId(name))


def _adjustment(role: str, name: str, manifest: DatasetManifest, basis: str) -> str:
    """The ``adjustment=`` token of the dataset's ``source`` (``none`` for a raw series)."""
    for part in manifest.source.split(";"):
        key, _, value = part.partition("=")
        if key.strip() == "adjustment" and value.strip():
            return value.strip()
    if basis == "raw":
        return "none"
    msg = (
        f"dataset {name!r} (role {role}) declares price_basis={basis!r} but its manifest source "
        f"names no adjustment= token ({manifest.source!r}): the run cannot say which adjustment "
        "made these prices. Rebuild the series with `crucible data build` (it writes "
        "adjustment=ratio for the ratio-adjusted series, ADR-0086)"
    )
    raise DataQualityError(msg)


def _dataset_ref(role: str, name: str, manifest: DatasetManifest) -> DatasetRef:
    """What the manifest says about a dataset: the run records this, never the data.

    The execution series, the raw per-contract bars and the rolls table are the contracts' own
    traded prices by construction (``price_basis=raw``): the execution series must declare it,
    because the signal path's guards are built on that declaration, and the other two default to
    it when they say nothing. The signal series may be either and is checked against
    ``signal.input`` by the bridge (ADR-0086, decision 8).
    """
    declared = price_basis_of(manifest)
    if declared is None and role in ("execution", "signal"):
        msg = (
            f"dataset {name!r} (role {role}) does not declare its price basis: its manifest "
            f"source ({manifest.source!r}) has no price_basis=raw|adjusted. The futures path "
            "needs to know whether it is reading traded prices or a research series; rebuild it "
            "with `crucible data build` (ADR-0086)"
        )
        raise DataQualityError(msg)
    basis = declared if declared is not None else "raw"
    if role in ("execution", "rolls", "raw") and basis != "raw":
        msg = (
            f"dataset {name!r} (role {role}) declares price_basis={basis!r}, but the {role} rows "
            "must be the contracts' own traded prices (price_basis=raw): fills, P&L and the "
            "causal roll legs are computed on them, and an adjusted series has no execution "
            "prices (ADR-0086). Use the unadjusted continuous series and the raw per-contract "
            "bars"
        )
        raise DataQualityError(msg)
    return DatasetRef(
        dataset=name,
        content_hash=manifest.content_hash,
        price_basis="raw" if basis == "raw" else "adjusted",
        adjustment=_adjustment(role, name, manifest, basis),
    )


def window_trade_bounds(
    calendar: SessionCalendar,
    window_start: dt.date,
    window_end: dt.date,
) -> tuple[dt.date, dt.date]:
    """First and last Globex trade dates inside ``[window_start, window_end]``, inclusive.

    Refuses a reversed window, a window reaching outside the calendar coverage, and a window
    that holds no trade date at all (for example a single holiday or weekend). Both returned
    bounds lie inside the requested window, so a holiday at either end never moves a bound out
    of it; a plain futures run accepts a holiday or weekend end for this reason.
    """
    if window_end < window_start:
        msg = f"window [{window_start}, {window_end}] is empty: its end is before its start"
        raise ConfigurationError(msg)
    if window_start < calendar.first or window_end > calendar.last:
        msg = (
            f"{calendar.root} window [{window_start}, {window_end}] reaches outside the CME "
            f"session calendar {calendar.table.version} coverage [{calendar.first}, "
            f"{calendar.last}]"
        )
        raise ConfigurationError(msg)
    first = window_start
    while first <= window_end and not calendar.is_trade_date(first):
        first += dt.timedelta(days=1)
    if first > window_end:
        msg = (
            f"window [{window_start}, {window_end}] holds no {calendar.root} Globex trade date: "
            "a window must include at least one trade date"
        )
        raise ConfigurationError(msg)
    last = window_end
    while last >= first and not calendar.is_trade_date(last):
        last -= dt.timedelta(days=1)
    return first, last


def _horizon_ns(config: FuturesRunConfig) -> int:
    """The last instant a run of this window can read: the CLOSE of the window's last trade date.

    It used to be the open-ended sentinel, which is a run-level read rather than a strategy
    read; it is now the window's own horizon, so the futures holdout vault can admit a run that
    stops before its start (ADR-0105). A non-trade-date end (holiday or weekend) uses the last
    Globex trade date on or before it inside the window; a window with no trade date is refused.
    A bar of the window cannot be later than that close, so the rows read are the same ones,
    and rolls and raw per-contract bars carry ``available_at == event_time``.
    """
    calendar: SessionCalendar = calendar_for(config.root)
    _, last_trade = window_trade_bounds(calendar, config.window.start, config.window.end)
    return int(calendar.session(last_trade).close_ns)


def _read(store: ParquetDataStore, name: str, horizon_ns: int) -> pl.LazyFrame:
    """Every row of a dataset up to the run's horizon: a run-level read, not a strategy read (the
    window is cut from trade dates below, and the bridge decides bar by bar)."""
    return store.read(DatasetId(name), TimestampNs(horizon_ns))


# ---------------------------------------------------------------------------------------------
# b. the window


@dataclass(frozen=True, slots=True)
class _Bars:
    """The bars a run simulates: the rows kept, their trade dates and their schedule flags."""

    execution: pl.DataFrame
    trade_dates: pl.Series
    on_schedule: pl.Series

    @property
    def first_ns(self) -> int:
        return int(self.execution["event_time"][0])

    @property
    def last_ns(self) -> int:
        return int(self.execution["event_time"][-1])


def _window_bars(
    config: FuturesRunConfig,
    calendar: SessionCalendar,
    execution_all: pl.DataFrame,
    bar_seconds: int | None = None,
    start: dt.date | None = None,
) -> _Bars:
    """Keep the bars whose Globex trade date is in ``[first, window.end]`` (refusing an empty
    selection), ``first`` being ``start`` when given and ``window.start`` otherwise.

    ``bar_seconds``: the length of the bars in ``execution_all`` (``None``: the run's own fidelity
    grid). The bar length is what places a bar in its scheduled segment, so the one-minute source
    window is measured with ``BAR_SECONDS`` even when the run simulates coarser bars. ``start``:
    an earlier first trade date, used only to read the signal's warm-up (ADR-0101 decision 1); the
    rows it adds are dropped before the simulator (``_subset``).
    """
    step = config.fidelity.bar_seconds if bar_seconds is None else bar_seconds
    first = config.window.start if start is None else start
    days, on_schedule = session_trade_dates(calendar, execution_all["event_time"].to_numpy(), step)
    date_series = pl.Series("trade_date", days).cast(pl.Date)
    keep = pl.Series(
        "keep",
        np.asarray(date_series >= first) & np.asarray(date_series <= config.window.end),
        dtype=pl.Boolean,
    )
    if not bool(keep.any()):
        msg = (
            f"no bar of the execution dataset {config.datasets.execution} falls on a Globex "
            f"trade date in [{first}, {config.window.end}]: the window is a range "
            "of trade dates, inclusive. Widen the window or check the dataset's dates"
        )
        raise DataQualityError(msg)
    return _Bars(
        execution=execution_all.filter(keep).sort("event_time"),
        trade_dates=date_series.filter(keep),
        on_schedule=pl.Series("on_schedule", on_schedule, dtype=pl.Boolean).filter(keep),
    )


def _subset(bars: _Bars, mask: NDArray[np.bool_]) -> _Bars:
    """The rows of ``bars`` where ``mask`` is true (the warm-up drop, ADR-0101 decision 1)."""
    keep = pl.Series("keep", mask, dtype=pl.Boolean)
    return _Bars(
        execution=bars.execution.filter(keep),
        trade_dates=bars.trade_dates.filter(keep),
        on_schedule=bars.on_schedule.filter(keep),
    )


def _warmup_trade_dates(
    config: FuturesRunConfig, calendar: SessionCalendar, execution_all: pl.DataFrame
) -> tuple[dt.date, ...]:
    """The ``window.warmup_trade_dates`` Globex trade dates immediately before ``window.start``.

    The candidates are the dataset's trade dates with at least one on-schedule bar, measured on the
    one-minute grid (``BAR_SECONDS``): a bar's trade date and its schedule flag do not change when
    a coarser resolution aggregates it, so the set is the same one a resampled run would select.
    Refuses a request the dataset cannot honour (fewer trade dates before the window than asked
    for) rather than silently warming up less than the config asked.
    """
    wanted = config.window.warmup_trade_dates
    if wanted == 0:
        return ()
    days, on_schedule = session_trade_dates(
        calendar, execution_all["event_time"].to_numpy(), BAR_SECONDS
    )
    frame = pl.DataFrame(
        {
            "trade_date": pl.Series("trade_date", days).cast(pl.Date),
            "on_schedule": pl.Series("on_schedule", on_schedule, dtype=pl.Boolean),
        }
    )
    prior = frame.filter(pl.col("on_schedule") & (pl.col("trade_date") < config.window.start))
    available = sorted(set(prior["trade_date"].to_list()))
    if len(available) < wanted:
        msg = (
            f"window.warmup_trade_dates = {wanted}, but the execution dataset "
            f"{config.datasets.execution} holds only {len(available)} Globex trade date(s) with "
            f"on-schedule bars before window.start {config.window.start}. A warm-up is past data "
            "the run reads before the window, so the dataset must reach that far back: extend the "
            "dataset, move window.start later, or lower warmup_trade_dates"
        )
        raise DataQualityError(msg)
    return tuple(available[-wanted:])


def _signal_warmup_required(strategy: object) -> int | None:
    """The bars an expression needs up to and including the bar it decides at, or ``None``.

    A compiled DSL expression reports the leading rows that are null by construction
    (``CompiledSignal.warmup_bars``, from its bound windows: ``ts_zscore(close, 60)`` needs 59 rows
    of history, so 60 bars including the deciding one). A spec or a Python ``FuturesSignalFunction``
    declares no warm-up, so only the run's explicit ``warmup_trade_dates`` applies to them and no
    requirement is checked (ADR-0101 decision 1).
    """
    if not isinstance(strategy, CompiledSignal):
        return None
    return strategy.warmup_bars + 1


def _window_signal(signal: pl.DataFrame, bars: _Bars) -> pl.DataFrame:
    """The signal frame's rows for exactly the kept bars (same event_times, same order)."""
    return signal.filter(pl.col("event_time").is_in(bars.execution["event_time"].to_list())).sort(
        "event_time"
    )


def _resampled(
    config: FuturesRunConfig, calendar: SessionCalendar, frame: pl.DataFrame, what: str
) -> tuple[pl.DataFrame, int, int]:
    """``frame`` aggregated to the run's fidelity resolution, with its resampling counts.

    ``fidelity.resolution = 1m`` is the identity (the stored series, nothing dropped, no bucket
    clipped). A coarser resolution aggregates the one-minute bars causally
    (``resample_session_bars``): a bucket never spans a maintenance break or a session boundary, an
    off-schedule bar is not aggregated and is counted, and a bucket with no constituent produces no
    bar. ``what`` names the frame in refusals.

    A bucket CLIPPED by a session's open or close (``partial``) refuses a coarser run: the session
    rules (``flat_by_close``, ``exit_at``) are evaluated on a bar grid that starts at the
    session's scheduled open, and a clipped bucket is off that grid, so the run would either treat
    a tradable bucket as off schedule or pick the wrong final bar. No CME Globex session of this
    table opens or closes off a 5- or 15-minute boundary, so this is a guard, not a limit.
    """
    if not config.fidelity.resampled:
        return frame, 0, 0
    try:
        result = resample_session_bars(
            frame, calendar=calendar, minutes=config.fidelity.minutes, source_seconds=BAR_SECONDS
        )
    except DataQualityError as exc:
        msg = f"the {what} series cannot be resampled to {config.fidelity.resolution}: {exc}"
        raise DataQualityError(msg) from exc
    if result.partial_buckets:
        clipped = result.bars.filter(pl.col("partial"))["event_time"].to_list()
        msg = (
            f"the {what} series has {len(clipped)} {config.fidelity.resolution} bucket(s) clipped "
            f"by a session open or close (first: event_time={int(clipped[0])} ns): the session "
            "rules are evaluated on a grid anchored at the session's scheduled open, so a run "
            "cannot simulate a clipped bucket honestly. Use resolution=1m for this window, or "
            "fix the session schedule"
        )
        raise DataQualityError(msg)
    return result.bars, result.dropped_off_schedule, result.partial_buckets


def _window_rolls(config: FuturesRunConfig, rolls_all: pl.DataFrame, bars: _Bars) -> pl.DataFrame:
    """The rolls that become effective inside the window and are decided inside it.

    ``effective_trade_date`` is the first trade date of the new contract, so a roll effective on
    the window's first day happened before it and cannot be executed here (the series already
    holds the new contract at the first bar). A roll whose decision bar lies at or after the last
    kept bar switches the series after the window: it is not simulated either. What remains is
    exactly the set of switches ``simulate_futures`` must be able to execute.
    """
    effective = pl.col("effective_trade_date").str.to_date("%Y-%m-%d")
    return rolls_all.filter(
        (effective > config.window.start)
        & (effective <= config.window.end)
        & (pl.col("event_time") > bars.first_ns)
        & (pl.col("event_time") < bars.last_ns)
    ).select(list(ROLL_SCHEMA))


def _window_raw(raw_all: pl.DataFrame, bars: _Bars) -> pl.DataFrame:
    """The raw per-contract bars from the day before the window to its last bar: enough for every
    causal roll leg, and not the whole contract history."""
    return raw_all.filter(
        pl.col("event_time").is_between(bars.first_ns - _NS_PER_DAY, bars.last_ns)
    ).sort("event_time")


# ---------------------------------------------------------------------------------------------
# c. the strategy


def _strategy(
    config: FuturesRunConfig,
) -> StrategySpec | FuturesSignalFunction | CompiledSignal:
    """The spec (parsed), the compiled DSL expression or the imported signal function."""
    if config.strategy.spec is not None:
        return parse_spec(config.strategy.spec)
    if config.strategy.expression is not None:
        # compiled with the config's params and signal role: the ids land in the manifest record
        return config.strategy.compiled_signal(config.signal.input)
    entrypoint = config.strategy.entrypoint
    assert entrypoint is not None  # guaranteed by the config's exactly-one rule
    candidate = import_entrypoint(entrypoint)
    if not callable(candidate):
        msg = (
            f"strategy.entrypoint {entrypoint!r} resolved to {type(candidate).__name__}, which "
            "is not callable: a futures signal is a function (or an object) called as "
            "strategy(bars, params) -> LazyFrame(ts, score)"
        )
        raise ConfigurationError(msg)
    return candidate  # type: ignore[return-value]


# ---------------------------------------------------------------------------------------------
# d. the run


@dataclass(frozen=True, slots=True)
class _Prepared:
    """What a run decides before it simulates, with the signal warm-up already dropped.

    ``bars``, ``targets`` and ``on_schedule`` cover exactly the config's window: the warm-up rows
    the signal read are gone, so the simulator cannot fill, mark or ledger anything in them.
    ``warmup`` is the manifest's record of what was asked for and what the dataset provided.
    """

    calendar: SessionCalendar
    spec: FuturesContractSpec
    refs: Mapping[str, DatasetRef]
    bars: _Bars
    targets: pl.DataFrame
    on_schedule: pl.Series
    signal_record: dict[str, object]
    rolls: pl.DataFrame
    raw: pl.DataFrame
    fidelity: dict[str, object]
    warmup: dict[str, object]
    ic: InformationCoefficient


def run_id_basis(
    config: FuturesRunConfig, refs: Mapping[str, DatasetRef], calendar_hash: str
) -> str:
    """The text the run id hashes: config, the four datasets in a fixed order, the calendar, the
    contract-spec table and the simulator version."""
    parts = [
        futures_config_hash(config),
        *(refs[role].content_hash for role in DATASET_ROLES),
        calendar_hash,
        spec_table_hash(),
        SIMULATOR_VERSION,
    ]
    return "|".join(parts)


def _run_id(config: FuturesRunConfig, refs: Mapping[str, DatasetRef], calendar_hash: str) -> str:
    """``FUT-`` + the truncated SHA-256 of ``run_id_basis``."""
    return (
        RUN_ID_PREFIX
        + hashlib.sha256(run_id_basis(config, refs, calendar_hash).encode("utf-8")).hexdigest()[
            :RUN_ID_HEX
        ]
    )


def futures_run_id(config: FuturesRunConfig, *, store_root: Path) -> str:
    """The run id ``config`` would get against ``store_root``, WITHOUT simulating anything.

    Same basis as ``run_futures`` (the config hash, the four datasets' content hashes, the session
    calendar's table hash, the contract-spec table hash and the simulator version), so a caller can
    ask "has this exact run been computed already?" by looking for ``artifacts_root/run_id``. Reads
    only the datasets' manifests; refuses the same missing/undeclared datasets a run would.
    """
    calendar = calendar_for(config.root)
    store = ParquetDataStore(store_root)
    names = {role: getattr(config.datasets, role) for role in DATASET_ROLES}
    refs = {
        role: _dataset_ref(role, names[role], _manifest(store, store_root, names[role], role))
        for role in DATASET_ROLES
    }
    return _run_id(config, refs, str(table_summary(calendar.table)["sha256"]))


def _approximations(
    config: FuturesRunConfig,
    rolls: pl.DataFrame,
    signal_record: Mapping[str, object],
    fidelity: Mapping[str, object],
) -> list[str]:
    """What the run assumed: the OHLC marks, uncalibrated costs, approximate rolls, unverified
    sessions, and what a reduced fidelity level leaves out. Each entry says the thing in plain
    words, because a reader of the artifact needs to know what is measured and what is assumed."""
    out = [UNHEDGED_MARK_NOTE]
    costs = config.costs
    if config.fidelity.cost_detail == "commission_only":
        out.append("costs reduced to commission and fees (fidelity screen): optimistic")
    elif not (costs.spread_calibrated and costs.slippage_calibrated):
        uncalibrated = [
            name for name in ("spread", "slippage") if not getattr(costs, f"{name}_calibrated")
        ]
        out.append(
            f"costs uncalibrated: {' and '.join(uncalibrated)} in ticks are the config's "
            "assumption, not a measurement on this instrument and period"
        )
    if config.fidelity.resampled:
        out.append(
            f"bars aggregated to {config.fidelity.resolution} by a causal resampling of the "
            f"{BAR_SECONDS}s series: a bucket never spans a maintenance break or a session "
            f"boundary, {fidelity['dropped_off_schedule']} off-schedule bar(s) were not "
            f"aggregated and {fidelity['partial_buckets']} bucket(s) are clipped by a session "
            "open or close"
        )
        out.append(
            "causal rolls execute at the first coarse-bar open at or after the first joint 1m "
            "print (delay up to one coarse bar)"
        )
    approximate = rolls.filter(pl.col("mode") == "reference_approximation")
    if approximate.height:
        pairs = ", ".join(
            f"{row['from_contract']}->{row['to_contract']}"
            for row in approximate.iter_rows(named=True)
        )
        out.append(
            f"{approximate.height} roll(s) valued at reference prices "
            f"(reference_approximation, not causal): {pairs}"
        )
    unverified = signal_record.get("unverified_sessions")
    if config.session.allow_unverified_sessions and isinstance(unverified, list) and unverified:
        days = [str(day) for day in unverified[:5]]
        out.append(
            "unverified sessions allowed: the CME schedule of "
            f"{len(unverified)} trade date(s) is not covered by a transcribed source "
            f"({', '.join(days)})"
        )
    return out


def _write_parquet(frame: pl.DataFrame, path: Path) -> None:
    """Deterministic Parquet: uncompressed, no statistics, so identical frames are identical
    bytes (ADR-0011)."""
    frame.write_parquet(path, compression="uncompressed", statistics=False)


def write_result_parquet(frame: pl.DataFrame, path: Path) -> None:
    """``_write_parquet`` as the one public writer: another artifact of this layer writes its
    frames the same way, so a reproduction is byte-identical (ADR-0011)."""
    _write_parquet(frame, path)


def _replace(run_dir: Path, overwrite: bool) -> None:
    """Create the run directory, or replace it (keeping the previous seal for ``created_at``)."""
    if run_dir.exists():
        if not overwrite:
            msg = (
                f"run directory {run_dir} already exists: this config and these datasets were "
                "already simulated. Pass overwrite=True to re-run it (a reproduction keeps the "
                "same artifact id, and the trial count of the family does not grow)"
            )
            raise ConfigurationError(msg)
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)


def import_prepared_run(config: FuturesRunConfig, store_root: Path) -> _Prepared:
    """The public spelling of ``_prepare``: what a run decides before it simulates.

    A prop evaluation (``crucible.experiments.futures_prop``, ADR-0107 section 4) reuses the run's
    prepared bars, targets, rolls and raw per-contract bars instead of building a second signal
    pipeline: the strategy signal is causal and independent of the account, so one preparation
    serves every attempt start. Reads only the datasets' manifests and rows; writes nothing.
    """
    return _prepare(config, store_root)


def _prepare(config: FuturesRunConfig, store_root: Path) -> _Prepared:
    """Everything a run decides before it simulates: the window bars, the targets, the rolls.

    The signal is computed on the WINDOW PLUS ITS WARM-UP (``window.warmup_trade_dates`` trade
    dates before ``window.start``, ADR-0101 decision 1), and the warm-up rows are then dropped
    (``_subset``): the returned bars, targets and rolls cover exactly ``[start, end]``, so no fill,
    mark, ledger row, position or roll can come from the warm-up. With a warm-up of 0 the extended
    and the window series are the same frame and the run is the one of ADR-0095.
    """
    calendar = calendar_for(config.root)
    store = ParquetDataStore(store_root)
    names = {role: getattr(config.datasets, role) for role in DATASET_ROLES}
    manifests = {role: _manifest(store, store_root, names[role], role) for role in DATASET_ROLES}
    refs = {role: _dataset_ref(role, names[role], manifests[role]) for role in DATASET_ROLES}
    horizon_ns = _horizon_ns(config)
    execution_all = _read(store, names["execution"], horizon_ns).collect()
    warmup_dates = _warmup_trade_dates(config, calendar, execution_all)
    source_start = warmup_dates[0] if warmup_dates else config.window.start

    # the extended source series (warm-up + window) FIRST: its one-minute bars are what a coarser
    # resolution aggregates, so the signal series is read for exactly the same source instants and
    # both are aggregated with the same function (the bridge's alignment check then passes by
    # construction)
    source_bars = _window_bars(config, calendar, execution_all, BAR_SECONDS, start=source_start)
    # the signal, rolls and raw scans are bounded before they are materialized: the C3 store
    # holds years of minute bars and the whole contract history, and only these rows are read
    signal_source = (
        _read(store, names["signal"], horizon_ns)
        .filter(pl.col("event_time").is_between(source_bars.first_ns, source_bars.last_ns))
        .collect()
    )
    execution, dropped_execution, partial_execution = _resampled(
        config, calendar, source_bars.execution, "execution"
    )
    signal, dropped_signal, partial_signal = _resampled(config, calendar, signal_source, "signal")
    extended = _window_bars(config, calendar, execution, start=source_start)
    extended_signal = _window_signal(signal, extended)
    in_window = np.asarray(extended.trade_dates >= config.window.start)
    bars = _subset(extended, in_window)
    fidelity = config.fidelity.record(
        dropped_off_schedule=dropped_execution + dropped_signal,
        partial_buckets=partial_execution + partial_signal,
    )

    strategy = _strategy(config)
    required = _signal_warmup_required(strategy)
    warmup_bars = extended.execution.height - bars.execution.height
    if config.window.warmup_trade_dates > 0 and required is not None:
        # only a run that ASKED for a warm-up is held to it: with 0 the run is the ADR-0095 one,
        # where an expression's first bars are simply decided flat for lack of history (refusing
        # that would change every existing config), so the ask is what is checked
        # the bars a signal can read up to and including the first bar of the window
        available = warmup_bars + 1
        if available < required:
            first_day = bars.trade_dates[0]
            msg = (
                f"window.warmup_trade_dates = {config.window.warmup_trade_dates} gives "
                f"{available} bar(s) up to and including the first window bar ({first_day}), but "
                "the strategy's expression needs "
                f"{required} bar(s) before it decides anything (its own warm-up: the widest "
                "window, delay or delta after binding). The first window bars would therefore "
                "decide flat for lack of history. Raise warmup_trade_dates until it covers "
                f"{required} bars, shorten the expression's window, or widen the dataset"
            )
            raise ConfigurationError(msg)

    decided = futures_targets(
        root=config.root,
        execution_bars=extended.execution,
        signal_bars=extended_signal,
        execution_ref=refs["execution"],
        signal_ref=refs["signal"],
        strategy=strategy,
        contracts=config.contracts,
        signal_input=config.signal.input,
        session=config.session_policy(),
        params=config.strategy.params,
        bar_seconds=config.fidelity.bar_seconds,
    )
    window_rows = pl.Series("keep", in_window, dtype=pl.Boolean)
    rolls = _window_rolls(config, _read(store, names["rolls"], horizon_ns).collect(), bars)
    raw = _window_raw(_read(store, names["raw"], horizon_ns).collect(), bars)
    missing = [name for name in _RAW_COLUMNS if name not in raw.columns]
    if missing:
        msg = (
            f"the raw dataset {names['raw']} lacks {missing}: the causal roll legs need the "
            "per-contract bars (symbol, event_time, OHLC) of BAR_SCHEMA"
        )
        raise DataQualityError(msg)
    warmup: dict[str, object] = {
        "trade_dates": config.window.warmup_trade_dates,
        "first_trade_date": warmup_dates[0].isoformat() if warmup_dates else None,
        "last_trade_date": warmup_dates[-1].isoformat() if warmup_dates else None,
        "bars": int(warmup_bars),
        "signal_bars_required": required,
    }
    return _Prepared(
        calendar=calendar,
        spec=futures_spec(config.root),
        refs=refs,
        bars=bars,
        targets=decided.targets.filter(window_rows),
        on_schedule=pl.Series(
            "on_schedule", np.asarray(decided.on_schedule)[in_window], dtype=pl.Boolean
        ),
        signal_record=decided.record,
        rolls=rolls,
        raw=raw,
        fidelity=fidelity,
        warmup=warmup,
        ic=_information_coefficient(config, strategy, extended_signal, bars, calendar),
    )


def _information_coefficient(
    config: FuturesRunConfig,
    strategy: StrategySpec | FuturesSignalFunction | CompiledSignal,
    extended_signal: pl.DataFrame,
    bars: _Bars,
    calendar: SessionCalendar,
) -> InformationCoefficient:
    """The run's information coefficient, or a null IC with the reason it has none (ADR-0103).

    Only a DSL expression has one: its score is a number per bar that can be ranked against the
    forward return. A spec or a ``FuturesSignalFunction`` decides positions (a sign, a size), not
    a score, so ranking it would measure something the strategy never used. The IC is computed on
    the WINDOW's signal series only (the warm-up rows are gone, exactly as they are for the
    simulator), on the series the signal actually read.
    """
    if not isinstance(strategy, CompiledSignal):
        what = "spec" if config.strategy.spec is not None else "entrypoint"
        return no_information_coefficient(
            f"only a DSL expression has an information coefficient: this run decides with a "
            f"strategy {what}, whose bars carry a position rather than a score to rank against "
            "the forward return. Use strategy.expression to measure an IC",
            horizon_bars=config.statistics.ic_horizon_bars,
        )
    window_signal = _window_signal(extended_signal, bars)
    outputs = strategy.evaluate(
        window_signal, calendar=calendar, bar_seconds=config.fidelity.bar_seconds
    )
    return information_coefficient(
        outputs,
        window_signal,
        horizon_bars=config.statistics.ic_horizon_bars,
        calendar=calendar,
        bar_seconds=config.fidelity.bar_seconds,
    )


def run_futures(
    config: FuturesRunConfig,
    *,
    store_root: Path,
    artifacts_root: Path,
    overwrite: bool = False,
    mode: str = MODE,
    registry_root: Path | None = None,
    evaluation: VaultEvaluationContext | None = None,
) -> FuturesRunResult:
    """Simulate one futures config and write its sealed artifact.

    ``store_root``: the ParquetDataStore root holding the four datasets. ``artifacts_root``: where
    the run directory and the shared ``trial_registry.duckdb`` live. ``registry_root``: where the
    family's trial registry and its effective-trials panel live when they are NOT the artifacts
    root -- the holdout vault (ADR-0105 decision 7) seals its artifact under
    ``<artifacts>/VAULT/<VR-...>/`` while the trial is counted in, and deflated by, the family's
    own registry. Defaults to ``artifacts_root``, which is what every research run does.
    ``overwrite``: replace an existing run directory (the same config and data reproduce the same
    artifact id). ``mode``:
    what the recorded trial is FOR, ``futures`` for a run of the path itself (the default) and
    ``trial_registry.PBO_PANEL_MODE`` for a walk-forward's audit panel (C6b, ADR-0104 decision
    6): the row stays auditable in ``trials`` but is not counted as a submission event. It does
    not enter the run's identity: the same config and data reproduce the same run id and the
    same artifact.

    ``evaluation``: when the run is an authorized vault evaluation, the provenance and
    contamination context sealed with it (ADR-0124 decisions 1 and 7). The manifest then carries
    an ``evaluation`` block with the verdict; a plain run passes None and writes the same bytes
    as before.

    Timing: the whole run is a function of the config and the datasets; nothing reads the clock
    except the artifact seal. Pessimism: fills come from ``simulate_futures`` (next-eligible-open
    by default, stops before targets, nothing fills off schedule), the daily
    ledger is asserted against the marks, and an unverified session or an approximate roll is
    recorded as an approximation rather than passed off as measured. A fidelity resolution coarser
    than ``1m`` aggregates both series causally BEFORE the bridge sees them (``_resampled``), so
    the decision at a bar's close still reads only bars that had closed by then. A signal warm-up
    (``window.warmup_trade_dates``) reads past trade dates to decide the first window bars and is
    dropped before the simulator (``_prepare``), so it adds no fill, mark or ledger row.
    """
    refuse_protected_window(
        root=config.root,
        start=config.window.start,
        end=config.window.end,
        store_root=store_root,
        what=f"the futures run {config.run.name!r}",
    )
    ledger_root = artifacts_root if registry_root is None else registry_root
    calendar = calendar_for(config.root)
    prepared = _prepare(config, store_root)
    refs = prepared.refs
    bars = prepared.bars
    first_ns, last_ns = bars.first_ns, bars.last_ns
    fidelity = prepared.fidelity
    targets = prepared.targets
    simulation = simulate_futures(
        bars=bars.execution.with_columns(prepared.on_schedule),
        targets=targets,
        rolls=prepared.rolls,
        spec=prepared.spec,
        costs=config.cost_schedule(),
        initial_capital=config.capital,
        policy=config.execution_policy(),
        raw=prepared.raw,
    )

    marks = build_marks(
        bars=simulation.bars,
        execution=bars.execution,
        trade_dates=bars.trade_dates,
        on_schedule=prepared.on_schedule,
        spec=prepared.spec,
    )
    fills = build_fills(fills=simulation.fills, marks=marks)
    rolls = build_rolls(simulation.rolls)
    daily = build_daily(
        marks=marks,
        bars=simulation.bars,
        fills=fills,
        calendar=calendar,
        capital=config.capital,
    )
    check_daily_ledger(daily, marks, config.capital)
    metrics = build_metrics(
        marks=marks, daily=daily, fills=fills, rolls=rolls, capital=config.capital
    )

    calendar_summary = table_summary(calendar.table)
    run_id = _run_id(config, refs, str(calendar_summary["sha256"]))
    run_dir = artifacts_root / run_id
    prior = read_seal(run_dir) if run_dir.is_dir() else None
    _replace(run_dir, overwrite)

    registry = DuckDBTrialRegistry(ledger_root / "trial_registry.duckdb")
    returns_series = daily_returns(
        daily,
        initial_capital=config.capital,
        calendar=calendar,
        window=(config.window.start, config.window.end),
    )
    sharpe = (
        None
        if is_degenerate_returns(returns_series.returns)
        else per_period_sharpe(returns_series.returns)
    )
    candidate = candidate_id(config)
    trial_count = registry.record_trial(
        config.run.family,
        run_id,
        sharpe=sharpe,
        mode=mode,
        start_ns=first_ns,
        end_ns=last_ns,
        period_ns=_NS_PER_DAY,
        candidate_id=candidate,
        n_obs=returns_series.n_observations,
    )
    registry_total_trials = registry.total_trials(config.run.family)
    declared_total_trials = evaluation.declared_total_trials if evaluation is not None else None
    total_trials = (
        total_trials_for(registry_total_trials, declared_total_trials)
        if evaluation is not None
        else registry_total_trials
    )
    report = futures_statistics(
        returns_series,
        owner_id=run_id,
        total_trials=total_trials,
        trial_sharpes=registry.candidate_sharpes(config.run.family),
        config=config.statistics,
        ic=prepared.ic,
    )
    statistics_block = _statistics_block(config, report, candidate, registry)
    if evaluation is not None:
        trials_block = cast("dict[str, object]", statistics_block["trials"])
        trials_block["registry_total_trials"] = registry_total_trials
        trials_block["declared_total_trials"] = declared_total_trials
        trials_block["total_trials"] = total_trials
        statistics_block["trials"] = trials_block
    statistics_metrics = cast("dict[str, dict[str, object]]", report["metrics"])
    all_metrics: dict[str, dict[str, object]] = {
        **{name: dict(entry) for name, entry in metrics.items()},
        **statistics_metrics,
    }
    supplementary = supplementary_block(
        returns_series.returns,
        report=futures_effective_trials(
            config.run.family,
            artifacts_root=ledger_root,
            owner=OwnerSeries(
                run_id=run_id,
                candidate_id=candidate,
                series=DailySeries(run_id, _daily_pnl(daily)),
                key=config_comparison_key(config, fidelity),
            ),
        ),
    )
    statistics_block["supplementary"] = supplementary
    supplementary_entry = cast("dict[str, object]", supplementary["dsr_effective_trials"])
    all_metrics["dsr_effective_trials"] = dict(supplementary_entry)

    verdict_block: dict[str, object] | None = None
    evaluation_block: dict[str, object] | None = None
    if evaluation is not None:
        try:
            round_trips: int | None = count_round_trips(fills)
        except DataQualityError:
            round_trips = None
        home = home_wide_dsr(returns_series.returns, registry)
        stats_metrics = cast("dict[str, object]", report["metrics"])
        stats_block = statistics_block
        bootstrap_block = cast("dict[str, object]", stats_block["bootstrap"])
        mean_return = _verdict_stat(stats_metrics, "mean_daily_return", "value")
        if mean_return is None:
            msg = "the vault evaluation's statistics have no mean daily return"
            raise InvariantViolation(msg)
        net_entry = metrics.get("net_pnl_usd")
        net_value = net_entry.get("value") if isinstance(net_entry, dict) else None
        net_pnl = (
            float(net_value)
            if isinstance(net_value, int | float) and not isinstance(net_value, bool)
            else None
        )
        trials_with_sharpe = cast("dict[str, object]", stats_block["trials"]).get(
            "trials_with_sharpe"
        )
        verdict = futures_verdict(
            FuturesVerdictInputs(
                sharpe_per_period=_verdict_stat(stats_metrics, "sharpe_per_period", "value"),
                sharpe_ci_low=_verdict_stat(stats_metrics, "sharpe_per_period", "ci_low"),
                sharpe_ci_high=_verdict_stat(stats_metrics, "sharpe_per_period", "ci_high"),
                mean_daily_return=mean_return,
                net_pnl_usd=net_pnl,
                round_trips=round_trips,
                fills=int(fills.height),
                dsr=_verdict_stat(stats_metrics, "dsr", "value"),
                dsr_reason=_verdict_reason(stats_metrics, "dsr"),
                observations=int(cast("int", stats_block["observations"])),
                registry_total_trials=registry_total_trials,
                declared_total_trials=declared_total_trials,
                home_trials=home.home_trials,
                home_dsr=home.home_dsr,
                home_dsr_reason=home.reason,
                same_candidate_overlap=bool(evaluation.same_candidate),
                family_seen_oos_dates=bool(evaluation.family_candidates),
                prior_runs_not_checkable=bool(evaluation.not_checkable),
                bootstrap_confidence=float(cast("float", bootstrap_block["confidence"])),
                trials_with_sharpe=(
                    int(trials_with_sharpe)
                    if isinstance(trials_with_sharpe, int)
                    and not isinstance(trials_with_sharpe, bool)
                    else None
                ),
                cost_detail=config.fidelity.cost_detail,
                fill=config.execution.fill,
                resampled=config.fidelity.resampled,
                resolution=config.fidelity.resolution,
                roll_execution=config.execution.roll_execution,
                allow_unverified_sessions=config.session.allow_unverified_sessions,
                cutoff_seq=evaluation.cutoff_seq,
            )
        )
        verdict_block = verdict.document()
        evaluation_block = {
            "kind": "vault_evaluation",
            "vr_id": evaluation.vr_id,
            "vault_id": evaluation.vault_id,
            "window": {
                "start": evaluation.window_start,
                "end": evaluation.window_end,
            },
            "registry_total_trials": registry_total_trials,
            "declared_total_trials": declared_total_trials,
            "total_trials": total_trials,
            "cutoff_seq": evaluation.cutoff_seq,
            "contamination": evaluation.contamination_document(),
            "verdict": verdict_block,
        }
    manifest: dict[str, object] = {
        "kind": "futures_run",
        "schema_version": SCHEMA_VERSION,
        "experiment_id": run_id,
        "run_name": config.run.name,
        "trial_family": config.run.family,
        "config_hash": futures_config_hash(config),
        "root": config.root,
        "window": {
            "start": config.window.start.isoformat(),
            "end": config.window.end.isoformat(),
        },
        "datasets": {role: asdict(refs[role]) for role in DATASET_ROLES},
        "fidelity": fidelity,
        "warmup": prepared.warmup,
        "signal": prepared.signal_record,
        "execution_policy": simulation.policy,
        "strict_execution": simulation.strict_execution,
        "session_calendar": calendar_summary,
        "marking_policy": MARKING_POLICY,
        "approximations": _approximations(config, rolls, prepared.signal_record, fidelity),
        "files": sorted(RESULT_FILES),
        "bars": marks.height,
        "trade_dates": daily.height,
        "trial_count": trial_count,
        "statistics": statistics_block,
    }
    if evaluation_block is not None:
        manifest["evaluation"] = evaluation_block
    (run_dir / "config.yaml").write_text(
        canonical_futures_yaml(config), encoding="utf-8", newline="\n"
    )
    write_manifest(run_dir, manifest)
    _write_parquet(marks, run_dir / "marks.parquet")
    _write_parquet(daily, run_dir / "daily.parquet")
    _write_parquet(fills, run_dir / "fills.parquet")
    _write_parquet(rolls, run_dir / "rolls.parquet")
    (run_dir / "metrics.json").write_text(
        json.dumps(all_metrics, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    artifact_id = seal_artifact(run_dir, prior=prior)
    summary: dict[str, object] = {
        "run_name": config.run.name,
        "trial_family": config.run.family,
        "bars": marks.height,
        "trade_dates": daily.height,
        "fills": fills.height,
        "rolls": rolls.height,
        "strict_execution": simulation.strict_execution,
        "final_balance_usd": str(daily["closing_balance_usd"][-1]),
        "final_equity_usd": str(daily["closing_equity_usd"][-1]),
        "trial_count": trial_count,
    }
    return FuturesRunResult(
        run_dir=run_dir,
        run_id=run_id,
        artifact_id=artifact_id,
        trial_count=trial_count,
        summary=summary,
        verdict=verdict_block,
    )


def _daily_pnl(daily: pl.DataFrame) -> dict[dt.date, Decimal]:
    """The run's daily marked P&L by trade date (``closing_equity_usd - opening_equity_usd``).

    The same series a comparison reads back from ``daily.parquet`` (``_run_member``), built in
    memory so a run can correlate itself before it is sealed (C6b, ADR-0104).
    """
    return {
        day: Decimal(closing) - Decimal(opening)
        for day, opening, closing in zip(
            daily["trade_date"].to_list(),
            daily["opening_equity_usd"].to_list(),
            daily["closing_equity_usd"].to_list(),
            strict=True,
        )
    }


def _statistics_block(
    config: FuturesRunConfig,
    report: dict[str, object],
    candidate: str,
    registry: DuckDBTrialRegistry,
) -> dict[str, object]:
    """The manifest's ``statistics`` block: the report's own block plus the family's counts.

    ``submission_count``/``unique_candidate_count`` are read from the registry AFTER this run's
    trial was recorded, so the numbers describe the family including the run that reports them:
    ``total_trials`` is what the Deflated Sharpe Ratio was deflated by (ADR-0103 decision 4).
    """
    family = config.run.family
    block = dict(cast("dict[str, object]", report["block"]))
    trials = dict(cast("dict[str, object]", block["trials"]))
    trials["submission_count"] = registry.submission_count(family)
    trials["unique_candidate_count"] = registry.unique_candidate_count(family)
    block["trials"] = trials
    block["candidate_id"] = candidate
    return block


def _verdict_stat(metrics: dict[str, object], name: str, field: str) -> float | None:
    """One numeric field of one statistics metric, or None when it is null."""
    entry = metrics.get(name)
    if not isinstance(entry, dict):
        return None
    value = entry.get(field)
    if value is None or isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _verdict_reason(metrics: dict[str, object], name: str) -> str | None:
    entry = metrics.get(name)
    if not isinstance(entry, dict):
        return None
    reason = entry.get("reason")
    return str(reason) if isinstance(reason, str) and reason else None


__all__ = [
    "DATASET_ROLES",
    "MODE",
    "RESULT_FILES",
    "RUN_ID_PREFIX",
    "SCHEMA_VERSION",
    "FuturesRunResult",
    "futures_run_id",
    "import_prepared_run",
    "run_futures",
    "run_id_basis",
    "window_trade_bounds",
    "write_result_parquet",
]

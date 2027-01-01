"""A derived config keeps an unset field unset (2026-10 audit, M5 follow-up).

`run_experiment` derives `periods_per_year` from the bars when the author left it unset
(`model_fields_set`). A config rebuilt for a sweep, optimize, walk-forward fold, perturbation,
null test or scenario fan-out used to dump every default and re-validate it, which marked
`periods_per_year` as explicitly set to the daily 252 and under-annualized the derived intraday
runs by sqrt(bars per session).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import polars as pl
import pytest
import yaml

from crucible.core.types import DatasetId, TimestampNs
from crucible.data.calendars import get_trading_calendar
from crucible.data.contracts import BAR_SCHEMA, BAR_SORT_KEYS
from crucible.data.store import ParquetDataStore, build_dataset
from crucible.experiments.config import ExperimentConfig, config_hash
from crucible.experiments.null_tests import _run_on_transformed_bars
from crucible.experiments.perturbation import _derived_execution_config
from crucible.experiments.runner import (
    _derived_scenario_config,
    _periods_per_year,
    experiment_id,
    run_experiment,
)
from crucible.experiments.sensitivity import _derived_param_config, sweep_1d
from crucible.experiments.walk_forward import _window

HOUR_NS = 3_600 * 10**9
BARS = DatasetId("bars_hourly_derived_test")
LOOKBACK = 2
EXPECTED_PER_YEAR = 7 * 252.0  # 7 hourly bars per XNYS session


def _session_closes() -> list[int]:
    start = TimestampNs(1_704_067_200 * 10**9)
    end = TimestampNs(1_704_931_200 * 10**9)
    cal = get_trading_calendar("XNYS", start=start, end=end)
    return [int(c) for c in cal.session_closes(start, end)][:5]


def _hourly_store(root: Path) -> tuple[ParquetDataStore, pl.DataFrame]:
    closes = sorted(close - k * HOUR_NS for close in _session_closes() for k in range(7))
    # an alternating drift per session so the trend strategy trades and returns have dispersion
    steps = np.array([0.004 if (i // 7) % 2 == 0 else -0.002 for i in range(len(closes))])
    close = 100.0 * np.cumprod(1.0 + steps)
    open_ = np.r_[100.0, close[:-1]]
    frame = pl.DataFrame(
        {
            "symbol": ["TRENDY"] * len(closes),
            "event_time": closes,
            "available_at": closes,
            "open": open_,
            "high": np.maximum(open_, close) * 1.001,
            "low": np.minimum(open_, close) * 0.999,
            "close": close,
            "volume": np.full(len(closes), 1e6),
        },
        schema=BAR_SCHEMA,
    )
    build_dataset(root, BARS, frame, schema=BAR_SCHEMA, sort_keys=BAR_SORT_KEYS, source="test")
    return ParquetDataStore(root), frame


def _raw_config(store: Path) -> dict[str, object]:
    raw = yaml.safe_load(Path("examples/trend_demo/config.yaml").read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    raw["data"]["store"] = str(store)
    raw["data"]["bars"] = str(BARS)
    raw["start"] = "2024-01-02"
    raw["end"] = "2024-01-09"
    raw["strategy"]["params"] = {
        "bars_dataset": str(BARS),
        "symbol": "TRENDY",
        "lookback": LOOKBACK,
        "rebalance_every": 1,
        "base_currency": "USD",
    }
    raw.pop("periods_per_year", None)  # the example sets the daily 252 explicitly
    return raw


def _config(store: Path, *, periods_per_year: float | None = None) -> ExperimentConfig:
    raw = _raw_config(store)
    if periods_per_year is not None:
        raw["periods_per_year"] = periods_per_year
    return ExperimentConfig.model_validate(raw)


def _scenario_config(store: Path) -> ExperimentConfig:
    raw = _raw_config(store)
    raw["execution"]["scenarios"] = {"wide": {"spread": {"type": "static", "half_spread_bps": 5.0}}}
    return ExperimentConfig.model_validate(raw)


@pytest.fixture(scope="module")
def hourly(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, ParquetDataStore, pl.DataFrame]:
    root = tmp_path_factory.mktemp("hourly_data")
    store, bars = _hourly_store(root)
    return root, store, bars


def test_an_intraday_sweep_annualizes_every_point_like_a_single_run(
    tmp_path: Path, hourly: tuple[Path, ParquetDataStore, pl.DataFrame]
) -> None:
    root, _store, _bars = hourly
    config = _config(root)
    assert "periods_per_year" not in config.model_fields_set
    direct = run_experiment(config, tmp_path / "direct")
    values = [float(LOOKBACK - 1), float(LOOKBACK), float(LOOKBACK + 1)]
    _surface, runs = sweep_1d(config, "lookback", values, tmp_path / "sweep")
    assert direct.metrics["sharpe"].value != 0.0
    # the swept point whose value equals the config's own is the same experiment
    assert runs[1].metrics["sharpe"].value == pytest.approx(direct.metrics["sharpe"].value)


def test_every_derived_config_keeps_periods_per_year_unset(
    tmp_path: Path, hourly: tuple[Path, ParquetDataStore, pl.DataFrame]
) -> None:
    root, store, bars = hourly
    config = _config(root)
    derived_configs = {
        "sensitivity/optimize/perturbation param": _derived_param_config(
            config, "lookback", LOOKBACK + 1
        ),
        "walk-forward window": _window(config, config.start_ns, config.end_ns),
        "perturbation execution": _derived_execution_config(config, "slippage_bps", 1.0),
        "scenario fan-out": _derived_scenario_config(_scenario_config(root), "wide"),
    }
    for label, derived in derived_configs.items():
        assert "periods_per_year" not in derived.model_fields_set, label
        assert _periods_per_year(derived, store) == EXPECTED_PER_YEAR, label

    # the null-test derived store runs in its own copy of the store, so it must annualize like
    # the base run on the same bars
    direct = run_experiment(config, tmp_path / "direct")
    null_run = _run_on_transformed_bars(config, bars, tmp_path / "null", "identity")
    assert null_run.metrics["sharpe"].value == pytest.approx(direct.metrics["sharpe"].value)


def test_an_explicit_periods_per_year_stays_set_in_a_derived_config(
    hourly: tuple[Path, ParquetDataStore, pl.DataFrame],
) -> None:
    root, store, _bars = hourly
    config = _config(root, periods_per_year=365.0)
    derived = _derived_param_config(config, "lookback", LOOKBACK + 1)
    assert "periods_per_year" in derived.model_fields_set
    assert derived.periods_per_year == 365.0
    assert _periods_per_year(derived, store) == 365.0


def test_deriving_a_config_keeps_its_hash_and_experiment_id(
    hourly: tuple[Path, ParquetDataStore, pl.DataFrame],
) -> None:
    root, store, _bars = hourly
    config = _config(root)
    derived = _derived_param_config(config, "lookback", LOOKBACK)
    assert config_hash(derived) == config_hash(config)
    data_hashes = {"bars": store.manifest(BARS).content_hash}
    assert experiment_id(derived, data_hashes) == experiment_id(config, data_hashes)

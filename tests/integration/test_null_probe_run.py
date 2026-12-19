"""The null probe wired into a futures run: one entry per session, at its clock, none without it.

The store is synthetic and conforming (two ES Globex trade dates, one contract, five minute bars a
day). What is under test is the RUN, not the statistics: the proxy under test decides a signed
one-contract target per bar, and the simulator (ADR-0090) is what turns it into fills. The bars sit
on real ES trade dates (2024-03-05, 2024-03-06) inside one scheduled Globex session:

- 2024-03-05 has a bar stamped 09:00 Chicago = 10:00 America/New_York, the probe's entry clock, and
  a monotone 6-point rally after it, so the 1R = 20-tick bracket (ES is 12.50 USD per tick, 20 ticks
  = 5 points) closes the position inside the session whichever side the coin picked;
- 2024-03-06 has every bar EXCEPT that one, so the probe's own rule says no trade that day: the
  targets are all 0 and no fill exists.

Nothing reads the real store, the real home or the repository: every root is a ``tmp_path``.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import polars as pl
import pytest

from crucible.core.types import DatasetId
from crucible.data.calendars import chicago_wall_to_utc_ns
from crucible.data.contracts import (
    BAR_SCHEMA,
    BAR_SORT_KEYS,
    CONTINUOUS_BAR_SCHEMA,
    CONTINUOUS_BAR_SORT_KEYS,
    ROLL_SCHEMA,
    ROLL_SORT_KEYS,
)
from crucible.data.store import build_dataset
from crucible.experiments.futures_config import parse_futures_config
from crucible.experiments.futures_run import run_futures
from examples.null_probe.futures_signal import direction_for, null_probe_config

ESH = "ESH2024"
FAMILY = "null-probe-run-test"
CLOCKS = ("09:00", "09:01", "09:02", "15:59", "16:00")
PRICES = {
    "2024-03-05": [4400.00, 4400.25, 4406.00, 4406.00, 4406.00],
    "2024-03-06": [4406.00, 4406.00, 4406.00, 4406.00],
}
"""Chicago wall clocks and closes: a 6-point rally on day one, a day two with no 09:00 bar."""


def utc(wall: str) -> int:
    return chicago_wall_to_utc_ns([dt.datetime.fromisoformat(wall)])[0]


def _bars() -> pl.DataFrame:
    rows: list[tuple[int, str, float]] = []
    for day, closes in PRICES.items():
        clocks = CLOCKS if day == "2024-03-05" else CLOCKS[1:]
        rows.extend(
            (utc(f"{day} {clock}"), day, close) for clock, close in zip(clocks, closes, strict=True)
        )
    return pl.DataFrame(
        {
            "symbol": ["ES"] * len(rows),
            "event_time": [stamp for stamp, _, _ in rows],
            # a bar is known at its own label (its end): a +1 ns would sit past the last trade
            # date's read horizon and silently drop the window's final bar
            "available_at": [stamp for stamp, _, _ in rows],
            "open": [close for _, _, close in rows],
            "high": [close + 0.25 for _, _, close in rows],
            "low": [close - 0.25 for _, _, close in rows],
            "close": [close for _, _, close in rows],
            "volume": [100.0] * len(rows),
            "contract": [ESH] * len(rows),
        },
        schema=CONTINUOUS_BAR_SCHEMA,
    )


def build_store_from(root: Path, execution: pl.DataFrame, *, raw_rows: int) -> Path:
    """The four synthetic datasets of one root, with a ratio factor of exactly 1.0."""
    root.mkdir(parents=True, exist_ok=True)
    build_dataset(
        root,
        DatasetId("es_1m_cont_v3"),
        execution,
        schema=CONTINUOUS_BAR_SCHEMA,
        sort_keys=CONTINUOUS_BAR_SORT_KEYS,
        source="continuous:v3;price_basis=raw;adjustment=none;root=ES;synthetic",
    )
    build_dataset(
        root,
        DatasetId("es_1m_cont_ratio_v3"),
        execution,
        schema=CONTINUOUS_BAR_SCHEMA,
        sort_keys=CONTINUOUS_BAR_SORT_KEYS,
        source="continuous:v3;price_basis=adjusted;adjustment=ratio;root=ES;synthetic",
    )
    build_dataset(
        root,
        DatasetId("es_1m_rolls_v3"),
        pl.DataFrame(schema=ROLL_SCHEMA),
        schema=ROLL_SCHEMA,
        sort_keys=ROLL_SORT_KEYS,
        source="continuous:v3;rolls;root=ES;synthetic",
    )
    build_dataset(
        root,
        DatasetId("es_1m_raw"),
        execution.select(list(BAR_SCHEMA)),
        schema=BAR_SCHEMA,
        sort_keys=BAR_SORT_KEYS,
        source=f"import:databento;price_basis=raw;rows_read={raw_rows};synthetic",
    )
    return root


def build_store(root: Path) -> Path:
    """The four synthetic datasets of one root, with a ratio factor of exactly 1.0."""
    return build_store_from(root, _bars(), raw_rows=9)


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_store(tmp_path_factory.mktemp("store") / "store")


def config() -> object:
    return parse_futures_config(
        null_probe_config(
            risk_fraction="0.005",
            account_size_usd="50000",
            commission_usd="2.00",
            start=dt.date(2024, 3, 5),
            end=dt.date(2024, 3, 6),
            seed=1,
            name="null-probe-run",
            family=FAMILY,
            entry_time="10:00",
        )
    )


def test_one_entry_per_session_at_the_clock_and_no_trade_without_the_bar(
    store: Path, tmp_path: Path
) -> None:
    result = run_futures(config(), store_root=store, artifacts_root=tmp_path / "artifacts")
    fills = pl.read_parquet(result.run_dir / "fills.parquet")

    entries = fills.filter(pl.col("kind") == "signal")
    # exactly one entry, on the only session holding the bar that closes at 10:00 New York
    # (09:00 Chicago); it fills at the next bar's open, which is the entry clock itself
    assert entries.height == 1
    assert entries["fill_time"].to_list() == [utc("2024-03-05 09:00")]
    side = direction_for(1, dt.date(2024, 3, 5))
    assert side == -1
    assert entries["quantity"].to_list() == [side]
    assert entries["price"].to_list() == [Decimal("4400.25")]

    # the 1R bracket (5 points, 20 ticks) closed it inside the same session, against the short
    exits = fills.filter(pl.col("kind") != "signal")
    assert exits["kind"].to_list() == ["stop"]
    assert exits["price"].to_list() == [Decimal("4406.00")]
    assert Decimal("4405.25") == Decimal("4400.25") + 20 * Decimal("0.25")

    # day two has no bar ending at 10:00 New York, so the probe never traded late: the marks of
    # that session are flat from its first bar to its last
    marks = pl.read_parquet(result.run_dir / "marks.parquet")
    day_two = marks.filter(pl.col("event_time") >= utc("2024-03-06 00:00"))
    assert day_two.height == 4
    assert day_two["position"].to_list() == [0, 0, 0, 0]
    assert all(fill < utc("2024-03-06 00:00") for fill in fills["fill_time"].to_list())


def test_a_bracket_exit_and_the_evening_session_never_reenter_the_same_trade_date(
    tmp_path: Path,
) -> None:
    """One entry on 2024-03-05, a target exit, a rebound, then the evening of 2024-03-06."""
    rows = [
        ("2024-03-05 08:58", 4400.00, 4400.25, 4399.75, 4400.00),
        ("2024-03-05 08:59", 4400.00, 4400.25, 4399.75, 4400.00),
        ("2024-03-05 09:00", 4400.00, 4400.25, 4399.75, 4400.00),
        ("2024-03-05 09:01", 4400.25, 4400.50, 4400.00, 4400.25),
        ("2024-03-05 09:02", 4400.00, 4400.00, 4394.75, 4395.50),
        ("2024-03-05 09:03", 4395.50, 4399.00, 4395.25, 4398.00),
        ("2024-03-05 09:04", 4398.00, 4405.00, 4398.00, 4400.00),
        ("2024-03-05 15:59", 4400.00, 4400.25, 4399.75, 4400.00),
        ("2024-03-05 16:00", 4400.00, 4400.25, 4399.75, 4400.00),
        # Tuesday 17:01/17:02 Chicago is the evening session of trade date 2024-03-06.
        ("2024-03-05 17:01", 4400.00, 4400.25, 4399.75, 4400.00),
        ("2024-03-05 17:02", 4400.00, 4400.25, 4399.75, 4400.00),
    ]
    stamps = [utc(wall) for wall, *_ in rows]
    execution = pl.DataFrame(
        {
            "symbol": ["ES"] * len(rows),
            "event_time": stamps,
            "available_at": stamps,
            "open": [price for _, price, _, _, _ in rows],
            "high": [high for _, _, high, _, _ in rows],
            "low": [low for _, _, _, low, _ in rows],
            "close": [close for _, _, _, _, close in rows],
            "volume": [100.0] * len(rows),
            "contract": [ESH] * len(rows),
        },
        schema=CONTINUOUS_BAR_SCHEMA,
    )
    custom_store = build_store_from(tmp_path / "store", execution, raw_rows=len(rows))
    result = run_futures(config(), store_root=custom_store, artifacts_root=tmp_path / "artifacts")
    fills = pl.read_parquet(result.run_dir / "fills.parquet")

    entries = fills.filter(pl.col("kind") == "signal")
    assert entries.height == 1
    assert entries["fill_time"].to_list() == [utc("2024-03-05 09:00")]
    assert entries["quantity"].to_list() == [direction_for(1, dt.date(2024, 3, 5))]
    # the 1R target closed the short inside the session; the rebound did not re-enter it
    assert fills.filter(pl.col("kind") == "target").height == 1
    # the evening session opening on the same New York date (trade date 2024-03-06) stayed flat
    assert fills.filter(pl.col("trade_date") == dt.date(2024, 3, 6)).height == 0
    assert entries["trade_date"].to_list() == [dt.date(2024, 3, 5)]

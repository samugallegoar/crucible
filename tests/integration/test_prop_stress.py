"""The C7c stress grid over a prop evaluation: costs, slippage, delay and parameters (ADR-0110).

Every number here is hand-computed from a four-session ES store whose prices are written out bar by
bar, so a cell's pass probability is arithmetic and not a property of the engine:

    session 09:02 open   low       close     (the 09:01 and 16:00 bars carry the same price)
    2024-06-03   4800    4761.25   4761.25   entry at the open, the adverse extreme is the dip
    2024-06-04   4850    4850      4850      the rally that reaches the target
    2024-06-05   4850    4850      4850      flat
    2024-06-06   4850    4850      4850      flat

The ruleset is one evaluation phase with a $2,000 intraday equity drawdown (a hard ``fail``) and a
$1,000 end-of-day profit target (a ``pass``); its commission is $50.00 per side, which makes the
cost axis legible in dollars rather than in rounding:

- baseline (1x, $50/side): at the 09:02 low the equity is
  ``50,000 - 50 - (4800 - 4761.25) * 50 = 48,012.50``, above the 48,000 floor, so the attempt
  survives the dip and passes on 06-04 at ``50,000 - 50 - 50 + 2,500 = 52,400`` (two sides paid);
- 1.25x ($62.50/side): ``49,937.50 - 1,937.50 = 48,000.00``, exactly on the floor, so it BREACHES
  in that same bar (the comparison is ``<=``) instead of passing;
- 1.5x ($75/side): ``49,925 - 1,937.50 = 47,987.50``, below the floor: the same fail.

So the cost axis flips an attempt from ``pass`` to ``fail`` at the exact bar, which is the
hand-computed proof that the axis reaches the attempt simulation.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from decimal import Decimal
from pathlib import Path

import polars as pl
import pytest

from crucible.core.errors import ConfigurationError, InvariantViolation
from crucible.core.types import DatasetId
from crucible.data.contracts import (
    BAR_SCHEMA,
    BAR_SORT_KEYS,
    CONTINUOUS_BAR_SCHEMA,
    CONTINUOUS_BAR_SORT_KEYS,
    ROLL_SCHEMA,
    ROLL_SORT_KEYS,
)
from crucible.data.store import build_dataset
from crucible.experiments.futures_prop import (
    PROP_STRESS_SCHEMA,
    RESULT_FILES,
    STRESS_RESULT_FILE,
    evaluation_basis,
    parameter_variant,
    run_prop_evaluation,
)
from crucible.prop.stress import (
    CellObservation,
    ParameterNeighbourhood,
    StressGrid,
    check_monotonicity,
    grid_cells,
    grid_sha256,
    tally,
)
from crucible.validation.trial_registry import DuckDBTrialRegistry
from tests.integration.test_futures_prop import (
    _COMPONENTS_ALL_IN,
    _COMPONENTS_UNKNOWN,
    config,
    ct_ns,
    ruleset,
    write_ruleset,
)
from tests.integration.test_futures_prop import (
    build_store as _shared_store,
)

NS = 1_000_000_000
DAYS = [dt.date(2024, 6, day) for day in (3, 4, 5, 6)]
ESH = "ESH2024"
FAMILY = "prop-stress-test"

DRAWDOWN = {
    "kind": "static_drawdown",
    "rule_id": "loss_limit",
    "amount_usd": "2000",
    "basis": "equity",
    "evaluated": "intraday",
    "comparison": "<=",
    "action": "fail",
}
TARGET = {
    "kind": "profit_target",
    "rule_id": "target",
    "amount_usd": "1000",
    "basis": "equity",
    "evaluated": "eod",
    "comparison": ">=",
    "action": "promote_phase",
    "require_flat": False,
}
COMMISSION = "50.00"

# (open, high, low, close) per bar: 09:01, 09:02, 16:00 of each session
BARS_BY_DAY: dict[dt.date, list[tuple[float, float, float, float]]] = {
    DAYS[0]: [
        (4800.0, 4800.0, 4800.0, 4800.0),
        (4800.0, 4800.0, 4761.25, 4761.25),
        (4761.25, 4761.25, 4761.25, 4761.25),
    ],
    DAYS[1]: [(4850.0, 4850.0, 4850.0, 4850.0)] * 3,
    DAYS[2]: [(4850.0, 4850.0, 4850.0, 4850.0)] * 3,
    DAYS[3]: [(4850.0, 4850.0, 4850.0, 4850.0)] * 3,
}


def _stamps() -> list[int]:
    out: list[int] = []
    for day in DAYS:
        out.extend([ct_ns(day, 9, 1), ct_ns(day, 9, 2), ct_ns(day, 16, 0)])
    return out


def _continuous() -> pl.DataFrame:
    stamps = _stamps()
    rows = [bar for day in DAYS for bar in BARS_BY_DAY[day]]
    return pl.DataFrame(
        {
            "symbol": ["ES"] * len(stamps),
            "event_time": stamps,
            "available_at": stamps,
            "open": [row[0] for row in rows],
            "high": [row[1] for row in rows],
            "low": [row[2] for row in rows],
            "close": [row[3] for row in rows],
            "volume": [100.0] * len(stamps),
            "contract": [ESH] * len(stamps),
        },
        schema=CONTINUOUS_BAR_SCHEMA,
    )


def build_synthetic_store(root: Path) -> Path:
    """The four synthetic futures datasets plus the synthetic calendar (no fee table needed)."""
    root = _shared_store(root)
    execution = _continuous()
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
        source="import:databento;price_basis=raw;rows_read=12;synthetic",
    )
    return root


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_synthetic_store(tmp_path_factory.mktemp("prop_stress_store") / "store")


def _config(*, params: dict[str, object] | None = None):
    """The four-session run: AlwaysLong one contract, no spread or slippage in its schedule."""
    overrides: dict[str, object] = {
        "window.start": DAYS[0].isoformat(),
        "window.end": DAYS[-1].isoformat(),
        "run.family": FAMILY,
    }
    if params is not None:
        overrides["strategy.params"] = params
    return config(**overrides)


def _rules() -> object:
    return ruleset(
        (DRAWDOWN,),
        (TARGET,),
        commissions={
            "status": "known",
            "components": _COMPONENTS_ALL_IN,
            "per_side_usd": {"ES": COMMISSION},
            "platform": None,
            "source": {
                "url": "https://example.invalid/synthetic-rules",
                "quote": "Synthetic rule value invented for a test, not a real firm's rule",
                "snapshot_sha256": "0" * 64,
                "retrieved_at": "2024-01-01T00:00:00+00:00",
                "synthetic": True,
            },
        },
    )


def _evaluate(artifacts: Path, store: Path, *, grid: StressGrid | None = None, **options: object):
    path = write_ruleset(artifacts / "ruleset.yaml", _rules())  # type: ignore[arg-type]
    run_config = options.pop("run_config", _config())
    return run_prop_evaluation(
        run_config,  # type: ignore[arg-type]
        ruleset_path=path,
        horizon_trading_days=2,
        execution_mode="manual",
        store_root=store,
        artifacts_root=artifacts,
        overwrite=True,
        stress=grid,
    )


def test_the_baseline_passes_on_the_later_session_and_the_cost_axis_flips_it_to_a_fail(
    store: Path, tmp_path: Path
) -> None:
    """The hand-computed cells: baseline passes on 06-04, 1.25x and 1.5x breach on 06-03's dip."""
    grid = StressGrid(name="cost-only", cost_multipliers=["1", "1.25", "1.5", "2"])
    result = _evaluate(tmp_path / "artifacts", store, grid=grid)
    scenario = result.summary["stress"]["scenarios"][0]  # type: ignore[index]
    cells = {cell["cell_id"]: cell for cell in scenario["cells"]}

    baseline = cells["baseline"]
    # 06-03 is the only start that sees the rally inside two trade dates; 06-04 and 06-05 are flat
    # (horizon) and 06-06's H trade dates do not fit in the data (censored)
    assert baseline["counts"] == {
        "pass": 1,
        "fail": 0,
        "timeout": 0,
        "horizon": 2,
        "censored": 1,
    }
    assert baseline["probability"]["value"] == pytest.approx(1 / 3)
    assert baseline["mean_net_cash_usd"] == "0.000000"

    for cell_id in ("cost=1.25", "cost=1.5", "cost=2"):
        cell = cells[cell_id]
        assert cell["counts"]["pass"] == 0, cell_id
        assert cell["counts"]["fail"] == 1, cell_id
        assert cell["flips"] == {"to_fail": 1, "to_pass": 0}, cell_id
        assert cell["probability"]["value"] == pytest.approx(0.0), cell_id
        assert cell["pass_probability_change"] == pytest.approx(-1 / 3), cell_id
        assert cell["dominant_failure_rule"] == "loss_limit", cell_id

    # the flip happens at 06-03's 09:02 bar (the dip), not at a later one
    frame = pl.read_parquet(result.evaluation_dir / STRESS_RESULT_FILE)
    earliest = DAYS[0]
    stressed = frame.filter(
        (pl.col("cell_id") == "cost=1.5") & (pl.col("start_trade_date") == earliest)
    )
    assert stressed["outcome"].to_list() == ["fail"]
    assert stressed["breached_rule"].to_list() == ["loss_limit"]
    # the baseline's own row for that start is a pass
    plain = frame.filter(
        (pl.col("cell_id") == "baseline") & (pl.col("start_trade_date") == earliest)
    )
    assert plain["outcome"].to_list() == ["pass"]


def test_every_cell_replays_the_same_starts_and_the_same_bootstrap(
    store: Path, tmp_path: Path
) -> None:
    """Common random numbers: identical start set, identical seed and block length per cell."""
    grid = StressGrid(name="crn", cost_multipliers=["1", "2"], slippage_ticks=[0, 1])
    result = _evaluate(tmp_path / "artifacts", store, grid=grid)
    frame = pl.read_parquet(result.evaluation_dir / STRESS_RESULT_FILE)
    base_dates = frame.filter(pl.col("cell_id") == "baseline")["start_trade_date"].to_list()
    for cell_id in frame["cell_id"].unique().to_list():
        assert (
            frame.filter(pl.col("cell_id") == cell_id)["start_trade_date"].to_list() == base_dates
        ), cell_id
    baseline = result.summary["scenarios"][0]["bootstrap"]["pass_probability"]  # type: ignore[index]
    for cell in result.summary["stress"]["scenarios"][0]["cells"]:  # type: ignore[index]
        record = cell["bootstrap"]["pass_probability"]
        assert record["seed"] == baseline["seed"], cell["cell_id"]
        assert record["block_length"] == baseline["block_length"], cell["cell_id"]
        assert record["observations"] == baseline["observations"], cell["cell_id"]


def test_no_cell_reports_a_cash_number_or_interval_when_cash_is_unavailable(
    store: Path, tmp_path: Path
) -> None:
    """Unknown cost components leave the cash status unavailable (None); every cell follows.

    Hand calculation: the synthetic ruleset declares all four components ``unknown`` and the run
    passes no cost assumption, so every attempt's cost is unknown and ``cash.status`` is
    ``unavailable`` with no number. A cell that multiplied the unknown cost must not report the
    pays/fees difference as a mean net cash (it would read as $0.000000) or an available
    interval: the baseline and every cell keep the unavailable status, a null mean, a null
    change and the baseline's unavailable interval.
    """
    unknown_source = {
        "url": "https://example.invalid/synthetic-rules",
        "quote": "Synthetic rule value invented for a test, not a real firm's rule",
        "snapshot_sha256": "0" * 64,
        "retrieved_at": "2024-01-01T00:00:00+00:00",
        "synthetic": True,
    }
    unknown_ruleset = ruleset(
        (DRAWDOWN,),
        (TARGET,),
        commissions={
            "status": "unknown",
            "components": _COMPONENTS_UNKNOWN,
            "platform": None,
            "source": unknown_source,
        },
    )
    path = write_ruleset(tmp_path / "ruleset.yaml", unknown_ruleset)
    grid = StressGrid(
        name="unknown-cost",
        cost_multipliers=["1", "1.5"],
        slippage_ticks=[0],
        execution_delay_bars=[0],
        joint_worst_corner=False,
    )
    result = run_prop_evaluation(
        _config(),  # type: ignore[arg-type]
        ruleset_path=path,
        horizon_trading_days=2,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
        overwrite=True,
        stress=grid,
    )
    baseline = result.summary["scenarios"][0]
    assert baseline["cash"]["status"] == "unavailable"
    assert baseline["cash"]["mean_net_cash_usd"] is None
    baseline_reason = baseline["cash"]["interval"]["reason"]
    assert baseline["cash"]["interval"]["status"] == "unavailable"
    assert baseline["funded"]["mean_net_cash_usd"] is None
    cells = result.summary["stress"]["scenarios"][0]["cells"]  # type: ignore[index]
    assert {cell["cell_id"] for cell in cells} == {"baseline", "cost=1.5"}
    for cell in cells:
        assert cell["cash"]["status"] == "unavailable", cell["cell_id"]
        assert cell["mean_net_cash_usd"] is None, cell["cell_id"]
        assert cell["mean_net_cash_change_usd"] is None, cell["cell_id"]
        assert cell["cash"]["mean_net_cash_usd"] is None, cell["cell_id"]
        assert cell["cash"]["interval"]["status"] == "unavailable", cell["cell_id"]
        assert cell["cash"]["interval"]["low"] is None, cell["cell_id"]
        assert cell["cash"]["interval"]["high"] is None, cell["cell_id"]
        assert cell["cash"]["interval"]["reason"] == baseline_reason, cell["cell_id"]


def test_the_delay_cell_replays_the_starts_and_is_reported(store: Path, tmp_path: Path) -> None:
    """A one-bar delay is a cell of its own: same starts, its own counts and its own bootstrap.

    The fill PRICE a delay implies is proved at the simulator level
    (``tests/unit/test_futures_stress_axes.py``), where the bar opens are known exactly; here the
    point is that the cell runs over the baseline's starts and reports its own numbers.
    """
    grid = StressGrid(
        name="delay",
        cost_multipliers=["1"],
        slippage_ticks=[0],
        execution_delay_bars=[0, 1],
        joint_worst_corner=False,
    )
    result = _evaluate(tmp_path / "artifacts", store, grid=grid)
    scenario = result.summary["stress"]["scenarios"][0]  # type: ignore[index]
    cells = {cell["cell_id"]: cell for cell in scenario["cells"]}
    assert cells["delay=1"]["starts"] == 4
    assert cells["delay=1"]["counts"]["pass"] == 1
    assert (
        cells["delay=1"]["bootstrap"]["pass_probability"]["seed"]
        == (
            result.summary["scenarios"][0]["bootstrap"]["pass_probability"]["seed"]  # type: ignore[index]
        )
    )


def test_a_parameter_cell_is_a_different_candidate_and_counts_as_a_trial(
    store: Path, tmp_path: Path
) -> None:
    """Parameter cells register in the C6 registry as trials, never as submission events."""
    artifacts = tmp_path / "artifacts"
    grid = StressGrid(
        name="params",
        cost_multipliers=["1"],
        slippage_ticks=[0],
        execution_delay_bars=[0],
        parameter_neighbourhood=ParameterNeighbourhood(enabled=True),
    )
    run_config = _config(params={"lookback": 10})
    result = _evaluate(artifacts, store, grid=grid, run_config=run_config)
    stress = result.summary["stress"]  # type: ignore[assignment]
    parameters = stress["parameter_neighbourhood"]
    assert parameters["enabled"] is True
    assert parameters["cells"] == 2  # -10% and +10%, never the 0 move
    assert parameters["trials_recorded"] == 2

    registry = DuckDBTrialRegistry(artifacts / "trial_registry.duckdb")
    assert registry.trial_count(FAMILY) == 2
    assert registry.total_trials(FAMILY) == 2
    # nothing submitted them: a stress parameter cell is a trial, not a submission event
    assert registry.submission_count(FAMILY) == 0

    scenario = stress["scenarios"][0]
    moved = [cell for cell in scenario["cells"] if cell["parameter"] is not None]
    assert [cell["parameter"] for cell in moved] == ["lookback", "lookback"]
    assert [cell["parameter_value"] for cell in moved] == [9.0, 11.0]
    assert [cell["parameter_delta"] for cell in moved] == ["-0.10", "0.10"]


def test_a_parameter_move_that_rounds_back_to_the_same_value_is_refused() -> None:
    """A cell that moves nothing would report the baseline's numbers under another name."""
    run_config = _config(params={"lookback": 3})
    with pytest.raises(ConfigurationError, match="rounds back to 3"):
        parameter_variant(run_config, "lookback", Decimal("0.10"))


def test_no_stress_writes_exactly_the_three_result_files_and_none_of_the_stress_keys(
    store: Path, tmp_path: Path
) -> None:
    """The inert addition: without a grid the artifact is the one C7b wrote, byte for byte."""
    first = _evaluate(tmp_path / "a", store)
    second = _evaluate(tmp_path / "b", store)
    assert first.evaluation_id == second.evaluation_id
    names = sorted(path.name for path in first.evaluation_dir.iterdir())
    assert names == sorted([*RESULT_FILES, "manifest.json"])
    for name in RESULT_FILES:
        assert (first.evaluation_dir / name).read_bytes() == (
            second.evaluation_dir / name
        ).read_bytes(), name
    assert "stress" not in first.summary
    manifest = json.loads((first.evaluation_dir / "manifest.json").read_text(encoding="utf-8"))
    assert "stress" not in manifest
    assert manifest["files"] == sorted(RESULT_FILES)
    assert first.artifact_id == second.artifact_id


def test_the_evaluation_basis_only_grows_when_a_grid_is_given() -> None:
    """A pre-C7c basis is reproduced exactly, so no existing evaluation id is renamed."""
    arguments = {
        "run_basis": "run",
        "ruleset_sha256": "abc",
        "horizon_trading_days": 20,
        "execution_mode": "automated",
        "payout_policy": "max_eligible",
        "cost_assumption": None,
        "scenarios_requested": "primary",
        "news_dataset": "econ_events_v2",
        "news_hash": "news",
        "exchange_fees_dataset": "exchange_fees_v1",
        "exchange_fees_hash": "fees",
        "participant_profile_sha256": None,
    }
    before = (
        "run|abc|horizon=20|execution_mode=automated|payout_policy=max_eligible|"
        "cost_assumption=:|participant_profile=|scenarios=primary|news=econ_events_v2:news|"
        "exchange_fees=exchange_fees_v1:fees|prop-evaluation:2"
    )
    assert evaluation_basis(**arguments) == before
    grid = StressGrid(name="basis")
    with_grid = evaluation_basis(**arguments, stress_hash=grid_sha256(grid))
    assert with_grid == f"{before}|stress={grid_sha256(grid)}"


def test_the_same_grid_and_inputs_reproduce_byte_identical_stress_artifacts(
    store: Path, tmp_path: Path
) -> None:
    """Two stress runs with the same grid are the same artifact, and the parquet has its schema."""
    grid = StressGrid(name="repeat", cost_multipliers=["1", "1.5"])
    first = _evaluate(tmp_path / "a", store, grid=grid)
    second = _evaluate(tmp_path / "b", store, grid=grid)
    assert first.evaluation_id == second.evaluation_id
    assert first.artifact_id == second.artifact_id
    for name in (*RESULT_FILES, STRESS_RESULT_FILE):
        assert (first.evaluation_dir / name).read_bytes() == (
            second.evaluation_dir / name
        ).read_bytes(), name
    frame = pl.read_parquet(first.evaluation_dir / STRESS_RESULT_FILE)
    assert dict(frame.schema) == PROP_STRESS_SCHEMA
    manifest = json.loads((first.evaluation_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["stress"]["grid_sha256"] == grid_sha256(grid)
    assert manifest["stress"]["result_file"] == STRESS_RESULT_FILE
    assert manifest["files"] == sorted([*RESULT_FILES, STRESS_RESULT_FILE])


def test_a_ruleset_with_a_share_shaped_rule_is_excluded_from_the_monotonicity_check(
    store: Path, tmp_path: Path
) -> None:
    """A consistency share can move either way with cost, so I15 says so instead of guessing."""
    rule = {
        "kind": "consistency",
        "rule_id": "share",
        "max_day_share": "0.5",
        "measure": "best_day_profit/total_profit",
        "window": "all_time",
        "applies_to": "pass",
        "comparison": "<=",
        "action": "promote_phase",
    }
    path = write_ruleset(
        tmp_path / "ruleset.yaml",
        ruleset((DRAWDOWN,), (TARGET, rule)),  # type: ignore[arg-type]
    )
    result = run_prop_evaluation(
        _config(),  # type: ignore[arg-type]
        ruleset_path=path,
        horizon_trading_days=2,
        execution_mode="manual",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
        overwrite=True,
        stress=StressGrid(name="share", cost_multipliers=["1", "2"]),
    )
    monotonicity = result.summary["stress"]["scenarios"][0]["monotonicity"]  # type: ignore[index]
    assert monotonicity["checked"] is False
    assert monotonicity["pairs_checked"] == 0
    assert monotonicity["excluded_rules"] == ["share"]
    assert "share-shaped or cap-shaped" in monotonicity["reason"]


def test_the_invariant_raises_when_a_costlier_cell_turns_a_failure_into_a_pass() -> None:
    """I15 is code, not a comment: a fabricated inversion is refused with what/where/how to fix."""
    start = DAYS[0]
    baseline = {
        start: CellObservation(
            start=start,
            outcome="fail",
            complete=True,
            breached_rule="loss_limit",
            net_cash_usd=Decimal("-50"),
        )
    }
    cell = grid_cells(StressGrid(name="invert", slippage_ticks=[0, 1]))[1]
    stressed = {
        start: CellObservation(
            start=start,
            outcome="pass",
            complete=True,
            breached_rule=None,
            net_cash_usd=Decimal("50"),
        )
    }
    with pytest.raises(InvariantViolation, match=r"I15\.cost_stress_monotonicity"):
        check_monotonicity(baseline, [(cell, stressed)], excluded_rules=[])
    # the same inversion is NOT checked when the ruleset declares a non-monotone rule
    assert check_monotonicity(baseline, [(cell, stressed)], excluded_rules=["share"]) == 0


def test_the_tally_counts_a_flip_in_both_directions_and_names_the_dominant_failure() -> None:
    """The flips are per attempt: pass->fail and fail->pass, with the most frequent breach rule."""
    starts = DAYS
    baseline = {
        start: CellObservation(
            start=start,
            outcome=("pass" if index % 2 else "fail"),
            complete=True,
            breached_rule=None if index % 2 else "loss_limit",
            net_cash_usd=Decimal(index),
        )
        for index, start in enumerate(starts)
    }
    stressed = {
        start: CellObservation(
            start=start,
            outcome=("fail" if index % 2 else "pass"),
            complete=True,
            breached_rule="loss_limit" if index % 2 else None,
            net_cash_usd=Decimal(-index),
        )
        for index, start in enumerate(starts)
    }
    cell = grid_cells(StressGrid(name="flips", slippage_ticks=[0, 1]))[1]
    result = tally(cell, stressed, baseline=baseline)
    assert (result.flips_to_fail, result.flips_to_pass) == (2, 2)
    assert result.dominant_failure_rule == "loss_limit"
    assert result.pass_probability == pytest.approx(0.5)


def test_the_stress_parquet_covers_every_scenario_cell_and_start(
    store: Path, tmp_path: Path
) -> None:
    """One row per (scenario, cell, start), and its digest is inside the seal's result files."""
    grid = StressGrid(name="rows", cost_multipliers=["1", "2"], slippage_ticks=[0])
    result = _evaluate(tmp_path / "artifacts", store, grid=grid)
    frame = pl.read_parquet(result.evaluation_dir / STRESS_RESULT_FILE)
    stress = result.summary["stress"]  # type: ignore[assignment]
    cells = sum(len(scenario["cells"]) for scenario in stress["scenarios"])
    starts = result.summary["start_dates"]["count"]  # type: ignore[index]
    assert frame.height == cells * starts
    manifest = json.loads((result.evaluation_dir / "manifest.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(
        "\n".join(
            f"{name}:{hashlib.sha256((result.evaluation_dir / name).read_bytes()).hexdigest()}"
            for name in sorted(manifest["files"])
        ).encode("utf-8")
    ).hexdigest()
    assert digest == manifest["results_digest"]

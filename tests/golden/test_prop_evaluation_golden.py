"""Golden equivalence test for ``run_prop_evaluation`` (C7b/C7c, ADR-0107/0110).

The prop evaluation is a pure function of its inputs: the only wall-clock read is the seal's
``created_at`` in ``manifest.json``. This test pins the byte-identical artifacts of several fixed,
small but non-trivial evaluations -- the ``attempts.parquet`` SHA-256, the ``summary.json``
SHA-256 (no wall-clock fields), the ``prop_stress.parquet`` SHA-256 where a grid is given, and the
manifest SHA-256 with ``created_at`` stripped -- so any optimisation that changes a single output
byte fails here. The coverage spans the rule shapes the per-bar overlay evaluates (intraday and
end-of-day trailing drawdown, a daily loss limit with a news window, a funded phase with payouts
that reaches a pass, a stress grid, the null probe with a mixed-frequency pass set (an EOD target
plus a frequency-less minimum), and both execution modes).

Everything runs on the synthetic store built by ``tests.integration.test_futures_prop``: nothing
reads the real store, the real home or the repository. Regeneration requires ``--regen-golden``
and a justification in the commit message plus a changelog entry (AGENTS.md section 1.6, 7).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import polars as pl
import pytest
import yaml

from crucible.experiments.futures_prop import run_prop_evaluation
from crucible.prop.ruleset import PropRuleset
from crucible.prop.stress import StressGrid
from tests.integration.test_futures_prop import (
    _COMPONENTS_ALL_IN,
    DRAWDOWN,
    NEWS,
    TARGET,
    build_store,
    config,
    ruleset,
    write_ruleset,
)

FIXTURE = Path("tests/golden/fixtures/prop_evaluation_golden.json")

_NS_PER_DAY = 86_400 * 1_000_000_000
_LONG_DATES = frozenset({"2024-06-03", "2024-06-06", "2024-06-11"})


def _selective_long_signal(bars: pl.LazyFrame, params: object) -> pl.LazyFrame:
    """Long (score 1) on three fixed trade dates, flat (score 0) elsewhere.

    The three dates are the days before the synthetic store's +30 moves (``PRICES``), so the
    position captures every rally and sits flat through every -50 drop. The target CHANGES day to
    day, so a phase that passes and flattens lets the next phase re-enter once the decided target
    differs from the flattened one (the signal-reset block, ADR-0090) -- a constant-one signal
    would leave a funded phase flat forever.
    """
    del params
    return bars.with_columns(
        pl.from_epoch("event_time", time_unit="ns")
        .dt.replace_time_zone("UTC")
        .dt.date()
        .cast(pl.String)
        .is_in(_LONG_DATES)
        .cast(pl.Int64)
        .alias("score")
    ).select(pl.col("event_time").alias("ts"), "score")


_selective_long_signal.scale_invariant = True  # type: ignore[attr-defined]

_TRAILING_INTRA: dict[str, object] = {
    "kind": "trailing_drawdown",
    "rule_id": "trail_intraday",
    "amount_usd": "2000",
    "mode": "intraday",
    "evaluated": "intraday",
    "basis": "equity",
    "hwm_basis": "equity",
    "comparison": "<=",
    "action": "fail",
}
_TRAILING_EOD: dict[str, object] = {**_TRAILING_INTRA, "rule_id": "trail_eod", "mode": "eod"}
_DLL: dict[str, object] = {
    "kind": "daily_loss",
    "rule_id": "dll",
    "amount_usd": "1500",
    "reference": "day_start_balance",
    "basis": "equity",
    "evaluated": "intraday",
    "comparison": "<=",
    "action": "fail",
    "reset": {"time": "17:00:00", "tz": "America/Chicago"},
}
_MIN_DAYS: dict[str, object] = {
    "kind": "min_trading_days",
    "rule_id": "min_days",
    "days": 2,
    "unit": "trading_days",
    "day_counts_if": {"min_trades": 1},
    "comparison": ">=",
    "action": "promote_phase",
}
"""A two-day minimum with no declared frequency: an intraday pass condition (ADR-0107 section 9)."""
_FUNDED_TARGET: dict[str, object] = {
    "kind": "profit_target",
    "rule_id": "funded_target",
    "amount_usd": "2000",
    "basis": "equity",
    "evaluated": "eod",
    "comparison": ">=",
    "action": "promote_phase",
    "require_flat": False,
    "source": {
        "url": "https://example.invalid/synthetic-rules",
        "quote": "Synthetic rule value invented for a test, not a real firm's rule",
        "snapshot_sha256": "0" * 64,
        "retrieved_at": "2024-01-01T00:00:00+00:00",
        "synthetic": True,
    },
    "evidence": "official_quote",
}


def _two_phase_ruleset() -> PropRuleset:
    """An evaluation phase that passes on a +30 day, then a funded phase with a payout rule and a
    funded profit target that reaches a terminal pass (``passed_terminal``, ADR-0107 section 9)."""
    raw = yaml.safe_load(
        (Path("tests/fixtures/prop/synthetic_p_payout.yaml")).read_text(encoding="utf-8")
    )
    source = {
        "url": "https://example.invalid/synthetic-rules",
        "quote": "Synthetic rule value invented for a test, not a real firm's rule",
        "snapshot_sha256": "0" * 64,
        "retrieved_at": "2024-01-01T00:00:00+00:00",
        "synthetic": True,
    }
    evaluation = {
        "phase_id": "evaluation",
        "kind": "evaluation",
        "starting_balance_usd": "50000",
        "rules": [dict(DRAWDOWN) | {"source": source, "evidence": "official_quote"}],
        "pass_conditions": [dict(TARGET) | {"source": source, "evidence": "official_quote"}],
        "fees": [],
        "max_trading_days": None,
        "max_calendar_days": None,
    }
    funded = raw["phases"][0]
    funded["pass_conditions"] = [dict(_FUNDED_TARGET)]
    raw["phases"] = [evaluation, funded]
    return PropRuleset.model_validate(raw)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _surface(evaluation_dir: Path) -> dict[str, object]:
    """The deterministic surface of one finished evaluation (the manifest minus ``created_at``)."""
    manifest = json.loads((evaluation_dir / "manifest.json").read_text(encoding="utf-8"))
    assert isinstance(manifest, dict)
    manifest.pop("created_at", None)
    manifest_bytes = json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8") + b"\n"
    stress_path = evaluation_dir / "prop_stress.parquet"
    return {
        "attempts_sha256": _sha256(evaluation_dir / "attempts.parquet"),
        "summary_sha256": _sha256(evaluation_dir / "summary.json"),
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "stress_sha256": _sha256(stress_path) if stress_path.exists() else None,
        "evaluation_id": manifest.get("evaluation_id"),
    }


def _run(
    tmp_path: Path,
    store: Path,
    ruleset_object: PropRuleset,
    *,
    run_config: object,
    horizon: int,
    execution_mode: str,
    stress: StressGrid | None = None,
    max_workers: int | None = None,
) -> dict[str, object]:
    ruleset_file = write_ruleset(tmp_path / "ruleset.yaml", ruleset_object)
    result = run_prop_evaluation(
        run_config,  # type: ignore[arg-type]
        ruleset_path=ruleset_file,
        horizon_trading_days=horizon,
        execution_mode=execution_mode,  # type: ignore[arg-type]
        payout_policy="max_eligible",
        store_root=store,
        artifacts_root=tmp_path / "artifacts",
        overwrite=True,
        stress=stress,
        max_workers=max_workers,
    )
    return _surface(result.evaluation_dir)


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_store(tmp_path_factory.mktemp("prop_golden_store") / "store")


def _cases(tmp_path: Path, store: Path) -> dict[str, dict[str, object]]:
    """Every case this golden pins, in a fixed order, each over a fresh artifacts subtree.

    The entrypoint is fully qualified (``tests.integration.test_futures_prop``): the unqualified
    form only resolves because pytest puts ``tests/integration`` on ``sys.path`` for that test's
    own run, which a golden test in another directory cannot rely on.
    """
    base_cfg = config(**{"strategy.entrypoint": "tests.integration.test_futures_prop:ALWAYS_LONG"})
    alternating_cfg = config(
        **{
            "strategy.entrypoint": (
                "tests.golden.test_prop_evaluation_golden:_selective_long_signal"
            )
        }
    )
    null_cfg = config(
        **{
            "strategy.entrypoint": "examples.null_probe.futures_signal:null_probe_signal",
            "strategy.params": {"seed": 1, "entry_time": "10:01"},
            "execution.stop_ticks": 20,
            "execution.target_ticks": 20,
        }
    )
    stress = StressGrid(
        name="small",
        cost_multipliers=["1", "1.25"],
        slippage_ticks=[0, 1],
        execution_delay_bars=[0],
        joint_worst_corner=False,
    )
    out: dict[str, dict[str, object]] = {}
    out["intraday_trailing_manual"] = _run(
        tmp_path / "intraday",
        store,
        ruleset((_TRAILING_INTRA,), (TARGET,)),
        run_config=base_cfg,
        horizon=5,
        execution_mode="manual",
    )
    out["eod_trailing_manual"] = _run(
        tmp_path / "eod",
        store,
        ruleset((_TRAILING_EOD,), (TARGET,)),
        run_config=base_cfg,
        horizon=5,
        execution_mode="manual",
    )
    out["dll_news_manual"] = _run(
        tmp_path / "dll_news",
        store,
        ruleset((_DLL,), (TARGET,), extra_rules=[NEWS]),
        run_config=base_cfg,
        horizon=5,
        execution_mode="manual",
    )
    out["payout_funded_pass_manual"] = _run(
        tmp_path / "funded",
        store,
        _two_phase_ruleset(),
        run_config=alternating_cfg,
        horizon=10,
        execution_mode="manual",
    )
    out["stress_small_grid_automated"] = _run(
        tmp_path / "stress",
        store,
        ruleset(
            (DRAWDOWN,),
            (TARGET,),
            commissions={
                "status": "known",
                "components": _COMPONENTS_ALL_IN,
                "per_side_usd": {"ES": "50.00"},
                "platform": None,
                "source": {
                    "url": "https://example.invalid/synthetic-rules",
                    "quote": "Synthetic rule value invented for a test, not a real firm's rule",
                    "snapshot_sha256": "0" * 64,
                    "retrieved_at": "2024-01-01T00:00:00+00:00",
                    "synthetic": True,
                },
            },
        ),
        run_config=base_cfg,
        horizon=5,
        execution_mode="automated",
        stress=stress,
    )
    out["null_probe_manual"] = _run(
        tmp_path / "null_probe",
        store,
        # the EOD target with a frequency-less minimum: the mixed-frequency pass set that used to
        # pass intraday without its target (ADR-0107 amendment of 2026-12-05)
        ruleset((DRAWDOWN,), (TARGET, _MIN_DAYS)),
        run_config=null_cfg,
        horizon=5,
        execution_mode="manual",
    )
    out["baseline_automated"] = _run(
        tmp_path / "automated",
        store,
        ruleset((DRAWDOWN,), (TARGET,)),
        run_config=base_cfg,
        horizon=5,
        execution_mode="automated",
    )
    return out


@pytest.mark.golden
def test_prop_evaluations_match_the_stored_golden(
    store: Path, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    actual = _cases(tmp_path, store)
    if request.config.getoption("--regen-golden"):
        FIXTURE.write_text(
            json.dumps(actual, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        pytest.skip("golden fixture regenerated; justify this in the commit message")
    assert FIXTURE.is_file(), "generate it once with --regen-golden and commit with a justification"
    expected = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert actual == expected, (
        "golden mismatch: a prop-evaluation artifact changed. If intentional, regenerate with "
        "--regen-golden and justify it in the commit and CHANGELOG (never silently)."
    )


def test_the_attempt_pool_is_byte_identical_to_the_sequential_run(
    store: Path, tmp_path: Path
) -> None:
    """The same evaluation with ``max_workers=1`` and ``max_workers=2``: identical bytes.

    ADR-0111: the attempts are independent, and the pool merges in start-date order, never
    completion order, so the worker count cannot change a single output byte.
    """
    cfg = config(**{"strategy.entrypoint": "tests.integration.test_futures_prop:ALWAYS_LONG"})
    ruleset_object = ruleset((DRAWDOWN,), (TARGET,))
    sequential = _run(
        tmp_path / "seq",
        store,
        ruleset_object,
        run_config=cfg,
        horizon=5,
        execution_mode="manual",
        max_workers=1,
    )
    parallel = _run(
        tmp_path / "par",
        store,
        ruleset_object,
        run_config=cfg,
        horizon=5,
        execution_mode="manual",
        max_workers=2,
    )
    assert parallel == sequential


def test_the_reference_path_reaches_the_pool_workers(store: Path, tmp_path: Path) -> None:
    """``_reference_path()`` disables the fast path in workers too (ADR-0116): the pooled
    reference run must produce the same bytes as the pooled fast run, and the flag itself is
    checked in ``tests/unit/test_prop_fast_path_switch.py``."""
    from crucible.prop.attempt import _reference_path

    cfg = config(**{"strategy.entrypoint": "tests.integration.test_futures_prop:ALWAYS_LONG"})
    ruleset_object = ruleset((DRAWDOWN,), (TARGET,))
    fast = _run(
        tmp_path / "fast",
        store,
        ruleset_object,
        run_config=cfg,
        horizon=5,
        execution_mode="manual",
        max_workers=2,
    )
    with _reference_path():
        reference = _run(
            tmp_path / "reference",
            store,
            ruleset_object,
            run_config=cfg,
            horizon=5,
            execution_mode="manual",
            max_workers=2,
        )
    assert reference == fast

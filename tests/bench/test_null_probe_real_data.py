"""Opt-in acceptance of the null probe on the real ES datasets (ADR-0110).

Run: ``CRUCIBLE_DATA_STORE=D:/proyectos/crucible/data/processed uv run pytest -m bench tests/bench
-q -k null_probe``. Needs the four ``es_1m_*_v3`` datasets of ``docs/data/glbx-futures-1m.md``, the
``econ_events_v2`` calendar and the ``exchange_fees_v1`` table; skips when any is missing.

The configuration is the shipped example's own, unchanged: ES 2024-01-02 .. 2024-12-31, the last
trade date of the pre-vault span (ADR-0105), 50,000 USD at 0.5 % (a 20-tick 1R bracket), the entry
at 10:00 New York, the flat clock at 11:55 Chicago and ``allow_unverified_sessions`` on, because
the MLK 2024 session's early close is a window no transcribed CME schedule covers. The evaluation is
a prop evaluation against a real ruleset, because the pass probability of a zero-edge signal IS the
calibration.

What this asserts (a bench never gates correctness): it runs on a real year of one-minute ES bars,
every start is classified, the estimate is ``partial`` and never a verdict, and the artifact
verifies. The counts are printed, never pinned: a data or ruleset update must not fail a benchmark.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from crucible.experiments.artifact_id import verify_artifact
from crucible.experiments.futures_config import load_futures_config
from crucible.experiments.futures_prop import OUTCOMES, run_prop_evaluation

STORE = Path(os.environ.get("CRUCIBLE_DATA_STORE", "data/processed"))
RULESET = Path("rulesets/prop/topstep/topstep-trading-combine-50k.v1.yaml")
UPPER_BOUND = Path("rulesets/prop/cost_assumptions/upper_bound_v1.yaml")
CONFIG = Path("examples/futures/null_probe.yaml")
HORIZON = 60

pytestmark = pytest.mark.bench


def _need() -> None:
    needed = (
        "es_1m_cont_v3",
        "es_1m_cont_ratio_v3",
        "es_1m_rolls_v3",
        "es_1m_raw",
        "econ_events_v2",
        "exchange_fees_v1",
    )
    if not STORE.is_dir():
        pytest.skip(f"no data store at {STORE}; set CRUCIBLE_DATA_STORE")
    for dataset in needed:
        if not (STORE / dataset / "manifest.json").is_file():
            pytest.skip(f"{dataset} is not built in {STORE}; see docs/data/glbx-futures-1m.md")
    for path in (RULESET, UPPER_BOUND, CONFIG):
        if not path.is_file():
            pytest.skip(f"missing {path}")


def _config():
    """The shipped example, untouched: it already carries the entry, flat and session decisions."""
    return load_futures_config(CONFIG)


def test_the_probe_is_evaluated_against_a_real_ruleset(tmp_path: Path) -> None:
    _need()
    started = time.perf_counter()
    result = run_prop_evaluation(
        _config(),
        ruleset_path=RULESET,
        horizon_trading_days=HORIZON,
        execution_mode="manual",
        payout_policy="max_eligible",
        cost_assumption=UPPER_BOUND,
        store_root=STORE,
        artifacts_root=tmp_path / "artifacts",
        overwrite=True,
    )
    elapsed = time.perf_counter() - started
    summary = result.summary["scenarios"][0]
    counts = summary["counts"]
    print(
        f"\nnull probe bench: {elapsed:.1f}s for {summary['starts']} starts "
        f"({summary['complete_starts']} complete), outcomes {counts}, "
        f"{summary['probability']['field']} {summary['probability']['value']}, "
        f"cash {summary['cash']['mean_net_cash_usd']} ({summary['cash']['status']})"
    )
    assert summary["starts"] > 200
    assert set(counts) == set(OUTCOMES)
    assert summary["probability"]["field"] in ("pass_probability", "conditional_pass_probability")
    reasons = " ".join(summary["probability"]["reasons"])
    assert "upper bound" in reasons  # the cost file is labelled, never silent
    assert verify_artifact(result.evaluation_dir) == result.artifact_id
    manifest = json.loads((result.evaluation_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["window"]["end"] == "2024-12-31"  # never past the vault's start
    assert manifest["trial_recorded"] is False

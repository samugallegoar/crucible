"""The prop verdict (C7e, ADR-0114): every blocker alone, the AND, the floor and the bar.

Each test builds the verdict inputs by hand: the numbers, the labels and the null reference's
match keys are literals, so a rule that fires for the wrong reason is visible. The null reference
is the same in every case unless a test replaces it, which keeps "one blocker" truly one.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pytest

from crucible.core.errors import ConfigurationError
from crucible.prop.null_reference import (
    NullReference,
    NullReferenceCell,
    NullReferenceKeys,
    NullReferenceRuleset,
    NullReferenceWindow,
    check_match,
    load_null_reference,
    null_bar_of,
)
from crucible.prop.verdict import (
    ALPHA,
    MIN_INDEPENDENT_ATTEMPTS,
    NO_EDGE_DETECTED,
    NOT_CONCLUSIVE,
    SOME_EVIDENCE,
    SOME_EVIDENCE_TEXT,
    PropCutObservation,
    PropVerdictInputs,
    prop_verdict,
)

_BAR = 0.30
_WINDOW = (dt.date(2022, 1, 3), dt.date(2024, 1, 3))
"""Two calendar years: clears ``short_sample`` and ``very_short_sample``."""


def _keys(**overrides: object) -> NullReferenceKeys:
    base: dict[str, object] = {
        "ruleset_id": "synthetic-firm",
        "ruleset_sha256": "a" * 64,
        "window_start": _WINDOW[0].isoformat(),
        "window_end": _WINDOW[1].isoformat(),
        "horizon_trading_days": 20,
        "execution_mode": "manual",
        "payout_policy": "max_eligible",
        "cost_assumption_sha256": None,
        "participant_profile_sha256": None,
        "data_fingerprint": "f" * 64,
    }
    base.update(overrides)
    return NullReferenceKeys.model_validate(base)


def _reference(**overrides: object) -> NullReference:
    keys = _keys()
    base: dict[str, object] = {
        "kind": "prop_null_reference",
        "schema_version": 2,
        "ruleset": NullReferenceRuleset(
            ruleset_id=keys.ruleset_id, version=1, sha256=keys.ruleset_sha256
        ),
        "window": NullReferenceWindow(start=keys.window_start, end=keys.window_end),
        "horizon_trading_days": keys.horizon_trading_days,
        "execution_mode": keys.execution_mode,
        "payout_policy": keys.payout_policy,
        "cost_assumption_sha256": None,
        "participant_profile_sha256": None,
        "data_fingerprint": keys.data_fingerprint,
        "risks": ["0.005"],
        "seeds": [1],
        "cells": [
            NullReferenceCell(
                risk_fraction="0.005",
                seed=1,
                pass_probability=_BAR,
                starts=100,
                complete_starts=100,
            )
        ],
        "null_bar": _BAR,
        "null_bar_cell": {"risk_fraction": "0.005", "seed": 1},
        "source_note": "synthetic",
    }
    base.update(overrides)
    return NullReference.model_validate(base)


def _inputs(**overrides: object) -> PropVerdictInputs:
    """Every guard passing: the sample is far above the bar and every label is clean."""
    base: dict[str, object] = {
        "samples": np.full(200, 0.60, dtype=np.float64),
        "probability": 0.60,
        "raw_low": 0.55,
        "raw_high": 0.65,
        "effective_trials": 1,
        "trials_source": "one",
        "effective_independent_attempts": MIN_INDEPENDENT_ATTEMPTS + 10,
        "estimate_status": "conditional",
        "evaluation_status": "conditional_on_modeled_rules",
        "unmodeled_materialities": (),
        "eligibility_status": "eligible",
        "ruleset_unverified": False,
        "counterfactual_starts": 0,
        "cost_bound": None,
        "cash_status": "exact",
        "window_start": _WINDOW[0],
        "window_end": _WINDOW[1],
        "stress_assessed": True,
        "worst_corner": 0.45,
        "stress_to_pass": 0,
        "stress_to_fail": 1,
        "stress_flip_cells": (("cost_1.25", 0, 1),),
        "cuts_assessed": True,
        "cuts": (
            PropCutObservation("calendar_year", "2022", "available", 0.55, 0.65),
            PropCutObservation("calendar_year", "2023", "available", 0.55, 0.65),
            PropCutObservation("regime", "low", "available", 0.55, 0.65),
        ),
        "session_fails_eth": 1,
        "session_fails_total": 10,
        "match_keys": _keys(),
    }
    base.update(overrides)
    return PropVerdictInputs(**base)  # type: ignore[arg-type]


def test_every_guard_passing_reaches_some_evidence_and_uses_the_fixed_sentence() -> None:
    verdict = prop_verdict(_inputs(), _reference())
    assert verdict.level == SOME_EVIDENCE
    assert verdict.text == SOME_EVIDENCE_TEXT
    assert verdict.blockers == []


@pytest.mark.parametrize(
    ("override", "blocker"),
    [
        ({"ruleset_unverified": True}, "ruleset_unverified"),
        ({"unmodeled_materialities": ("material",)}, "material_rule_unmodeled"),
        ({"unmodeled_materialities": ("critical",)}, "material_rule_unmodeled"),
        ({"eligibility_status": "blocked_by_compliance"}, "blocked_by_compliance"),
        ({"eligibility_status": "unknown"}, "eligibility_unknown"),
        ({"effective_independent_attempts": 10.0}, "few_independent_attempts"),
        ({"effective_independent_attempts": None}, "few_independent_attempts"),
        ({"window_end": dt.date(2023, 1, 3)}, "very_short_sample"),
        (
            {"samples": np.linspace(0.0, 0.5, 200)},
            "not_above_null",
        ),
        ({"stress_assessed": False}, "stress_not_assessed"),
        ({"worst_corner": 0.10}, "fragile_to_stress"),
        ({"worst_corner": None}, "fragile_to_stress"),
        ({"cuts_assessed": False}, "cuts_not_assessed"),
        (
            {"cuts": (PropCutObservation("calendar_year", "2022", "available", 0.10, 0.20),)},
            "uneven_across_years",
        ),
        ({"estimate_status": "partial"}, "estimate_not_conditional"),
        ({"estimate_status": "unavailable"}, "estimate_not_conditional"),
    ],
)
def test_each_blocker_fires_alone_and_caps_the_level(
    override: dict[str, object], blocker: str
) -> None:
    verdict = prop_verdict(_inputs(**override), _reference())
    assert blocker in verdict.blockers
    assert verdict.level == NOT_CONCLUSIVE
    assert verdict.level != SOME_EVIDENCE


def test_no_reference_is_null_not_assessed_and_not_conclusive() -> None:
    verdict = prop_verdict(_inputs(), None)
    assert verdict.level == NOT_CONCLUSIVE
    assert verdict.blockers == ["null_not_assessed"]
    assert verdict.null_bar is None
    assert "null reference" in verdict.text


def test_an_upper_bound_at_or_below_the_bar_is_no_edge_detected_even_with_blockers() -> None:
    inputs = _inputs(samples=np.full(200, 0.10, dtype=np.float64), ruleset_unverified=True)
    verdict = prop_verdict(inputs, _reference())
    assert verdict.level == NO_EDGE_DETECTED
    assert "ruleset_unverified" in verdict.blockers


def test_a_short_window_between_one_and_two_years_is_only_a_flag() -> None:
    verdict = prop_verdict(_inputs(window_end=dt.date(2023, 7, 3)), _reference())
    assert "very_short_sample" not in verdict.blockers
    assert "short_sample" in [flag.code for flag in verdict.flags]
    assert verdict.level == SOME_EVIDENCE


def test_bonferroni_widens_the_compared_interval_with_the_effective_trials() -> None:
    samples = np.linspace(0.40, 0.80, 500)
    one = prop_verdict(_inputs(samples=samples), _reference())
    many = prop_verdict(_inputs(samples=samples, effective_trials=40), _reference())
    assert one.confidence == pytest.approx(1.0 - ALPHA)
    assert many.confidence == pytest.approx(1.0 - ALPHA / 40)
    assert many.interval_low is not None
    assert one.interval_low is not None
    assert many.interval_high is not None
    assert one.interval_high is not None
    assert many.interval_low < one.interval_low
    assert many.interval_high > one.interval_high
    assert many.document()["interval"]["confidence"] == pytest.approx(1.0 - ALPHA / 40)


def test_a_reference_from_another_ruleset_is_refused() -> None:
    other = _reference(ruleset=NullReferenceRuleset(ruleset_id="other", version=1, sha256="a" * 64))
    with pytest.raises(ConfigurationError, match="ruleset id"):
        prop_verdict(_inputs(), other)


def test_an_identical_window_is_accepted() -> None:
    reference = _reference(
        window=NullReferenceWindow(start=_WINDOW[0].isoformat(), end=_WINDOW[1].isoformat())
    )
    check_match(reference, _keys())


def test_a_wider_reference_is_refused_for_the_working_year() -> None:
    reference = _reference(window=NullReferenceWindow(start="2024-01-02", end="2024-12-31"))
    keys = _keys(window_start="2024-01-16", window_end="2024-12-31")
    with pytest.raises(ConfigurationError, match="exactly this window") as raised:
        check_match(reference, keys)
    message = str(raised.value)
    assert "2024-01-02..2024-12-31" in message
    assert "2024-01-16..2024-12-31" in message


@pytest.mark.parametrize(
    ("start", "end"),
    [
        pytest.param("2023-01-02", "2024-01-03", id="wider-start-same-end"),
        pytest.param("2022-01-03", "2023-12-31", id="same-start-narrower-end"),
        pytest.param("2024-01-02", "2024-12-31", id="later-start-and-end"),
        pytest.param("2022-06-01", "2023-01-03", id="narrower-window"),
        pytest.param("2022-01-04", "2024-01-03", id="later-start-same-end"),
    ],
)
def test_any_non_identical_window_is_refused(start: str, end: str) -> None:
    reference = _reference(window=NullReferenceWindow(start=start, end=end))
    with pytest.raises(ConfigurationError, match="exactly this window") as raised:
        check_match(reference, _keys())
    message = str(raised.value)
    assert start in message
    assert end in message
    assert _WINDOW[0].isoformat() in message
    assert _WINDOW[1].isoformat() in message
    assert "crucible futures prop-null" in message


def test_a_reference_from_the_evening_reentry_probe_is_refused(tmp_path: Path) -> None:
    """A version 1 reference was measured while the probe re-entered in the evening session."""
    old = _reference().model_dump(mode="json")
    old["schema_version"] = 1
    path = tmp_path / "old_reference.json"
    path.write_text(json.dumps(old), encoding="utf-8")
    with pytest.raises(ConfigurationError) as raised:
        load_null_reference(path)
    message = str(raised.value)
    assert str(path) in message
    assert "schema_version 1" in message
    assert "schema_version 2" in message
    assert "evening session" in message
    assert "crucible futures prop-null" in message
    assert "Rebuild" in message


def test_a_reference_with_a_missing_or_unknown_version_is_refused(tmp_path: Path) -> None:
    old = _reference().model_dump(mode="json")
    old["schema_version"] = 99
    path = tmp_path / "future_reference.json"
    path.write_text(json.dumps(old), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="crucible futures prop-null"):
        load_null_reference(path)


def test_the_bar_is_the_maximum_over_the_cells_and_ties_keep_the_first() -> None:
    cells = [
        NullReferenceCell(
            risk_fraction="0.0025", seed=1, pass_probability=0.10, starts=10, complete_starts=10
        ),
        NullReferenceCell(
            risk_fraction="0.005", seed=1, pass_probability=None, starts=0, complete_starts=0
        ),
        NullReferenceCell(
            risk_fraction="0.01", seed=1, pass_probability=0.42, starts=10, complete_starts=10
        ),
        NullReferenceCell(
            risk_fraction="0.01", seed=2, pass_probability=0.42, starts=10, complete_starts=10
        ),
    ]
    bar, best = null_bar_of(cells)
    assert bar == 0.42
    assert best.risk_fraction == "0.01"
    assert best.seed == 1


def test_a_reference_with_no_measured_cell_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="no null-probe cell"):
        null_bar_of(
            [
                NullReferenceCell(
                    risk_fraction="0.005",
                    seed=1,
                    pass_probability=None,
                    starts=0,
                    complete_starts=0,
                )
            ]
        )


def test_the_verdict_never_says_a_strategy_works_passes_or_is_recommended() -> None:
    levels = [
        prop_verdict(_inputs(), _reference()),
        prop_verdict(_inputs(), None),
        prop_verdict(_inputs(samples=np.full(200, 0.0)), _reference()),
    ]
    for verdict in levels:
        lowered = verdict.text.lower()
        for forbidden in ("works", "recommended", "will pass", "is a pass"):
            assert forbidden not in lowered


def test_only_the_confirmed_real_rulesets_can_reach_some_evidence() -> None:
    """With every other guard passing, ``ruleset_unverified`` decides it for each shipped file.

    The verified files are exactly the one-off delegated confirmation of ADR-0107 section 2
    (all of Lucid and the FundedNext Flex plans); every other one (including the 26 new Topstep
    v2 files of ADR-0119, the 6 FTMO v2 files, the 20 MFFU v2 files and the 12 FundedNext v2
    files) must never be ``some_evidence``.
    """
    rulesets = sorted(
        path
        for path in Path("rulesets/prop").glob("*/*.yaml")
        if path.parent.name != "cost_assumptions" and not path.name.endswith(".verification.yaml")
    )
    assert rulesets, "the tracked rulesets are the point of this test"
    from crucible.prop.ruleset import load_ruleset

    verified = 0
    for path in rulesets:
        loaded = load_ruleset(path)
        confirmed = path.parent.name == "lucid" or path.name.startswith("fundednext-futures-flex-")
        assert loaded.verified is confirmed, path
        verified += loaded.verified
        verdict = prop_verdict(_inputs(ruleset_unverified=not loaded.verified), _reference())
        assert ("ruleset_unverified" in verdict.blockers) is not confirmed, path
        assert (verdict.level == SOME_EVIDENCE) is confirmed, path
    assert (verified, len(rulesets) - verified) == (47, 218)

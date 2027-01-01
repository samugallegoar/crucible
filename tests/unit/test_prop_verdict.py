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
from tests.prop_verified import CONFIRMED_BY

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
        "evaluation_status": "complete",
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
        ({"evaluation_status": "conditional_on_modeled_rules"}, "material_rule_unmodeled"),
        ({"evaluation_status": "blocked"}, "material_rule_unmodeled"),
        ({"eligibility_status": "blocked_by_compliance"}, "blocked_by_compliance"),
        ({"eligibility_status": "unknown"}, "eligibility_unknown"),
        ({"effective_independent_attempts": 10.0}, "few_independent_attempts"),
        ({"effective_independent_attempts": None}, "few_independent_attempts"),
        # one day short of the one-year anniversary of 2022-01-03 (2023-01-03): the inclusive
        # window 2022-01-03..2023-01-01 covers 364 of that year's 365 days, below 1 year
        ({"window_end": dt.date(2023, 1, 1)}, "very_short_sample"),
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


@pytest.mark.parametrize(
    ("start", "end", "years", "very_short", "short"),
    [
        # a full calendar year, inclusive: 2024-01-01..2024-12-31 ends on the day before the
        # 2025-01-01 anniversary, so it spans exactly 1.0 year even though 2024 is a leap year
        pytest.param(dt.date(2024, 1, 1), dt.date(2024, 12, 31), 1.0, False, True, id="leap-year"),
        pytest.param(
            dt.date(2024, 1, 1),
            dt.date(2024, 12, 30),
            365.0 / 366.0,
            True,
            False,
            id="leap-year-minus-one-day",
        ),
        # a non-leap calendar year, inclusive: 2023-01-01..2023-12-31 ends on the day before
        # the 2024-01-01 anniversary, so it spans exactly 1.0 year
        pytest.param(
            dt.date(2023, 1, 1), dt.date(2023, 12, 31), 1.0, False, True, id="non-leap-year"
        ),
        pytest.param(
            dt.date(2023, 1, 1),
            dt.date(2023, 12, 30),
            364.0 / 365.0,
            True,
            False,
            id="non-leap-year-minus-one-day",
        ),
        # two calendar years inclusive: 2022-01-03..2024-01-02 ends one day before the
        # 2024-01-03 anniversary -> exactly 2.0 years
        pytest.param(dt.date(2022, 1, 3), dt.date(2024, 1, 2), 2.0, False, False, id="two-years"),
        pytest.param(
            dt.date(2022, 1, 3),
            dt.date(2024, 1, 1),
            1.0 + 364.0 / 365.0,
            False,
            True,
            id="two-years-minus-one-day",
        ),
        # a leap-day start clamps its anniversary to 28 February in the next non-leap year:
        # 2024-02-29..2025-02-27 is exactly one calendar year
        pytest.param(
            dt.date(2024, 2, 29), dt.date(2025, 2, 27), 1.0, False, True, id="leap-day-start"
        ),
        pytest.param(
            dt.date(2024, 2, 29),
            dt.date(2025, 2, 26),
            364.0 / 365.0,
            True,
            False,
            id="leap-day-start-minus-one-day",
        ),
    ],
)
def test_the_window_length_is_inclusive_calendar_days_in_calendar_years(
    start: dt.date, end: dt.date, years: float, very_short: bool, short: bool
) -> None:
    verdict = prop_verdict(_inputs(window_start=start, window_end=end), _reference())
    assert verdict.window_years == pytest.approx(years)
    assert ("very_short_sample" in verdict.blockers) is very_short
    assert ("short_sample" in [flag.code for flag in verdict.flags]) is short


@pytest.mark.parametrize(
    ("override", "code"),
    [
        ({"cuts_disabled": ("regime",)}, "regime_not_assessed"),
        ({"cuts_disabled": ("session",)}, "session_not_assessed"),
        (
            {"cuts_disabled": ("session",), "session_fails_eth": None, "session_fails_total": None},
            "session_not_assessed",
        ),
    ],
)
def test_a_disabled_or_absent_cut_caveat_is_a_flag_not_a_clean_result(
    override: dict[str, object], code: str
) -> None:
    """A disabled regime/session cut is reported as not assessed; absence never reads as passed."""
    verdict = prop_verdict(_inputs(**override), _reference())
    assert code in [flag.code for flag in verdict.flags]
    assert verdict.level == SOME_EVIDENCE  # a flag never changes the level


def test_absent_regime_and_session_blocks_are_flagged_not_read_as_passed() -> None:
    """An assessed evaluation with no regime cut rows and no session block must say so."""
    verdict = prop_verdict(
        _inputs(cuts=(), session_fails_eth=None, session_fails_total=None), _reference()
    )
    codes = {flag.code for flag in verdict.flags}
    assert {"regime_not_assessed", "session_not_assessed"} <= codes
    assert verdict.level == SOME_EVIDENCE


def test_the_cost_upper_bound_flag_states_real_costs_can_only_be_lower() -> None:
    """A ceiling is the MOST the cost can be: real costs can only be lower, net cash higher."""
    verdict = prop_verdict(_inputs(cost_bound="upper", cash_status="lower_bound"), _reference())
    flag = next(flag for flag in verdict.flags if flag.code == "cost_upper_bound")
    text = flag.text.lower()
    assert "real costs can only be lower" in text
    assert "net cash can only rise" in text
    assert "worse" not in text
    assert "never better" not in text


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


def _write_reference(tmp_path: Path, reference: NullReference) -> Path:
    path = tmp_path / "reference.json"
    path.write_text(json.dumps(reference.model_dump(mode="json")), encoding="utf-8")
    return path


def _two_cells() -> list[NullReferenceCell]:
    return [
        NullReferenceCell(
            risk_fraction="0.005", seed=1, pass_probability=0.20, starts=10, complete_starts=10
        ),
        NullReferenceCell(
            risk_fraction="0.01", seed=1, pass_probability=0.42, starts=10, complete_starts=10
        ),
    ]


def test_a_null_bar_below_the_maximum_cell_is_refused_at_load(tmp_path: Path) -> None:
    """The bar must be max(cells) = 0.42; a stored 0.10 would make the bar easier to beat."""
    reference = _reference(
        risks=["0.005", "0.01"],
        seeds=[1],
        cells=_two_cells(),
        null_bar=0.10,
        null_bar_cell={"risk_fraction": "0.01", "seed": 1},
    )
    with pytest.raises(ConfigurationError) as raised:
        load_null_reference(_write_reference(tmp_path, reference))
    message = str(raised.value)
    assert "0.1" in message
    assert "0.42" in message
    assert "maximum" in message
    assert "crucible futures prop-null" in message


def test_a_null_bar_cell_that_does_not_reach_the_bar_is_refused_at_load(tmp_path: Path) -> None:
    """The recorded cell must have probability 0.42, not 0.20, and must exist in the cells."""
    lower = _reference(
        risks=["0.005", "0.01"],
        seeds=[1],
        cells=_two_cells(),
        null_bar=0.42,
        null_bar_cell={"risk_fraction": "0.005", "seed": 1},
    )
    with pytest.raises(ConfigurationError) as raised:
        load_null_reference(_write_reference(tmp_path, lower))
    message = str(raised.value)
    assert "0.005" in message
    assert "0.2" in message
    assert "0.42" in message

    missing = _reference(
        risks=["0.005", "0.01"],
        seeds=[1],
        cells=_two_cells(),
        null_bar=0.42,
        null_bar_cell={"risk_fraction": "0.01", "seed": 9},
    )
    with pytest.raises(ConfigurationError, match="names no cell"):
        load_null_reference(_write_reference(tmp_path, missing))


def test_risks_and_seeds_must_match_the_cells(tmp_path: Path) -> None:
    """Declared risk grid [0.005, 0.01] does not match cells that only carry risk 0.01."""
    reference = _reference(
        risks=["0.005", "0.01"],
        seeds=[1],
        cells=[
            NullReferenceCell(
                risk_fraction="0.01",
                seed=1,
                pass_probability=0.42,
                starts=10,
                complete_starts=10,
            )
        ],
        null_bar=0.42,
        null_bar_cell={"risk_fraction": "0.01", "seed": 1},
    )
    with pytest.raises(ConfigurationError, match="risks"):
        load_null_reference(_write_reference(tmp_path, reference))

    bad_seeds = _reference(
        risks=["0.005"],
        seeds=[1, 2],
        cells=[
            NullReferenceCell(
                risk_fraction="0.005",
                seed=1,
                pass_probability=0.42,
                starts=10,
                complete_starts=10,
            )
        ],
        null_bar=0.42,
        null_bar_cell={"risk_fraction": "0.005", "seed": 1},
    )
    with pytest.raises(ConfigurationError, match="seeds"):
        load_null_reference(_write_reference(tmp_path, bad_seeds))


def test_a_malformed_or_reversed_window_is_refused_at_load(tmp_path: Path) -> None:
    malformed = _reference(
        window=NullReferenceWindow(start="not-a-date", end=_WINDOW[1].isoformat())
    )
    with pytest.raises(ConfigurationError, match="window start"):
        load_null_reference(_write_reference(tmp_path, malformed))
    reversed_window = _reference(
        window=NullReferenceWindow(start=_WINDOW[1].isoformat(), end=_WINDOW[0].isoformat())
    )
    with pytest.raises(ConfigurationError, match="before"):
        load_null_reference(_write_reference(tmp_path, reversed_window))


def test_a_consistent_two_cell_reference_loads(tmp_path: Path) -> None:
    reference = _reference(
        risks=["0.005", "0.01"],
        seeds=[1],
        cells=_two_cells(),
        null_bar=0.42,
        null_bar_cell={"risk_fraction": "0.01", "seed": 1},
    )
    assert load_null_reference(_write_reference(tmp_path, reference)) == reference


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

    The verified files are exactly the three one-off delegated confirmations of ADR-0107 section 2
    (``tests/prop_verified.py``); every other one must never be ``some_evidence``.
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
        confirmed = (loaded.ruleset_id, loaded.version) in CONFIRMED_BY
        assert loaded.verified is confirmed, path
        verified += loaded.verified
        verdict = prop_verdict(_inputs(ruleset_unverified=not loaded.verified), _reference())
        assert ("ruleset_unverified" in verdict.blockers) is not confirmed, path
        assert (verdict.level == SOME_EVIDENCE) is confirmed, path
    assert (verified, len(rulesets) - verified) == (47 + 39 + 19, 374 - 47 - 39 - 19)

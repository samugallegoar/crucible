"""The general futures verdict (ADR-0124): every level, blocker and flag, hand-built.

Each test supplies the verdict's numbers directly; nothing here reads market data, a run artifact
or the registry. The clean case passes every guard, so a single overridden input shows exactly
what that guard does. The monotonicity tests drive a set of blockers through
``VerdictMonotonicity`` (invariant I17), including the negative-base floor.
"""

from __future__ import annotations

import itertools
import re

import numpy as np
import pytest

from crucible.core.errors import ConfigurationError, InvariantViolation
from crucible.core.invariants import VerdictMonotonicity, VerdictObservation
from crucible.core.types import (
    DSR_CONFIDENT,
    MIN_TRADES,
    MIN_YEARS,
    VERY_FEW_TRADES,
    VERY_SHORT_YEARS,
    verdict_rank,
)
from crucible.experiments.futures_verdict import (
    NO_EDGE_DETECTED,
    NOT_CONCLUSIVE,
    SOME_EVIDENCE,
    SOME_EVIDENCE_TEXT,
    FuturesVerdictInputs,
    futures_verdict,
    total_trials_for,
)
from crucible.validation.dsr import deflated_sharpe_ratio


def _inputs(**overrides: object) -> FuturesVerdictInputs:
    """Every guard passing (some_evidence with only null_not_assessed), overridden per test."""
    base: dict[str, object] = {
        "sharpe_per_period": 0.2,
        "sharpe_ci_low": 0.05,
        "sharpe_ci_high": 0.35,
        "mean_daily_return": 0.001,
        "net_pnl_usd": 5_000.0,
        "round_trips": 120,
        "fills": 140,
        "dsr": 0.97,
        "dsr_reason": None,
        "observations": 1_500,
        "registry_total_trials": 1,
        "declared_total_trials": None,
        "home_trials": 1,
        "home_dsr": None,
        "home_dsr_reason": None,
        "same_candidate_overlap": False,
        "family_seen_oos_dates": False,
        "prior_runs_not_checkable": False,
        "bootstrap_confidence": 0.95,
        "trials_with_sharpe": 2,
        "cost_detail": "full",
        "fill": "next_eligible_bar_open",
        "resampled": False,
        "resolution": "1m",
        "roll_execution": "causal",
        "allow_unverified_sessions": False,
    }
    base.update(overrides)
    return FuturesVerdictInputs(**base)  # type: ignore[arg-type]


def _codes(verdict: object) -> set[str]:
    return {flag.code for flag in verdict.flags}  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------------------------
# the levels


def test_clean_result_reaches_some_evidence_with_the_fixed_sentence() -> None:
    verdict = futures_verdict(_inputs())
    assert verdict.level == SOME_EVIDENCE
    assert verdict.text == SOME_EVIDENCE_TEXT
    assert verdict.blockers == []
    assert [flag.code for flag in verdict.flags] == ["null_not_assessed"]
    document = verdict.document()
    assert document["verdict_level"] == SOME_EVIDENCE
    assert document["verdict_reason"] is None
    assert document["vocabulary"] == ["some_evidence", "not_conclusive", "no_edge_detected"]
    assert document["blockers"] == []
    assert document["text"] == SOME_EVIDENCE_TEXT
    assert "level" not in document


@pytest.mark.parametrize(
    ("field", "value"),
    [
        (field, value)
        for field in (
            "sharpe_per_period",
            "sharpe_ci_low",
            "sharpe_ci_high",
            "mean_daily_return",
            "net_pnl_usd",
            "dsr",
            "home_dsr",
            "bootstrap_confidence",
        )
        for value in (float("nan"), float("inf"), float("-inf"))
    ],
)
def test_non_finite_numeric_inputs_are_refused_naming_the_field(
    field: str, value: float
) -> None:
    overrides: dict[str, object] = {field: value}
    if field == "home_dsr":
        overrides["home_trials"] = 5
    with pytest.raises(ConfigurationError, match=field):
        futures_verdict(_inputs(**overrides))


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"dsr": None, "dsr_reason": "fewer than 2 candidate Sharpes"}, "dsr_unavailable"),
        ({"dsr": 0.949}, "dsr_low"),
        ({"home_trials": 5, "home_dsr": 0.94}, "dsr_low_home_wide"),
        ({"sharpe_ci_low": None}, "no_interval"),
        ({"sharpe_ci_low": 0.0}, "ci_includes_zero"),
        ({"round_trips": None}, "round_trips_unavailable"),
        ({"round_trips": VERY_FEW_TRADES - 1}, "very_few_round_trips"),
        ({"round_trips": VERY_FEW_TRADES}, "few_round_trips"),
        ({"round_trips": MIN_TRADES - 1}, "few_round_trips"),
        ({"observations": int(VERY_SHORT_YEARS * 252) - 1}, "very_short_sample"),
        ({"observations": int(VERY_SHORT_YEARS * 252)}, "short_sample"),
        ({"observations": int(MIN_YEARS * 252) - 1}, "short_sample"),
        ({"cost_detail": "commission_only"}, "commission_only_costs"),
        ({"fill": "signal_bar_close"}, "signal_bar_close_fills"),
        ({"bootstrap_confidence": DSR_CONFIDENT - 0.01}, "interval_confidence_too_low"),
        ({"same_candidate_overlap": True}, "contaminated"),
    ],
)
def test_each_blocker_alone_caps_a_positive_result(
    overrides: dict[str, object], expected: str
) -> None:
    verdict = futures_verdict(_inputs(**overrides))
    assert verdict.level == NOT_CONCLUSIVE
    assert verdict.blockers == [expected]
    assert "null_not_assessed" in _codes(verdict)


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"mean_daily_return": 0.0}, ["non_positive_result"]),
        ({"mean_daily_return": -0.001}, ["non_positive_result"]),
        ({"sharpe_per_period": 0.0}, ["non_positive_result"]),
        ({"sharpe_per_period": -0.1}, ["non_positive_result"]),
    ],
)
def test_no_edge_detected_on_non_positive_marked_return_or_sharpe(
    overrides: dict[str, object], expected: list[str]
) -> None:
    verdict = futures_verdict(_inputs(**overrides))
    assert verdict.level == NO_EDGE_DETECTED
    assert verdict.blockers == expected


def test_non_positive_result_is_the_floor_even_with_blockers() -> None:
    verdict = futures_verdict(
        _inputs(
            mean_daily_return=-0.001,
            dsr=None,
            dsr_reason="only one candidate Sharpe",
            round_trips=10,
            bootstrap_confidence=0.9,
            same_candidate_overlap=True,
        )
    )
    assert verdict.level == NO_EDGE_DETECTED
    assert verdict.blockers == [
        "contaminated",
        "dsr_unavailable",
        "interval_confidence_too_low",
        "non_positive_result",
        "very_few_round_trips",
    ]
    assert verdict.document()["verdict_level"] == NO_EDGE_DETECTED


@pytest.mark.parametrize(
    ("overrides", "expected_level"),
    [
        ({}, SOME_EVIDENCE),
        ({"dsr": None}, NOT_CONCLUSIVE),
        ({"mean_daily_return": 0.0}, NO_EDGE_DETECTED),
    ],
)
def test_every_level_text_avoids_claiming_work_passes_or_recommendation(
    overrides: dict[str, object], expected_level: str
) -> None:
    verdict = futures_verdict(_inputs(**overrides))
    assert verdict.level == expected_level
    assert (
        re.search(r"\b(works?|work|pass(es|ed|ing)?|recommend(ed|ation)?)\b", verdict.text, re.I)
        is None
    )
    assert verdict.text


# ---------------------------------------------------------------------------------------------
# the null case


def test_null_primary_dsr_never_yields_some_evidence_and_preserves_its_reason() -> None:
    reason = "DSR needs at least 2 distinct candidate Sharpe ratios"
    verdict = futures_verdict(_inputs(dsr=None, dsr_reason=reason))
    assert verdict.level == NOT_CONCLUSIVE
    assert verdict.blockers == ["dsr_unavailable"]
    assert verdict.document()["compared"]["dsr_reason"] == reason  # type: ignore[index]
    assert "dsr_unavailable" in verdict.text

    negative = futures_verdict(_inputs(dsr=None, dsr_reason=reason, mean_daily_return=0.0))
    assert negative.level == NO_EDGE_DETECTED
    assert negative.blockers == ["dsr_unavailable", "non_positive_result"]


def test_declared_count_cannot_turn_a_null_dsr_into_positive_evidence() -> None:
    absent = futures_verdict(_inputs(dsr=None, declared_total_trials=None))
    declared = futures_verdict(_inputs(dsr=None, declared_total_trials=50))
    assert absent.level == NOT_CONCLUSIVE
    assert declared.level == NOT_CONCLUSIVE
    assert absent.blockers == declared.blockers == ["dsr_unavailable"]
    negative_absent = futures_verdict(_inputs(dsr=None, mean_daily_return=0.0))
    negative_declared = futures_verdict(
        _inputs(dsr=None, mean_daily_return=0.0, declared_total_trials=50)
    )
    assert negative_absent.level == negative_declared.level == NO_EDGE_DETECTED


def test_absent_statistics_never_yield_a_positive_level() -> None:
    verdict = futures_verdict(
        _inputs(
            sharpe_per_period=None,
            sharpe_ci_low=None,
            sharpe_ci_high=None,
            dsr=None,
            round_trips=0,
            observations=0,
        )
    )
    assert verdict.level == NOT_CONCLUSIVE
    assert set(verdict.blockers) == {
        "dsr_unavailable",
        "no_interval",
        "very_few_round_trips",
        "very_short_sample",
    }


# ---------------------------------------------------------------------------------------------
# declared trial count


def test_total_trials_is_the_larger_of_registry_and_declaration_and_reports_both() -> None:
    assert total_trials_for(2, 5) == 5
    assert total_trials_for(5, 2) == 5
    assert total_trials_for(3, None) == 3
    assert total_trials_for(0, 3) == 3

    above = futures_verdict(_inputs(registry_total_trials=2, declared_total_trials=5))
    assert above.level == SOME_EVIDENCE
    assert above.document()["compared"]["registry_total_trials"] == 2  # type: ignore[index]
    assert above.document()["compared"]["declared_total_trials"] == 5  # type: ignore[index]
    assert above.document()["compared"]["total_trials"] == 5  # type: ignore[index]
    assert "declared_trials_below_registry" not in _codes(above)
    assert "multiple_trials" in _codes(above)

    below = futures_verdict(_inputs(registry_total_trials=5, declared_total_trials=2))
    assert below.level == SOME_EVIDENCE
    assert below.document()["compared"]["total_trials"] == 5  # type: ignore[index]
    assert "declared_trials_below_registry" in _codes(below)

    equal = futures_verdict(_inputs(registry_total_trials=3, declared_total_trials=3))
    assert equal.document()["compared"]["total_trials"] == 3  # type: ignore[index]
    assert "declared_trials_below_registry" not in _codes(equal)

    absent = futures_verdict(_inputs(registry_total_trials=3))
    assert absent.document()["compared"]["declared_total_trials"] is None  # type: ignore[index]
    assert absent.document()["compared"]["total_trials"] == 3  # type: ignore[index]


@pytest.mark.parametrize("declared", [0, -1])
def test_a_declaration_below_one_is_refused(declared: int) -> None:
    with pytest.raises(ConfigurationError, match="declared_total_trials"):
        futures_verdict(_inputs(declared_total_trials=declared))
    with pytest.raises(ConfigurationError, match="declared_total_trials"):
        total_trials_for(2, declared)


def test_total_trials_below_one_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="total_trials"):
        total_trials_for(0, None)


def test_a_larger_declared_count_lowers_the_dsr_and_never_raises_the_level() -> None:
    rng = np.random.default_rng(0)
    returns = rng.normal(0.004, 0.01, 250)
    trial_sharpes = [0.5, 0.2, -0.1]
    small_count = total_trials_for(3, None)
    large_count = total_trials_for(3, 10)
    small_dsr = deflated_sharpe_ratio(returns, trial_sharpes, n_trials=small_count).dsr
    large_dsr = deflated_sharpe_ratio(returns, trial_sharpes, n_trials=large_count).dsr
    assert small_count == 3
    assert large_count == 10
    assert large_dsr <= small_dsr
    small = futures_verdict(
        _inputs(registry_total_trials=3, declared_total_trials=None, dsr=small_dsr)
    )
    large = futures_verdict(
        _inputs(registry_total_trials=3, declared_total_trials=10, dsr=large_dsr)
    )
    assert small.level == SOME_EVIDENCE
    assert large.level == NOT_CONCLUSIVE
    assert "dsr_low" in large.blockers
    assert verdict_rank(large.level) <= verdict_rank(small.level)


# ---------------------------------------------------------------------------------------------
# home-wide deflation


def test_home_wide_boundary_and_the_not_assessed_flag() -> None:
    at_threshold = futures_verdict(_inputs(home_trials=5, home_dsr=DSR_CONFIDENT))
    assert at_threshold.level == SOME_EVIDENCE
    assert at_threshold.blockers == []
    assert "home_wide_not_assessed" not in _codes(at_threshold)

    not_required = futures_verdict(_inputs(registry_total_trials=10, home_trials=5, home_dsr=0.5))
    assert not_required.level == SOME_EVIDENCE
    assert not_required.blockers == []

    missing = futures_verdict(
        _inputs(
            home_trials=5,
            home_dsr=None,
            home_dsr_reason="the pooled trials have incompatible frequencies",
        )
    )
    assert missing.level == SOME_EVIDENCE  # a flag never changes the level
    assert missing.blockers == []
    assert "home_wide_not_assessed" in _codes(missing)
    home_flag = next(flag for flag in missing.flags if flag.code == "home_wide_not_assessed")
    assert "incompatible frequencies" in home_flag.text
    assert missing.document()["compared"]["home_dsr_reason"] == (  # type: ignore[index]
        "the pooled trials have incompatible frequencies"
    )

    not_needed = futures_verdict(_inputs(registry_total_trials=10, home_trials=5, home_dsr=None))
    assert "home_wide_not_assessed" not in _codes(not_needed)


# ---------------------------------------------------------------------------------------------
# selection on the OOS dates


def test_selection_flags_never_cap_and_contaminated_does() -> None:
    family_only = futures_verdict(_inputs(family_seen_oos_dates=True))
    assert family_only.level == SOME_EVIDENCE
    assert family_only.blockers == []
    assert "family_seen_oos_dates" in _codes(family_only)

    uncheckable_only = futures_verdict(_inputs(prior_runs_not_checkable=True))
    assert uncheckable_only.level == SOME_EVIDENCE
    assert uncheckable_only.blockers == []
    assert "prior_runs_not_checkable" in _codes(uncheckable_only)

    both_flags = futures_verdict(_inputs(family_seen_oos_dates=True, prior_runs_not_checkable=True))
    assert both_flags.level == SOME_EVIDENCE
    assert {"family_seen_oos_dates", "prior_runs_not_checkable"} <= _codes(both_flags)

    contaminated = futures_verdict(
        _inputs(
            same_candidate_overlap=True,
            family_seen_oos_dates=True,
            prior_runs_not_checkable=True,
        )
    )
    assert contaminated.level == NOT_CONCLUSIVE
    assert contaminated.blockers == ["contaminated"]
    assert {"family_seen_oos_dates", "prior_runs_not_checkable"} <= _codes(contaminated)


# ---------------------------------------------------------------------------------------------
# flags: each one reported, never changing the level


@pytest.mark.parametrize(
    ("overrides", "flag_code"),
    [
        ({"sharpe_ci_low": 0.01, "sharpe_ci_high": 1.5}, "wide_interval"),
        ({"registry_total_trials": 2}, "multiple_trials"),
        (
            {"registry_total_trials": 5, "declared_total_trials": 2},
            "declared_trials_below_registry",
        ),
        (
            {"home_trials": 5, "home_dsr": None, "home_dsr_reason": "too few Sharpes"},
            "home_wide_not_assessed",
        ),
        ({}, "null_not_assessed"),
        ({"family_seen_oos_dates": True}, "family_seen_oos_dates"),
        ({"prior_runs_not_checkable": True}, "prior_runs_not_checkable"),
        ({"resampled": True}, "resampled_bars"),
        ({"roll_execution": "reference_approximation"}, "reference_roll_approximation"),
        ({"allow_unverified_sessions": True}, "unverified_sessions"),
    ],
)
def test_each_flag_is_reported_without_changing_the_level(
    overrides: dict[str, object], flag_code: str
) -> None:
    verdict = futures_verdict(_inputs(**overrides))
    assert verdict.level == SOME_EVIDENCE
    assert verdict.blockers == []
    assert flag_code in _codes(verdict)


def test_flags_are_in_the_fixed_order() -> None:
    verdict = futures_verdict(
        _inputs(
            sharpe_ci_low=0.01,
            sharpe_ci_high=1.5,
            registry_total_trials=5,
            declared_total_trials=2,
            home_trials=6,
            home_dsr=None,
            home_dsr_reason="frequency mismatch",
            family_seen_oos_dates=True,
            prior_runs_not_checkable=True,
            resampled=True,
            roll_execution="reference_approximation",
            allow_unverified_sessions=True,
        )
    )
    assert verdict.level == SOME_EVIDENCE
    assert [flag.code for flag in verdict.flags] == [
        "wide_interval",
        "multiple_trials",
        "declared_trials_below_registry",
        "home_wide_not_assessed",
        "null_not_assessed",
        "family_seen_oos_dates",
        "prior_runs_not_checkable",
        "resampled_bars",
        "reference_roll_approximation",
        "unverified_sessions",
    ]


# ---------------------------------------------------------------------------------------------
# blocker monotonicity (I17)


_INDEPENDENT_BLOCKER_OVERRIDES: dict[str, dict[str, object]] = {
    "dsr_unavailable": {"dsr": None, "dsr_reason": "only one candidate Sharpe"},
    "dsr_low_home_wide": {"home_trials": 5, "home_dsr": 0.94},
    "no_interval": {"sharpe_ci_low": None},
    "very_few_round_trips": {"round_trips": 10},
    "very_short_sample": {"observations": 100},
    "commission_only_costs": {"cost_detail": "commission_only"},
    "signal_bar_close_fills": {"fill": "signal_bar_close"},
    "interval_confidence_too_low": {"bootstrap_confidence": 0.9},
    "contaminated": {"same_candidate_overlap": True},
}

_ALL_BLOCKER_OVERRIDES: dict[str, dict[str, object]] = {
    **_INDEPENDENT_BLOCKER_OVERRIDES,
    "dsr_low": {"dsr": 0.5},
    "ci_includes_zero": {"sharpe_ci_low": 0.0},
    "few_round_trips": {"round_trips": 50},
    "short_sample": {"observations": 1_000},
}
"""Every blocker code, one trigger per code; the four alternatives conflict with one of the
independent nine, which is why the subset test adds them only when their conflicting trigger is
absent."""

_CONFLICTS = {
    "dsr_low": "dsr_unavailable",
    "ci_includes_zero": "no_interval",
    "few_round_trips": "very_few_round_trips",
    "short_sample": "very_short_sample",
}


def _overrides_for(names: set[str]) -> dict[str, object]:
    merged: dict[str, object] = {}
    for name in sorted(names):
        merged.update(_ALL_BLOCKER_OVERRIDES[name])
    return merged


def test_adding_any_blocker_never_raises_the_level_for_every_subset_of_independent_blockers() -> (
    None
):
    names = tuple(_INDEPENDENT_BLOCKER_OVERRIDES)
    for size in range(len(names) + 1):
        for subset in itertools.combinations(names, size):
            active = set(subset)
            before = futures_verdict(_inputs(**_overrides_for(active)))
            assert before.blockers == sorted(active)
            for extra in names:
                if extra in active:
                    continue
                after = futures_verdict(_inputs(**_overrides_for(active | {extra})))
                assert set(before.blockers) <= set(after.blockers)
                assert verdict_rank(after.level) <= verdict_rank(before.level)
                VerdictMonotonicity().check(
                    (
                        VerdictObservation(before.level, tuple(before.blockers)),
                        VerdictObservation(after.level, tuple(after.blockers)),
                    )
                )


def test_adding_an_alternative_blocker_never_raises_the_level() -> None:
    independent = tuple(_INDEPENDENT_BLOCKER_OVERRIDES)
    for alt, conflict in _CONFLICTS.items():
        for size in range(len(independent) + 1):
            for subset in itertools.combinations(independent, size):
                active = set(subset)
                if conflict in active:
                    continue
                before = futures_verdict(_inputs(**_overrides_for(active)))
                after = futures_verdict(_inputs(**_overrides_for(active | {alt})))
                assert after.blockers == sorted(active | {alt})
                assert verdict_rank(after.level) <= verdict_rank(before.level)
                VerdictMonotonicity().check(
                    (
                        VerdictObservation(before.level, tuple(before.blockers)),
                        VerdictObservation(after.level, tuple(after.blockers)),
                    )
                )


def test_the_no_edge_floor_is_monotone_when_a_blocker_is_added() -> None:
    before = futures_verdict(_inputs(mean_daily_return=-0.001))
    assert before.level == NO_EDGE_DETECTED
    assert before.blockers == ["non_positive_result"]
    for name, overrides in _ALL_BLOCKER_OVERRIDES.items():
        after = futures_verdict(_inputs(mean_daily_return=-0.001, **overrides))
        assert after.level == NO_EDGE_DETECTED, name
        assert set(before.blockers) <= set(after.blockers), name
        VerdictMonotonicity().check(
            (
                VerdictObservation(before.level, tuple(before.blockers)),
                VerdictObservation(after.level, tuple(after.blockers)),
            )
        )


def test_the_identity_raises_on_a_fabricated_inversion() -> None:
    before = VerdictObservation("not_conclusive", ())
    after = VerdictObservation("some_evidence", ("contaminated",))
    with pytest.raises(InvariantViolation, match="never raise"):
        VerdictMonotonicity().check((before, after))

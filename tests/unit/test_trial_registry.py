"""DuckDBTrialRegistry: persistent, idempotent trial counting (ADR-0008,
ADR-0014)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from crucible.validation.trial_registry import (
    PBO_PANEL_MODE,
    PROP_STRESS_MODE,
    DuckDBTrialRegistry,
    TrialRecord,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_record_trial_increments_and_returns_running_count(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    assert registry.record_trial("family_a", "EXP-1") == 1
    assert registry.record_trial("family_a", "EXP-2") == 2
    assert registry.record_trial("family_a", "EXP-3") == 3


def test_record_trial_is_idempotent_per_experiment_id(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    assert registry.record_trial("family_a", "EXP-1") == 1
    assert registry.record_trial("family_a", "EXP-1") == 1
    assert registry.record_trial("family_a", "EXP-1") == 1
    assert registry.trial_count("family_a") == 1


def test_families_are_independently_scoped(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    registry.record_trial("family_a", "EXP-1")
    registry.record_trial("family_a", "EXP-2")
    registry.record_trial("family_b", "EXP-3")
    assert registry.trial_count("family_a") == 2
    assert registry.trial_count("family_b") == 1


def test_trial_count_of_unknown_family_is_zero(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    assert registry.trial_count("never_recorded") == 0


def test_same_experiment_id_in_different_families_counts_once_each(
    tmp_path: Path,
) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    assert registry.record_trial("family_a", "EXP-shared") == 1
    assert registry.record_trial("family_b", "EXP-shared") == 1
    assert registry.trial_count("family_a") == 1
    assert registry.trial_count("family_b") == 1


def test_counts_persist_across_registry_instances(tmp_path: Path) -> None:
    path = tmp_path / "trials.duckdb"
    DuckDBTrialRegistry(path).record_trial("family_a", "EXP-1")
    DuckDBTrialRegistry(path).record_trial("family_a", "EXP-2")
    reopened = DuckDBTrialRegistry(path)
    assert reopened.trial_count("family_a") == 2
    # deleting/losing a run never decrements the persisted count (ADR-0008)
    assert reopened.record_trial("family_a", "EXP-1") == 2


def test_creates_parent_directory_if_missing(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "artifacts" / "trials.duckdb"
    registry = DuckDBTrialRegistry(path)
    assert registry.record_trial("family_a", "EXP-1") == 1
    assert path.is_file()


def test_trial_sharpes_returns_every_recorded_sharpe_in_the_family(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    registry.record_trial("family_a", "EXP-1", sharpe=0.5)
    registry.record_trial("family_a", "EXP-2", sharpe=1.2)
    registry.record_trial("family_b", "EXP-3", sharpe=9.9)
    assert sorted(registry.trial_sharpes("family_a")) == [0.5, 1.2]
    assert registry.trial_sharpes("family_b") == [9.9]


def test_trial_sharpes_of_unknown_family_is_empty(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    assert registry.trial_sharpes("never_recorded") == []


def test_trial_sharpes_omits_trials_recorded_without_a_sharpe(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    registry.record_trial("family_a", "EXP-1", sharpe=0.5)
    registry.record_trial("family_a", "EXP-2")  # sharpe omitted
    assert registry.trial_sharpes("family_a") == [0.5]
    assert registry.trial_count("family_a") == 2  # count is unaffected


def test_recording_the_same_trial_again_does_not_overwrite_its_sharpe(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    registry.record_trial("family_a", "EXP-1", sharpe=0.5)
    registry.record_trial("family_a", "EXP-1", sharpe=99.0)  # idempotent: ignored
    assert registry.trial_sharpes("family_a") == [0.5]


def test_overlapping_optimization_trials_finds_a_window_overlap(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    registry.record_trial("family_a", "EXP-opt", mode="optimization", start_ns=0, end_ns=100)
    assert registry.overlapping_optimization_trials("family_a", 50, 150) == ["EXP-opt"]


def test_overlapping_optimization_trials_ignores_non_overlapping_windows(
    tmp_path: Path,
) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    registry.record_trial("family_a", "EXP-opt", mode="optimization", start_ns=0, end_ns=100)
    assert registry.overlapping_optimization_trials("family_a", 100, 200) == []  # half-open, abuts
    assert registry.overlapping_optimization_trials("family_a", 200, 300) == []


def test_overlapping_optimization_trials_ignores_non_optimization_mode(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    registry.record_trial("family_a", "EXP-eval", mode="evaluation", start_ns=0, end_ns=100)
    assert registry.overlapping_optimization_trials("family_a", 0, 100) == []


def test_overlapping_optimization_trials_ignores_a_different_family(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    registry.record_trial("family_a", "EXP-opt", mode="optimization", start_ns=0, end_ns=100)
    assert registry.overlapping_optimization_trials("family_b", 0, 100) == []


def test_overlapping_optimization_trials_ignores_rows_recorded_without_a_window(
    tmp_path: Path,
) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    registry.record_trial("family_a", "EXP-1")  # no mode/window given
    assert registry.overlapping_optimization_trials("family_a", 0, 1_000_000) == []


def test_all_trials_returns_every_recorded_field_ordered_by_experiment_id(
    tmp_path: Path,
) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    registry.record_trial(
        "family_a", "EXP-2", sharpe=1.5, mode="optimization", start_ns=0, end_ns=100
    )
    registry.record_trial("family_a", "EXP-1", sharpe=0.5)
    assert registry.all_trials("family_a") == [
        TrialRecord(experiment_id="EXP-1", sharpe=0.5, mode=None, start_ns=None, end_ns=None),
        TrialRecord(experiment_id="EXP-2", sharpe=1.5, mode="optimization", start_ns=0, end_ns=100),
    ]


def test_all_trials_of_unknown_family_is_empty(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    assert registry.all_trials("never_recorded") == []


def test_all_trials_ignores_a_different_family(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "trials.duckdb")
    registry.record_trial("family_a", "EXP-1", sharpe=1.0)
    registry.record_trial("family_b", "EXP-2", sharpe=2.0)
    assert [t.experiment_id for t in registry.all_trials("family_a")] == ["EXP-1"]


def test_the_whole_registry_counts_distinct_experiments_across_families(tmp_path: Path) -> None:
    # ADR-0070: the home-wide search behind the one-step backtest's second DSR
    registry = DuckDBTrialRegistry(tmp_path / "r.duckdb")
    registry.record_trial(family="quick:spy", experiment_id="E1", sharpe=0.10)
    registry.record_trial(family="quick:spy", experiment_id="E2", sharpe=0.05)
    registry.record_trial(family="quick:qqq", experiment_id="E3", sharpe=-0.02)
    registry.record_trial(family="pre-registered", experiment_id="E1", sharpe=0.10)
    assert registry.trial_count("quick:spy") == 2
    assert registry.total_trial_count() == 3  # E1 is one experiment in two families
    assert registry.all_trial_sharpes() == [0.10, 0.05, -0.02]


def test_an_empty_registry_has_no_trials(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "empty.duckdb")
    assert registry.total_trial_count() == 0
    assert registry.all_trial_sharpes() == []


# --- return frequency (ADR-0071) -----------------------------------------------------------

_DAY = 86_400 * 10**9


def test_median_period_of_daily_marks_with_weekends_is_one_day() -> None:
    from crucible.validation.trial_registry import median_period_ns

    # Mon..Fri, Mon..Fri: four 1-day gaps and one 3-day gap per week
    days = [0, 1, 2, 3, 4, 7, 8, 9, 10, 11]
    assert median_period_ns([d * _DAY for d in days]) == _DAY
    assert median_period_ns([5]) is None


def test_daily_trials_on_two_calendars_are_one_frequency() -> None:
    from crucible.validation.trial_registry import frequency_mismatch

    assert frequency_mismatch([_DAY, _DAY]) is None
    assert frequency_mismatch([_DAY]) is None
    assert frequency_mismatch([]) is None


def test_daily_and_weekly_trials_are_refused_together() -> None:
    from crucible.validation.trial_registry import frequency_mismatch

    reason = frequency_mismatch([_DAY, 7 * _DAY])
    assert reason is not None
    assert "different return frequencies" in reason


def test_periods_are_recorded_per_family_and_across_the_registry(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "r.duckdb")
    registry.record_trial("daily", "E1", sharpe=0.1, period_ns=_DAY)
    registry.record_trial("daily", "E2", sharpe=0.2, period_ns=_DAY)
    registry.record_trial("weekly", "E3", sharpe=0.3, period_ns=7 * _DAY)
    registry.record_trial("legacy", "E4", sharpe=0.0)  # no period recorded
    assert registry.trial_periods("daily") == [_DAY]
    assert registry.trial_periods() == [_DAY, 7 * _DAY]
    assert registry.trial_periods("legacy") == []


def test_a_registry_from_before_the_period_column_is_migrated(tmp_path: Path) -> None:
    import duckdb

    path = tmp_path / "old.duckdb"
    with duckdb.connect(str(path)) as conn:
        conn.execute(
            "CREATE TABLE trials (family VARCHAR NOT NULL, experiment_id VARCHAR NOT NULL, "
            "sharpe DOUBLE, mode VARCHAR, start_ns BIGINT, end_ns BIGINT, "
            "PRIMARY KEY (family, experiment_id))"
        )
        conn.execute("INSERT INTO trials VALUES ('f', 'OLD', 0.1, NULL, NULL, NULL)")
    registry = DuckDBTrialRegistry(path)
    registry.record_trial("f", "NEW", sharpe=0.2, period_ns=_DAY)
    assert registry.trial_count("f") == 2
    assert registry.trial_periods("f") == [_DAY]


def test_a_pbo_panel_trial_is_auditable_but_is_not_a_submission_event(tmp_path: Path) -> None:
    """A walk-forward's PBO panel run is a trial of an existing candidate, not a search event.

    C6b (ADR-0104 decision 6): the panel run is recorded in ``trials`` (so the family can show
    every evaluation it made) with ``mode = PBO_PANEL_MODE``, which keeps it out of
    ``submission_count`` while leaving ``unique_candidate_count`` and ``total_trials`` alone: a
    candidate evaluated one more time is still one candidate, and nothing submitted or selected
    that run.
    """
    registry = DuckDBTrialRegistry(tmp_path / "r.duckdb")
    # one candidate submitted and run, plus a standalone run of a second candidate
    registry.record_submission(
        "BAT-1", 0, "fam", "FUT-1", "DSX-1", "DSP-1", "cand", "computed", candidate_id="CND-1"
    )
    registry.record_trial(
        "fam", "FUT-1", sharpe=0.1, mode="futures", candidate_id="CND-1", n_obs=20
    )
    registry.record_trial(
        "fam", "FUT-2", sharpe=0.2, mode="futures", candidate_id="CND-2", n_obs=20
    )
    assert registry.submission_count("fam") == 2  # one submitted + one standalone run
    assert registry.unique_candidate_count("fam") == 2
    assert registry.total_trials("fam") == 2
    # the audit panel: the same candidates, once more, on the base window
    registry.record_trial(
        "fam",
        "FUT-3",
        sharpe=0.3,
        mode=PBO_PANEL_MODE,
        candidate_id="CND-1",
        n_obs=40,
    )
    registry.record_trial(
        "fam",
        "FUT-4",
        sharpe=0.4,
        mode=PBO_PANEL_MODE,
        candidate_id="CND-2",
        n_obs=40,
    )
    assert registry.trial_count("fam") == 4, "every panel run stays in trials: auditable"
    assert registry.submission_count("fam") == 2, "a panel run is not an event of the search"
    assert registry.unique_candidate_count("fam") == 2
    assert registry.total_trials("fam") == 2
    # and the panel runs are still readable back, with their mode
    assert {record.mode for record in registry.all_trials("fam")} == {"futures", PBO_PANEL_MODE}


# --- home-wide futures candidates and earlier overlaps (ADR-0124) ---------------------------


def test_home_futures_candidates_are_one_representative_sharpe_per_distinct_candidate(
    tmp_path: Path,
) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "r.duckdb")
    # candidate CND-A has two futures runs in one family: the one with more observations wins
    registry.record_trial(
        "fam-a",
        "FUT-A1",
        sharpe=0.1,
        mode="futures",
        candidate_id="CND-A",
        n_obs=10,
        period_ns=_DAY,
    )
    registry.record_trial(
        "fam-a",
        "FUT-A2",
        sharpe=0.2,
        mode="futures",
        candidate_id="CND-A",
        n_obs=20,
        period_ns=_DAY,
    )
    # candidate CND-B has a futures run and a longer PBO panel run: still one candidate
    registry.record_trial(
        "fam-b",
        "FUT-B1",
        sharpe=0.3,
        mode="futures",
        candidate_id="CND-B",
        n_obs=15,
        period_ns=_DAY,
    )
    registry.record_trial(
        "fam-b",
        "FUT-B2",
        sharpe=0.4,
        mode=PBO_PANEL_MODE,
        candidate_id="CND-B",
        n_obs=40,
        period_ns=_DAY,
    )
    # a prop stress parameter cell, an equity evaluation and a legacy row without candidate_id
    registry.record_trial(
        "fam-b",
        "FUT-PROP",
        sharpe=None,
        mode=PROP_STRESS_MODE,
        candidate_id="CND-PROP",
        period_ns=_DAY,
    )
    registry.record_trial(
        "equity",
        "EXP-EQ",
        sharpe=0.9,
        mode="evaluation",
        candidate_id="CND-EQ",
        n_obs=100,
        period_ns=_DAY,
    )
    registry.record_trial(
        "fam-old",
        "FUT-OLD",
        sharpe=0.5,
        mode="futures",
        period_ns=_DAY,
    )

    entries = registry.home_futures_candidates()
    assert [(entry.candidate_id, entry.sharpe, entry.period_ns) for entry in entries] == [
        ("CND-A", 0.2, _DAY),
        ("CND-B", 0.4, _DAY),
        ("EXP:FUT-OLD", 0.5, _DAY),
    ]
    assert registry.home_futures_candidates() == entries  # deterministic


def test_home_futures_candidates_of_an_empty_registry_is_empty(tmp_path: Path) -> None:
    assert DuckDBTrialRegistry(tmp_path / "empty.duckdb").home_futures_candidates() == []


def test_carrier_cutoff_persists_across_reopen_and_other_carrier_takes_a_new_cutoff(
    tmp_path: Path,
) -> None:
    path = tmp_path / "r.duckdb"
    registry = DuckDBTrialRegistry(path)
    registry.record_trial("fam", "PRIOR", mode="futures", candidate_id="CND-1")
    assert registry.carrier_cutoff("WFA-1") == 1
    registry.record_trial("fam", "OWN-RUN", mode="futures", candidate_id="CND-2")
    # the same carrier reuses its persisted cutoff: its own later run stays above it
    assert registry.carrier_cutoff("WFA-1") == 1
    reopened = DuckDBTrialRegistry(path)
    assert reopened.carrier_cutoff("WFA-1") == 1
    # a different carrier takes a fresh cutoff: the first carrier's runs are earlier to it
    assert reopened.carrier_cutoff("WFA-2") == 2
    assert reopened.carrier_cutoff("WFA-2") == 2


def test_a_missing_persisted_cutoff_with_runs_existing_takes_the_new_cutoff(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "r.duckdb")
    registry.record_trial("fam", "OLD-1", mode="futures", candidate_id="CND-1")
    registry.record_trial("fam", "OLD-2", mode="futures", candidate_id="CND-2")
    # no row for WFA-NEW yet: the conservative cutoff includes the runs already present
    assert registry.carrier_cutoff("WFA-NEW") == 2
    registry.record_trial("fam", "OWN", mode="futures", candidate_id="CND-3")
    assert registry.carrier_cutoff("WFA-NEW") == 2


def test_trial_seq_cutoff_is_the_highest_recorded_seq_and_ignores_duplicates(
    tmp_path: Path,
) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "r.duckdb")
    assert registry.trial_seq_cutoff() == 0
    registry.record_trial("f", "E1", mode="futures", candidate_id="CND-1")
    assert registry.trial_seq_cutoff() == 1
    registry.record_trial("f", "E2", mode="futures", candidate_id="CND-2")
    assert registry.trial_seq_cutoff() == 2
    registry.record_trial("f", "E1", mode="futures", candidate_id="CND-1")  # idempotent
    assert registry.trial_seq_cutoff() == 2


def test_earlier_overlaps_classifies_same_candidate_family_and_uncheckable_rows(
    tmp_path: Path,
) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "r.duckdb")
    registry.record_trial(
        "fam",
        "P-SAME",
        sharpe=0.1,
        mode="futures",
        start_ns=0,
        end_ns=150,
        period_ns=_DAY,
        candidate_id="CND-SAME",
        n_obs=10,
    )
    # same candidate in another family still contaminates the candidate
    registry.record_trial(
        "other",
        "P-XFAM-SAME",
        sharpe=0.2,
        mode="futures",
        start_ns=150,
        end_ns=300,
        period_ns=_DAY,
        candidate_id="CND-SAME",
        n_obs=10,
    )
    # another candidate of the same family: flag only
    registry.record_trial(
        "fam",
        "P-OTHER",
        sharpe=0.3,
        mode="futures",
        start_ns=120,
        end_ns=130,
        period_ns=_DAY,
        candidate_id="CND-OTHER",
        n_obs=10,
    )
    # non-overlapping rows and another family are not matches
    registry.record_trial(
        "fam",
        "P-ABUT",
        sharpe=0.4,
        mode="futures",
        start_ns=0,
        end_ns=100,
        period_ns=_DAY,
        candidate_id="CND-ABUT",
        n_obs=10,
    )
    registry.record_trial(
        "other",
        "P-XFAM-OTHER",
        sharpe=0.5,
        mode="futures",
        start_ns=0,
        end_ns=150,
        period_ns=_DAY,
        candidate_id="CND-XFAM",
        n_obs=10,
    )
    # rows with no dates or no candidate id cannot be checked
    registry.record_trial(
        "fam",
        "P-UNCHECK-CAND",
        sharpe=0.6,
        mode="futures",
        start_ns=0,
        end_ns=150,
        period_ns=_DAY,
    )
    registry.record_trial(
        "fam",
        "P-UNCHECK-DATES",
        sharpe=0.7,
        mode="futures",
        candidate_id="CND-UNCHECK",
        period_ns=_DAY,
    )
    cutoff = registry.trial_seq_cutoff()
    # the carrier's own runs (after the cutoff) are excluded
    registry.record_trial(
        "fam",
        "OWN-SAME",
        sharpe=0.1,
        mode="futures",
        start_ns=100,
        end_ns=200,
        period_ns=_DAY,
        candidate_id="CND-SAME",
        n_obs=10,
    )
    registry.record_trial(
        "fam",
        "OWN-OTHER",
        sharpe=0.2,
        mode="futures",
        start_ns=100,
        end_ns=200,
        period_ns=_DAY,
        candidate_id="CND-OWN",
        n_obs=10,
    )
    # a cached/--overwrite re-run keeps the earlier seq, so it still counts as earlier
    registry.record_trial(
        "fam",
        "P-SAME",
        sharpe=0.1,
        mode="futures",
        start_ns=0,
        end_ns=150,
        period_ns=_DAY,
        candidate_id="CND-SAME",
        n_obs=10,
    )

    result = registry.earlier_overlaps("fam", ("CND-SAME",), 100, 200, cutoff)
    assert result.cutoff_seq == cutoff
    assert result.candidate_ids == ("CND-SAME",)
    assert result.same_candidate == ("P-SAME", "P-XFAM-SAME")
    assert result.family_candidates == ("CND-OTHER",)
    assert result.not_checkable == ("P-UNCHECK-CAND", "P-UNCHECK-DATES")
    assert registry.trial_seq_cutoff() == cutoff + 2  # the duplicate added no row


def test_earlier_overlaps_with_no_candidates_still_flags_the_family(tmp_path: Path) -> None:
    registry = DuckDBTrialRegistry(tmp_path / "r.duckdb")
    registry.record_trial(
        "fam",
        "P-OTHER",
        sharpe=0.3,
        mode="futures",
        start_ns=0,
        end_ns=150,
        period_ns=_DAY,
        candidate_id="CND-OTHER",
        n_obs=10,
    )
    cutoff = registry.trial_seq_cutoff()
    result = registry.earlier_overlaps("fam", (), 100, 200, cutoff)
    assert result.same_candidate == ()
    assert result.family_candidates == ("CND-OTHER",)
    assert result.not_checkable == ()


def test_an_old_registry_opens_and_reports_prior_rows_it_cannot_check(tmp_path: Path) -> None:
    import duckdb

    path = tmp_path / "old.duckdb"
    with duckdb.connect(str(path)) as conn:
        conn.execute(
            "CREATE TABLE trials (family VARCHAR NOT NULL, experiment_id VARCHAR NOT NULL, "
            "sharpe DOUBLE, mode VARCHAR, start_ns BIGINT, end_ns BIGINT, "
            "PRIMARY KEY (family, experiment_id))"
        )
        conn.execute("INSERT INTO trials VALUES ('fam', 'OLD', 0.1, NULL, NULL, NULL)")
    registry = DuckDBTrialRegistry(path)
    assert registry.trial_seq_cutoff() == 0
    assert registry.home_futures_candidates() == []
    result = registry.earlier_overlaps("fam", ("CND-1",), 0, 10, 0)
    assert result.not_checkable == ("OLD",)

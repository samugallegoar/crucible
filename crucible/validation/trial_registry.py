"""DuckDB-backed TrialRegistry (ADR-0008, ADR-0014).

Persistent, append-only count of parameter evaluations per experiment
family. One trial = one distinct ``experiment_id`` (a pure function of
config + data hashes); re-recording the same experiment_id under the same
family does not inflate the count — it is the same evaluation, not a new
one. Deleting runs never decrements a family's count (ADR-0008).

``sharpe`` (per-period, NOT annualized — ADR-0015) is recorded alongside
each trial so DSR can estimate the cross-trial dispersion of Sharpe
estimates it needs (``docs/adr/0015-dsr-pbo.md``); it is optional purely
for API flexibility, not because a real caller should omit it.

``mode``/``start_ns``/``end_ns`` (ADR-0021) let
contamination flagging (``validation.contamination``) answer "did an
optimization-mode trial in this family already see this evaluation's data
window?" from the registry alone, without re-reading every past trial's
``manifest.json``/``config.yaml`` off the artifact store.

Since C6b (ADR-0104) ``mode`` may also be ``pbo_panel``: a walk-forward's PBO panel run is an
evaluation of a candidate the family already holds, kept in ``trials`` for audit but not
counted as a submission event (``PBO_PANEL_MODE``).

Since C6a (ADR-0103) a row may also carry ``candidate_id`` (the ``CND-`` identity of the CANDIDATE
the run evaluated: the strategy plus its parameter values, on these datasets, under these costs,
this execution, fidelity, session and signal policy, and NOT its window or name), ``n_obs`` (the
observations the recorded Sharpe was measured over) and ``seq`` (insertion order). Those three are
what let a family report ``submission_count``, ``unique_candidate_count``, ``total_trials`` and
``candidate_sharpes`` -- the counts a Deflated Sharpe Ratio needs -- without changing what
``trial_count`` meant before: one row per distinct ``experiment_id``. A row recorded without them
behaves exactly as it did, so an older database keeps its counts.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import TYPE_CHECKING

import duckdb

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


@dataclass(frozen=True, slots=True)
class CandidateTrial:
    """One candidate's REPRESENTATIVE recorded run (ADR-0103 decision 3, ADR-0104 decision 1).

    ``experiment_id`` is the run with the most observations for ``candidate_id`` (a tie going to
    the earliest recorded); ``sharpe`` and ``n_obs`` are that run's. The effective-trials report
    reads the representative run's daily returns from it, which is why the run id travels here and
    not only the Sharpe. ``period_ns`` is that run's return period, so a home-wide DSR can refuse
    to pool daily and weekly Sharpes (ADR-0071).
    """

    candidate_id: str
    experiment_id: str
    sharpe: float | None
    n_obs: int | None
    period_ns: int | None = None


@dataclass(frozen=True, slots=True)
class EarlierOverlaps:
    """Prior trials that could have seen a carrier's out-of-sample dates (ADR-0124).

    Captured before the carrier starts: ``cutoff_seq`` is the registry's highest ``seq`` at that
    moment. Every row with ``seq <= cutoff_seq`` is "earlier"; the carrier's own rows have higher
    ``seq`` and are excluded. A cached or ``--overwrite`` row created by an earlier carrier keeps
    its earlier ``seq`` and counts as earlier.

    ``same_candidate`` holds experiment ids of earlier overlapping trials of the checked
    ``candidate_ids`` (blocker ``contaminated``); ``family_candidates`` holds distinct candidate
    ids of earlier overlapping trials of other candidates of ``family`` (flag
    ``family_seen_oos_dates``); ``not_checkable`` holds experiment ids of prior family/candidate
    rows whose missing dates or missing candidate id make the overlap unknown (flag
    ``prior_runs_not_checkable``). All tuples are sorted.
    """

    family: str
    candidate_ids: tuple[str, ...]
    start_ns: int
    end_ns: int
    cutoff_seq: int
    same_candidate: tuple[str, ...] = ()
    family_candidates: tuple[str, ...] = ()
    not_checkable: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TrialRecord:
    """One row of a family's trial history (ADR-0038)
    -- the result-registry query surface."""

    experiment_id: str
    sharpe: float | None
    mode: str | None
    start_ns: int | None
    end_ns: int | None


@dataclass(frozen=True, slots=True)
class SubmissionRecord:
    """One candidate a batch SUBMITTED, whether or not it computed a run (C5a).

    The ``trials`` table counts distinct evaluations; a batch's submissions count what the
    researcher actually asked for, including the candidates that turned out to be duplicates of
    another (status ``cached``) or that hit an existing run directory. Since C6a (ADR-0103) the
    registry also reports ``submission_count``, ``unique_candidate_count`` and ``total_trials``:
    the first counts submission EVENTS (these rows plus standalone runs), the second counts the
    distinct ``candidate_id``s a family evaluated, and ``total_trials`` is what a deflation is
    computed against (today the same as the unique count).
    """

    batch_id: str
    position: int
    family: str
    experiment_id: str
    structure_id: str
    parameterization_id: str
    candidate_name: str
    status: str
    candidate_id: str | None = None
    """The ``CND-`` identity of the candidate the submitted run evaluated (ADR-0103); null on a
    row recorded before C6a."""


_SCHEMA = """
CREATE TABLE IF NOT EXISTS trials (
    family VARCHAR NOT NULL,
    experiment_id VARCHAR NOT NULL,
    sharpe DOUBLE,
    mode VARCHAR,
    start_ns BIGINT,
    end_ns BIGINT,
    PRIMARY KEY (family, experiment_id)
);
ALTER TABLE trials ADD COLUMN IF NOT EXISTS period_ns BIGINT;
ALTER TABLE trials ADD COLUMN IF NOT EXISTS candidate_id VARCHAR;
ALTER TABLE trials ADD COLUMN IF NOT EXISTS n_obs BIGINT;
ALTER TABLE trials ADD COLUMN IF NOT EXISTS seq BIGINT;
CREATE TABLE IF NOT EXISTS submissions (
    batch_id VARCHAR NOT NULL,
    position INTEGER NOT NULL,
    family VARCHAR NOT NULL,
    experiment_id VARCHAR NOT NULL,
    structure_id VARCHAR NOT NULL,
    parameterization_id VARCHAR NOT NULL,
    candidate_name VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    PRIMARY KEY (batch_id, position)
);
ALTER TABLE submissions ADD COLUMN IF NOT EXISTS candidate_id VARCHAR;
CREATE TABLE IF NOT EXISTS carrier_cutoffs (
    carrier_id VARCHAR PRIMARY KEY,
    cutoff_seq BIGINT NOT NULL
);
"""
# period_ns (ADR-0071): the trial's median spacing between equity marks, i.e. the return
# frequency its per-period Sharpe is measured at. Null for rows from before the column existed.
# submissions (Fathom C5a): every candidate a futures batch submitted, in submission order. It is
# ADDITIVE: the trials table keeps one row per distinct experiment_id, and the primary key makes
# re-running a batch a no-op instead of a duplicate.
# carrier_cutoffs (ADR-0124): the seq cutoff persisted for a carrier (WFA-) before its first run,
# so a reproduction or crash/resume excludes its own rows and a different carrier still sees them.
# candidate_id (ADR-0103 decision 4): the CND- identity of the CANDIDATE a row evaluates, so a
# family can count distinct candidates instead of distinct run directories. Additive: rows from
# before the column existed have none and keep counting by experiment_id (see
# ``unique_candidate_count``). n_obs: the number of observations the recorded Sharpe was measured
# over (``candidate_sharpes`` keeps the row with the most of them). seq: insertion order, so the
# tie-break "earliest recorded" of ADR-0103 decision 3 is reproducible without a wall clock.

PBO_PANEL_MODE = "pbo_panel"
"""The ``mode`` of a trial a walk-forward's PBO panel records (C6b, ADR-0104 decision 6).

A panel run is a real futures run of an EXISTING candidate, made once on the base window so
the family has a comparable panel. It is not a submission to the selection process (nothing
submitted it, no fold selected it), so :meth:`DuckDBTrialRegistry.submission_count` leaves it
out of its standalone part, while the row itself stays in ``trials``: the panel run is
auditable like every other evaluation, it just does not count as an event of the search. It
never changes ``unique_candidate_count`` or ``total_trials`` either, because it evaluates a
candidate the family already holds. ``mode`` is otherwise the run's own mode (``futures``,
``optimization``, ...), and contamination reads only ``mode = 'optimization'``, so this value
is inert everywhere else.
"""

FUTURES_TRIAL_MODES: tuple[str, ...] = ("futures", PBO_PANEL_MODE)
"""The registry ``mode`` values of futures-run trials (``futures_run.MODE`` and a walk-forward's
PBO panel): the rows a home-wide futures DSR counts (ADR-0124). ``prop_stress_parameter`` rows are
excluded: a prop attempt sequence is not a daily-returns run and records no Sharpe."""

PROP_STRESS_MODE = "prop_stress_parameter"
"""The ``mode`` of a trial a prop stress grid's PARAMETER cell records (C7c, ADR-0110).

A parameter cell moves one numeric strategy parameter of the evaluated run, so it is a different
CANDIDATE and it counts as a trial (``unique_candidate_count``/``total_trials``): that is what
ADR-0103 counts, and deflating a pass probability against a parameter search that was actually
run is the point. It is not a submission event -- nothing submitted it as a candidate -- so
:meth:`DuckDBTrialRegistry.submission_count` leaves it out like a PBO panel run. ``sharpe`` and
``n_obs`` are null: a prop attempt sequence is not a daily-returns run, and inventing a Sharpe
would be worse than recording none.
"""

FREQUENCY_TOLERANCE = 1.5
"""Two trials' return periods count as the same frequency when they differ by less than this
factor (daily marks on an exchange calendar and on 24/7 both have a median of one day)."""


def median_period_ns(timestamps: Sequence[int]) -> int | None:
    """Median spacing of sorted mark timestamps (UTC ns), or None with fewer than two marks."""
    ts = sorted(int(t) for t in timestamps)
    if len(ts) < 2:
        return None
    diffs = sorted(b - a for a, b in itertools.pairwise(ts))
    return int(diffs[len(diffs) // 2])


def frequency_mismatch(periods: Sequence[int]) -> str | None:
    """A reason DSR must not pool these trials, or None. Per-period Sharpe ratios measured at
    different return frequencies (daily vs weekly) are not comparable: their cross-trial
    dispersion, and so the deflation benchmark, would mean nothing (ADR-0071)."""
    known = [p for p in periods if p > 0]
    if len(known) < 2:
        return None
    if max(known) / min(known) < FREQUENCY_TOLERANCE:
        return None
    days = sorted({round(p / 86_400e9, 3) for p in known})
    return (
        "cannot compute DSR: the trials pooled here were measured at different return "
        f"frequencies (median periods of {days} days), so their per-period Sharpe ratios are "
        "not comparable. Put trials of different frequencies in different families"
    )


class DuckDBTrialRegistry:
    """Implements ``crucible.validation.interfaces.TrialRegistry``. One row
    per (family, experiment_id); the primary key makes recording the same
    trial twice a no-op rather than a double-count (and never overwrites
    that trial's stored ``sharpe``/``mode``/window).

    A batch's submissions live in their own table (one row per submitted candidate, keyed by
    ``(batch_id, position)``), so a researcher's submitted set is preserved even when two
    candidates deduplicate onto one evaluation."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)

    def record_trial(
        self,
        family: str,
        experiment_id: str,
        sharpe: float | None = None,
        mode: str | None = None,
        start_ns: int | None = None,
        end_ns: int | None = None,
        period_ns: int | None = None,
        candidate_id: str | None = None,
        n_obs: int | None = None,
    ) -> int:
        """Record one distinct evaluation; returns the family's trial-row count.

        ``candidate_id``/``n_obs`` (ADR-0103) are additive: a row recorded without them keeps
        counting by ``experiment_id``, exactly as before C6a.

        ``mode`` is what the row was recorded FOR: a run of the futures path records
        ``futures`` (``futures_run.MODE``), an optimization sweep ``optimization`` (which
        contamination reads), and a walk-forward's PBO panel run ``pbo_panel``
        (:data:`PBO_PANEL_MODE`, C6b): an evaluation of a candidate the family already holds,
        kept in ``trials`` for audit but not counted as a submission event.
        """
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            conn.execute(
                "INSERT INTO trials (family, experiment_id, sharpe, mode, start_ns, end_ns, "
                "period_ns, candidate_id, n_obs, seq) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, "
                "(SELECT COALESCE(MAX(seq), 0) + 1 FROM trials)) "
                "ON CONFLICT (family, experiment_id) DO NOTHING",
                [
                    family,
                    experiment_id,
                    sharpe,
                    mode,
                    start_ns,
                    end_ns,
                    period_ns,
                    candidate_id,
                    n_obs,
                ],
            )
            return self._count(conn, family)

    def trial_count(self, family: str) -> int:
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            return self._count(conn, family)

    # --- submissions (Fathom C5a) ----------------------------------------------------------

    def record_submission(
        self,
        batch_id: str,
        position: int,
        family: str,
        experiment_id: str,
        structure_id: str,
        parameterization_id: str,
        candidate_name: str,
        status: str,
        candidate_id: str | None = None,
    ) -> int:
        """Record one submitted candidate; returns the batch's submission count.

        ``(batch_id, position)`` is the key, so re-running a batch never duplicates a submission
        and never rewrites the status first recorded (a candidate that computed keeps
        ``computed``; the run it names is reused on a re-run). ``candidate_id`` (ADR-0103) is the
        candidate identity the run recorded; it is additive.
        """
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            conn.execute(
                "INSERT INTO submissions (batch_id, position, family, experiment_id, "
                "structure_id, parameterization_id, candidate_name, status, candidate_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (batch_id, position) DO NOTHING",
                [
                    batch_id,
                    int(position),
                    family,
                    experiment_id,
                    structure_id,
                    parameterization_id,
                    candidate_name,
                    status,
                    candidate_id,
                ],
            )
            row = conn.execute(
                "SELECT COUNT(*) FROM submissions WHERE batch_id = ?", [batch_id]
            ).fetchone()
            assert row is not None
            return int(row[0])

    def submissions(
        self, batch_id: str | None = None, family: str | None = None
    ) -> list[SubmissionRecord]:
        """Every recorded submission, in ``(batch_id, position)`` order: submission order, never
        an order a metric would impose."""
        clauses: list[str] = []
        params: list[object] = []
        if batch_id is not None:
            clauses.append("batch_id = ?")
            params.append(batch_id)
        if family is not None:
            clauses.append("family = ?")
            params.append(family)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            rows = conn.execute(
                "SELECT batch_id, position, family, experiment_id, structure_id, "
                f"parameterization_id, candidate_name, status, candidate_id FROM submissions "
                f"{where} ORDER BY batch_id, position",
                params,
            ).fetchall()
        return [
            SubmissionRecord(
                batch_id=str(row[0]),
                position=int(row[1]),
                family=str(row[2]),
                experiment_id=str(row[3]),
                structure_id=str(row[4]),
                parameterization_id=str(row[5]),
                candidate_name=str(row[6]),
                status=str(row[7]),
                candidate_id=None if row[8] is None else str(row[8]),
            )
            for row in rows
        ]

    def submission_count(self, family: str) -> int:
        """How many SUBMISSION EVENTS ``family`` has (ADR-0103 decision 4).

        A submission event is either a row of the ``submissions`` table (a candidate a batch or a
        walk-forward submitted) or a standalone futures run: a ``trials`` row of the family that
        carries a ``candidate_id`` and whose ``experiment_id`` no submission row of the family
        names. A walk-forward's TEST run is such a standalone run (nothing submitted it as a
        candidate: its training candidates were), and it is counted, so every run the family
        recorded is one of the two kinds and nothing is counted twice.

        The ONE exception is a walk-forward's PBO panel run (``mode = PBO_PANEL_MODE``, C6b,
        ADR-0104 decision 6): it is an extra evaluation of a candidate the family already
        holds, made only to build a comparable panel, so it is NOT an event of the search. It
        stays in ``trials`` (auditable) and counts toward neither this count nor
        ``unique_candidate_count``.

        A prop stress grid's parameter cell (``mode = PROP_STRESS_MODE``, C7c, ADR-0110) is the
        same shape: a parameter move of a candidate already evaluated counts as a TRIAL (it is a
        different candidate) but not as a submission event, because nothing submitted it.

        Rows recorded before C6a (no ``candidate_id``) contribute nothing here: they were not
        submitted through the C6a paths, and their family's count stays what it was.
        """
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            row = conn.execute(
                "SELECT (SELECT COUNT(*) FROM submissions WHERE family = ?) + "
                "(SELECT COUNT(*) FROM trials WHERE family = ? AND candidate_id IS NOT NULL "
                "AND COALESCE(mode, '') NOT IN (?, ?) "
                "AND experiment_id NOT IN (SELECT experiment_id FROM submissions "
                "WHERE family = ?))",
                [family, family, PBO_PANEL_MODE, PROP_STRESS_MODE, family],
            ).fetchone()
            assert row is not None
            return int(row[0])

    def unique_candidate_count(self, family: str) -> int:
        """How many DISTINCT candidates ``family`` evaluated (ADR-0103 decision 4).

        A row with a ``candidate_id`` counts once per distinct id (so the same candidate
        evaluated on several windows, or across several walk-forward folds, counts once); a row
        recorded before C6a without one counts by ``experiment_id``, exactly as
        :meth:`trial_count` counts. That keeps every pre-C6a family's count unchanged.
        """
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            row = conn.execute(
                "SELECT COUNT(*) FROM (SELECT DISTINCT "
                "COALESCE(candidate_id, 'EXP:' || experiment_id) AS candidate "
                "FROM trials WHERE family = ?)",
                [family],
            ).fetchone()
            assert row is not None
            return int(row[0])

    def home_futures_candidates(self) -> list[CandidateTrial]:
        """One representative trial per distinct FUTURES candidate across all families (ADR-0124).

        A futures candidate is a trial recorded with a futures-run mode (``FUTURES_TRIAL_MODES``),
        keyed by ``COALESCE(candidate_id, 'EXP:' || experiment_id)`` so old rows without a
        candidate id still count once each. Across the whole registry the candidate's
        representative row is the one with the most observations (tie: earliest ``seq``, then
        ``experiment_id``, then family), the same rule as :meth:`candidate_trials`. Candidates may
        have no recorded Sharpe; they still count in the returned list and cannot enter the
        dispersion. Sorted by candidate key.

        Known limit (ADR-0124): only registry trials are counted. Other families' declared trial
        counts are not stored in the registry and are not included here.
        """
        candidates = ", ".join("?" for _ in FUTURES_TRIAL_MODES)
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            rows = conn.execute(
                "SELECT COALESCE(candidate_id, 'EXP:' || experiment_id) AS candidate, "
                "experiment_id, sharpe, n_obs, period_ns FROM trials "
                f"WHERE mode IN ({candidates}) "
                "ORDER BY candidate, COALESCE(n_obs, -1) DESC, COALESCE(seq, 0) ASC, "
                "experiment_id ASC, family ASC",
                list(FUTURES_TRIAL_MODES),
            ).fetchall()
        best: dict[str, CandidateTrial] = {}
        for candidate, experiment_id, sharpe, n_obs, period_ns in rows:
            best.setdefault(
                str(candidate),
                CandidateTrial(
                    candidate_id=str(candidate),
                    experiment_id=str(experiment_id),
                    sharpe=None if sharpe is None else float(sharpe),
                    n_obs=None if n_obs is None else int(n_obs),
                    period_ns=None if period_ns is None else int(period_ns),
                ),
            )
        return [best[key] for key in sorted(best)]

    def total_trials(self, family: str) -> int:
        """The number of trials a deflation is computed against (ADR-0103 decision 4).

        In C6a this equals :meth:`unique_candidate_count`: counting submissions instead would
        deflate a strategy against its own duplicates. Kept as its own method because C6b (the
        effective number of trials) and C6c (the holdout vault) may add to it.
        """
        return self.unique_candidate_count(family)

    def candidate_trials(self, family: str) -> list[CandidateTrial]:
        """One REPRESENTATIVE trial per distinct candidate of ``family`` (ADR-0103 decision 3).

        The representative run of a candidate is the one with the most observations (``n_obs``), a
        tie going to the earliest recorded row (``seq``), so the choice never depends on the order
        DuckDB happens to return rows in. Rows recorded before C6a have neither ``n_obs`` nor
        ``seq``; they group by ``experiment_id`` and order as if they were the first recorded,
        which is what "one per distinct experiment_id" meant before C6a. A candidate whose
        representative row has no Sharpe still gets an entry (``sharpe`` null): it counts toward
        ``total_trials`` and cannot contribute to the cross-trial dispersion (ADR-0071).

        Sorted by the candidate key, so two calls over the same registry give the same list. This
        is the one place the representative rule lives: :meth:`candidate_sharpes` reads it, and so
        does the effective-trials report (ADR-0104 decision 1), which needs the run id too.
        """
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            rows = conn.execute(
                "SELECT COALESCE(candidate_id, 'EXP:' || experiment_id) AS candidate, "
                "experiment_id, sharpe, n_obs, period_ns FROM trials WHERE family = ? "
                "ORDER BY candidate, COALESCE(n_obs, -1) DESC, COALESCE(seq, 0) ASC, "
                "experiment_id ASC",
                [family],
            ).fetchall()
        best: dict[str, CandidateTrial] = {}
        for candidate, experiment_id, sharpe, n_obs, period_ns in rows:  # first row wins
            best.setdefault(
                str(candidate),
                CandidateTrial(
                    candidate_id=str(candidate),
                    experiment_id=str(experiment_id),
                    sharpe=None if sharpe is None else float(sharpe),
                    n_obs=None if n_obs is None else int(n_obs),
                    period_ns=None if period_ns is None else int(period_ns),
                ),
            )
        return [best[key] for key in sorted(best)]

    def candidate_sharpes(self, family: str) -> list[float]:
        """One per-period Sharpe per distinct candidate of ``family`` (ADR-0103 decision 3).

        A candidate's Sharpe is the one from its run with the most observations (``n_obs``); a
        tie goes to the earliest recorded row (``seq``), so the list never depends on the order
        DuckDB happens to return rows in. Candidates with no recorded Sharpe are omitted (they
        still count toward ``total_trials``: ADR-0071).

        Sorted by the candidate key, so two calls over the same registry give the same list. The
        representative rule itself lives in :meth:`candidate_trials`.
        """
        return [trial.sharpe for trial in self.candidate_trials(family) if trial.sharpe is not None]

    def trial_sharpes(self, family: str) -> list[float]:
        """Per-period Sharpe of every distinct trial recorded for
        ``family`` that was given one (omits rows recorded with
        ``sharpe=None``)."""
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            rows = conn.execute(
                "SELECT sharpe FROM trials WHERE family = ? AND sharpe IS NOT NULL",
                [family],
            ).fetchall()
            return [float(row[0]) for row in rows]

    def trial_periods(self, family: str | None = None) -> list[int]:
        """Distinct recorded return periods (``period_ns``) of ``family``, or of the whole
        registry when ``family`` is None; trials without one are omitted (ADR-0071)."""
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            if family is None:
                rows = conn.execute(
                    "SELECT DISTINCT period_ns FROM trials WHERE period_ns IS NOT NULL "
                    "ORDER BY period_ns"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT DISTINCT period_ns FROM trials WHERE family = ? "
                    "AND period_ns IS NOT NULL ORDER BY period_ns",
                    [family],
                ).fetchall()
            return [int(row[0]) for row in rows]

    def total_trial_count(self) -> int:
        """Distinct experiments recorded in any family of this registry (ADR-0070): the whole
        search this registry has seen. An experiment recorded under two families counts once."""
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            row = conn.execute("SELECT COUNT(DISTINCT experiment_id) FROM trials").fetchone()
            return int(row[0]) if row else 0

    def all_trial_sharpes(self) -> list[float]:
        """Per-period Sharpe of every distinct experiment in any family that was given one,
        ordered by ``experiment_id`` (ADR-0070)."""
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            rows = conn.execute(
                "SELECT experiment_id, MAX(sharpe) FROM trials WHERE sharpe IS NOT NULL "
                "GROUP BY experiment_id ORDER BY experiment_id"
            ).fetchall()
            return [float(row[1]) for row in rows]

    def all_trials(self, family: str) -> list[TrialRecord]:
        """Every recorded trial for ``family``, ordered by ``experiment_id``
        (deterministic and reproducible -- DuckDB makes no ordering
        guarantee without an explicit ``ORDER BY``). The registry-query
        surface a ``crucible compare`` command reads from."""
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            rows = conn.execute(
                "SELECT experiment_id, sharpe, mode, start_ns, end_ns FROM trials "
                "WHERE family = ? ORDER BY experiment_id",
                [family],
            ).fetchall()
            return [
                TrialRecord(
                    experiment_id=str(row[0]),
                    sharpe=float(row[1]) if row[1] is not None else None,
                    mode=str(row[2]) if row[2] is not None else None,
                    start_ns=int(row[3]) if row[3] is not None else None,
                    end_ns=int(row[4]) if row[4] is not None else None,
                )
                for row in rows
            ]

    def carrier_cutoff(self, carrier_id: str) -> int:
        """The persisted ``seq`` cutoff of a carrier (walk-forward), created on first use.

        The cutoff is captured the first time a carrier id starts and stored in the additive
        ``carrier_cutoffs`` table, before the carrier's first run. A reproduction, an
        ``--overwrite`` re-run or a crash/resume of the same carrier reuses it, so its own runs
        (recorded with higher ``seq`` values) are never mistaken for earlier trials. A different
        carrier always takes a fresh cutoff, so an earlier different walk-forward over the same
        dates still counts as earlier. If no row exists but runs do, the new cutoff is the
        current maximum ``seq``: conservative, because those existing runs count as earlier.
        """
        if not isinstance(carrier_id, str) or not carrier_id:
            msg = f"carrier_id {carrier_id!r} must be a non-empty string (a WFA- id)"
            raise ValueError(msg)
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            row = conn.execute(
                "SELECT cutoff_seq FROM carrier_cutoffs WHERE carrier_id = ?", [carrier_id]
            ).fetchone()
            if row is not None:
                return int(row[0])
            current = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM trials").fetchone()
            cutoff = int(current[0]) if current is not None else 0
            conn.execute(
                "INSERT INTO carrier_cutoffs (carrier_id, cutoff_seq) VALUES (?, ?) "
                "ON CONFLICT (carrier_id) DO NOTHING",
                [carrier_id, cutoff],
            )
            saved = conn.execute(
                "SELECT cutoff_seq FROM carrier_cutoffs WHERE carrier_id = ?", [carrier_id]
            ).fetchone()
            return int(saved[0]) if saved is not None else cutoff

    def trial_seq_cutoff(self) -> int:
        """The registry's current highest ``seq`` (0 when it has no seq rows).

        Capture this BEFORE a carrier (walk-forward or vault evaluation) starts and pass it to
        :meth:`earlier_overlaps`; every trial recorded afterwards, including the carrier's own
        training, test and PBO panel runs, has a higher ``seq`` and is excluded (ADR-0124).
        """
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            row = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM trials").fetchone()
            assert row is not None
            return int(row[0])

    def earlier_overlaps(
        self,
        family: str,
        candidate_ids: Sequence[str],
        start_ns: int,
        end_ns: int,
        cutoff_seq: int,
    ) -> EarlierOverlaps:
        """Earlier trials overlapping ``[start_ns, end_ns)`` (half-open) for a carrier (ADR-0124).

        Only rows with ``COALESCE(seq, 0) <= cutoff_seq`` are considered, so a cutoff captured
        before the carrier starts excludes the carrier's own training, test and PBO panel runs. A
        cached or ``--overwrite`` row created by an earlier carrier keeps its earlier ``seq`` and
        counts as earlier. The query checks the given ``candidate_ids`` across every family (a
        same-``candidate_id`` overlap is the blocker ``contaminated``) and other candidates of
        ``family`` (a flag ``family_seen_oos_dates`` only). Rows in ``family`` or with a checked
        candidate id that lack a window or a candidate id are returned in ``not_checkable``; they
        are never ignored silently. Rows in another family with a different candidate are not
        relevant. Deterministic ordering: all result tuples are sorted.
        """
        checked = tuple(sorted(set(candidate_ids)))
        checked_set = set(checked)
        clauses = ["family = ?"]
        params: list[object] = [cutoff_seq, family]
        if checked:
            placeholders = ", ".join("?" for _ in checked)
            clauses.append(f"candidate_id IN ({placeholders})")
            params.extend(checked)
        where = "COALESCE(seq, 0) <= ? AND (" + " OR ".join(clauses) + ")"
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            rows = conn.execute(
                "SELECT experiment_id, family, candidate_id, start_ns, end_ns FROM trials "
                f"WHERE {where} "
                "ORDER BY COALESCE(seq, 0) ASC, experiment_id ASC, family ASC",
                params,
            ).fetchall()
        same: set[str] = set()
        family_seen: set[str] = set()
        uncheckable: set[str] = set()
        for experiment_id, row_family, candidate, row_start, row_end in rows:
            if candidate is None or row_start is None or row_end is None:
                uncheckable.add(str(experiment_id))
                continue
            if not (int(row_start) < end_ns and int(row_end) > start_ns):
                continue
            if candidate in checked_set:
                same.add(str(experiment_id))
            elif row_family == family:
                family_seen.add(str(candidate))
        return EarlierOverlaps(
            family=family,
            candidate_ids=checked,
            start_ns=start_ns,
            end_ns=end_ns,
            cutoff_seq=cutoff_seq,
            same_candidate=tuple(sorted(same)),
            family_candidates=tuple(sorted(family_seen)),
            not_checkable=tuple(sorted(uncheckable)),
        )

    def overlapping_optimization_trials(
        self, family: str, start_ns: int, end_ns: int
    ) -> Sequence[str]:
        """``experiment_id``s of every ``mode="optimization"`` trial in
        ``family`` whose recorded ``[start_ns, end_ns)`` window overlaps
        the query window (half-open interval overlap: ``a.start < b.end
        AND a.end > b.start``). Rows recorded without a window (``mode``/
        ``start_ns``/``end_ns`` all ``None``) can never match."""
        with duckdb.connect(str(self._path)) as conn:
            conn.execute(_SCHEMA)
            rows = conn.execute(
                "SELECT experiment_id FROM trials WHERE family = ? AND mode = 'optimization' "
                "AND start_ns IS NOT NULL AND end_ns IS NOT NULL "
                "AND start_ns < ? AND end_ns > ?",
                [family, end_ns, start_ns],
            ).fetchall()
            return [str(row[0]) for row in rows]

    @staticmethod
    def _count(conn: duckdb.DuckDBPyConnection, family: str) -> int:
        row = conn.execute("SELECT COUNT(*) FROM trials WHERE family = ?", [family]).fetchone()
        assert row is not None
        return int(row[0])

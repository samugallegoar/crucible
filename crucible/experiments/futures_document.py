"""The futures-run document (Fathom C3c, ADR-0097): one versioned shape for a sealed run.

:func:`futures_document` builds the document from the run directory alone (``manifest.json`` plus
``metrics.json``), so ``crucible futures run --json`` and ``crucible artifact show <ART> --json``
produce the identical document by construction, and a reader (Fathom) needs no other file. The
document is versioned (``FUTURES_DOCUMENT_SCHEMA_VERSION``) and described by a JSON Schema
(``crucible schema --kind futures-run-document``).

What it says about the run's evidence, exactly:

* every metric of ``metrics.json`` is **descriptive** (``assessment: "descriptive"``) and carries
  NO confidence interval (``ci_low`` and ``ci_high`` are null). A descriptive metric with a
  non-null interval is a contract violation and refuses the document;
* the verdict is a **null verdict with a reason**: ``verdict_level`` is null and
  ``verdict_reason.code`` is ``"not_assessed"``, because Crucible computes no Sharpe, no deflated
  Sharpe, no confidence interval and no null test for futures runs before milestones C6
  (multiple-testing statistics) and C7 (robustness and prop-firm rules);
* an absence of assessment is never negative evidence: the reason's own message says so, and the
  closed ``vocabulary`` lists the levels a later milestone may assign.

Hard restriction (ADR-0095, owner): nothing here computes a statistic. It reshapes and versions
what the run already reported, and it cannot turn "not assessed" into "no edge".
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast, get_args

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from crucible.core.errors import ExperimentError, InvariantViolation
from crucible.core.types import VERDICT_LEVELS
from crucible.experiments.artifact_id import verify_artifact
from crucible.experiments.futures_artifacts import sealed_round_trips
from crucible.experiments.futures_stats import STATISTICS_METRIC_UNITS

if TYPE_CHECKING:
    from collections.abc import Mapping

FUTURES_DOCUMENT_SCHEMA_VERSION = 2
"""Version of the futures-run document (``docs/COMPATIBILITY.md`` §3: adding a key is additive;
removing, renaming or changing the meaning of one bumps this)."""

VERDICT_REASON_CODES = ("robustness_not_assessed",)
"""The closed set of verdict reason codes. ``robustness_not_assessed`` is the only one: since C6a
(ADR-0103 decision 8) a futures artifact reports inferential STATISTICS, but no VERDICT --
robustness and prop-firm rules are C7, so nothing states an edge yet."""

VERDICT_VOCABULARY = VERDICT_LEVELS
"""The verdict levels of ``crucible/core/types.py`` (shared with the product summary and the prop
verdict), in the order the product uses them. A futures run assigns none of them today; the
document lists them so a reader knows the vocabulary without importing Crucible."""

METRIC_ASSESSMENTS = ("descriptive", "inferential", "statistical")
"""The closed set of metric assessments. ``descriptive``: a total, a count or a conservative
drawdown, with null intervals. ``inferential``: a statistic whose uncertainty the artifact reports
(an interval, or a closed-form probability such as PSR/DSR), which is what C6a added. Both are
statements about the run's own numbers; neither is a verdict."""

METRIC_UNITS = {
    "final_balance_usd": "usd",
    "final_equity_usd": "usd",
    "net_pnl_usd": "usd",
    "total_costs_usd": "usd",
    "min_equity_usd": "usd",
    "max_intraday_drawdown_usd": "usd",
    "fills": "count",
    "rolls": "count",
    "round_trips": "count",
    "trade_dates": "trade_dates",
    "max_contracts": "contracts",
    **STATISTICS_METRIC_UNITS,
    "dsr_effective_trials": "probability",
}
"""The unit of every metric a futures run reports: the descriptive totals and counts of ADR-0095
and the statistics of ADR-0103 (per-period and annualized Sharpe, mean daily return, PSR, DSR, mean
IC) plus the SUPPLEMENTARY deflation of ADR-0104 (``dsr_effective_trials``, a probability that is
never the primary reading). A metric name outside this table refuses the document: a value with no
unit cannot be read (``docs/CONVENTIONS.md`` §2)."""

METRIC_UNIT_NAMES = (
    "usd",
    "count",
    "contracts",
    "trade_dates",
    "sharpe",
    "fraction",
    "probability",
    "correlation",
)
"""The closed set of metric units. ``sharpe`` is dimensionless (per period or annualized),
``fraction`` a per-trade-date return on the fixed capital, ``probability`` a number in [0, 1] and
``correlation`` a correlation coefficient."""

VerdictReasonCode = Literal["robustness_not_assessed"]
"""The type of a verdict reason code: the members of ``VERDICT_REASON_CODES``."""

MetricAssessment = Literal["descriptive", "inferential", "statistical"]
"""The type of a metric assessment: the members of ``METRIC_ASSESSMENTS``."""

MetricUnit = Literal[
    "usd",
    "count",
    "contracts",
    "trade_dates",
    "sharpe",
    "fraction",
    "probability",
    "correlation",
]
"""The type of a metric unit: the members of ``METRIC_UNIT_NAMES``."""

VerdictLevel = Literal["some_evidence", "not_conclusive", "no_edge_detected"]
"""The type of a verdict level: the members of ``VERDICT_VOCABULARY``."""


def _closed_sets_agree() -> None:
    """The ``Literal`` types above and the tuples they document must name the same values.

    Called at import: a value added to one and not the other is a schema that promises a closed
    set the code does not enforce (or the reverse), so it fails here rather than in a document.
    """
    pairs = (
        (VerdictReasonCode, VERDICT_REASON_CODES, "VERDICT_REASON_CODES"),
        (MetricAssessment, METRIC_ASSESSMENTS, "METRIC_ASSESSMENTS"),
        (MetricUnit, METRIC_UNIT_NAMES, "METRIC_UNIT_NAMES"),
        (VerdictLevel, VERDICT_VOCABULARY, "VERDICT_VOCABULARY"),
    )
    for alias, values, name in pairs:
        assert get_args(alias) == values, f"{name} and its Literal type have drifted apart"
    for table, name in (
        (REASON_MESSAGES, "REASON_MESSAGES"),
        (REASON_ASSESSED_BY, "REASON_ASSESSED_BY"),
    ):
        assert tuple(table) == VERDICT_REASON_CODES, f"{name} must name every reason code"


HEADLINE_METRICS = (
    "net_pnl_usd",
    "final_equity_usd",
    "min_equity_usd",
    "max_intraday_drawdown_usd",
    "total_costs_usd",
    "fills",
    "sharpe_annualized",
    "psr",
    "dsr",
)
"""The headline metrics, in reading order: what the run made, what it ended at, its worst equity,
its conservative worst drawdown, what it cost, how many fills it took, and (C6a) the annualized
Sharpe with PSR and DSR. A headline statistic with a null value is a missing number with a reason
in its own metric entry, and AGENTS.md §9 is why they belong here: a Sharpe is never reported
without its trial count, its interval and its deflation in the same document."""

NOT_ASSESSED_MESSAGE = (
    "Crucible reports inferential statistics for this futures artifact (per-period Sharpe, PSR, "
    "DSR, bootstrap intervals and, for a DSL expression, the information coefficient) but no "
    "VERDICT: robustness and prop-firm rules are milestone C7, so no document states an edge. "
    "This is an absence of a verdict, not evidence of no edge."
)
"""Recorded verbatim in every futures document (ADR-0097, ADR-0103 decision 8). The sentence
matters: a null verdict must never be read as \"no edge detected\"."""

PLAIN_RUN_NOT_ASSESSED_MESSAGE = (
    "This is a plain futures run, not a walk-forward out-of-sample chain or an authorized vault "
    "evaluation, so no verdict is assigned. An in-sample run is not assessed; this is an absence "
    "of a verdict, not evidence of no edge."
)
"""The null verdict message of a futures-run document at version 2 (ADR-0124 decision 1)."""

REASON_MESSAGES = {"robustness_not_assessed": NOT_ASSESSED_MESSAGE}
"""The message of each verdict reason code (one per member of ``VERDICT_REASON_CODES``)."""

REASON_ASSESSED_BY = {"robustness_not_assessed": ["C7"]}
"""The milestones whose absence leaves this reason standing: C6a reports the statistics, C7 owns
the robustness assessment a verdict would need."""

PLAIN_RUN_REASON_MESSAGES = {"robustness_not_assessed": PLAIN_RUN_NOT_ASSESSED_MESSAGE}
"""The plain-run document's verdict reason message (version 2)."""

PLAIN_RUN_REASON_ASSESSED_BY: dict[str, list[str]] = {"robustness_not_assessed": []}
"""A plain futures run is not a verdict carrier; no later milestone assesses it in place."""


_closed_sets_agree()


class _Document(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FuturesDatasetDocument(_Document):
    """One dataset of the run, as its manifest records it (the run records this, never the data)."""

    dataset: str
    content_hash: str
    price_basis: Literal["raw", "adjusted"]
    adjustment: str


class FuturesWindowDocument(_Document):
    """The window the run simulated: inclusive Globex trade dates (day labels, not instants)."""

    start: str
    end: str


class FuturesFidelityDocument(_Document):
    """How finely and how expensively the run read its series (C5a).

    ``resolution``: the bar length the run simulated (``1m`` is the stored series, ``5m``/``15m`` a
    causal aggregate of it). ``cost_detail``: ``full`` charges spread and slippage,
    ``commission_only`` charges commission and fees only (OPTIMISTIC, and listed in
    ``approximations``). ``preset``: the named level that decided both fields, or null.
    ``table_version``: the version of the preset table, so a reader never reinterprets an old run.
    ``resampled``: whether the stored one-minute series was aggregated; ``dropped_off_schedule``:
    one-minute bars outside every scheduled session, not aggregated; ``partial_buckets``: buckets
    clipped by a session open or close (a run refuses one, so it is 0 in a sealed run).
    """

    resolution: Literal["1m", "5m", "15m"]
    cost_detail: Literal["full", "commission_only"]
    preset: Literal["screen", "standard", "full"] | None
    table_version: str
    resampled: bool
    dropped_off_schedule: int
    partial_buckets: int


class FuturesVerdictReasonDocument(_Document):
    """Why the verdict level is what it is: a code from ``VERDICT_REASON_CODES``, the message a
    reader must see, and the milestones whose absence leaves the reason standing."""

    code: VerdictReasonCode = Field(
        json_schema_extra={"enum": list(VERDICT_REASON_CODES)},
    )
    message: str
    assessed_by: list[str]


class FuturesVerdictFlagDocument(_Document):
    """One reported flag of an assigned verdict: a stable code and its sentence."""

    code: str
    text: str


class FuturesVerdictDocument(_Document):
    """The verdict block: a null level with a reason, or an assigned level with its evidence.

    A null verdict carries exactly ``verdict_level: null``, ``verdict_reason`` and ``vocabulary``.
    An assigned level carries ``verdict_level``, ``verdict_reason: null``, ``vocabulary``, fixed
    ``text``, sorted ``blockers``, ``flags`` and ``compared`` (ADR-0124 decision 7).
    """

    verdict_level: VerdictLevel | None
    verdict_reason: FuturesVerdictReasonDocument | None
    vocabulary: list[VerdictLevel]
    text: str | None = None
    blockers: list[str] | None = None
    flags: list[FuturesVerdictFlagDocument] | None = None
    compared: dict[str, object] | None = None

    @model_validator(mode="after")
    def _consistent(self) -> FuturesVerdictDocument:
        extras = (self.text, self.blockers, self.flags, self.compared)
        if self.verdict_level is None:
            if self.verdict_reason is None:
                msg = "a null verdict level requires a verdict_reason"
                raise ValueError(msg)
            if any(item is not None for item in extras):
                msg = "a null verdict carries no text, blockers, flags or compared block"
                raise ValueError(msg)
        else:
            if self.verdict_reason is not None:
                msg = "an assigned verdict level has verdict_reason: null, not a reason"
                raise ValueError(msg)
            if any(item is None for item in extras):
                msg = "an assigned verdict requires text, blockers, flags and compared"
                raise ValueError(msg)
        return self

    @model_serializer(mode="plain")
    def _serialize(self) -> dict[str, object]:
        if self.verdict_level is None:
            assert self.verdict_reason is not None
            return {
                "verdict_level": None,
                "verdict_reason": self.verdict_reason.model_dump(mode="json"),
                "vocabulary": list(self.vocabulary),
            }
        return {
            "verdict_level": self.verdict_level,
            "verdict_reason": None,
            "vocabulary": list(self.vocabulary),
            "text": self.text,
            "blockers": list(self.blockers or []),
            "flags": [flag.model_dump(mode="json") for flag in (self.flags or [])],
            "compared": dict(self.compared or {}),
        }


class FuturesMetricDocument(_Document):
    """One metric: its value, its unit and its assessment.

    ``descriptive`` metrics (totals, counts, a conservative drawdown) carry no interval: both CI
    fields are null, and a non-null one refuses the document. ``inferential`` metrics (C6a,
    ADR-0103) may carry the bootstrap interval of the statistic, and PSR/DSR -- probabilities
    computed in closed form -- carry none but say so in ``method``. ``value`` may be null for an
    inferential metric that could not be computed, and then ``reason`` says why: a null is a
    missing number, never a zero.
    """

    value: float | None
    ci_low: float | None
    ci_high: float | None
    assessment: MetricAssessment
    unit: MetricUnit
    method: str | None = None
    reason: str | None = None


class FuturesAnnualizationDocument(_Document):
    """How the annualized Sharpe is derived from the per-period one (presentation only)."""

    periods_per_year: int
    convention: Literal["sqrt"]


class FuturesBootstrapDocument(_Document):
    """The bootstrap recipe, recorded so the intervals can be reproduced or challenged.

    ``seeds`` maps a statistic name to its own 64-bit seed; ``seed`` repeats the primary one (the
    per-period Sharpe's), which is the number a reader needs most often.
    """

    rng: str
    seed: int
    block_length_policy: str
    block_length: int
    resamples: int
    confidence: float
    observations: int
    seeds: dict[str, int]


class FuturesTrialsDocument(_Document):
    """The family's trial counts (ADR-0103 decision 4): what a DSR is deflated against.

    ``submission_count`` counts submission EVENTS (a batch or walk-forward candidate, or a
    standalone run), ``unique_candidate_count`` the distinct ``CND-`` candidates, and
    ``total_trials`` the number the deflation used -- in C6a the same as the unique count, kept as
    its own field because C6b and C6c may add to it. ``trials_with_sharpe`` is how many candidates
    contributed the cross-trial dispersion the DSR needs.
    """

    submission_count: int
    unique_candidate_count: int
    total_trials: int
    trials_with_sharpe: int
    registry_total_trials: int | None = None
    declared_total_trials: int | None = None


class FuturesICMonthDocument(_Document):
    """One calendar month of information coefficients: the mean and how many trade dates fed it."""

    ic_mean: float
    ic_days: int


class FuturesICDocument(_Document):
    """The information coefficient record: horizon, days, pairs, per-month means and a reason.

    ``reason`` is set exactly when no IC was computed (a spec or Python strategy, or a window with
    too few valid pairs); it is never a zero IC.
    """

    horizon_bars: int
    days: int
    pairs: int
    by_month: dict[str, FuturesICMonthDocument]
    reason: str | None = None


class FuturesSupplementaryMetricDocument(_Document):
    """The SUPPLEMENTARY deflation beside the primary ``dsr`` (C6b, ADR-0104 decision 4).

    ``value`` is the DSR computed with ``N`` = the effective number of trials, keeping the primary
    reading's per-period Sharpe and cross-trial dispersion. It is ``assessment: "inferential"``
    with null intervals (a probability computed in closed form, like PSR and DSR), it records the
    threshold and the effective count it used and the candidate ids it covered, and it is null
    with a reason when the estimate is unavailable. It NEVER feeds a verdict: the primary ``dsr``,
    deflated by ``total_trials``, stays the conservative reading.
    """

    value: float | None
    ci_low: float | None
    ci_high: float | None
    assessment: Literal["inferential"]
    unit: Literal["probability"]
    method: str
    reason: str | None = None
    threshold: float
    effective_trials: int | None
    candidate_ids: list[str]


class FuturesSupplementaryDocument(_Document):
    """The supplementary readings of a statistics block: at C6b, the effective-trials DSR."""

    dsr_effective_trials: FuturesSupplementaryMetricDocument


class FuturesStatisticsDocument(_Document):
    """The run's statistics block (C6a, ADR-0103): conventions, intervals, counts and the IC.

    Null for a manifest written before C6a (adding the key is additive, so
    ``FUTURES_DOCUMENT_SCHEMA_VERSION`` stays 1). ``supplementary`` is the C6b addition (ADR-0104
    decision 4): readings that sit beside the primary ones and never replace them, null for a
    manifest written before C6b.
    """

    returns_convention: str
    annualization: FuturesAnnualizationDocument
    bootstrap: FuturesBootstrapDocument
    trials: FuturesTrialsDocument
    candidate_id: str
    observations: int
    missing_sessions: int
    zero_position_days: int
    ic: FuturesICDocument
    supplementary: FuturesSupplementaryDocument | None = None


class FuturesEvaluationDocument(_Document):
    """The authorized vault evaluation provenance and verdict sealed with the run (ADR-0124)."""

    kind: Literal["vault_evaluation"]
    vr_id: str
    vault_id: str
    window: FuturesWindowDocument
    registry_total_trials: int
    declared_total_trials: int | None
    total_trials: int
    cutoff_seq: int
    contamination: dict[str, object]
    verdict: FuturesVerdictDocument


class FuturesRunDocument(_Document):
    """A sealed futures run, as one versioned document: identity, what it assumed, the verdict
    and every descriptive metric. Read by ``crucible futures run --json``,
    ``crucible artifact show --json`` and the MCP tools (one builder, one schema)."""

    schema_version: Literal[2]
    kind: Literal["futures_run"]
    artifact_id: str
    experiment_id: str
    run_name: str
    trial_family: str
    trial_count: int
    root: str
    window: FuturesWindowDocument
    fidelity: FuturesFidelityDocument
    run_dir: str
    datasets: dict[str, FuturesDatasetDocument]
    approximations: list[str]
    strict_execution: bool
    verdict: FuturesVerdictDocument
    evaluation: FuturesEvaluationDocument | None
    headline: list[str]
    metrics: dict[str, FuturesMetricDocument]
    statistics: FuturesStatisticsDocument | None
    files: list[str]


def verdict_document(
    verdict_level: str | None = None, reason_code: str | None = "robustness_not_assessed"
) -> FuturesVerdictDocument:
    """The verdict of a futures artifact: a null level with a reason (ADR-0097, ADR-0103).

    ``verdict_level`` is null EXACTLY when ``reason_code`` is present; a level from
    ``VERDICT_VOCABULARY`` without a reason, or a null level without one, is refused because
    neither can be read honestly. No futures artifact sets a level: C6a reports statistics, C7 owns
    the robustness assessment a verdict would need.
    """
    if verdict_level is not None and verdict_level not in VERDICT_VOCABULARY:
        msg = (
            f"verdict_level {verdict_level!r} is not in the vocabulary "
            f"{list(VERDICT_VOCABULARY)}: a verdict level is one of those, or null"
        )
        raise InvariantViolation(msg)
    if (verdict_level is None) != (reason_code is not None):
        msg = (
            f"verdict_level {verdict_level!r} with reason code {reason_code!r}: a null level "
            "requires a reason code (why the run was not assessed) and a level requires none. "
            "The document refuses both mismatches: a null verdict with no reason reads as "
            "'nothing to report', which is not what an unassessed run says"
        )
        raise InvariantViolation(msg)
    if verdict_level is not None:
        msg = (
            "the futures path assigns no verdict level (got "
            f"{verdict_level!r}): a futures artifact reports statistics but no verdict before "
            "milestone C7 (ADR-0095, ADR-0097, "
            "ADR-0103). A milestone that assesses one extends this function and bumps "
            "FUTURES_DOCUMENT_SCHEMA_VERSION"
        )
        raise InvariantViolation(msg)
    assert reason_code is not None  # a null level requires it (the mismatch check above)
    message = REASON_MESSAGES.get(reason_code)
    if message is None:
        msg = (
            f"unknown verdict reason code {reason_code!r}; the closed set is "
            f"{list(VERDICT_REASON_CODES)} (ADR-0097). Add a code to VERDICT_REASON_CODES and its "
            "message, and bump FUTURES_DOCUMENT_SCHEMA_VERSION"
        )
        raise InvariantViolation(msg)
    return FuturesVerdictDocument(
        verdict_level=None,
        verdict_reason=FuturesVerdictReasonDocument(
            code=reason_code,
            message=message,
            assessed_by=list(REASON_ASSESSED_BY[reason_code]),
        ),
        vocabulary=list(VERDICT_VOCABULARY),
    )


def plain_run_verdict_document() -> FuturesVerdictDocument:
    """The null verdict of a plain futures run (document version 2, ADR-0124 decision 1)."""
    reason_code = "robustness_not_assessed"
    return FuturesVerdictDocument(
        verdict_level=None,
        verdict_reason=FuturesVerdictReasonDocument(
            code=reason_code,
            message=PLAIN_RUN_REASON_MESSAGES[reason_code],
            assessed_by=list(PLAIN_RUN_REASON_ASSESSED_BY[reason_code]),
        ),
        vocabulary=list(VERDICT_VOCABULARY),
    )


def assigned_verdict_document(block: Mapping[str, object]) -> FuturesVerdictDocument:
    """Validate and load an assigned verdict block (``verdict_level`` and its evidence)."""
    return FuturesVerdictDocument.model_validate(dict(block))


def metric_document(name: str, entry: Mapping[str, object]) -> FuturesMetricDocument:
    """One metric of the document: its value, its unit and its assessment.

    ``entry`` is the metric as ``metrics.json`` writes it (``value``, ``ci_low``, ``ci_high``, and
    for an inferential metric also ``assessment``, ``unit``, ``method``/``reason``). The rules the
    constructor enforces, because a wrong one would read as a claim the artifact never made:

    - the name must have a unit in ``METRIC_UNITS`` (a value with no unit cannot be read);
    - a metric whose entry carries no ``assessment`` is ``descriptive``;
    - a ``descriptive`` metric must have null intervals;
    - a metric that carries an interval must be ``inferential`` (an interval on a descriptive
      number is a statistical claim in disguise);
    - the entry's ``unit``, when given, must be the table's;
    - the value must be a number, or null with a ``reason`` (a descriptive metric may be null
      when its input is unavailable, e.g. ``round_trips`` without readable fills, but it must
      say why and is never zero in silence).
    """
    unit = METRIC_UNITS.get(name)
    if unit is None:
        msg = (
            f"metric {name!r} of the run has no unit in METRIC_UNITS: a value with no unit cannot "
            "be read. Add it to METRIC_UNITS (and to the document's schema) before shipping it"
        )
        raise InvariantViolation(msg)
    declared = entry.get("assessment", "descriptive")
    if declared not in METRIC_ASSESSMENTS:
        msg = (
            f"metric {name!r} declares assessment={declared!r}; the closed set is "
            f"{list(METRIC_ASSESSMENTS)}"
        )
        raise InvariantViolation(msg)
    assessment = cast("MetricAssessment", declared)
    given_unit = entry.get("unit")
    if given_unit is not None and given_unit != unit:
        msg = (
            f"metric {name!r} declares unit={given_unit!r} but the document's table says {unit!r}: "
            "one of the two is wrong, and a value with the wrong unit is worse than no value"
        )
        raise InvariantViolation(msg)
    ci_low = entry.get("ci_low")
    ci_high = entry.get("ci_high")
    if assessment == "descriptive" and (ci_low is not None or ci_high is not None):
        msg = (
            f"metric {name!r} is descriptive but carries an interval (ci_low={ci_low!r}, "
            f"ci_high={ci_high!r}): a descriptive metric states what the run did, and an interval "
            "here would read as a statistical claim the metric does not make (AGENTS.md §9)"
        )
        raise InvariantViolation(msg)
    if assessment != "descriptive" and (ci_low is None) != (ci_high is None):
        msg = (
            f"metric {name!r} has half an interval (ci_low={ci_low!r}, ci_high={ci_high!r}): an "
            "interval is both ends or neither"
        )
        raise InvariantViolation(msg)
    value = entry.get("value")
    reason = entry.get("reason")
    if value is None:
        if not isinstance(reason, str) or not reason:
            msg = (
                f"metric {name!r} is null with no reason: a missing number must say why it is "
                "missing, or a reader cannot tell it from a zero (ADR-0103, ADR-0124)"
            )
            raise InvariantViolation(msg)
    elif isinstance(value, bool) or not isinstance(value, int | float):
        msg = (
            f"metric {name!r} has value {value!r}, which is not a number: metrics.json writes "
            "each metric as {'value': <number>, 'ci_low': null, 'ci_high': null}"
        )
        raise InvariantViolation(msg)
    method = entry.get("method")
    return FuturesMetricDocument(
        value=None if value is None else float(value),
        ci_low=None if ci_low is None else float(cast("float", ci_low)),
        ci_high=None if ci_high is None else float(cast("float", ci_high)),
        assessment=assessment,
        unit=cast("MetricUnit", unit),
        method=None if method is None else str(method),
        reason=None if reason is None else str(reason),
    )


def _read_json(path: Path) -> dict[str, object]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        msg = (
            f"cannot read {path} ({exc}): the directory is not a finished futures run. Point at "
            "a run directory under the artifacts root, or run `crucible futures run` again"
        )
        raise ExperimentError(msg).at(path=str(path)) from exc
    if not isinstance(raw, dict):
        msg = f"{path} does not hold a JSON object; it is not a Crucible manifest or metrics file"
        raise ExperimentError(msg).at(path=str(path))
    return {str(key): value for key, value in raw.items()}


def _text(manifest: Mapping[str, object], key: str, where: Path) -> str:
    value = manifest.get(key)
    if not isinstance(value, str):
        msg = (
            f"the manifest of {where.name} has no {key!r}: the directory is not a futures run "
            "written by `crucible futures run` (ADR-0095)"
        )
        raise ExperimentError(msg).at(path=str(where), key=key)
    return value


def _datasets(manifest: Mapping[str, object], where: Path) -> dict[str, FuturesDatasetDocument]:
    raw = manifest.get("datasets")
    if not isinstance(raw, dict) or not raw:
        msg = (
            f"the manifest of {where.name} records no datasets: the futures document reports the "
            "four datasets of the run, so a manifest without them cannot be read"
        )
        raise ExperimentError(msg).at(path=str(where), key="datasets")
    out: dict[str, FuturesDatasetDocument] = {}
    for role in sorted(raw):
        entry = raw[role]
        if not isinstance(entry, dict):
            msg = f"the manifest's datasets[{role!r}] is not an object; it is a DatasetRef"
            raise ExperimentError(msg).at(path=str(where), key=f"datasets.{role}")
        out[role] = FuturesDatasetDocument.model_validate(entry)
    return out


DEFAULT_FIDELITY: dict[str, object] = {
    "resolution": "1m",
    "cost_detail": "full",
    "preset": None,
    "table_version": "1",
    "resampled": False,
    "dropped_off_schedule": 0,
    "partial_buckets": 0,
}
"""The fidelity block of a run that recorded none: a manifest written before C5a simulated the
stored one-minute series with the full cost model, so it reads as ``1m`` + ``full`` rather than
failing (adding the key is additive, ``FUTURES_DOCUMENT_SCHEMA_VERSION`` stays 1)."""


def _fidelity(manifest: Mapping[str, object], where: Path) -> FuturesFidelityDocument:
    """The manifest's ``fidelity`` block, or the pre-C5a default when it recorded none."""
    raw = manifest.get("fidelity", DEFAULT_FIDELITY)
    if not isinstance(raw, dict):
        msg = (
            f"the manifest of {where.name} records fidelity={raw!r}: the fidelity block is an "
            "object {resolution, cost_detail, preset, table_version, resampled, "
            "dropped_off_schedule, partial_buckets}"
        )
        raise ExperimentError(msg).at(path=str(where), key="fidelity")
    return FuturesFidelityDocument.model_validate(raw)


def _strings(manifest: Mapping[str, object], key: str, where: Path) -> list[str]:
    value = manifest.get(key)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        msg = (
            f"the manifest of {where.name} has no {key!r} list of strings: the futures document "
            "reports the run's assumptions and result files verbatim"
        )
        raise ExperimentError(msg).at(path=str(where), key=key)
    return [str(item) for item in value]


def _statistics(manifest: Mapping[str, object], where: Path) -> FuturesStatisticsDocument | None:
    """The manifest's ``statistics`` block (C6a), or None for a run written before it.

    The block is validated, not passed through: a document that claims a bootstrap seed, a trial
    count or an IC record describes numbers a reader will try to reproduce, so each field has a
    type here (``FuturesStatisticsDocument``).
    """
    raw = manifest.get("statistics")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        msg = (
            f"the manifest of {where.name} records statistics={raw!r}: the statistics block is an "
            "object {returns_convention, annualization, bootstrap, trials, candidate_id, "
            "observations, missing_sessions, zero_position_days, ic}"
        )
        raise ExperimentError(msg).at(path=str(where), key="statistics")
    try:
        return FuturesStatisticsDocument.model_validate(raw)
    except ValueError as exc:
        msg = (
            f"the manifest of {where.name} records a statistics block the document cannot read "
            f"({exc}): re-run the artifact with `crucible futures run` (ADR-0103)"
        )
        raise ExperimentError(msg).at(path=str(where), key="statistics") from exc


def futures_document(run_dir: Path) -> dict[str, object]:
    """The futures-run document for the sealed run in ``run_dir`` (ADR-0097, ADR-0124).

    Built from the directory alone (``manifest.json`` + ``metrics.json`` + the sealed
    ``fills.parquet`` for ``round_trips``), so a freshly finished run and the same artifact
    fetched by id give the identical document. Refuses a directory that is not a futures run or
    whose seal does not verify (``verify_artifact`` runs first: an edited artifact is never
    described as if it were the run).

    Timing: a read of a sealed artifact, after the fact; nothing here reads the clock or computes
    a statistic (the restriction of ADR-0095). ``round_trips`` is derived from the sealed fills
    and is never written into ``metrics.json``; a sealed run whose fills cannot be read reports a
    null metric with its reason.
    """
    verify_artifact(run_dir)
    manifest = _read_json(run_dir / "manifest.json")
    kind = manifest.get("kind")
    if kind != "futures_run":
        msg = (
            f"{run_dir.name} is not a futures run: its manifest says kind={kind!r}. The futures "
            "document describes a run of `crucible futures run` (ADR-0095); use `crucible "
            "artifact show` for an equity run"
        )
        raise ExperimentError(msg).at(path=str(run_dir), kind=str(kind))
    metrics_raw = _read_json(run_dir / "metrics.json")
    window = manifest.get("window")
    if not isinstance(window, dict):
        msg = f"the manifest of {run_dir.name} records no window {{start, end}}"
        raise ExperimentError(msg).at(path=str(run_dir), key="window")
    trial_count = manifest.get("trial_count")
    if isinstance(trial_count, bool) or not isinstance(trial_count, int):
        msg = (
            f"the manifest of {run_dir.name} records trial_count={trial_count!r}: the document "
            "reports the family's trial count as an integer (ADR-0008)"
        )
        raise ExperimentError(msg).at(path=str(run_dir), key="trial_count")
    strict_execution = manifest.get("strict_execution")
    if not isinstance(strict_execution, bool):
        msg = (
            f"the manifest of {run_dir.name} records strict_execution={strict_execution!r}: the "
            "document reports whether the run refused off-schedule fills as a boolean"
        )
        raise ExperimentError(msg).at(path=str(run_dir), key="strict_execution")
    metrics: dict[str, FuturesMetricDocument] = {}
    for name in sorted(metrics_raw):
        entry = metrics_raw[name]
        if not isinstance(entry, dict):
            msg = (
                f"the run's metrics.json entry {name!r} is not an object: every metric is "
                "{'value': <number>, 'ci_low': null, 'ci_high': null}"
            )
            raise ExperimentError(msg).at(path=str(run_dir / "metrics.json"), metric=name)
        metrics[name] = metric_document(name, entry)
    missing = [name for name in HEADLINE_METRICS if name not in metrics]
    if missing:
        msg = (
            f"the run's metrics.json lacks the headline metric(s) {missing}: a futures document "
            "always reports the headline set"
        )
        raise ExperimentError(msg).at(path=str(run_dir / "metrics.json"), missing=missing)
    round_trips_value, round_trips_reason = sealed_round_trips(run_dir)
    round_trips_entry: dict[str, object] = {
        "value": round_trips_value,
        "ci_low": None,
        "ci_high": None,
        "assessment": "descriptive",
        "unit": "count",
    }
    if round_trips_reason is not None:
        round_trips_entry["reason"] = round_trips_reason
    metrics["round_trips"] = metric_document("round_trips", round_trips_entry)
    raw_evaluation = manifest.get("evaluation")
    evaluation: FuturesEvaluationDocument | None = None
    if raw_evaluation is not None:
        try:
            evaluation = FuturesEvaluationDocument.model_validate(raw_evaluation)
        except ValueError as exc:
            msg = (
                f"the manifest of {run_dir.name} records an evaluation block the document cannot "
                f"read ({exc}): re-run the authorized vault evaluation"
            )
            raise ExperimentError(msg).at(path=str(run_dir), key="evaluation") from exc
    document = FuturesRunDocument(
        schema_version=FUTURES_DOCUMENT_SCHEMA_VERSION,
        kind="futures_run",
        artifact_id=_text(manifest, "artifact_id", run_dir),
        experiment_id=_text(manifest, "experiment_id", run_dir),
        run_name=_text(manifest, "run_name", run_dir),
        trial_family=_text(manifest, "trial_family", run_dir),
        trial_count=trial_count,
        root=_text(manifest, "root", run_dir),
        window=FuturesWindowDocument(
            start=str(window.get("start", "")), end=str(window.get("end", ""))
        ),
        fidelity=_fidelity(manifest, run_dir),
        run_dir=Path(run_dir).resolve().as_posix(),
        datasets=_datasets(manifest, run_dir),
        approximations=_strings(manifest, "approximations", run_dir),
        strict_execution=strict_execution,
        verdict=evaluation.verdict if evaluation is not None else plain_run_verdict_document(),
        evaluation=evaluation,
        headline=list(HEADLINE_METRICS),
        metrics=metrics,
        statistics=_statistics(manifest, run_dir),
        files=_strings(manifest, "files", run_dir),
    )
    dumped: dict[str, object] = document.model_dump(mode="json")
    return dumped


def futures_document_json_schema() -> dict[str, object]:
    """JSON Schema (draft 2020-12) of the futures-run document, generated from the models above.

    ``verdict_level`` is typed null, ``verdict_reason.code`` and ``assessment`` are enums of their
    closed sets, and the metric intervals are typed null (every metric is descriptive), so a
    consumer that validates before reading cannot accept a document that claims an interval.
    """
    schema: dict[str, object] = FuturesRunDocument.model_json_schema()
    return schema


__all__ = [
    "DEFAULT_FIDELITY",
    "FUTURES_DOCUMENT_SCHEMA_VERSION",
    "HEADLINE_METRICS",
    "METRIC_ASSESSMENTS",
    "METRIC_UNITS",
    "METRIC_UNIT_NAMES",
    "NOT_ASSESSED_MESSAGE",
    "PLAIN_RUN_NOT_ASSESSED_MESSAGE",
    "VERDICT_REASON_CODES",
    "VERDICT_VOCABULARY",
    "FuturesEvaluationDocument",
    "FuturesRunDocument",
    "FuturesStatisticsDocument",
    "assigned_verdict_document",
    "futures_document",
    "futures_document_json_schema",
    "metric_document",
    "plain_run_verdict_document",
    "verdict_document",
]

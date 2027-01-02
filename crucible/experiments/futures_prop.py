"""Prop evaluation over one futures run: the attempt sequence, censoring and pass probability.

A prop evaluation answers one question about an existing candidate: *if this strategy were traded on
this futures run under one firm's ruleset, how often would an attempt starting on trade date ``d``
pass, and how little would that number know?* It simulates nothing new about the strategy — the
signal is causal and independent of the account, so ``import_prepared_run`` prepares the bars,
targets, rolls and raw per-contract bars ONCE (ADR-0095, ADR-0107 section 4) and every attempt
replays a slice of them through ``simulate_attempt``.

What this module enforces (ADR-0107 sections 4, 5, 6, 10, 11 and 12):

- **Start dates.** Every Globex trade date of the run's window with at least one on-schedule bar is
  a start. An attempt begins at the open of that trade date.
- **The horizon.** ``horizon_trading_days`` (``H``) is the analyst's horizon, in TRADING days, and
  it is required. It is converted to a calendar-day window per start with the CME session calendar
  (a start before a holiday spans more calendar days for the same H trade dates), and it is refused
  when it is shorter than any phase's own time limit (a ``max_calendar_days`` limit is converted per
  start, because a firm limit that could never fire inside the horizon makes the horizon a lie).
- **Outcome classes.** ``pass`` (every evaluation phase passed), ``fail`` (a hard rule was
  breached), ``timeout`` (the firm's own time limit ended a phase), ``horizon`` (H was reached
  unresolved) and ``censored`` (the data ended before ``d + H`` and before resolution). ``horizon``
  and ``censored`` are separate classes; neither is folded into a failure or a pass. The funded
  phase's outcome is DESCRIPTIVE: it is reported for the starts whose evaluation passed and never
  turns such a start into a non-pass (ADR-0107 section 4).
- **Pass probability.** ``p = passes / complete starts`` where a complete start is one whose
  horizon fits in the data (``d + H <= last date``); ``p_low = passes / all starts`` (censored
  counted as failures) and ``p_high = (passes + censored) / all starts`` (censored as passes) sit
  beside it. The interval is a SEEDED circular block bootstrap over the complete starts in date
  order with a block of ``max(H, ceil(sqrt(n)))`` trade dates — one block therefore always covers
  the starts whose attempts can overlap (``futures_stats.circular_block_bootstrap``, ADR-0103
  decision 5) — and with fewer than two blocks it is ``unavailable`` with its reason, never a
  narrower invention. ``effective_independent_attempts = n / H`` states how little independent
  information overlapping starts carry.
- **Status, never a verdict.** The number is named ``pass_probability`` only when nothing
  qualifies it: every rule modeled, the ruleset verified, the costs known, the calendar covered and
  the data inside the ruleset's effective period. Otherwise it is ``conditional_pass_probability``
  with ``definitive: false`` and every reason. ``practical_eligibility`` is judged for the
  EXECUTION MODE: a mechanical pass under a critical compliance blocker is never reported as a
  practically valid pass. There is no threshold and no verdict.
- **Not a submission.** A prop evaluation evaluates an existing candidate. It never records a
  trial, so it changes neither ``submission_count`` nor ``total_trials`` (ADR-0107 section 6); the
  manifest links it to the candidate id and the trial family instead.

The artifact is ``<artifacts>/PRP-<16hex>/``: ``attempts.parquet`` (one row per scenario and
start), ``summary.json`` (the statistics, the bootstrap record and the coverage), ``ruleset.yaml``
(the exact bytes used) and ``manifest.json`` with the seal. ``PRP-`` is a pure function of the
inputs — the run's id basis, the ruleset's content hash, H, the execution mode, the payout policy,
the cost assumption, whether scenarios were simulated and the two auxiliary datasets' content
hashes — so the same inputs reproduce byte-identical files and the same directory (ADR-0079,
ADR-0084). The bootstrap seed is ``bootstrap_seed(evaluation_id, statistic)``, which is why the id
is computed before the simulation starts.

Timing: a pure function of its arguments; nothing reads the wall clock except the artifact seal's
``created_at``. Money is USD ``Decimal`` throughout; times are UTC int64 nanoseconds; ``trade_date``
is a Globex day label. Market data past 2024-12-31 is refused by the vault guard, never by weakening
it (ADR-0105).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import multiprocessing
import os
import pickle
import shutil
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, cast

import numpy as np
import polars as pl
from pydantic import BaseModel, ConfigDict, Field

from crucible.core.errors import ConfigurationError, CrucibleError, DataQualityError
from crucible.core.types import DatasetId, TimestampNs
from crucible.data.cme_sessions import session_trade_dates, trade_date_of
from crucible.data.econ_events import (
    EVENT_TYPES,
    load_econ_events,
)
from crucible.data.econ_events import (
    Coverage as EconCalendarCoverage,
)
from crucible.data.econ_events import (
    coverage as econ_calendar_coverage,
)
from crucible.data.exchange_fees import ParticipantProfile
from crucible.data.store import ParquetDataStore
from crucible.data.vault import refuse_protected_window
from crucible.execution.futures_sim import CostSchedule, ExecutionPolicy
from crucible.experiments.artifact_id import read_seal, seal_artifact, write_manifest
from crucible.experiments.contracts import OUTPUT_SCHEMA_VERSION
from crucible.experiments.futures_config import (
    BAR_SECONDS,
    FuturesRunConfig,
    candidate_id,
    futures_config_hash,
)
from crucible.experiments.futures_run import (
    RUN_ID_HEX,
    RUN_ID_PREFIX,
    _Prepared,
    import_prepared_run,
    run_id_basis,
    write_result_parquet,
)
from crucible.experiments.futures_run import (
    SCHEMA_VERSION as RUN_SCHEMA_VERSION,
)
from crucible.experiments.futures_stats import (
    BOOTSTRAP_RNG,
    block_length,
    bootstrap_seed,
    circular_block_bootstrap,
    percentile_interval,
)
from crucible.prop.attempt import (
    AttemptResult,
    _AttemptInputs,
    _build_attempt_inputs,
    _fast_path_enabled,
    _set_fast_path,
    evaluations_passed,
    practical_eligibility,
    simulate_attempt,
)
from crucible.prop.costs import (
    UPPER_BOUND_COMPARABILITY_NOTE,
    UPPER_BOUND_COST_LABEL,
    UPPER_BOUND_REASON,
    ComponentFeeSource,
    CostAssumption,
    load_cost_assumption,
    store_component_fees,
)
from crucible.prop.coverage import (
    EvaluationStatus,
    attempt_coverage,
    evaluation_status,
    rule_coverage,
)
from crucible.prop.cuts import (
    CutObservation,
    PropCuts,
    check_partition,
    prop_cuts_sha256,
    regime_labels,
    roll_effective_dates,
    roll_label,
    session_label,
    tally_cuts,
    trend_labels,
)
from crucible.prop.engine import (
    EngineChoice,
    engine_choice,
    engine_choice_context,
    set_engine_announcements_enabled,
    set_engine_choice,
)
from crucible.prop.list import directory_identities, superseded_from_identities
from crucible.prop.news import Coverage, NewsEvent
from crucible.prop.null_reference import (
    SCHEMA_VERSION as NULL_REFERENCE_SCHEMA_VERSION,
)
from crucible.prop.null_reference import (
    NullReference,
    NullReferenceCell,
    NullReferenceKeys,
    NullReferenceRuleset,
    NullReferenceWindow,
    load_null_reference,
    null_bar_of,
)
from crucible.prop.promotions import resolve_promotions
from crucible.prop.ruleset import PropRuleset, load_ruleset
from crucible.prop.scenarios import (
    PRIMARY_SCENARIO_ID,
    RulesetScenario,
)
from crucible.prop.scenarios import (
    scenarios as scenario_list,
)
from crucible.prop.stress import (
    CellObservation,
    CellRunner,
    CellTally,
    StressCell,
    StressGrid,
    check_monotonicity,
    excluded_rule_ids,
    grid_cells,
    grid_sha256,
    tally,
)
from crucible.prop.verdict import PropCutObservation, PropVerdictInputs, prop_verdict
from crucible.validation.trial_registry import PROP_STRESS_MODE, DuckDBTrialRegistry

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from numpy.typing import NDArray

    from crucible.data.cme_sessions import SessionCalendar
    from crucible.data.futures_specs import FuturesContractSpec
    from crucible.experiments.futures_signals import DatasetRef
    from crucible.prop.rules_schema import ExecutionMode

EVALUATION_PREFIX: Final = "PRP-"
EVALUATION_ID_HEX: Final = 16
"""Hex digits of the SHA-256 kept in the directory name (64 bits, like a run id)."""

SCHEMA_VERSION: Final = 2
"""Version of this artifact layout: its file set, its attempt columns and its summary fields.

Version 2 (C7e, ADR-0114) adds the always-present ``summary["verdict"]`` block. It is additive -- no
existing key changed -- but adding a key to ``summary.json`` changes the bytes (and therefore the
seal), so the version moves with it and the golden fixture was re-pinned with its reason."""

EVALUATION_VERSION: Final = "prop-evaluation:2"
"""The semantics of a prop evaluation, in the evaluation id: a change to how an attempt is
classified or to how an interval is built is a new version, never a silent re-reading of an old
id."""

KIND: Final[Literal["prop_evaluation"]] = "prop_evaluation"

RESULT_FILES: Final = ("attempts.parquet", "summary.json", "ruleset.yaml")
"""The result files of a prop evaluation (the seal's digest covers these; ADR-0084)."""

OUTCOMES: Final = ("pass", "fail", "timeout", "horizon", "censored")
"""The five classes of ADR-0107 section 4, in report order."""

EXECUTION_MODES: Final = ("automated", "manual")
PAYOUT_POLICIES: Final = ("max_eligible", "none")
SCENARIO_MODES: Final = ("primary", "all")

PASS_PROBABILITY: Final = "pass_probability"
CONDITIONAL_PASS_PROBABILITY: Final = "conditional_pass_probability"
"""The two names of the same number: the second is used whenever anything qualifies it, so a
conditional number can never be read as a definitive one (ADR-0107 section 5)."""

BLOCK_LENGTH_POLICY: Final = "max(horizon_trading_days, ceil(sqrt(n)))"
"""ADR-0107 section 5: a block is at least H trade dates long, so it always covers the starts whose
attempts can overlap, and grows to ``ceil(sqrt(n))`` when the sequence is longer than that."""

STATISTICS: Final = ("pass_probability", "mean_net_cash_usd")
"""The two bootstrapped statistics: the pass rate and the mean net cash per attempt."""

CashStatus = Literal["exact", "conditional", "lower_bound", "upper_bound", "unavailable"]
EligibilityStatus = Literal["eligible", "eligible_conditional", "blocked_by_compliance", "unknown"]
"""``unknown`` is never produced by the ruleset: it is reserved for a caller that cannot judge."""

_CASH_VALUES: dict[str, CashStatus] = {
    "exact": "exact",
    "conditional": "conditional",
    "lower_bound": "lower_bound",
    "upper_bound": "upper_bound",
    "unavailable": "unavailable",
}
_CASH_RANK: dict[str, int] = {
    "exact": 0,
    "conditional": 1,
    # both are bounds on the same number: a run that used an upper-bound cost file has every
    # attempt ``lower_bound``, so the two never compete inside one scenario
    "lower_bound": 2,
    "upper_bound": 2,
    "unavailable": 3,
}

_ELIGIBILITY_VALUES: dict[str, EligibilityStatus] = {
    "eligible": "eligible",
    "eligible_conditional": "eligible_conditional",
    "blocked_by_compliance": "blocked_by_compliance",
    "unknown": "unknown",
}
"""The only eligibility labels a summary may carry, so a new one cannot slip in unreported."""

_ESTIMATE_RANK: dict[str, int] = {
    "complete": 0,
    "conditional": 1,
    "partial": 2,
    "unavailable": 3,
}
"""How bad an attempt's ``estimate_status`` is, for the worst-of-the-starts label."""

_NS_PER_DAY = 86_400 * 1_000_000_000
"""Nanoseconds in one calendar day (the day label an attempt window is measured in)."""

PROP_ATTEMPTS_SCHEMA: dict[str, pl.DataType] = {
    "scenario_id": pl.String(),  # primary, or <conflict_id>#<index> for a sensitivity scenario
    "scenario_label": pl.String(),  # official_primary | alternative_sensitivity
    "start_trade_date": pl.Date(),  # Globex trade date the attempt started at (a day label)
    "outcome": pl.String(),  # pass | fail | timeout | horizon | censored (ADR-0107 section 4)
    "complete": pl.Boolean(),  # true when d + H fits in the data (the start is never censored)
    "horizon_end_trade_date": pl.Date(),  # nullable: the H-th trade date of the horizon
    "horizon_trading_days": pl.Int64(),  # H, the analyst's horizon in TRADING days
    "phase_outcomes": pl.String(),  # "<phase_id>:<outcome>" per phase, joined by ';'
    "breached_rule": pl.String(),  # nullable: the rule id of the first hard breach
    "breach_time_ns": pl.Int64(),  # nullable: UTC ns of that breach
    "days_to_pass_trading": pl.Int64(),  # nullable: trading days from the start to the pass
    "days_to_pass_calendar": pl.Int64(),  # nullable: calendar days from the start to the pass
    "min_buffer_usd": pl.Decimal(38, 6),  # nullable: USD, the smallest basis-minus-threshold
    "payouts_usd": pl.Decimal(38, 6),  # USD; the trader's net payouts over the attempt
    "payout_bound": pl.String(),  # exact | upper_bound | exact+upper_bound | '' (none paid)
    "fees_evaluation_usd": pl.Decimal(38, 6),  # USD; evaluation-kind fees (not per_month)
    "fees_activation_usd": pl.Decimal(38, 6),  # USD; activation-kind fees at_start or at_pass
    "fees_monthly_usd": pl.Decimal(38, 6),  # USD; every per_month fee per started calendar month
    "fees_reset_usd": pl.Decimal(38, 6),  # USD; reset-kind fees times resets bought (on_reset)
    "fees_usd": pl.Decimal(38, 6),  # USD; every fee of the attempt, the four buckets above
    "net_cash_usd": pl.Decimal(38, 6),  # USD; payouts_usd - fees_usd (see cash_estimate_status)
    "cash_estimate_status": pl.String(),  # exact | conditional | lower_bound | upper_bound | …
    "cost_bound": pl.String(),  # 'upper' when the cost assumption's amounts are ceilings, else ''
    "commission_usd": pl.Decimal(38, 6),  # nullable: USD per side the firm's commission charges
    "commission_status": pl.String(),  # known | unknown | assumption (never read as zero)
    "exchange_usd": pl.Decimal(38, 6),  # nullable: USD per side added for the exchange fee
    "exchange_status": pl.String(),  # included|excluded_priced|excluded_unpriced|unknown|assumption
    "clearing_usd": pl.Decimal(38, 6),  # nullable: USD per side added for the clearing fee
    "clearing_status": pl.String(),  # included|excluded_priced|excluded_unpriced|unknown|assumption
    "nfa_usd": pl.Decimal(38, 6),  # nullable: USD per side added for the NFA assessment
    "nfa_status": pl.String(),  # included|excluded_priced|excluded_unpriced|unknown|assumption
    "other_usd": pl.Decimal(38, 6),  # nullable: USD per side added for any other per-side charge
    "other_status": pl.String(),  # included|excluded_priced|excluded_unpriced|unknown|assumption
    "cost_status": pl.String(),  # complete | conditional | unavailable (see cost_gaps)
    "cost_gaps": pl.String(),  # components no source could price, joined by ';' ('' when none)
    "cost_assumption_sha256": pl.String(),  # nullable: SHA-256 of the cost-assumption file used
    "participant_profile_sha256": pl.String(),  # nullable: canonical sha256 of the run's profile
    "coverage_gap_count": pl.Int64(),  # news and session-calendar coverage gaps of the attempt
    "coverage_gaps": pl.String(),  # the gaps themselves, joined by ';' ('' when none)
    "estimate_status": pl.String(),  # complete | conditional | partial | unavailable
    "estimate_reasons": pl.String(),  # why the estimate is not complete, joined by ';'
    "practical_eligibility": pl.String(),  # eligible | eligible_conditional | blocked | unknown
    "practical_eligibility_conditions": pl.String(),  # what the trader must meet, ";"-joined
    "unverified_ruleset": pl.Boolean(),  # true when the ruleset has no matching verification
    "counterfactual_application": pl.Boolean(),  # data starts before the ruleset's effective_from
    "promotions_applied": pl.String(),  # promotions used, "<id>:<rule>:<field>=<v>", ";"-joined
}
"""``attempts.parquet``: one row per (scenario, start), sorted by scenario then start date."""

_SOURCE_NOTE = (
    "Every number in summary.json is a property of the simulated attempt sequence, not an "
    "assessment of the strategy: there is no threshold and no verdict (C7e). Market data is "
    "strictly before 2025-01-01, so a current ruleset applied to it is a counterfactual "
    "application, and a ruleset stays unverified until the owner confirms it (ADR-0107)."
)
"""Recorded verbatim in the summary and the manifest."""


PROP_STRESS_SCHEMA: dict[str, pl.DataType] = {
    "scenario_id": pl.String(),  # the scenario the row was replayed under
    "cell_id": pl.String(),  # the grid cell ('baseline', 'cost=1.25', 'worst_corner:…', …)
    "axis": pl.String(),  # baseline|cost|slippage|delay|fixed_fee|worst_corner|parameter
    "cost_multiplier": pl.Decimal(38, 6),  # multiplier on the per-side cost actually charged
    "slippage_ticks": pl.Int64(),  # adverse ticks per side added to every market fill
    "execution_delay_bars": pl.Int64(),  # extra bars a decided target waits before it may fill
    "fixed_fee_multiplier": pl.Decimal(38, 6),  # multiplier on the attempt's fixed fees
    "parameter": pl.String(),  # nullable: the numeric strategy parameter a parameter cell moves
    "parameter_delta": pl.Decimal(38, 6),  # nullable: the relative move (-0.10, +0.10)
    "parameter_value": pl.Float64(),  # nullable: the value the variant config bound
    "start_trade_date": pl.Date(),  # Globex trade date the attempt started at
    "complete": pl.Boolean(),  # true when d + H fits in the data
    "outcome": pl.String(),  # pass | fail | timeout | horizon | censored (ADR-0107 section 4)
    "breached_rule": pl.String(),  # nullable: the rule id of the first hard breach
    "net_cash_usd": pl.Decimal(38, 6),  # USD; payouts minus fees under the cell's assumptions
    "slippage_clipped_fills": pl.Int64(),  # market fills the cell's slippage clipped to the bar
}
"""``prop_stress.parquet``: one row per (scenario, cell, start), present only with a grid.

It is written only when a stress grid is given, so a run without ``--stress`` keeps exactly its
two result files and its digest (ADR-0110): the file is additive, never a renamed default.
"""

STRESS_RESULT_FILE: Final = "prop_stress.parquet"
"""The stress result file, written only when a grid is given."""

STRESS_RESULT_FILES: Final = (*RESULT_FILES, STRESS_RESULT_FILE)
"""Every result file of a stress evaluation: the baseline's three plus the stress parquet."""

_STRESS_SOURCE_NOTE = (
    "Every stress number is a property of the simulated attempt sequence under one worse "
    "assumption, not an assessment of the strategy: there is no threshold and no verdict. A "
    "parameter cell is a different candidate and counts as a trial; a cost cell is not a new "
    "candidate and records no trial. A cell inherits the baseline's labels, because multiplying "
    "a ceiling is still a ceiling."
)
"""Recorded verbatim in the stress block of ``summary.json``."""


PROP_ATTEMPTS_TERMINAL_SCHEMA: dict[str, pl.DataType] = {
    **PROP_ATTEMPTS_SCHEMA,
    "terminal_trade_date": pl.Date(),  # nullable: the terminal event's date; None for censored
}
"""``attempts.parquet`` when ``--cuts`` is given: the baseline columns plus ``terminal_trade_date``.

The column is written ONLY with ``--cuts`` (ADR-0113): a run without the option keeps exactly the
``PROP_ATTEMPTS_SCHEMA`` columns, so the PR #42 golden stays byte-identical.
"""

PROP_CUTS_SCHEMA: dict[str, pl.DataType] = {
    "dimension": pl.String(),  # calendar_year | calendar_quarter | regime | trend | roll_spans/…
    "label": pl.String(),  # the cut's value of the dimension (2024, low, up, spans_roll, 0-5)
    "starts": pl.Int64(),  # attempts whose start carries the label
    "complete_starts": pl.Int64(),  # of those, the ones whose H trade dates fit in the data
    "passes": pl.Int64(),  # pass count of the cut (ADR-0107 section 4)
    "fails": pl.Int64(),  # fail count of the cut
    "timeouts": pl.Int64(),  # timeout count of the cut
    "horizons": pl.Int64(),  # horizon count of the cut
    "censored": pl.Int64(),  # censored count of the cut
    "pass_probability": pl.Float64(),  # nullable: passes/complete_starts; null when insufficient
    "interval_status": pl.String(),  # available | unavailable | insufficient
    "interval_low": pl.Float64(),  # nullable: the pass-probability percentile interval's low end
    "interval_high": pl.Float64(),  # nullable: the pass-probability percentile interval's high end
    "dominant_failure_rule": pl.String(),  # nullable: most frequent breached rule of the fails
    "median_days_to_terminal": pl.Float64(),  # nullable: median trading days to the terminal event
    "mean_net_cash_usd": pl.String(),  # nullable: exact USD mean of net cash over complete starts
    "cash_status": pl.String(),  # nullable: the inherited cash label (exact|conditional|…)
}
"""``prop_cuts.parquet``: one row per cut over the probability dimensions, written only with cuts.

The session dimension has no pass probability and is reported in ``summary.json["cuts"]`` instead.
The artifact is additive (ADR-0113): without ``--cuts`` the file does not exist.
"""

CUTS_RESULT_FILE: Final = "prop_cuts.parquet"
"""The cuts result file, written only when a cuts definition is given."""

_CUTS_SOURCE_NOTE = (
    "The cuts are descriptive and are multiple comparisons: overlapping attempts make neighbouring "
    "cuts dependent, and no multiple-test correction is applied. There is no threshold and no "
    "verdict (C7e). Every label is causal: at a start date it depends only on data available at or "
    "before that start."
)
"""Recorded verbatim in the cuts block of ``summary.json``."""


# ---------------------------------------------------------------------------------------------
# a. the summary document


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PropInterval(_Strict):
    """A percentile interval, or the reason it is not a number."""

    status: Literal["available", "unavailable"]
    low: float | None
    high: float | None
    reason: str | None


class PropBounds(_Strict):
    """The censoring bounds over ALL starts (ADR-0107 section 5)."""

    low: float | None
    high: float | None


class PropBootstrapRecord(_Strict):
    """Exactly how one interval was made, so it can be reproduced."""

    rng: str
    seed: int
    block_length_policy: str
    block_length: int
    resamples: int
    confidence: float
    observations: int


class PropProbability(_Strict):
    """The pass probability under its honest name, with its interval, bounds and reasons."""

    field: Literal["pass_probability", "conditional_pass_probability"]
    value: float | None
    interval: PropInterval
    bounds: PropBounds
    passes: int
    passes_complete: int
    complete_starts: int
    all_starts: int
    censored: int
    effective_independent_attempts: float | None
    evaluation_status: str
    definitive: bool
    reasons: list[str]


class PropCash(_Strict):
    """The mean net cash per attempt: payouts minus fees, and what the number is worth.

    ``lower_bound`` is the label under an upper-bound cost-assumption file: the cost is a ceiling,
    so every net-cash number can only be higher once real costs arrive.
    """

    status: Literal["exact", "conditional", "lower_bound", "upper_bound", "unavailable"]
    mean_net_cash_usd: str | None
    interval: PropInterval
    reasons: list[str]


class PropFunded(_Strict):
    """Descriptive funded-phase outcomes of the starts whose evaluation passed (no probability)."""

    passing_starts: int
    no_funded_phase: int
    survived: int
    breached: int
    unresolved: int
    payouts_made: int
    payout_total_usd: str
    payout_gross_usd: str
    fees_usd: str
    mean_net_cash_usd: str | None


class PropPracticalEligibility(_Strict):
    """Practical eligibility for the exact execution mode, and the passes it allows.

    ``eligible_conditional`` means no critical blocker applies but at least one compliance
    obligation the SIMULATION cannot prove does: ``conditions`` lists every one of them. A
    mechanical pass under a condition is counted in ``conditionally_valid_passes`` and NEVER in
    ``practically_valid_passes`` (ADR-0107 section 11, amended 2026-11-23).
    """

    execution_mode: str
    status: Literal["eligible", "eligible_conditional", "blocked_by_compliance", "unknown"]
    conditions: list[str]
    mechanical_passes: int
    practically_valid_passes: int
    conditionally_valid_passes: int
    reason: str | None


class PropUnmodeledRule(_Strict):
    """One declared unmodeled firm rule, its materiality and the fact that would change it."""

    rule: str
    materiality: str
    becomes_immaterial_if: str | None


class PropScenarioSummary(_Strict):
    """One scenario: its counts, its probability, its cash, its funded phase and its labels."""

    scenario_id: str
    ruleset_scenario_label: Literal["official", "sensitivity"]
    scenario_label: Literal["official_primary", "alternative_sensitivity"]
    conflict_id: str | None
    rationale: str
    starts: int
    complete_starts: int
    counts: dict[str, int]
    probability: PropProbability
    cash: PropCash
    funded: PropFunded
    bootstrap: dict[str, PropBootstrapRecord]
    coverage_gap_starts: int
    estimate_status: str
    estimate_reasons: list[str]
    practical_eligibility: PropPracticalEligibility
    unmodeled_rules: list[PropUnmodeledRule]
    cost_components: list[PropCostComponents]
    cost_bound: Literal["upper"] | None = None
    """``upper`` when the run's cost assumption is an upper bound (``docs/GLOSSARY.md``)."""
    comparability_note: str | None = None
    """The cross-firm caveat an upper-bound run carries, verbatim; ``None`` otherwise."""
    warnings: list[str]


class PropCostAssumption(_Strict):
    """The cost-assumption file a run used: its identity, and what it priced (ADR-0107 s10)."""

    name: str
    kind: Literal["point_estimate", "upper_bound"]
    """What the file's amounts claim: a best single figure, or a ceiling over the gaps."""
    sha256: str
    provided_by: str
    status: str
    description: str
    evidence: str
    source_path: str
    roots: list[str]
    unused_roots: list[str]
    priced_components: list[str]
    remaining_gaps: list[str]


class PropCostComponents(_Strict):
    """The per-component cost status of one root: declared, and how the attempts priced it."""

    root: str
    participant_profile_sha256: str | None
    components: dict[str, str]
    cost_status: str
    gaps: list[str]


class PropNewsCoverage(_Strict):
    """What the economic calendar covered for the event types the rules name (ADR-0107 s12)."""

    dataset: str
    content_hash: str | None
    event_types: list[str]
    events_in_window: int
    unknown_time_events: list[str]
    covered_intervals: list[list[int]]
    gaps: list[dict[str, object]]


class PropRulesetReference(_Strict):
    """The ruleset the evaluation used, and the status the owner gave it."""

    ruleset_id: str
    version: int
    ruleset_sha256: str
    verification_status: str
    unverified: bool
    as_of: str
    effective_from: str
    effective_to: str | None
    file: str


class PropFlag(_Strict):
    """One reported caveat of a verdict: a stable code and the sentence a person reads."""

    code: str
    text: str


class PropVerdictInterval(_Strict):
    """The interval the verdict compared, at the Bonferroni-adjusted confidence.

    ``raw_low``/``raw_high`` are the interval the summary already reports at the evaluation's
    confidence, kept beside the adjusted one so a reader sees the widening. ``status`` is
    ``unavailable`` when there was no bootstrap distribution to take a percentile of.
    """

    status: Literal["available", "unavailable"]
    confidence: float
    low: float | None
    high: float | None
    raw_low: float | None
    raw_high: float | None
    reason: str | None


class PropVerdictCompared(_Strict):
    """Every number the verdict compared, so the level can be recomputed by hand."""

    probability: float | None
    effective_trials: int
    trials_source: Literal["one", "c6_effective", "registry_total"]
    effective_independent_attempts: float | None
    window_years: float
    worst_corner_pass_probability: float | None
    stress_to_pass: int
    stress_to_fail: int
    uneven_calendar_years: list[str]
    uneven_regimes: list[str]


class PropVerdictDocument(_Strict):
    """``summary.json["verdict"]``: the conservative reading of one prop evaluation (C7e)."""

    level: Literal["some_evidence", "not_conclusive", "no_edge_detected"]
    text: str
    blockers: list[str]
    flags: list[PropFlag]
    interval: PropVerdictInterval
    null_bar: float | None
    null_reference: NullReference | None
    compared: PropVerdictCompared


class PropEvaluationSummary(_Strict):
    """``summary.json``: the statistics, the bootstrap record and the coverage of one evaluation."""

    schema_version: Literal[2]
    kind: Literal["prop_evaluation"]
    evaluation_id: str
    run_id: str
    candidate_id: str
    trial_family: str
    root: str
    window: dict[str, str]
    horizon_trading_days: int
    execution_mode: str
    payout_policy: str
    cost_assumption: PropCostAssumption | None
    cost_components: list[PropCostComponents]
    cost_bound: Literal["upper"] | None
    """``upper`` when the run's cost-assumption file states ceilings, else ``None``."""
    comparability_note: str | None
    """The cross-firm caveat an upper-bound run carries, verbatim; ``None`` otherwise."""
    promotions_applied: list[str]
    promotions_not_applied: list[str]
    participant_profile: dict[str, str] | None
    participant_profile_sha256: str | None
    scenarios_requested: Literal["primary", "all"]
    start_dates: dict[str, object]
    ruleset: PropRulesetReference
    news: PropNewsCoverage
    exchange_fees: dict[str, str] | None
    scenarios: list[PropScenarioSummary]
    verdict: PropVerdictDocument
    not_a_submission: bool
    source_note: str


def prop_evaluation_json_schema() -> dict[str, object]:
    """The JSON Schema of ``summary.json`` (``crucible schema --kind prop-evaluation``)."""
    return PropEvaluationSummary.model_json_schema()


# ---------------------------------------------------------------------------------------------
# a2. the stress report (C7c, ADR-0110)


class PropStressNeighbourhood(_Strict):
    """The parameter-neighbourhood block of the grid, as the artifact records it."""

    enabled: bool
    deltas: list[str]


class PropStressGrid(_Strict):
    """The exact stress grid a run used (its axes, verbatim as decimal strings)."""

    kind: Literal["prop_stress_grid"]
    schema_version: Literal[1]
    name: str
    cost_multipliers: list[str]
    slippage_ticks: list[int]
    execution_delay_bars: list[int]
    fixed_fee_multipliers: list[str]
    parameter_neighbourhood: PropStressNeighbourhood
    joint_worst_corner: bool


class PropStressFlips(_Strict):
    """Attempts whose EVALUATION CLASS changed between the baseline and a cell.

    ``to_fail`` counts attempts that passed at the baseline and fail under the stress (the flips
    that make a pass probability an artefact of the configuration); ``to_pass`` counts the reverse,
    which a monotone cost increase cannot produce (invariant I15). Neither is a probability and
    neither is a verdict.
    """

    to_fail: int
    to_pass: int


class PropStressCell(_Strict):
    """One cell of the grid: its assumptions, counts, probability, cash, flips and labels.

    ``probability``/``cash`` reuse the baseline evaluation's document shapes. A cell's probability
    is never definitive (it is a replay of the baseline under a worse assumption) and its cash
    label is the baseline's: an upper-bound cost file stays ``lower_bound`` when multiplied.
    """

    cell_id: str
    axis: str
    cost_multiplier: str
    slippage_ticks: int
    execution_delay_bars: int
    fixed_fee_multiplier: str
    parameter: str | None
    parameter_delta: str | None
    parameter_value: float | None
    is_baseline: bool
    starts: int
    complete_starts: int
    counts: dict[str, int]
    probability: PropProbability
    bootstrap: dict[str, PropBootstrapRecord]
    """The seeded bootstrap records of this cell: the SAME seed and block length as the baseline's,
    which is what makes two cells comparable (common random numbers, ADR-0110)."""
    pass_probability_change: float | None
    mean_net_cash_usd: str | None
    mean_net_cash_change_usd: str | None
    cash: PropCash
    dominant_failure_rule: str | None
    flips: PropStressFlips
    slippage_clipped_fills: int
    cost_bound: Literal["upper"] | None
    comparability_note: str | None
    estimate_status: str


class PropStressWorstCorner(_Strict):
    """The joint worst corner's pass probability and its change from the baseline (descriptive)."""

    cell_id: str | None
    pass_probability: float | None
    pass_probability_change: float | None


class PropStressMonotonicity(_Strict):
    """Whether invariant I15 was checked, and the rules it did not speak for.

    ``excluded_rules`` is non-empty when the ruleset declares a share-shaped or cap-shaped rule (a
    consistency share, a payout cap, a scaling plan, an activity requirement): those can make a
    cost increase turn a fail into a pass on purpose, so the identity is not checked and the
    artifact says exactly which rules kept it silent.
    """

    checked: bool
    pairs_checked: int
    excluded_rules: list[str]
    reason: str | None


class PropStressScenario(_Strict):
    """Every cell of one scenario, the per-axis changes, the worst corner and the monotonicity."""

    scenario_id: str
    baseline_cell_id: str
    cells: list[PropStressCell]
    axes: dict[str, dict[str, float | None]]
    worst_corner: PropStressWorstCorner
    monotonicity: PropStressMonotonicity


class PropStressParameters(_Strict):
    """The parameter neighbourhood as it ran: off, empty, or the trials it recorded."""

    enabled: bool
    cells: int
    trials_recorded: int
    trial_family: str
    reason: str | None


class PropStress(_Strict):
    """``summary.json["stress"]``: the grid, its cells and the derived descriptives (C7c)."""

    schema_version: Literal[1]
    kind: Literal["prop_stress"]
    grid: PropStressGrid
    grid_sha256: str
    common_random_numbers: str
    scenarios: list[PropStressScenario]
    parameter_neighbourhood: PropStressParameters
    flips: PropStressFlips
    source_note: str


def prop_stress_json_schema() -> dict[str, object]:
    """The JSON Schema of the stress block (``crucible schema --kind prop-stress``)."""
    return PropStress.model_json_schema()


class PropCutInterval(_Strict):
    """One cut's pass-probability interval, or the reason it is not a number.

    ``status`` is ``available`` (a percentile interval), ``unavailable`` (fewer than two blocks, so
    no dispersion) or ``insufficient`` (fewer than ``min_attempts`` complete starts, so no number).
    """

    status: Literal["available", "unavailable", "insufficient"]
    low: float | None
    high: float | None
    reason: str | None


class PropCut(_Strict):
    """One cut: the same fields as the pooled result, restricted to the cut's attempts."""

    dimension: str
    label: str
    starts: int
    complete_starts: int
    counts: dict[str, int]
    conditional_pass_probability: float | None
    interval: PropCutInterval
    dominant_failure_rule: str | None
    median_days_to_terminal: float | None
    mean_net_cash_usd: str | None
    cash_status: str | None


class PropCutDimension(_Strict):
    """Every cut of one dimension, in report order."""

    dimension: str
    cuts: list[PropCut]


class PropSessionRuleFail(_Strict):
    """One (rule, session) cell of the session-of-fails breakdown."""

    session: str
    rule: str
    fails: int


class PropSessionFails(_Strict):
    """The session cut of fails: where the failures happened, and by which rule (descriptive)."""

    rth: int
    eth: int
    non_fails: int
    total_fails: int
    by_rule: list[PropSessionRuleFail]


class PropCutsInherited(_Strict):
    """The baseline's labels, which every cut inherits (ADR-0113)."""

    evaluation_status: str
    estimate_status: str
    cash_status: str
    cost_bound: str | None
    unverified_ruleset: bool
    counterfactual_starts: int
    practical_eligibility: str
    reasons: list[str]


class PropCutsReport(_Strict):
    """``summary.json["cuts"]``: the per-cut table, the session of fails and inherited labels.

    ``session_fails`` is absent from the artifact when the cuts file sets ``session.enabled:
    false``; the model keeps it optional so the enabled output is unchanged.
    """

    schema_version: Literal[1]
    cuts_sha256: str
    min_attempts: int
    regime_warmup: int
    inherited: PropCutsInherited
    dimensions: list[PropCutDimension]
    session_fails: PropSessionFails | None = None
    source_note: str
    disabled_dimensions: list[str] = Field(default_factory=list)


def prop_cuts_json_schema() -> dict[str, object]:
    """The JSON Schema of the cuts block (``crucible schema --kind prop-cuts``)."""
    return PropCutsReport.model_json_schema()


# ---------------------------------------------------------------------------------------------
# b. horizon, start dates and the outcome classes


@dataclass(frozen=True, slots=True)
class _EvaluationPlan:
    """The calendar arithmetic a run's window implies, before anything is simulated.

    ``start_dates`` are the trade dates an attempt may start on; ``horizon_end`` maps each to the
    trade date its H-th trading day falls on (``None`` when the calendar has fewer than H trade
    dates left). ``calendar_days`` is the window length ``simulate_attempt`` needs for that start: H
    trade dates measured on the CALENDAR, not on the data, because the data may end inside the
    horizon and the attempt must then be censored, not silently shortened.
    """

    trade_dates: tuple[dt.date, ...]
    start_dates: tuple[dt.date, ...]
    horizon_end: Mapping[dt.date, dt.date | None]
    calendar_days: Mapping[dt.date, int]

    def is_complete(self, start: dt.date) -> bool:
        """Whether the start's H trade dates fit in the data (``d + H <= last date``)."""
        end = self.horizon_end[start]
        return end is not None and end <= self.trade_dates[-1]


def _start_dates(prepared: _Prepared) -> tuple[dt.date, ...]:
    """Every trade date of the window whose first scheduled bar is tradable (ADR-0107 section 4).

    A date without an on-schedule bar cannot be a start: an attempt begins at the OPEN of its trade
    date, and a date the series reaches only off schedule (outside every scheduled Globex segment)
    has no open for the account to trade from.
    """
    dates = prepared.bars.trade_dates.cast(pl.Date).to_list()
    flags = prepared.bars.on_schedule.to_list()
    selected: list[dt.date] = []
    for day, on_schedule in zip(dates, flags, strict=True):
        if on_schedule and isinstance(day, dt.date) and day not in selected:
            selected.append(day)
    if not selected:
        msg = (
            "no bar of the prepared window is on the CME schedule, so no trade date can start an "
            "attempt: check the session calendar and the execution dataset's timestamps"
        )
        raise DataQualityError(msg)
    return tuple(selected)


def _evaluation_plan(
    prepared: _Prepared, calendar: SessionCalendar, horizon_trading_days: int
) -> _EvaluationPlan:
    """The start dates of the window and, for each, the horizon end and the calendar-day window."""
    dates = prepared.bars.trade_dates.cast(pl.Date).to_list()
    trade_dates = tuple(dict.fromkeys(day for day in dates if isinstance(day, dt.date)))
    if not trade_dates:
        msg = "the prepared window holds no trade date: nothing can start an attempt"
        raise DataQualityError(msg)
    horizon_end: dict[dt.date, dt.date | None] = {}
    calendar_days: dict[dt.date, int] = {}
    for start in _start_dates(prepared):
        end = _nth_trade_date(calendar, start, horizon_trading_days)
        horizon_end[start] = end
        calendar_days[start] = (trade_dates[-1] - start).days if end is None else (end - start).days
    return _EvaluationPlan(
        trade_dates=trade_dates,
        start_dates=tuple(sorted(horizon_end)),
        horizon_end=horizon_end,
        calendar_days=calendar_days,
    )


def _nth_trade_date(
    calendar: SessionCalendar, start: dt.date, horizon_trading_days: int
) -> dt.date | None:
    """The ``horizon_trading_days``-th Globex trade date counting ``start`` as the first, or None.

    Read from the SESSION CALENDAR (never from the data): the horizon is the analyst's H trade
    dates, and whether the data covers them decides whether a start is complete, not how long the
    attempt is allowed to run.
    """
    if horizon_trading_days < 1:
        msg = f"horizon_trading_days must be >= 1, got {horizon_trading_days}"
        raise ConfigurationError(msg)
    # four calendar days per trade date is generous for a five-session week, plus the closures a
    # holiday week adds; ask the calendar for that range and count its trade dates
    limit = min(calendar.last, start + dt.timedelta(days=4 * horizon_trading_days + 14))
    sessions = calendar.sessions(start, limit)
    if len(sessions) < horizon_trading_days:
        return None
    return sessions[horizon_trading_days - 1].trade_date


def classify_attempt(attempt: AttemptResult, *, complete: bool) -> str:
    """One attempt's class, from its phases (ADR-0107 section 4).

    ``pass`` requires EVERY evaluation phase to have passed — the funded phase's own outcome is
    descriptive and never turns a passed evaluation into something else. A hard breach in an
    evaluation phase is ``fail``; the firm's own time limit is ``timeout``; an attempt the horizon
    (or the data) ended unresolved is ``horizon`` when its H trade dates fit in the data and
    ``censored`` when they do not.
    """
    phases = [phase for phase in attempt.phase_outcomes if phase.kind == "evaluation"]
    if not phases:
        phases = list(attempt.phase_outcomes)
    if any(phase.outcome == "fail" for phase in phases):
        return "fail"
    if evaluations_passed(attempt.phase_outcomes):
        return "pass"
    if any(phase.outcome == "timeout" for phase in phases):
        return "timeout"
    return "horizon" if complete else "censored"


# ---------------------------------------------------------------------------------------------
# c. statistics and the bootstrap


def prop_block_length(n: int, horizon_trading_days: int) -> int:
    """``max(H, ceil(sqrt(n)))``: a block always spans the starts whose attempts can overlap."""
    if n < 1:
        msg = f"a bootstrap block length needs at least one observation; got n={n}"
        raise ConfigurationError(msg)
    return max(horizon_trading_days, block_length(n))


def _mean(values: NDArray[np.float64]) -> float:
    return float(np.mean(values))


def _interval_document(
    values: NDArray[np.float64],
    *,
    evaluation_id: str,
    statistic_name: str,
    horizon_trading_days: int,
    resamples: int,
    confidence: float,
    what: str,
) -> tuple[PropInterval, PropBootstrapRecord | None, NDArray[np.float64] | None]:
    """The seeded circular block bootstrap interval of one statistic, how it was made and the
    resamples themselves.

    Fewer than two blocks (``n < 2 * block``) makes the interval ``unavailable`` with its reason:
    one block resampled twice is the same block, so there is no dispersion to report. The samples
    are returned so the verdict (ADR-0114) can take a percentile at a Bonferroni-adjusted
    confidence of the SAME resample, never a second bootstrap.
    """
    n = len(values)
    if n == 0:
        return (
            PropInterval(
                status="unavailable",
                low=None,
                high=None,
                reason=f"there is no complete start to resample the {what} from",
            ),
            None,
            None,
        )
    block = prop_block_length(n, horizon_trading_days)
    record = PropBootstrapRecord(
        rng=BOOTSTRAP_RNG,
        seed=bootstrap_seed(evaluation_id, statistic_name),
        block_length_policy=BLOCK_LENGTH_POLICY,
        block_length=block,
        resamples=resamples,
        confidence=confidence,
        observations=n,
    )
    if n < 2 * block:
        return (
            PropInterval(
                status="unavailable",
                low=None,
                high=None,
                reason=(
                    f"{n} complete start(s) is fewer than two blocks of {block} trade dates "
                    f"(H = {horizon_trading_days}), so the {what} has no dispersion to report"
                ),
            ),
            record,
            None,
        )
    samples = circular_block_bootstrap(
        values,
        _mean,
        rng=np.random.Generator(np.random.PCG64(record.seed)),
        resamples=resamples,
        length=block,
    )
    low, high = percentile_interval(samples, confidence)
    return PropInterval(status="available", low=low, high=high, reason=None), record, samples


def _ratio(numerator: int, denominator: int) -> float | None:
    return None if denominator == 0 else numerator / denominator


def _mean_money(values: Sequence[Decimal]) -> Decimal | None:
    """The exact mean of a list of USD ``Decimal`` amounts, at the micro-dollar, or ``None``."""
    if not values:
        return None
    total = sum(values, Decimal(0))
    return (total / len(values)).quantize(Decimal("0.000001"))


# ---------------------------------------------------------------------------------------------
# d. the news calendar and the coverage it implies


def calendar_event_types(rulesets: Iterable[PropRuleset]) -> tuple[str, ...]:
    """The event types the rules' news restrictions name, sorted and de-duplicated."""
    names: set[str] = set()
    for ruleset in rulesets:
        for rule in ruleset.news_rules():
            names.update(rule.event_types)
    return tuple(sorted(names))


def covered_intervals(
    coverage: EconCalendarCoverage, event_types: Sequence[str]
) -> tuple[tuple[int, int], ...]:
    """The instants at which EVERY named event type is covered, as half-open intervals.

    A type's coverage runs from its first event to its last, minus the periods the dataset declares
    as gaps; the intervals reported here are their intersection, because a news rule is only
    modeled when the calendar would have carried an event of every type the rule names. An empty
    result means the period is not covered at all, which is ``not_modeled`` and reported.
    """
    per_type: list[list[tuple[int, int]]] = []
    for event_type in event_types:
        spans = [span for span in coverage.spans if span.event_type == event_type]
        if not spans:
            return ()
        intervals = [
            (min(span.first_event for span in spans), max(span.last_event for span in spans))
        ]
        for gap in coverage.gaps_of(event_type):
            intervals = _subtract(intervals, gap.start_at, gap.end_at)
        per_type.append(intervals)
    if not per_type:
        return ()
    out = per_type[0]
    for intervals in per_type[1:]:
        out = _intersect(out, intervals)
    return tuple(out)


def _subtract(intervals: list[tuple[int, int]], low: int, high: int) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for start, end in intervals:
        if high <= start or end <= low:
            out.append((start, end))
            continue
        if start < low:
            out.append((start, min(end, low)))
        if high < end:
            out.append((max(start, high), end))
    return [(start, end) for start, end in out if start < end]


def _intersect(left: list[tuple[int, int]], right: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for a_low, a_high in left:
        for b_low, b_high in right:
            low, high = max(a_low, b_low), min(a_high, b_high)
            if low < high:
                out.append((low, high))
    return sorted(out)


def _news_events(
    store: ParquetDataStore, dataset: str, event_types: Sequence[str], start_ns: int, end_ns: int
) -> tuple[NewsEvent, ...]:
    """The calendar rows of ``event_types`` in ``[start_ns, end_ns)``, ``time_known`` passed
    through.

    An event type the dataset does not carry is not requested here (the request would be refused)
    and stays absent from the result, which is how ``simulate_attempt`` reports it: the rule naming
    it is ``not_modeled`` for the attempt, never "no news".
    """
    wanted = [name for name in event_types if name in EVENT_TYPES]
    if not wanted:
        return ()
    frame = load_econ_events(store, wanted, start_ns, end_ns, dataset=DatasetId(dataset))
    return tuple(
        NewsEvent(
            event_id=str(row["event_id"]),
            event_type=str(row["event_type"]),
            scheduled_ns=int(row["event_time"]),
            time_known=bool(row["time_known"]),
        )
        for row in frame.iter_rows(named=True)
    )


def _calendar_gaps(
    coverage: EconCalendarCoverage, event_types: Sequence[str], start_ns: int, end_ns: int
) -> list[dict[str, object]]:
    """The dataset's declared gaps that overlap the evaluation window, for the artifact."""
    wanted = set(event_types)
    rows: list[dict[str, object]] = []
    for gap in coverage.gaps:
        if gap.event_type not in wanted:
            continue
        if gap.end_at <= start_ns or end_ns <= gap.start_at:
            continue
        rows.append(
            {
                "event_type": gap.event_type,
                "start_at": gap.start_at,
                "end_at": gap.end_at,
                "periods": gap.periods,
                "reason": gap.reason,
            }
        )
    return rows


# ---------------------------------------------------------------------------------------------
# e. one scenario


@dataclass(frozen=True, slots=True)
class _Classified:
    """One (scenario, start): the raw attempt plus the evaluation's own class and horizon."""

    scenario: RulesetScenario
    start: dt.date
    horizon_end: dt.date | None
    complete: bool
    outcome: str
    attempt: AttemptResult


def _scenario_label(
    scenario: RulesetScenario,
) -> Literal["official_primary", "alternative_sensitivity"]:
    """``official_primary`` or ``alternative_sensitivity`` — never a bare ``official``."""
    return "official_primary" if scenario.is_primary else "alternative_sensitivity"


def _estimate_label(classifications: Iterable[_Classified]) -> tuple[str, list[str]]:
    """The worst ``estimate_status`` of the scenario's attempts and every distinct reason."""
    status = "complete"
    reasons: set[str] = set()
    for item in classifications:
        current = item.attempt.estimate_status
        if _ESTIMATE_RANK.get(current, 0) > _ESTIMATE_RANK[status]:
            status = current
        reasons.update(item.attempt.estimate_reasons)
    return status, sorted(reasons)


def _probability_reasons(
    *,
    status: EvaluationStatus,
    material_unmodeled: Sequence[str],
    verified: bool,
    cost_assumption: str | None,
    news_gap_starts: int,
    session_gaps: Sequence[str],
    counterfactual_starts: int,
    cash_status: CashStatus,
    cash_reasons: Sequence[str],
    blocked_execution_mode: str | None,
    cost_bound: str | None = None,
) -> list[str]:
    """Every reason the pass probability is not definitive (ADR-0107 sections 5, 11 and 12)."""
    reasons: list[str] = []
    if status == "blocked":
        reasons.append(
            "a critical rule is not modeled, so the probability is not definitive (blocked)"
            if not material_unmodeled
            else "critical rules are not modeled: "
            + ", ".join(sorted(material_unmodeled))
            + " (blocked)"
        )
    elif status == "conditional_on_modeled_rules":
        reasons.append(
            "material rules are not modeled: " + ", ".join(sorted(material_unmodeled))
            if material_unmodeled
            else "the ruleset declares material values it cannot model"
        )
    if not verified:
        reasons.append("the ruleset is unverified: only the owner can confirm it")
    if cost_assumption is not None:
        reasons.append(f"a cost assumption {cost_assumption!r} was used")
    if cost_bound == UPPER_BOUND_COST_LABEL:
        reasons.append(UPPER_BOUND_REASON)
    if cash_status == "unavailable":
        reasons.append(
            "the cost of the attempt is unknown, so the cash statistic is unavailable: "
            + "; ".join(cash_reasons)
        )
    if news_gap_starts:
        reasons.append(
            f"the economic calendar does not cover {news_gap_starts} start(s) of the window"
        )
    if session_gaps:
        reasons.append(
            "the attempt trades through an unsourced CME session-calendar window: "
            + ", ".join(sorted(set(session_gaps)))
        )
    if counterfactual_starts:
        reasons.append(
            f"{counterfactual_starts} start(s) apply a ruleset that took effect after the data "
            "(a counterfactual application)"
        )
    if blocked_execution_mode is not None:
        reasons.append(
            f"practical eligibility is blocked_by_compliance for {blocked_execution_mode} "
            "execution, so no pass is a practically valid pass"
        )
    return reasons


def _funded_document(passing: Sequence[_Classified]) -> PropFunded:
    """The funded phase's outcomes over the passing starts: descriptive only (ADR-0107 s4)."""
    survived = breached = unresolved = no_funded = 0
    payouts_made = 0
    net_total = Decimal(0)
    gross_total = Decimal(0)
    fees_total = Decimal(0)
    for item in passing:
        funded = [phase for phase in item.attempt.phase_outcomes if phase.kind == "funded"]
        if not funded:
            no_funded += 1
        elif any(phase.outcome == "fail" for phase in funded):
            breached += 1
        elif all(phase.outcome == "pass" for phase in funded):
            survived += 1
        else:
            unresolved += 1
        payouts_made += len(item.attempt.payouts)
        net_total += item.attempt.payouts_usd
        gross_total += sum((record.gross_usd for record in item.attempt.payouts), Decimal(0))
        fees_total += item.attempt.fees_usd
    mean = _mean_money([item.attempt.net_cash_usd for item in passing])
    return PropFunded(
        passing_starts=len(passing),
        no_funded_phase=no_funded,
        survived=survived,
        breached=breached,
        unresolved=unresolved,
        payouts_made=payouts_made,
        payout_total_usd=str(net_total),
        payout_gross_usd=str(gross_total),
        fees_usd=str(fees_total),
        mean_net_cash_usd=None if mean is None else str(mean),
    )


def _cost_components_document(
    classifications: Sequence[_Classified],
) -> list[PropCostComponents]:
    """The per-component cost status of each root the attempts priced (ADR-0107 section 10).

    One entry per root, listing the five components (``commission`` plus ``exchange``,
    ``clearing``, ``nfa``, ``other``) with the status the attempt recorded, and the gaps that
    remained. A component priced differently by different starts is ``mixed``: the table reports
    the disagreement instead of picking one.
    """
    seen: dict[str, dict[str, set[str]]] = {}
    gaps: dict[str, set[str]] = {}
    statuses: dict[str, set[str]] = {}
    participant: dict[str, str | None] = {}
    for item in classifications:
        application = item.attempt.commissions
        root = application.root
        entries = seen.setdefault(root, {})
        for charge in application.components:
            entries.setdefault(charge.component, set()).add(charge.status)
        gaps.setdefault(root, set()).update(application.cost_gaps)
        statuses.setdefault(root, set()).add(application.cost_status)
        if application.participant_profile_sha256 is not None:
            participant[root] = application.participant_profile_sha256
    document: list[PropCostComponents] = []
    for root in sorted(seen):
        components = {
            name: (next(iter(values)) if len(values) == 1 else "mixed")
            for name, values in seen[root].items()
        }
        cost_statuses = statuses.get(root, set())
        document.append(
            PropCostComponents(
                root=root,
                participant_profile_sha256=participant.get(root),
                components=components,
                cost_status=(next(iter(cost_statuses)) if len(cost_statuses) == 1 else "mixed"),
                gaps=sorted(gaps.get(root, set())),
            )
        )
    return document


def _eligibility_reason(
    *,
    ruleset: PropRuleset,
    execution_mode: str,
    status: EligibilityStatus,
    conditions: tuple[str, ...],
) -> str | None:
    """Why the execution mode is not plainly eligible, in one sentence (ADR-0107 section 11).

    ``blocked_by_compliance`` and ``eligible_conditional`` answer different questions: the first
    says the account may not be traded this way at all, the second says it may, but only while the
    trader keeps every listed obligation, which the simulation cannot prove.
    """
    if status == "blocked_by_compliance":
        return (
            f"{execution_mode} execution is blocked by a critical compliance rule of "
            f"{ruleset.ruleset_id} v{ruleset.version}: a mechanically successful attempt under a "
            "compliance blocker is never a practically valid pass (ADR-0107 section 11)"
        )
    if status == "eligible_conditional":
        return (
            f"{execution_mode} execution is eligible only under {len(conditions)} condition(s) "
            f"the simulation cannot prove, listed in this block; a mechanical pass is a "
            "conditionally valid pass, never a practically valid one, and meeting them is the "
            "trader's responsibility, not something the ruleset's authorization guarantees "
            "(ADR-0107 section 11)"
        )
    return None


def _scenario_summary(
    scenario: RulesetScenario,
    classifications: Sequence[_Classified],
    *,
    evaluation_id: str,
    horizon_trading_days: int,
    execution_mode: ExecutionMode,
    cost_assumption: str | None,
    cost_bound: str | None = None,
    resamples: int,
    confidence: float,
) -> tuple[PropScenarioSummary, NDArray[np.float64] | None]:
    """One scenario's statistics, bootstrap records, funded descriptives and labels.

    The second value is the pass indicator's bootstrap sample (``None`` when it could not be
    resampled); the verdict takes its adjusted percentile from it (ADR-0114).
    """
    counts = dict.fromkeys(OUTCOMES, 0)
    for item in classifications:
        counts[item.outcome] += 1
    all_starts = len(classifications)
    complete = [item for item in classifications if item.complete]
    passes_all = counts["pass"]
    passes_complete = sum(1 for item in complete if item.outcome == "pass")
    censored = counts["censored"]

    indicator = np.array(
        [1.0 if item.outcome == "pass" else 0.0 for item in complete], dtype=np.float64
    )
    interval, pass_record, pass_samples = _interval_document(
        indicator,
        evaluation_id=evaluation_id,
        statistic_name=PASS_PROBABILITY,
        horizon_trading_days=horizon_trading_days,
        resamples=resamples,
        confidence=confidence,
        what="pass probability",
    )
    records: dict[str, PropBootstrapRecord] = {}
    if pass_record is not None:
        records[PASS_PROBABILITY] = pass_record

    cash_status: CashStatus = "exact"
    cash_reasons: set[str] = set()
    for item in complete:
        current = item.attempt.cash_estimate_status
        if _CASH_RANK.get(current, 0) > _CASH_RANK[cash_status]:
            cash_status = _CASH_VALUES.get(current, "unavailable")
        cash_reasons.update(item.attempt.cash_estimate_reasons)
    cash_values = np.array(
        [float(item.attempt.net_cash_usd) for item in complete], dtype=np.float64
    )
    cash_interval, cash_record, _ = _interval_document(
        cash_values,
        evaluation_id=evaluation_id,
        statistic_name="mean_net_cash_usd",
        horizon_trading_days=horizon_trading_days,
        resamples=resamples,
        confidence=confidence,
        what="mean net cash per attempt",
    )
    if cash_record is not None:
        records["mean_net_cash_usd"] = cash_record
    # the mean money is exact (Decimal), not a float: an attempt-level cash number is USD to the
    # micro-dollar, and a mean that drifts in the 15th digit is a number nobody can reconcile
    mean_cash = _mean_money([item.attempt.net_cash_usd for item in complete])
    cash_reasons_sorted = sorted(cash_reasons)
    if cash_status == "unavailable":
        # a number never travels beside an unavailable status: the mean of an incomplete cost is
        # not the mean net cash, it is a smaller number wearing its name
        mean_cash = None
        cash_interval = PropInterval(
            status="unavailable",
            low=None,
            high=None,
            reason="the net cash per attempt is not a number: " + "; ".join(cash_reasons_sorted),
        )

    coverage = (
        attempt_coverage([item.attempt.rule_coverage for item in classifications])
        if classifications
        else rule_coverage(scenario.ruleset)
    )
    status = evaluation_status(coverage)
    material = tuple(
        row.rule for row in coverage if not row.modeled and row.materiality != "immaterial"
    )
    news_gap_starts = sum(1 for item in classifications if item.attempt.news_coverage_gaps)
    session_gaps = [gap for item in classifications for gap in item.attempt.session_calendar_gaps]
    counterfactual_starts = sum(
        1 for item in classifications if item.attempt.counterfactual_application
    )
    raw_eligibility = practical_eligibility(scenario.ruleset, execution_mode)
    eligibility: EligibilityStatus = _ELIGIBILITY_VALUES.get(raw_eligibility.status, "unknown")
    blocked = eligibility == "blocked_by_compliance"
    conditional = eligibility == "eligible_conditional"
    reasons = _probability_reasons(
        status=status,
        material_unmodeled=material,
        verified=scenario.ruleset.verified,
        cost_assumption=cost_assumption,
        news_gap_starts=news_gap_starts,
        session_gaps=session_gaps,
        counterfactual_starts=counterfactual_starts,
        cash_status=cash_status,
        cash_reasons=cash_reasons_sorted,
        blocked_execution_mode=execution_mode if blocked else None,
        cost_bound=cost_bound,
    )
    definitive = not reasons
    probability = PropProbability(
        field=PASS_PROBABILITY if definitive else CONDITIONAL_PASS_PROBABILITY,
        value=_ratio(passes_complete, len(complete)),
        interval=interval,
        bounds=PropBounds(
            low=_ratio(passes_all, all_starts),
            high=_ratio(passes_all + censored, all_starts),
        ),
        passes=passes_all,
        passes_complete=passes_complete,
        complete_starts=len(complete),
        all_starts=all_starts,
        censored=censored,
        effective_independent_attempts=(
            None if not complete else len(complete) / horizon_trading_days
        ),
        evaluation_status=status,
        definitive=definitive,
        reasons=reasons,
    )
    estimate_status, estimate_reasons = _estimate_label(classifications)
    warnings: set[str] = set()
    for item in classifications:
        warnings.update(item.attempt.warnings)
    passing = [item for item in classifications if item.outcome == "pass"]
    summary = PropScenarioSummary(
        scenario_id=scenario.scenario_id,
        ruleset_scenario_label=scenario.label,
        scenario_label=_scenario_label(scenario),
        conflict_id=scenario.conflict_id,
        rationale=scenario.rationale,
        starts=all_starts,
        complete_starts=len(complete),
        counts=counts,
        probability=probability,
        cash=PropCash(
            status=cash_status,
            mean_net_cash_usd=None if mean_cash is None else str(mean_cash),
            interval=cash_interval,
            reasons=cash_reasons_sorted,
        ),
        funded=(
            _funded_document(passing).model_copy(update={"mean_net_cash_usd": None})
            if cash_status == "unavailable"
            else _funded_document(passing)
        ),
        bootstrap=records,
        coverage_gap_starts=sum(
            1
            for item in classifications
            if item.attempt.news_coverage_gaps or item.attempt.session_calendar_gaps
        ),
        estimate_status=estimate_status,
        estimate_reasons=estimate_reasons,
        cost_components=_cost_components_document(classifications),
        cost_bound=(UPPER_BOUND_COST_LABEL if cost_bound == UPPER_BOUND_COST_LABEL else None),
        comparability_note=(
            UPPER_BOUND_COMPARABILITY_NOTE if cost_bound == UPPER_BOUND_COST_LABEL else None
        ),
        practical_eligibility=PropPracticalEligibility(
            execution_mode=execution_mode,
            status=eligibility,
            conditions=list(raw_eligibility.conditions),
            mechanical_passes=passes_all,
            practically_valid_passes=0 if (blocked or conditional) else passes_all,
            conditionally_valid_passes=passes_all if conditional else 0,
            reason=_eligibility_reason(
                ruleset=scenario.ruleset,
                execution_mode=execution_mode,
                status=eligibility,
                conditions=raw_eligibility.conditions,
            ),
        ),
        unmodeled_rules=[
            PropUnmodeledRule(
                rule=entry.rule,
                materiality=entry.materiality,
                becomes_immaterial_if=entry.becomes_immaterial_if,
            )
            for entry in sorted(scenario.ruleset.not_modeled, key=lambda entry: entry.rule)
        ],
        warnings=sorted(warnings),
    )
    return summary, pass_samples


# ---------------------------------------------------------------------------------------------
# f. the attempt rows


def _terminal_trade_date(
    item: _Classified, calendar: SessionCalendar, bar_seconds: int
) -> dt.date | None:
    """The trade date of the attempt's terminal event (ADR-0113 section 4).

    The breach date for a ``fail``, the pass date for a ``pass``, the horizon end for a ``horizon``
    and the timeout date for a ``timeout``; ``None`` for a ``censored`` attempt (the data ended
    before any terminal event). The pass date and the timeout date count trade dates from the
    start; the breach date is read back from the breach instant's bar.
    """
    attempt = item.attempt
    if item.outcome == "pass":
        assert attempt.days_to_pass_trading is not None
        return _nth_trade_date(calendar, item.start, attempt.days_to_pass_trading)
    if item.outcome == "fail":
        assert attempt.breach_time_ns is not None
        day = trade_date_of(
            calendar, np.asarray([attempt.breach_time_ns], dtype=np.int64), bar_seconds
        )[0]
        if day is None:
            msg = (
                f"the breach of the attempt starting {item.start} at "
                f"{attempt.breach_time_ns} ns is outside every scheduled session, so the session "
                "calendar cannot date the terminal event"
            )
            raise DataQualityError(msg)
        return day
    if item.outcome == "horizon":
        return item.horizon_end
    if item.outcome == "timeout":
        current: dt.date = item.start
        for phase in attempt.phase_outcomes[:-1]:
            nxt = _nth_trade_date(calendar, current, phase.trading_days)
            if nxt is None:
                return None
            current = nxt
        terminal_phase = attempt.phase_outcomes[-1]
        return _nth_trade_date(calendar, current, terminal_phase.trading_days)
    return None


def _days_to_terminal(
    terminal: dt.date | None, item: _Classified, calendar: SessionCalendar
) -> int | None:
    """Trading dates from the start through the terminal event, or ``None`` for a censored start."""
    if terminal is None:
        return None
    return len(calendar.sessions(item.start, terminal))


def _attempt_row(item: _Classified, horizon_trading_days: int) -> dict[str, object]:
    """One ``attempts.parquet`` row: the attempt, its class and its coverage."""
    attempt = item.attempt
    application = attempt.commissions
    gaps = [*attempt.news_coverage_gaps, *attempt.session_calendar_gaps]
    return {
        "scenario_id": item.scenario.scenario_id,
        "scenario_label": _scenario_label(item.scenario),
        "start_trade_date": item.start,
        "outcome": item.outcome,
        "complete": item.complete,
        "horizon_end_trade_date": item.horizon_end,
        "horizon_trading_days": horizon_trading_days,
        "phase_outcomes": ";".join(
            f"{phase.phase_id}:{phase.outcome}" for phase in attempt.phase_outcomes
        ),
        "breached_rule": attempt.breached_rule,
        "breach_time_ns": attempt.breach_time_ns,
        "days_to_pass_trading": attempt.days_to_pass_trading,
        "days_to_pass_calendar": attempt.days_to_pass_calendar,
        "min_buffer_usd": attempt.min_buffer_usd,
        "payouts_usd": attempt.payouts_usd,
        "payout_bound": "+".join(sorted({record.bound for record in attempt.payouts})),
        "fees_evaluation_usd": attempt.fees.evaluation_usd,
        "fees_activation_usd": attempt.fees.activation_usd,
        "fees_monthly_usd": attempt.fees.monthly_usd,
        "fees_reset_usd": attempt.fees.reset_usd,
        "fees_usd": attempt.fees.total_usd,
        "net_cash_usd": attempt.net_cash_usd,
        "cash_estimate_status": attempt.cash_estimate_status,
        "cost_bound": attempt.cost_bound,
        "commission_usd": application.component("commission").usd,
        "commission_status": application.component("commission").status,
        "exchange_usd": application.component("exchange").usd,
        "exchange_status": application.component("exchange").status,
        "clearing_usd": application.component("clearing").usd,
        "clearing_status": application.component("clearing").status,
        "nfa_usd": application.component("nfa").usd,
        "nfa_status": application.component("nfa").status,
        "other_usd": application.component("other").usd,
        "other_status": application.component("other").status,
        "cost_status": application.cost_status,
        "cost_gaps": ";".join(application.cost_gaps),
        "cost_assumption_sha256": application.cost_assumption_sha256,
        "participant_profile_sha256": application.participant_profile_sha256,
        "coverage_gap_count": len(gaps),
        "coverage_gaps": ";".join(gaps),
        "estimate_status": attempt.estimate_status,
        "estimate_reasons": ";".join(attempt.estimate_reasons),
        "practical_eligibility": attempt.practical_eligibility,
        "practical_eligibility_conditions": ";".join(attempt.practical_eligibility_conditions),
        "unverified_ruleset": attempt.unverified_ruleset,
        "counterfactual_application": attempt.counterfactual_application,
        "promotions_applied": ";".join(attempt.promotions_applied),
    }


def attempts_frame(
    classifications: Sequence[_Classified],
    horizon_trading_days: int,
    *,
    calendar: SessionCalendar | None = None,
    bar_seconds: int = BAR_SECONDS,
) -> pl.DataFrame:
    """``attempts.parquet``: one row per (scenario, start), sorted by scenario then start date.

    With ``calendar`` (the ``--cuts`` path) the frame also carries ``terminal_trade_date`` per
    attempt; without it the frame is exactly ``PROP_ATTEMPTS_SCHEMA`` (the PR #42 golden).
    """
    ordered = sorted(classifications, key=lambda item: (item.scenario.scenario_id, item.start))
    rows = [_attempt_row(item, horizon_trading_days) for item in ordered]
    if calendar is not None:
        for item, row in zip(ordered, rows, strict=True):
            row["terminal_trade_date"] = _terminal_trade_date(item, calendar, bar_seconds)
    schema = PROP_ATTEMPTS_TERMINAL_SCHEMA if calendar is not None else PROP_ATTEMPTS_SCHEMA
    return pl.DataFrame(rows, schema=schema, strict=True)


# ---------------------------------------------------------------------------------------------
# f2. the stress grid (C7c, ADR-0110)


def numeric_parameters(config: FuturesRunConfig) -> tuple[str, ...]:
    """The numeric entries of ``strategy.params``, sorted: the parameter-neighbourhood domain.

    A boolean is refused as a parameter (it is an ``int`` subclass and a relative move of a flag
    means nothing), and so is a non-numeric value: only a number can be moved by a percentage. A
    config without such a parameter has an EMPTY neighbourhood, which the artifact reports rather
    than inventing a parameter to move.
    """
    return tuple(
        sorted(
            name for name, value in config.strategy.params.items() if type(value) in (int, float)
        )
    )


def parameter_variant(
    config: FuturesRunConfig, name: str, delta: Decimal
) -> tuple[FuturesRunConfig, float]:
    """The config with ``strategy.params[name]`` moved by ``delta`` (a new candidate, ADR-0103).

    The value is re-validated from scratch, so the variant has its own config hash and candidate
    id: a moved parameter is a different candidate, which is why its cell counts as a trial. An
    integer parameter is rounded to the nearest integer and a ``delta`` that rounds back to the
    current value is REFUSED -- a cell that moves nothing would report the baseline's numbers
    under another name.
    """
    current = config.strategy.params.get(name)
    if type(current) not in (int, float):
        msg = (
            f"strategy.params[{name!r}] = {current!r} is not a number, so a relative move has no "
            "meaning: the parameter neighbourhood only moves int and float parameters"
        )
        raise ConfigurationError(msg)
    assert isinstance(current, int | float)
    moved = float(current) * (1.0 + float(delta))
    value: float | int = round(moved) if type(current) is int else moved
    if value == current:
        msg = (
            f"the parameter neighbourhood move of {name}={current!r} by {delta} rounds back to "
            f"{value!r}: a cell that changes no value would only repeat the baseline. Widen the "
            "deltas, or drop this parameter from the grid"
        )
        raise ConfigurationError(msg)
    dumped = config.model_dump(mode="python")
    strategy = dumped["strategy"]
    assert isinstance(strategy, dict)
    params = strategy["params"]
    assert isinstance(params, dict)
    params[name] = value
    return type(config).model_validate(dumped), value


def _stress_probability(
    cell_tally: CellTally,
    *,
    baseline: PropScenarioSummary,
    evaluation_id: str,
    horizon_trading_days: int,
    resamples: int,
    confidence: float,
) -> tuple[PropProbability, PropBootstrapRecord | None]:
    """One cell's pass probability, its interval and the baseline's labels plus the stress one.

    The interval is the SAME seeded circular block bootstrap as the baseline's (same evaluation id,
    same statistic name, same block length), which is the common-random-numbers rule: two cells
    differ because of the stress, never because a different sample was drawn.
    """
    interval, record, _ = _interval_document(
        cell_tally.complete_indicator,
        evaluation_id=evaluation_id,
        statistic_name=PASS_PROBABILITY,
        horizon_trading_days=horizon_trading_days,
        resamples=resamples,
        confidence=confidence,
        what="pass probability",
    )
    all_starts = cell_tally.starts
    censored = cell_tally.censored
    reasons = [
        *baseline.probability.reasons,
        f"cell {cell_tally.cell.cell_id!r} replays the baseline's starts under a stressed "
        "assumption, so its probability is never definitive",
    ]
    probability = PropProbability(
        field=CONDITIONAL_PASS_PROBABILITY,
        value=cell_tally.pass_probability,
        interval=interval,
        bounds=PropBounds(
            low=_ratio(cell_tally.passes, all_starts),
            high=_ratio(cell_tally.passes + censored, all_starts),
        ),
        passes=cell_tally.passes,
        passes_complete=cell_tally.passes_complete,
        complete_starts=cell_tally.complete_starts,
        all_starts=all_starts,
        censored=censored,
        effective_independent_attempts=(
            None
            if not cell_tally.complete_starts
            else cell_tally.complete_starts / horizon_trading_days
        ),
        evaluation_status=baseline.probability.evaluation_status,
        definitive=False,
        reasons=reasons,
    )
    return probability, record


def _stress_cell_document(
    cell_tally: CellTally,
    *,
    baseline: PropScenarioSummary,
    baseline_mean_cash: Decimal | None,
    evaluation_id: str,
    horizon_trading_days: int,
    resamples: int,
    confidence: float,
    estimate_status: str,
) -> PropStressCell:
    """One cell's document: counts, probability, cash, dominant failure rule and flips."""
    cell = cell_tally.cell
    probability, pass_record = _stress_probability(
        cell_tally,
        baseline=baseline,
        evaluation_id=evaluation_id,
        horizon_trading_days=horizon_trading_days,
        resamples=resamples,
        confidence=confidence,
    )
    cash_interval, cash_record, _ = _interval_document(
        cell_tally.cash_values,
        evaluation_id=evaluation_id,
        statistic_name="mean_net_cash_usd",
        horizon_trading_days=horizon_trading_days,
        resamples=resamples,
        confidence=confidence,
        what="mean net cash per attempt",
    )
    mean_cash = cell_tally.mean_net_cash_usd
    if baseline.cash.status == "unavailable":
        # a number never travels beside an unavailable status: the cell inherits the baseline's
        # unavailable cash interval and reports no mean (or change) at all
        mean_cash = None
        cash_interval = PropInterval(
            status="unavailable",
            low=None,
            high=None,
            reason=baseline.cash.interval.reason,
        )
    change = (
        None
        if mean_cash is None or baseline_mean_cash is None
        else str((mean_cash - baseline_mean_cash).quantize(Decimal("0.000001")))
    )
    baseline_value = baseline.probability.value
    change_probability = (
        None
        if cell_tally.pass_probability is None or baseline_value is None
        else cell_tally.pass_probability - baseline_value
    )
    return PropStressCell(
        cell_id=cell.cell_id,
        axis=cell.axis,
        cost_multiplier=str(cell.cost_multiplier),
        slippage_ticks=cell.slippage_ticks,
        execution_delay_bars=cell.execution_delay_bars,
        fixed_fee_multiplier=str(cell.fixed_fee_multiplier),
        parameter=cell.parameter,
        parameter_delta=None if cell.parameter_delta is None else str(cell.parameter_delta),
        parameter_value=cell.parameter_value,
        is_baseline=cell.is_baseline,
        starts=cell_tally.starts,
        complete_starts=cell_tally.complete_starts,
        counts=dict(cell_tally.counts),
        probability=probability,
        bootstrap={
            name: record
            for name, record in (
                (PASS_PROBABILITY, pass_record),
                ("mean_net_cash_usd", cash_record),
            )
            if record is not None
        },
        pass_probability_change=change_probability,
        mean_net_cash_usd=None if mean_cash is None else str(mean_cash),
        mean_net_cash_change_usd=change,
        cash=PropCash(
            status=baseline.cash.status,
            mean_net_cash_usd=None if mean_cash is None else str(mean_cash),
            interval=cash_interval,
            reasons=list(baseline.cash.reasons),
        ),
        dominant_failure_rule=cell_tally.dominant_failure_rule,
        flips=PropStressFlips(to_fail=cell_tally.flips_to_fail, to_pass=cell_tally.flips_to_pass),
        slippage_clipped_fills=cell_tally.slippage_clipped_fills,
        cost_bound=baseline.cost_bound,
        comparability_note=baseline.comparability_note,
        estimate_status=estimate_status,
    )


def _stress_axis_changes(cells: Sequence[PropStressCell]) -> dict[str, dict[str, float | None]]:
    """The change in pass probability from the baseline, grouped by the cell's axis."""
    axes: dict[str, dict[str, float | None]] = {}
    for cell in cells:
        if cell.is_baseline:
            continue
        axes.setdefault(cell.axis, {})[cell.cell_id] = cell.pass_probability_change
    return axes


def _stress_worst_corner(cells: Sequence[PropStressCell]) -> PropStressWorstCorner:
    """The joint worst corner's cell, when the grid declared one (never a guess when it did not)."""
    for cell in cells:
        if cell.axis == "worst_corner":
            return PropStressWorstCorner(
                cell_id=cell.cell_id,
                pass_probability=cell.probability.value,
                pass_probability_change=cell.pass_probability_change,
            )
    return PropStressWorstCorner(cell_id=None, pass_probability=None, pass_probability_change=None)


def stress_frame(
    rows: Sequence[tuple[str, StressCell, Mapping[dt.date, CellObservation]]],
) -> pl.DataFrame:
    """``prop_stress.parquet``: one row per (scenario, cell, start), in cell then start order."""
    out: list[dict[str, object]] = []
    for scenario_id, cell, observations in rows:
        for start in sorted(observations):
            observation = observations[start]
            out.append(
                {
                    "scenario_id": scenario_id,
                    "cell_id": cell.cell_id,
                    "axis": cell.axis,
                    "cost_multiplier": cell.cost_multiplier,
                    "slippage_ticks": cell.slippage_ticks,
                    "execution_delay_bars": cell.execution_delay_bars,
                    "fixed_fee_multiplier": cell.fixed_fee_multiplier,
                    "parameter": cell.parameter,
                    "parameter_delta": (
                        None if cell.parameter is None else (cell.parameter_delta or Decimal(0))
                    ),
                    "parameter_value": cell.parameter_value,
                    "start_trade_date": start,
                    "complete": observation.complete,
                    "outcome": observation.outcome,
                    "breached_rule": observation.breached_rule,
                    "net_cash_usd": observation.net_cash_usd,
                    "slippage_clipped_fills": observation.slippage_clipped_fills,
                }
            )
    return pl.DataFrame(out, schema=PROP_STRESS_SCHEMA, strict=True)


def _as_observations(items: Sequence[CellObservation]) -> dict[dt.date, CellObservation]:
    """A runner's tuple as the mapping the tallies read, in start order."""
    return {item.start: item for item in items}


def _baseline_observations(
    classifications: Sequence[_Classified],
) -> dict[dt.date, CellObservation]:
    """The baseline cell's observations, read from the evaluation's own attempts (no re-simulation).

    The baseline cell is the evaluation that was already run: re-simulating it would be a second
    answer to the same question, and the two could disagree by a float. Its rows are exactly the
    ``attempts.parquet`` rows of that scenario.
    """
    return {
        item.start: CellObservation(
            start=item.start,
            outcome=item.outcome,
            complete=item.complete,
            breached_rule=item.attempt.breached_rule,
            net_cash_usd=item.attempt.net_cash_usd,
            slippage_clipped_fills=item.attempt.slippage_clipped_fills,
        )
        for item in classifications
    }


@dataclass(frozen=True, slots=True)
class _CellRunner:
    """Replays one evaluation's start dates under one stress cell (the `CellRunner` seam).

    Every field is one input of the attempt sequence the baseline evaluation already ran, so a cell
    differs from the baseline in exactly the assumptions it carries. ``attempt`` with ``cell=None``
    is the baseline attempt itself, which is why the runner needs no second code path.
    """

    scenario: RulesetScenario
    plan: _EvaluationPlan
    spec: FuturesContractSpec
    targets: pl.DataFrame
    rolls: pl.DataFrame
    raw: pl.DataFrame | None
    bars_now: pl.DataFrame
    calendar: SessionCalendar
    costs: CostSchedule
    policy: ExecutionPolicy
    payout_policy: str
    execution_mode: ExecutionMode
    news_events: Sequence[NewsEvent]
    news_coverage: Coverage
    fee_source: ComponentFeeSource | None
    cost_assumption: CostAssumption | None
    profile: ParticipantProfile | None
    context: _AttemptInputs | None = None

    def attempt(self, start: dt.date, cell: StressCell | None) -> AttemptResult:
        """One attempt from ``start``, under ``cell``'s assumptions or the baseline's."""
        return simulate_attempt(
            bars=self.bars_now,
            targets=self.targets,
            rolls=self.rolls,
            spec=self.spec,
            costs=self.costs,
            ruleset=self.scenario.ruleset,
            start_trade_date=start,
            max_horizon_days=self.plan.calendar_days[start],
            calendar=self.calendar,
            raw=self.raw,
            policy=self.policy,
            payout_policy=self.payout_policy,
            execution_mode=self.execution_mode,
            news_events=self.news_events,
            news_coverage=self.news_coverage,
            fee_source=self.fee_source,
            cost_assumption=self.cost_assumption,
            profile=self.profile,
            scenario_id=self.scenario.scenario_id,
            cost_multiplier=Decimal(1) if cell is None else cell.cost_multiplier,
            fixed_fee_multiplier=Decimal(1) if cell is None else cell.fixed_fee_multiplier,
            adverse_slippage_ticks=0 if cell is None else cell.slippage_ticks,
            execution_delay_bars=0 if cell is None else cell.execution_delay_bars,
            _context=self.context,
        )

    def __call__(self, cell: StressCell) -> tuple[CellObservation, ...]:
        """The cell's observation for every baseline start, in date order."""
        out: list[CellObservation] = []
        for start in self.plan.start_dates:
            complete = self.plan.is_complete(start)
            attempt = self.attempt(start, cell)
            out.append(
                CellObservation(
                    start=start,
                    outcome=classify_attempt(attempt, complete=complete),
                    complete=complete,
                    breached_rule=attempt.breached_rule,
                    net_cash_usd=attempt.net_cash_usd,
                    slippage_clipped_fills=attempt.slippage_clipped_fills,
                )
            )
        return tuple(out)


# ---------------------------------------------------------------------------------------------
# f1. the attempt process pool (ADR-0112)


_PARALLEL_MIN_ATTEMPTS = 64
"""Fewer attempts than this run in-process: a spawn pool costs more than it saves (ADR-0112)."""


_PROP_BAR_COLUMNS = ("event_time", "open", "high", "low", "close", "contract")
_PROP_TARGET_COLUMNS = ("event_time", "target")
_PROP_ROLL_COLUMNS = (
    "event_time",
    "from_contract",
    "to_contract",
    "reason",
    "reference_time",
    "from_price",
    "to_price",
)
_PROP_RAW_COLUMNS = ("symbol", "event_time", "open", "high", "low", "close")
"""The columns the prop attempt path reads (ADR-0116): the pool carries nothing else."""


def _runner_frames(
    prepared: _Prepared,
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """The slim bars/targets/rolls/raw frames the attempt path needs, in prepared order."""
    bars = prepared.bars.execution.select(
        [pl.col(column) for column in _PROP_BAR_COLUMNS]
    ).with_columns(prepared.bars.on_schedule)
    targets = prepared.targets.select([pl.col(column) for column in _PROP_TARGET_COLUMNS])
    rolls = prepared.rolls.select([pl.col(column) for column in _PROP_ROLL_COLUMNS])
    raw = prepared.raw.select([pl.col(column) for column in _PROP_RAW_COLUMNS])
    return bars, targets, rolls, raw


@dataclass(frozen=True, slots=True)
class _AttemptPoolInputs:
    """The RULESET-INDEPENDENT inputs a worker process loads once per pool (ADR-0123).

    A batch evaluates several rulesets over one prepared run: these frames, the plan, the cost
    schedule, the policy and the store identity are shared by every ruleset, so a worker builds
    its read-only ``_AttemptInputs`` once and keeps it for the whole pool. ``fee_source`` is the
    one input that does not pickle (a ``StoreComponentFees`` wraps the store's DuckDB connection),
    so a worker derives it from ``store_root`` when a ruleset's bundle asks for it.
    """

    bars: pl.DataFrame
    targets: pl.DataFrame
    rolls: pl.DataFrame
    raw: pl.DataFrame
    calendar: SessionCalendar
    spec: FuturesContractSpec
    plan: _EvaluationPlan
    costs: CostSchedule
    policy: ExecutionPolicy
    payout_policy: str
    execution_mode: ExecutionMode
    cost_assumption: CostAssumption | None
    profile: ParticipantProfile | None
    store_root: Path
    exchange_fees_dataset: str


@dataclass(frozen=True, slots=True)
class _RulesetPoolInputs:
    """The RULESET-SPECIFIC inputs a worker loads on the first task of one ruleset (ADR-0123).

    Small enough to pickle once per ruleset: its scenario list, the news rows and coverage its
    event types need, and whether its commissions charge components on top (so a worker knows
    whether to hand the runner the shared ``StoreComponentFees`` adapter).
    """

    scenarios: tuple[RulesetScenario, ...]
    news_events: tuple[NewsEvent, ...]
    news_coverage: Coverage
    needs_fees: bool


_ATTEMPT_WORKER_INPUTS: _AttemptPoolInputs | None = None
"""The shared read-only inputs of the worker process, loaded by ``_init_attempt_worker``."""

_ATTEMPT_WORKER_CONTEXT: _AttemptInputs | None = None
"""The shared fast-path context, built once per worker process (ADR-0116)."""

_ATTEMPT_WORKER_FEE_SOURCE: ComponentFeeSource | None = None
"""The shared ``StoreComponentFees`` adapter, built on demand (a ruleset may need none)."""

_ATTEMPT_WORKER_BUNDLE_PATH: str | None = None
"""The bundle file the current ``_ATTEMPT_WORKER_RUNNERS`` were built from."""

_ATTEMPT_WORKER_RUNNERS: tuple[_CellRunner, ...] = ()
"""The per-scenario runners of the current ruleset bundle in the worker process."""


def _init_attempt_worker(inputs: _AttemptPoolInputs) -> None:
    """Load the shared, read-only attempt inputs once per worker process (ADR-0112, ADR-0123)."""
    global _ATTEMPT_WORKER_INPUTS, _ATTEMPT_WORKER_CONTEXT, _ATTEMPT_WORKER_FEE_SOURCE
    global _ATTEMPT_WORKER_BUNDLE_PATH, _ATTEMPT_WORKER_RUNNERS
    _ATTEMPT_WORKER_INPUTS = inputs
    _ATTEMPT_WORKER_FEE_SOURCE = None
    _ATTEMPT_WORKER_BUNDLE_PATH = None
    _ATTEMPT_WORKER_RUNNERS = ()
    _ATTEMPT_WORKER_CONTEXT = (
        _build_attempt_inputs(
            bars=inputs.bars,
            targets=inputs.targets,
            rolls=inputs.rolls,
            raw=inputs.raw,
            calendar=inputs.calendar,
            spec=inputs.spec,
            costs=inputs.costs,
            policy=inputs.policy,
        )
        if _fast_path_enabled()
        else None
    )


def _init_attempt_worker_from_file(
    path: str, fast_path: bool, choice: EngineChoice = "auto"
) -> None:
    """Worker initializer for the pool: read the one pickled input file (ADR-0116, ADR-0122).

    Passing a 50+ MB payload through spawn's initargs serialises it once per worker over the
    process pipe; writing it once to a private temp file and reading it in each worker cuts that
    fixed cost without changing a byte of any result. ``fast_path`` and ``choice`` carry the
    parent's internal reference-path switch and engine choice into the worker so both work with a
    spawn pool too. Workers never print the engine stderr notice; the parent announces once.
    """
    _set_fast_path(fast_path)
    set_engine_choice(choice)
    set_engine_announcements_enabled(False)
    with open(path, "rb") as handle:
        inputs = pickle.load(handle)
    _init_attempt_worker(inputs)


def _worker_runners(bundle_path: str) -> tuple[_CellRunner, ...]:
    """The runners of ``bundle_path``, built once per worker and replaced on a ruleset switch."""
    global _ATTEMPT_WORKER_RUNNERS, _ATTEMPT_WORKER_BUNDLE_PATH, _ATTEMPT_WORKER_FEE_SOURCE
    if bundle_path == _ATTEMPT_WORKER_BUNDLE_PATH and _ATTEMPT_WORKER_RUNNERS:
        return _ATTEMPT_WORKER_RUNNERS
    shared = _ATTEMPT_WORKER_INPUTS
    assert shared is not None
    with open(bundle_path, "rb") as handle:
        bundle = pickle.load(handle)
    assert isinstance(bundle, _RulesetPoolInputs)
    if _ATTEMPT_WORKER_CONTEXT is not None:
        # the rule-day cache grows with distinct reset clocks; one ruleset at a time is enough
        _ATTEMPT_WORKER_CONTEXT.rule_day_arrays.clear()
    fee_source: ComponentFeeSource | None = None
    if bundle.needs_fees:
        if _ATTEMPT_WORKER_FEE_SOURCE is None:
            _ATTEMPT_WORKER_FEE_SOURCE = store_component_fees(
                ParquetDataStore(shared.store_root), dataset=shared.exchange_fees_dataset
            )
        fee_source = _ATTEMPT_WORKER_FEE_SOURCE
    _ATTEMPT_WORKER_RUNNERS = tuple(
        _CellRunner(
            scenario=scenario,
            plan=shared.plan,
            spec=shared.spec,
            targets=shared.targets,
            rolls=shared.rolls,
            raw=shared.raw,
            bars_now=shared.bars,
            calendar=shared.calendar,
            costs=shared.costs,
            policy=shared.policy,
            payout_policy=shared.payout_policy,
            execution_mode=shared.execution_mode,
            news_events=bundle.news_events,
            news_coverage=bundle.news_coverage,
            fee_source=fee_source,
            cost_assumption=shared.cost_assumption,
            profile=shared.profile,
            context=_ATTEMPT_WORKER_CONTEXT,
        )
        for scenario in bundle.scenarios
    )
    _ATTEMPT_WORKER_BUNDLE_PATH = bundle_path
    return _ATTEMPT_WORKER_RUNNERS


def _attempt_worker(task: tuple[str, int, dt.date, StressCell | None]) -> AttemptResult:
    """One attempt from a worker process: ``(bundle_path, scenario_index, start, cell)``."""
    bundle_path, scenario_index, start, cell = task
    return _worker_runners(bundle_path)[scenario_index].attempt(start, cell)


def _attempt_workers(n_tasks: int, max_workers: int | None) -> int | None:
    """The pool size for ``n_tasks``, or ``None`` to run sequentially in-process.

    ``max_workers=None`` auto-sizes to the machine's CPU count once there is enough work to justify
    the spawn cost; ``max_workers=1`` always runs in-process (the deterministic reference);
    ``max_workers=N >= 2`` always spawns N workers.
    """
    if max_workers == 1:
        return None
    if max_workers is not None:
        return max_workers
    return None if n_tasks < _PARALLEL_MIN_ATTEMPTS else (os.cpu_count() or 1)


def _open_attempt_pool(
    payload_path: str, workers: int, choice: EngineChoice | None = None
) -> ProcessPoolExecutor:
    """Open one spawn pool whose workers read the shared payload file (ADR-0112, ADR-0116)."""
    return ProcessPoolExecutor(
        max_workers=workers,
        initializer=_init_attempt_worker_from_file,
        initargs=(
            payload_path,
            _fast_path_enabled(),
            engine_choice() if choice is None else choice,
        ),
        mp_context=multiprocessing.get_context("spawn"),
    )


class _AttemptPoolSession:
    """One spawn pool shared by every ruleset and stress cell of a batch (ADR-0123).

    The shared, ruleset-independent payload is written once; each ruleset's small bundle is written
    when its first task runs. A worker keeps its ``_AttemptInputs`` for the life of the pool and
    swaps only its runner bundle, so the preparation and the spawn cost are paid once per process
    instead of once per ruleset. ``max_workers=1`` never opens a pool and runs in-process.
    """

    def __init__(self, shared: _AttemptPoolInputs, max_workers: int | None) -> None:
        self.shared = shared
        self.max_workers = max_workers
        # Captured at the session so the in-process and pool paths of one batch both use the
        # engine choice in force when the shared preparation (ADR-0123) started.
        self.choice: EngineChoice = engine_choice()
        self._pool: ProcessPoolExecutor | None = None
        self._scratch: Path | None = None
        self._bundle: _RulesetPoolInputs | None = None
        self._bundle_path: str | None = None
        self._bundles = 0

    def __enter__(self) -> _AttemptPoolSession:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        """Stop the pool (if any) and remove its private temp files."""
        if self._pool is not None:
            self._pool.shutdown(wait=True, cancel_futures=True)
            self._pool = None
        if self._scratch is not None:
            shutil.rmtree(self._scratch, ignore_errors=True)
            self._scratch = None

    def _ensure_pool(self, workers: int) -> ProcessPoolExecutor:
        if self._pool is None:
            self._scratch = Path(tempfile.mkdtemp(prefix="crucible-prop-pool-"))
            payload = self._scratch / "inputs.pkl"
            with payload.open("wb") as handle:
                pickle.dump(self.shared, handle, protocol=pickle.HIGHEST_PROTOCOL)
            self._pool = _open_attempt_pool(str(payload), workers, self.choice)
        return self._pool

    def _bundle_file(self, bundle: _RulesetPoolInputs) -> str:
        if bundle is not self._bundle or self._bundle_path is None:
            assert self._scratch is not None
            path = self._scratch / f"ruleset-{self._bundles}.pkl"
            with path.open("wb") as handle:
                pickle.dump(bundle, handle, protocol=pickle.HIGHEST_PROTOCOL)
            self._bundles += 1
            self._bundle = bundle
            self._bundle_path = str(path)
        return self._bundle_path

    def simulate(
        self,
        runners: Sequence[_CellRunner] | Callable[[], Sequence[_CellRunner]],
        tasks: Sequence[tuple[int, dt.date, StressCell | None]],
        bundle: _RulesetPoolInputs,
    ) -> list[AttemptResult]:
        """Every attempt of ``tasks`` in task order, in-process or through the shared pool."""
        workers = _attempt_workers(len(tasks), self.max_workers)
        if workers is None:
            with engine_choice_context(self.choice):
                ready = runners() if callable(runners) else runners
                return [ready[i].attempt(start, cell) for i, start, cell in tasks]
        pool = self._ensure_pool(workers)
        bundle_path = self._bundle_file(bundle)
        wire_tasks = [(bundle_path, i, start, cell) for i, start, cell in tasks]
        return list(pool.map(_attempt_worker, wire_tasks))


def _cell_observations(
    plan: _EvaluationPlan, starts: Sequence[dt.date], attempts: Sequence[AttemptResult]
) -> tuple[CellObservation, ...]:
    """One :class:`CellObservation` per attempt, in start order (the `__call__` shape)."""
    out: list[CellObservation] = []
    for start, attempt in zip(starts, attempts, strict=True):
        complete = plan.is_complete(start)
        out.append(
            CellObservation(
                start=start,
                outcome=classify_attempt(attempt, complete=complete),
                complete=complete,
                breached_rule=attempt.breached_rule,
                net_cash_usd=attempt.net_cash_usd,
                slippage_clipped_fills=attempt.slippage_clipped_fills,
            )
        )
    return tuple(out)


def _record_parameter_trial(
    registry: DuckDBTrialRegistry,
    variant: FuturesRunConfig,
    prepared_variant: _Prepared,
    session_hash: str,
) -> int:
    """Record one parameter cell as a C6 trial (a different candidate, not a submission event).

    ``mode = PROP_STRESS_MODE`` keeps it out of the family's ``submission_count`` (nothing
    submitted it) while ``candidate_id`` and ``total_trials`` count it: the parameter search that
    was actually run is the one a pass probability must be deflated against (ADR-0103, ADR-0110).
    ``sharpe``/``n_obs`` are null: an attempt sequence is not a daily-returns run, and a fabricated
    Sharpe would be worse than none.
    """
    basis = run_id_basis(variant, prepared_variant.refs, session_hash)
    run_id = f"{RUN_ID_PREFIX}{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:RUN_ID_HEX]}"
    return registry.record_trial(
        variant.run.family,
        run_id,
        sharpe=None,
        mode=PROP_STRESS_MODE,
        start_ns=prepared_variant.bars.first_ns,
        end_ns=prepared_variant.bars.last_ns,
        period_ns=_NS_PER_DAY,
        candidate_id=candidate_id(variant),
        n_obs=None,
    )


def _ruleset_rule_kinds(ruleset: PropRuleset) -> list[tuple[str, str]]:
    """Every declared rule of the ruleset as ``(rule_id, kind)``, pass conditions included."""
    return [
        (rule.rule_id, rule.kind)
        for phase in ruleset.phases
        for rule in (*phase.rules, *phase.pass_conditions)
    ]


def _parameter_value(config: FuturesRunConfig, cell: StressCell) -> float:
    """The value a parameter cell's variant config must bind, checked before the grid runs."""
    if cell.parameter is None or cell.parameter_delta is None:
        msg = f"cell {cell.cell_id!r} is not a parameter cell, so it has no parameter value"
        raise ConfigurationError(msg)
    _variant, value = parameter_variant(config, cell.parameter, cell.parameter_delta)
    return value


def _run_stress_grid(
    *,
    stress: StressGrid,
    chosen: Sequence[RulesetScenario],
    plan: _EvaluationPlan,
    prepared: _Prepared,
    make_runner: Callable[..., CellRunner],
    summaries: Sequence[PropScenarioSummary],
    classifications: Sequence[_Classified],
    config: FuturesRunConfig,
    store_root: Path,
    artifacts_root: Path,
    evaluation_id: str,
    horizon_trading_days: int,
    resamples: int,
    confidence: float,
    session_hash: str,
    session: _AttemptPoolSession,
    bundle: _RulesetPoolInputs,
    runners: Callable[[], Sequence[_CellRunner]],
) -> tuple[PropStress, list[tuple[str, StressCell, Mapping[dt.date, CellObservation]]]]:
    """Replay every cell of the grid over the baseline's starts and build the stress report.

    Common random numbers (ADR-0110): the same start dates, the same bootstrap seed and the same
    block length as the baseline, so the difference between two cells is the stress. The
    monotonicity identity (I15) is checked over the cells that cost at least the baseline on the
    same path, unless the ruleset declares a share- or cap-shaped rule, which is then listed
    instead.
    """
    parameters = numeric_parameters(config) if stress.parameter_neighbourhood.enabled else ()
    grid = tuple(
        replace(cell, parameter_value=_parameter_value(config, cell))
        if cell.parameter is not None
        else cell
        for cell in grid_cells(stress, parameters)
    )
    baseline_cell = grid[0]
    registry: DuckDBTrialRegistry | None = None
    if any(cell.parameter is not None for cell in grid):
        registry = DuckDBTrialRegistry(artifacts_root / "trial_registry.duckdb")
    variants: dict[tuple[str, str], _Prepared] = {}
    trials = 0
    rows: list[tuple[str, StressCell, Mapping[dt.date, CellObservation]]] = []
    scenario_documents: list[PropStressScenario] = []
    total_flips_to_fail = 0
    total_flips_to_pass = 0
    for scenario_index, (scenario, summary) in enumerate(zip(chosen, summaries, strict=True)):
        baseline = _baseline_observations(
            [item for item in classifications if item.scenario.scenario_id == scenario.scenario_id]
        )
        documents: list[PropStressCell] = []
        observed: list[tuple[StressCell, Mapping[dt.date, CellObservation]]] = []
        for cell in grid:
            if cell.is_baseline:
                observations = baseline
            elif cell.parameter is None:
                # a cost/execution cell replays the baseline's prepared run: the same attempts the
                # baseline simulated, under the cell's assumptions, in a pool (ADR-0112)
                cell_tasks = [(scenario_index, start, cell) for start in plan.start_dates]
                cell_attempts = session.simulate(runners, cell_tasks, bundle)
                observations = _as_observations(
                    _cell_observations(plan, plan.start_dates, cell_attempts)
                )
            else:
                prepared_now = prepared
                assert cell.parameter_delta is not None
                key = (cell.parameter, str(cell.parameter_delta))
                if key not in variants:
                    variant, _value = parameter_variant(
                        config, cell.parameter, cell.parameter_delta
                    )
                    prepared_variant = import_prepared_run(variant, store_root)
                    moved_starts = _start_dates(prepared_variant)
                    if moved_starts != plan.start_dates:
                        msg = (
                            f"the parameter cell {cell.cell_id!r} re-prepares the signal and "
                            "the start dates changed: a cell must replay the baseline's "
                            "starts, or its numbers are not comparable"
                        )
                        raise DataQualityError(msg)
                    if registry is not None:
                        trials = _record_parameter_trial(
                            registry, variant, prepared_variant, session_hash
                        )
                    variants[key] = prepared_variant
                prepared_now = variants[key]
                observations = _as_observations(make_runner(scenario, prepared_now)(cell))
            cell_tally = tally(cell, observations, baseline=baseline)
            documents.append(
                _stress_cell_document(
                    cell_tally,
                    baseline=summary,
                    baseline_mean_cash=(
                        None
                        if summary.cash.mean_net_cash_usd is None
                        else Decimal(summary.cash.mean_net_cash_usd)
                    ),
                    evaluation_id=evaluation_id,
                    horizon_trading_days=horizon_trading_days,
                    resamples=resamples,
                    confidence=confidence,
                    estimate_status=summary.estimate_status,
                )
            )
            observed.append((cell, observations))
            rows.append((scenario.scenario_id, cell, observations))
            total_flips_to_fail += cell_tally.flips_to_fail
            total_flips_to_pass += cell_tally.flips_to_pass
        excluded = excluded_rule_ids(_ruleset_rule_kinds(scenario.ruleset))
        pairs = check_monotonicity(
            baseline,
            [(cell, observations) for cell, observations in observed if not cell.is_baseline],
            excluded_rules=excluded,
        )
        scenario_documents.append(
            PropStressScenario(
                scenario_id=scenario.scenario_id,
                baseline_cell_id=baseline_cell.cell_id,
                cells=documents,
                axes=_stress_axis_changes(documents),
                worst_corner=_stress_worst_corner(documents),
                monotonicity=PropStressMonotonicity(
                    checked=not excluded,
                    pairs_checked=pairs,
                    excluded_rules=list(excluded),
                    reason=(
                        None
                        if not excluded
                        else "the ruleset declares share-shaped or cap-shaped conditions "
                        + ", ".join(excluded)
                        + ": a cost increase can move them either way by construction, so "
                        "invariant I15 does not speak for this ruleset"
                    ),
                ),
            )
        )
    parameter_cells = sum(1 for cell in grid if cell.parameter is not None)
    neighbourhood_reason: str | None = None
    if stress.parameter_neighbourhood.enabled and not parameters:
        neighbourhood_reason = (
            "the run declares no numeric strategy parameter under strategy.params, so the "
            "neighbourhood has no cell: add params to the config, or turn the neighbourhood off"
        )
    return (
        PropStress(
            schema_version=1,
            kind="prop_stress",
            grid=PropStressGrid.model_validate(stress.as_document()),
            grid_sha256=grid_sha256(stress),
            common_random_numbers=(
                "every cell replays the baseline's start dates with the baseline's bootstrap seed "
                "and block length, so a difference between cells is the stress (ADR-0110)"
            ),
            scenarios=scenario_documents,
            parameter_neighbourhood=PropStressParameters(
                enabled=stress.parameter_neighbourhood.enabled,
                cells=parameter_cells,
                trials_recorded=trials,
                trial_family=config.run.family,
                reason=neighbourhood_reason,
            ),
            flips=PropStressFlips(to_fail=total_flips_to_fail, to_pass=total_flips_to_pass),
            source_note=_STRESS_SOURCE_NOTE,
        ),
        rows,
    )


# ---------------------------------------------------------------------------------------------
# g. the evaluation


def _label(mapping: Mapping[dt.date, str], start: dt.date, dimension: str) -> str:
    """One labelled value for ``start``; a missing date is a data gap, never a silent ``warmup``."""
    try:
        return mapping[start]
    except KeyError:
        msg = (
            f"the {dimension} labeler has no value for start date {start}: the daily-close "
            "series does not cover the window's start dates"
        )
        raise DataQualityError(msg) from None


def _daily_closes(
    store: ParquetDataStore,
    dataset: str,
    calendar: SessionCalendar,
    *,
    window_start: dt.date,
    window_end: dt.date,
    warmup_trade_dates: int,
) -> pl.DataFrame:
    """Daily settlement closes (the last on-schedule close per trade date) of ``dataset``.

    Read from ``warmup_trade_dates`` trade dates before ``window_start`` through ``window_end``, so
    a start anywhere in the window has an expanding history for the causal regime labels. The
    dataset is the run's SIGNAL series — the ratio-adjusted continuous series, so a contract roll
    never reads as a price jump in the settlement-to-settlement returns. Columns: ``trade_date``
    (Date), ``close`` (Float64), sorted ascending.
    """
    prior = [
        session.trade_date
        for session in calendar.sessions(calendar.first, window_start - dt.timedelta(days=1))
    ]
    if len(prior) >= warmup_trade_dates:
        start_day = prior[-warmup_trade_dates]
    elif prior:
        start_day = prior[0]
    else:
        start_day = window_start
    start_ns = _midnight_ns(start_day - dt.timedelta(days=1))
    # the read ends at the last trade date's SESSION close, never midnight of the next day: the
    # run's own horizon, so a window ending on the last covered date does not reach into the vault
    end_ns = calendar.session(window_end).close_ns
    frame = (
        store.read(DatasetId(dataset), TimestampNs(end_ns))
        .filter(pl.col("event_time") >= start_ns)
        .collect()
    )
    if frame.height == 0:
        msg = (
            f"the signal dataset {dataset} has no bar in [{start_day}, {window_end}]: the cuts "
            "cannot compute a causal regime label"
        )
        raise DataQualityError(msg)
    days, on_schedule = session_trade_dates(calendar, frame["event_time"].to_numpy(), BAR_SECONDS)
    frame = frame.with_columns(
        pl.Series("_trade_date", days).cast(pl.Date),
        pl.Series("_on_schedule", on_schedule, dtype=pl.Boolean),
    )
    return (
        frame.filter(pl.col("_on_schedule") & (pl.col("_trade_date") >= start_day))
        .sort("event_time")
        .group_by("_trade_date")
        .agg(pl.col("close").last())
        .rename({"_trade_date": "trade_date"})
        .sort("trade_date")
        .select(["trade_date", "close"])
    )


def _cut_observations(
    classifications: Sequence[_Classified],
    *,
    cuts: PropCuts,
    calendar: SessionCalendar,
    bar_seconds: int,
    closes: pl.DataFrame,
    rolls: pl.DataFrame,
) -> list[CutObservation]:
    """The baseline attempts with one label per dimension, for the cut tally (ADR-0113)."""
    regime = regime_labels(
        closes, vol_lookback=cuts.regime.vol_lookback, regime_warmup=cuts.regime_warmup
    )
    trend = trend_labels(
        closes,
        trend_lookback=cuts.trend.trend_lookback,
        trend_flat_bps=cuts.trend.trend_flat_bps,
        regime_warmup=cuts.regime_warmup,
    )
    effective = roll_effective_dates(rolls)
    observations: list[CutObservation] = []
    for item in sorted(classifications, key=lambda entry: entry.start):
        terminal = _terminal_trade_date(item, calendar, bar_seconds)
        spans, bucket = roll_label(
            effective, item.start, terminal, calendar, cuts.roll.roll_buckets
        )
        quarter = (item.start.month - 1) // 3 + 1
        observations.append(
            CutObservation(
                start=item.start,
                outcome=item.outcome,
                complete=item.complete,
                breached_rule=item.attempt.breached_rule,
                breach_time_ns=item.attempt.breach_time_ns,
                terminal_trade_date=terminal,
                days_to_terminal=_days_to_terminal(terminal, item, calendar),
                net_cash_usd=item.attempt.net_cash_usd,
                labels={
                    "calendar_year": f"{item.start.year}",
                    "calendar_quarter": f"{item.start.year}Q{quarter}",
                    "regime": _label(regime, item.start, "regime"),
                    "trend": _label(trend, item.start, "trend"),
                    "session": session_label(
                        item.attempt.breach_time_ns,
                        rth_open=cuts.session.rth_open,
                        rth_close=cuts.session.rth_close,
                        timezone=cuts.session.timezone,
                    ),
                    "roll_spans": spans,
                    "roll_days": bucket,
                },
            )
        )
    return observations


def _cuts_report(
    observations: Sequence[CutObservation],
    *,
    cuts: PropCuts,
    primary: PropScenarioSummary,
    evaluation_id: str,
    horizon_trading_days: int,
    resamples: int,
    confidence: float,
    unverified_ruleset: bool,
    counterfactual_starts: int,
) -> PropCutsReport:
    """The cuts report: the per-cut table (with intervals) and the session of fails (ADR-0113)."""
    active_dimensions = cuts.active_dimensions()
    tally = tally_cuts(observations, dimensions=active_dimensions)
    pooled = dict(primary.counts)
    check_partition(tally.tallies, pooled=pooled, dimensions=active_dimensions)
    cash_unavailable = primary.cash.status == "unavailable"
    dimension_docs: list[PropCutDimension] = []
    for dimension in active_dimensions:
        cut_docs: list[PropCut] = []
        for entry in tally.tallies:
            if entry.dimension != dimension:
                continue
            if entry.complete_starts < cuts.min_attempts:
                probability: float | None = None
                interval = PropCutInterval(
                    status="insufficient",
                    low=None,
                    high=None,
                    reason=(
                        f"{entry.complete_starts} complete start(s) is fewer than "
                        f"min_attempts = {cuts.min_attempts}"
                    ),
                )
            else:
                document, _, _ = _interval_document(
                    entry.complete_indicator,
                    evaluation_id=evaluation_id,
                    statistic_name=f"cut:{dimension}:{entry.label}",
                    horizon_trading_days=horizon_trading_days,
                    resamples=resamples,
                    confidence=confidence,
                    what="pass probability",
                )
                probability = _ratio(entry.passes_complete, entry.complete_starts)
                interval = PropCutInterval(
                    status=document.status,
                    low=document.low,
                    high=document.high,
                    reason=document.reason,
                )
            cut_docs.append(
                PropCut(
                    dimension=dimension,
                    label=entry.label,
                    starts=entry.starts,
                    complete_starts=entry.complete_starts,
                    counts=dict(entry.counts),
                    conditional_pass_probability=probability,
                    interval=interval,
                    dominant_failure_rule=entry.dominant_failure_rule,
                    median_days_to_terminal=entry.median_days_to_terminal,
                    mean_net_cash_usd=(
                        None
                        if cash_unavailable or entry.mean_net_cash_usd is None
                        else str(entry.mean_net_cash_usd)
                    ),
                    cash_status=primary.cash.status,
                )
            )
        dimension_docs.append(PropCutDimension(dimension=dimension, cuts=cut_docs))
    session = tally.session
    session_doc: PropSessionFails | None = None
    if cuts.session.enabled:
        session_doc = PropSessionFails(
            rth=session.rth,
            eth=session.eth,
            non_fails=session.non_fails,
            total_fails=pooled["fail"],
            by_rule=[
                PropSessionRuleFail(session=entry_session, rule=rule, fails=fails)
                for entry_session, rule, fails in session.by_rule
            ],
        )
    return PropCutsReport(
        schema_version=1,
        cuts_sha256=prop_cuts_sha256(cuts),
        min_attempts=cuts.min_attempts,
        regime_warmup=cuts.regime_warmup,
        inherited=PropCutsInherited(
            evaluation_status=primary.probability.evaluation_status,
            estimate_status=primary.estimate_status,
            cash_status=primary.cash.status,
            cost_bound=primary.cost_bound,
            unverified_ruleset=unverified_ruleset,
            counterfactual_starts=counterfactual_starts,
            practical_eligibility=primary.practical_eligibility.status,
            reasons=list(primary.probability.reasons),
        ),
        dimensions=dimension_docs,
        session_fails=session_doc,
        source_note=_CUTS_SOURCE_NOTE,
        disabled_dimensions=list(cuts.disabled_dimensions()),
    )


def cuts_frame(report: PropCutsReport) -> pl.DataFrame:
    """``prop_cuts.parquet``: one row per cut, in report order, over the probability dimensions."""
    rows: list[dict[str, object]] = []
    for dimension in report.dimensions:
        for cut in dimension.cuts:
            interval = cut.interval
            rows.append(
                {
                    "dimension": cut.dimension,
                    "label": cut.label,
                    "starts": cut.starts,
                    "complete_starts": cut.complete_starts,
                    "passes": cut.counts["pass"],
                    "fails": cut.counts["fail"],
                    "timeouts": cut.counts["timeout"],
                    "horizons": cut.counts["horizon"],
                    "censored": cut.counts["censored"],
                    "pass_probability": cut.conditional_pass_probability,
                    "interval_status": interval.status,
                    "interval_low": interval.low,
                    "interval_high": interval.high,
                    "dominant_failure_rule": cut.dominant_failure_rule,
                    "median_days_to_terminal": cut.median_days_to_terminal,
                    "mean_net_cash_usd": cut.mean_net_cash_usd,
                    "cash_status": cut.cash_status,
                }
            )
    return pl.DataFrame(rows, schema=PROP_CUTS_SCHEMA, strict=True)


@dataclass(frozen=True, slots=True)
class PropEvaluationResult:
    """What a finished evaluation hands back. ``summary`` is the ``summary.json`` document."""

    evaluation_dir: Path
    evaluation_id: str
    artifact_id: str
    summary: dict[str, object]


EVALUATION_BATCH_KIND: Final[Literal["prop_evaluation_batch"]] = "prop_evaluation_batch"
"""Kind of the document ``run_prop_evaluations`` describes (ADR-0123)."""

EVALUATION_BATCH_SCHEMA_VERSION: Final = 1
"""Version of the batch document; additive changes keep it, renames bump it."""


@dataclass(frozen=True, slots=True)
class PropEvaluationRefusal:
    """Why one ruleset of a batch was refused, in the CLI's machine-readable error shape."""

    code: str
    type: str
    message: str
    location: Mapping[str, object] | None = None

    def document(self) -> dict[str, object]:
        """The ``{"schema_version", "code", "type", "message", "location"}`` error document."""
        return {
            "schema_version": OUTPUT_SCHEMA_VERSION,
            "code": self.code,
            "type": self.type,
            "message": self.message,
            "location": dict(self.location or {}),
        }


@dataclass(frozen=True, slots=True)
class PropEvaluationOutcome:
    """One ruleset of a batch: its sealed evaluation, or the refusal that stopped only it."""

    ruleset_path: Path
    status: Literal["evaluated", "refused"]
    result: PropEvaluationResult | None = None
    refusal: PropEvaluationRefusal | None = None

    @property
    def ok(self) -> bool:
        """Whether this ruleset was evaluated and sealed."""
        return self.status == "evaluated"


@dataclass(frozen=True, slots=True)
class PropEvaluationBatchResult:
    """What ``run_prop_evaluations`` hands back: one outcome per ruleset, in input order.

    A refused ruleset never removes another one's artifact. ``document`` is the ``--json``
    document of the batch form: the summaries of the evaluated rulesets plus each refusal, and a
    top-level error when at least one ruleset was refused (the CLI then exits non-zero).
    """

    outcomes: tuple[PropEvaluationOutcome, ...]

    @property
    def evaluated(self) -> tuple[PropEvaluationOutcome, ...]:
        return tuple(outcome for outcome in self.outcomes if outcome.ok)

    @property
    def refused(self) -> tuple[PropEvaluationOutcome, ...]:
        return tuple(outcome for outcome in self.outcomes if not outcome.ok)

    @property
    def ok(self) -> bool:
        """Whether every ruleset was evaluated."""
        return not self.refused

    def document(self) -> dict[str, object]:
        """The batch's ``--json`` document (ADR-0123)."""
        entries: list[dict[str, object]] = []
        for outcome in self.outcomes:
            entry: dict[str, object] = {
                "ruleset": str(outcome.ruleset_path),
                "status": outcome.status,
            }
            if outcome.ok:
                result = outcome.result
                assert result is not None
                ruleset_entry = result.summary.get("ruleset")
                if isinstance(ruleset_entry, dict):
                    entry["ruleset_id"] = ruleset_entry.get("ruleset_id")
                    entry["version"] = ruleset_entry.get("version")
                    entry["ruleset_sha256"] = ruleset_entry.get("ruleset_sha256")
                entry["evaluation_id"] = result.evaluation_id
                entry["artifact_id"] = result.artifact_id
                entry["evaluation_dir"] = str(result.evaluation_dir)
                entry["summary"] = result.summary
            else:
                refusal = outcome.refusal
                assert refusal is not None
                entry["error"] = refusal.document()
            entries.append(entry)
        document: dict[str, object] = {
            "schema_version": EVALUATION_BATCH_SCHEMA_VERSION,
            "kind": EVALUATION_BATCH_KIND,
            "evaluations": entries,
            "evaluated": len(self.evaluated),
            "refused": len(self.refused),
        }
        if self.refused:
            details = "; ".join(
                f"{outcome.ruleset_path.name}: "
                f"{outcome.refusal.message if outcome.refusal is not None else 'refused'}"
                for outcome in self.refused
            )
            document["error"] = {
                "schema_version": OUTPUT_SCHEMA_VERSION,
                "code": "rulesets_refused",
                "type": "RulesetBatchRefusal",
                "message": (
                    f"{len(self.refused)} of {len(self.outcomes)} ruleset(s) refused: {details}"
                ),
                "location": {
                    "command": "futures prop",
                    "refused": [str(outcome.ruleset_path) for outcome in self.refused],
                },
            }
        return document


class _SharedRun:
    """Everything a prop evaluation derives from the run configuration, not the ruleset.

    One instance serves every ruleset of a ``run_prop_evaluations`` batch: the prepared bars,
    targets, rolls and raw bars, the session calendar and evaluation plan, the calendar coverage,
    cost assumption, auxiliary content hashes, run basis/id, cost schedule, execution policy, slim
    runner frames, shared ``_AttemptInputs`` context and one process pool. The fields start empty
    and are filled at the same point as a single evaluation (after the ruleset's own checks), so a
    batch check happens exactly where the single call makes it; the ruleset-specific parts (the
    ruleset and its scenarios, news rows/coverage for its event types, evaluation id and artifact,
    summaries, verdict, stress and cuts blocks) are rebuilt per ruleset.
    """

    def __init__(
        self,
        config: FuturesRunConfig,
        *,
        store_root: Path,
        artifacts_root: Path,
        home: Path | None,
        horizon_trading_days: int,
        execution_mode: ExecutionMode,
        payout_policy: str,
        cost_assumption: str | Path | None,
        participant_profile: ParticipantProfile | None,
        scenarios: str,
        news_dataset: str,
        exchange_fees_dataset: str,
        overwrite: bool,
        stress: StressGrid | None,
        cuts: PropCuts | None,
        null_reference: str | Path | None,
        max_workers: int | None,
        prepared: _Prepared | None = None,
        plan: _EvaluationPlan | None = None,
    ) -> None:
        self.config = config
        self.store_root = store_root
        self.artifacts_root = artifacts_root
        self.home = home
        self.horizon_trading_days = horizon_trading_days
        self.execution_mode = execution_mode
        self.payout_policy = payout_policy
        self.cost_assumption_path = cost_assumption
        self.participant_profile = participant_profile
        self.scenarios = scenarios
        self.news_dataset = news_dataset
        self.exchange_fees_dataset = exchange_fees_dataset
        self.overwrite = overwrite
        self.stress = stress
        self.cuts = cuts
        self.null_reference = null_reference
        self.max_workers = max_workers
        refuse_protected_window(
            root=config.root,
            start=config.window.start,
            end=config.window.end,
            store_root=store_root,
            home=home,
            what=f"the prop evaluation of {config.run.name!r}",
        )
        self.prepared = import_prepared_run(config, store_root) if prepared is None else prepared
        self.calendar = self.prepared.calendar
        self.plan = (
            _evaluation_plan(self.prepared, self.calendar, horizon_trading_days)
            if plan is None
            else plan
        )
        self.store: ParquetDataStore | None = None
        self.calendar_coverage: EconCalendarCoverage | None = None
        self.assumption: CostAssumption | None = None
        self._aux_ready = False
        self._news_hash: str | None = None
        self._news_hash_ready = False
        self._fees_hash: str | None = None
        self._fees_hash_ready = False
        self._fee_store: ComponentFeeSource | None = None
        self._fee_store_ready = False
        self._run_basis = ""
        self._run_id = ""
        self._cost_schedule: CostSchedule | None = None
        self._execution_policy: ExecutionPolicy | None = None
        self._frames: tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame, pl.DataFrame] | None = None
        self._pool_inputs: _AttemptPoolInputs | None = None
        self._context: _AttemptInputs | None = None
        self._identities: dict[Path, dict[Path, tuple[str, int, str] | None]] = {}
        self._effective_trials: tuple[int, str] | None = None
        self._session: _AttemptPoolSession | None = None
        self._cuts_closes: pl.DataFrame | None = None

    def ensure_aux(self) -> None:
        """Load the shared auxiliary inputs at the position the single call loads them."""
        if self._aux_ready:
            return
        self.assumption = (
            None
            if self.cost_assumption_path is None
            else load_cost_assumption(Path(self.cost_assumption_path))
        )
        self.store = ParquetDataStore(self.store_root)
        self.calendar_coverage = econ_calendar_coverage(
            self.store, dataset=DatasetId(self.news_dataset)
        )
        self._run_basis = run_id_basis(
            self.config, self.prepared.refs, _session_table_hash(self.calendar)
        )
        self._run_id = (
            f"{RUN_ID_PREFIX}"
            f"{hashlib.sha256(self._run_basis.encode('utf-8')).hexdigest()[:RUN_ID_HEX]}"
        )
        self._cost_schedule = self.config.cost_schedule()
        self._execution_policy = self.config.execution_policy()
        self._aux_ready = True

    @property
    def run_basis(self) -> str:
        assert self._aux_ready
        return self._run_basis

    @property
    def run_id(self) -> str:
        assert self._aux_ready
        return self._run_id

    @property
    def cost_schedule(self) -> CostSchedule:
        assert self._cost_schedule is not None
        return self._cost_schedule

    @property
    def execution_policy(self) -> ExecutionPolicy:
        assert self._execution_policy is not None
        return self._execution_policy

    def news_hash(self) -> str | None:
        assert self.store is not None
        if not self._news_hash_ready:
            self._news_hash = _content_hash(self.store, self.news_dataset)
            self._news_hash_ready = True
        return self._news_hash

    def fee_source(self, needs_fees: bool) -> ComponentFeeSource | None:
        """The shared fee table adapter, built only when a ruleset charges components on top."""
        if not needs_fees:
            return None
        assert self.store is not None
        if not self._fee_store_ready:
            self._fee_store = store_component_fees(self.store, dataset=self.exchange_fees_dataset)
            self._fee_store_ready = True
        return self._fee_store

    def fees_hash(self) -> str | None:
        assert self.store is not None
        if not self._fees_hash_ready:
            self._fees_hash = _content_hash(self.store, self.exchange_fees_dataset)
            self._fees_hash_ready = True
        return self._fees_hash

    def baseline_frames(self) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame, pl.DataFrame]:
        if self._frames is None:
            self._frames = _runner_frames(self.prepared)
        return self._frames

    def pool_inputs(self) -> _AttemptPoolInputs:
        if self._pool_inputs is None:
            bars, targets, rolls, raw = self.baseline_frames()
            self._pool_inputs = _AttemptPoolInputs(
                bars=bars,
                targets=targets,
                rolls=rolls,
                raw=raw,
                calendar=self.calendar,
                spec=self.prepared.spec,
                plan=self.plan,
                costs=self.cost_schedule,
                policy=self.execution_policy,
                payout_policy=self.payout_policy,
                execution_mode=self.execution_mode,
                cost_assumption=self.assumption,
                profile=self.participant_profile,
                store_root=self.store_root,
                exchange_fees_dataset=self.exchange_fees_dataset,
            )
        return self._pool_inputs

    def attempt_session(self) -> _AttemptPoolSession:
        if self._session is None:
            self._session = _AttemptPoolSession(self.pool_inputs(), self.max_workers)
        return self._session

    def close(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None

    def clear_rule_day_cache(self) -> None:
        """Drop the shared context's per-clock rule-day arrays between rulesets (ADR-0123)."""
        if self._context is not None:
            self._context.rule_day_arrays.clear()

    def superseded_identities(self, path: Path) -> dict[Path, tuple[str, int, str] | None]:
        key = path.parent.resolve()
        cached = self._identities.get(key)
        if cached is None:
            cached = directory_identities(path)
            self._identities[key] = cached
        return cached

    def effective_trials(self, family: str) -> tuple[int, str]:
        """The C6 effective trials; cached only when no stress parameter cell can record a trial."""
        cacheable = self.stress is None or not self.stress.parameter_neighbourhood.enabled
        if not cacheable:
            return _effective_trials(family, self.artifacts_root)
        if self._effective_trials is None:
            self._effective_trials = _effective_trials(family, self.artifacts_root)
        return self._effective_trials

    def cuts_closes(self) -> pl.DataFrame:
        if self._cuts_closes is None:
            assert self.store is not None
            assert self.cuts is not None
            cuts = self.cuts
            self._cuts_closes = _daily_closes(
                self.store,
                self.config.datasets.signal,
                self.calendar,
                window_start=self.config.window.start,
                window_end=self.plan.trade_dates[-1],
                warmup_trade_dates=cuts.regime_warmup
                + max(cuts.regime.vol_lookback, cuts.trend.trend_lookback)
                + 2,
            )
        return self._cuts_closes


def _scenario_mode(value: str) -> Literal["primary", "all"]:
    """The scenario selection as its literal type; anything else is refused by name."""
    if value == "primary":
        return "primary"
    if value == "all":
        return "all"
    msg = (
        f"scenarios {value!r} is not one of {list(SCENARIO_MODES)}: 'primary' simulates the "
        "selected ruleset only and 'all' adds every sensitivity scenario of its conflicts"
    )
    raise ConfigurationError(msg)


def _refuse_options(
    *,
    horizon_trading_days: int,
    execution_mode: str,
    payout_policy: str,
    scenarios_requested: str,
) -> None:
    """Refuse anything that would make the evaluation mean something other than what it says."""
    if horizon_trading_days < 1:
        msg = (
            f"horizon_trading_days must be >= 1, got {horizon_trading_days}: an attempt has to "
            "run at least one trade date"
        )
        raise ConfigurationError(msg)
    if execution_mode not in EXECUTION_MODES:
        msg = (
            f"execution_mode {execution_mode!r} is not one of {list(EXECUTION_MODES)}: practical "
            "eligibility depends on how the strategy is executed, so the mode is required"
        )
        raise ConfigurationError(msg)
    if payout_policy not in PAYOUT_POLICIES:
        msg = (
            f"payout_policy {payout_policy!r} is not one of {list(PAYOUT_POLICIES)}: taking a "
            "payout is the trader's choice, and the attempt records which one was simulated"
        )
        raise ConfigurationError(msg)
    if scenarios_requested not in SCENARIO_MODES:
        _scenario_mode(scenarios_requested)


def _first_trade_date_at_or_after(calendar: SessionCalendar, day: dt.date) -> dt.date:
    """The first Globex trade date at or after ``day``; ``day`` itself past the calendar's end."""
    cursor = day
    while cursor <= calendar.last:
        if calendar.is_trade_date(cursor):
            return cursor
        cursor += dt.timedelta(days=1)
    return day


def _refuse_horizon(
    ruleset: PropRuleset,
    plan: _EvaluationPlan,
    horizon_trading_days: int,
    calendar: SessionCalendar,
) -> None:
    """Refuse an H shorter than any phase's own time limit (ADR-0107 section 4).

    A trading-day limit is compared directly. A CALENDAR-day limit is converted per start with the
    session calendar: the phase ends on the first rule-day at or after ``d + C``, so H has to reach
    that trade date or the firm's limit could never fire inside the horizon.
    """
    for phase in ruleset.phases:
        # a limit is declared on the phase or, in the schema-version-2 vocabulary, by a
        # ``time_limit`` rule of it: both end a phase, and H has to be able to see it happen
        rules = [
            rule for rule in (*phase.rules, *phase.pass_conditions) if rule.kind == "time_limit"
        ]
        trading_limits = [phase.max_trading_days, *(rule.max_trading_days for rule in rules)]
        calendar_limits = [phase.max_calendar_days, *(rule.max_calendar_days for rule in rules)]
        for limit in trading_limits:
            if limit is None or limit <= horizon_trading_days:
                continue
            msg = (
                f"horizon_trading_days = {horizon_trading_days} is shorter than phase "
                f"{phase.phase_id!r}'s trading-day limit {limit}: the firm's own limit could never "
                "end the phase inside the horizon. Raise the horizon to at least "
                f"{limit}"
            )
            raise ConfigurationError(msg)
        for days in (limit for limit in calendar_limits if limit is not None):
            for start in plan.start_dates:
                end = plan.horizon_end[start]
                # day 1 is the start trade date: the last tradeable trade date is start + C - 1
                # and the phase times out at its close, or before the next session if that date
                # has no session (ADR-0125)
                limit_day = start + dt.timedelta(days=days - 1)
                reached = _first_trade_date_at_or_after(calendar, limit_day)
                if end is not None and reached <= end:
                    continue
                msg = (
                    f"horizon_trading_days = {horizon_trading_days} is shorter than phase "
                    f"{phase.phase_id!r}'s calendar-day limit {days}: from {start} that limit is "
                    f"reached on {reached}, and H trade dates end on "
                    f"{end if end is not None else 'past the window'}. Raise the horizon so the "
                    "firm's own limit can fire inside it"
                )
                raise ConfigurationError(msg)


def evaluation_basis(
    *,
    run_basis: str,
    ruleset_sha256: str,
    horizon_trading_days: int,
    execution_mode: str,
    payout_policy: str,
    cost_assumption: CostAssumption | None,
    scenarios_requested: str,
    news_dataset: str,
    news_hash: str,
    exchange_fees_dataset: str,
    exchange_fees_hash: str,
    participant_profile_sha256: str | None = None,
    stress_hash: str = "",
    cuts_hash: str = "",
) -> str:
    """The text the evaluation id hashes: every input that can change a number or a label.

    ``stress_hash`` is the stress grid's content hash, appended ONLY when a grid is given: a run
    without ``--stress`` keeps its basis (and therefore its id and its bytes) exactly, so adding
    the stress option never renames an existing evaluation (ADR-0110). ``cuts_hash`` is the cuts
    definition's content hash, appended the same way (ADR-0113).
    """
    parts = [
        run_basis,
        ruleset_sha256,
        f"horizon={horizon_trading_days}",
        f"execution_mode={execution_mode}",
        f"payout_policy={payout_policy}",
        f"cost_assumption={cost_assumption.name if cost_assumption else ''}"
        f":{cost_assumption.sha256 if cost_assumption else ''}",
        f"participant_profile={participant_profile_sha256 or ''}",
        f"scenarios={scenarios_requested}",
        f"news={news_dataset}:{news_hash}",
        f"exchange_fees={exchange_fees_dataset}:{exchange_fees_hash}",
        EVALUATION_VERSION,
    ]
    if stress_hash:
        parts.append(f"stress={stress_hash}")
    if cuts_hash:
        parts.append(f"cuts={cuts_hash}")
    return "|".join(parts)


def evaluation_id_of(basis: str) -> str:
    """``PRP-`` + the truncated SHA-256 of the basis."""
    digest = hashlib.sha256(basis.encode("utf-8")).hexdigest()[:EVALUATION_ID_HEX]
    return f"{EVALUATION_PREFIX}{digest}"


def _content_hash(store: ParquetDataStore, dataset: str) -> str | None:
    """A dataset's content hash, or ``None`` when the store does not hold it (never a guess)."""
    try:
        return store.manifest(DatasetId(dataset)).content_hash
    except (CrucibleError, KeyError, OSError):
        return None


def _needs_exchange_fees(rulesets: Iterable[PropRuleset]) -> bool:
    """Whether any scenario's commission declares a component the firm charges ON TOP of it."""
    return any(bool(ruleset.commissions.excluded_components) for ruleset in rulesets)


def _refuse_missing_profile(
    rulesets: Iterable[PropRuleset], *, selected: PropRuleset, value: ParticipantProfile | None
) -> None:
    """Refuse a missing participant profile when a ruleset prices a component on top.

    The profile is a RUN input because a ruleset never states one, and every fee row states the
    classification it is written for: without a profile an ``excluded`` component cannot be priced
    at all, so the run stops here instead of reporting every attempt as a gap.
    """
    excluded = sorted(
        {name for ruleset in rulesets for name in ruleset.commissions.excluded_components}
    )
    if excluded and value is None:
        msg = (
            f"ruleset {selected.ruleset_id} v{selected.version} declares {excluded} charged on top "
            "of the commission, so the run needs a participant profile (--participant-profile "
            "FILE), e.g. 'cme_membership_status: non_member' and "
            "'nfa_assessment_eligibility: fcm_member': each fee row states the classification it "
            "is written for and the ruleset never states one"
        )
        raise ConfigurationError(msg)


def _replace(directory: Path, overwrite: bool) -> None:
    """Create the evaluation directory, or replace it (keeping the previous seal's time)."""
    if directory.exists():
        if not overwrite:
            msg = (
                f"evaluation directory {directory} already exists: these inputs were already "
                "evaluated. Pass overwrite=True to re-run it (a reproduction keeps the same "
                "artifact id, and nothing is recorded as a trial either way)"
            )
            raise ConfigurationError(msg)
        shutil.rmtree(directory)
    directory.mkdir(parents=True, exist_ok=True)


def _midnight_ns(day: dt.date) -> int:
    """UTC nanoseconds at 00:00 of ``day`` (a day boundary, never an instant in a session)."""
    return int(dt.datetime.combine(day, dt.time(0, 0), tzinfo=dt.UTC).timestamp()) * 1_000_000_000


def _session_table_hash(calendar: SessionCalendar) -> str:
    """The session calendar's table hash (the run id's own calendar input)."""
    from crucible.data.cme_sessions import table_summary

    return str(table_summary(calendar.table)["sha256"])


def _ref_document(ref: DatasetRef) -> dict[str, object]:
    """One dataset reference as JSON-ready values."""
    return dict(asdict(ref))


def _fingerprint_of(pairs: Iterable[tuple[str, str]]) -> str:
    """A stable SHA-256 over sorted ``role: content_hash`` pairs (the data's identity)."""
    return hashlib.sha256(
        "|".join(f"{role}:{content}" for role, content in sorted(pairs)).encode("utf-8")
    ).hexdigest()


def _data_fingerprint(refs: Mapping[str, DatasetRef]) -> str:
    """The fingerprint of every dataset an evaluation read (the null reference's data key)."""
    return _fingerprint_of((role, ref.content_hash) for role, ref in refs.items())


def _effective_trials(family: str, artifacts_root: Path) -> tuple[int, str]:
    """The C6 effective trial count (ADR-0104), and where it came from.

    The reported interval is Bonferroni-adjusted by this count (ADR-0114). C6 is the estimator;
    when it cannot produce a number (no sealed candidates, a pair without a valid coefficient),
    the registry's ``total_trials`` is the conservative stand-in: it is never SMALLER than the
    effective count, so the interval is never narrower than C6 would make it. A family with no
    trial at all counts one.
    """
    from crucible.experiments.futures_trials import REGISTRY_FILE, futures_effective_trials

    try:
        report = futures_effective_trials(family, artifacts_root=artifacts_root)
        count = report.estimator.effective_trials
    except CrucibleError:
        count = None
    if count is not None and count > 0:
        return count, "c6_effective"
    registry = DuckDBTrialRegistry(artifacts_root / REGISTRY_FILE)
    total = registry.total_trials(family)
    return max(1, total), ("registry_total" if total > 0 else "one")


def _verdict_inputs(
    *,
    primary: PropScenarioSummary,
    samples: NDArray[np.float64] | None,
    primary_items: Sequence[_Classified],
    stress_block: PropStress | None,
    cuts_block: PropCutsReport | None,
    config: FuturesRunConfig,
    ruleset: PropRuleset,
    execution_mode: ExecutionMode,
    horizon_trading_days: int,
    payout_policy: str,
    effective_start: dt.date,
    effective_end: dt.date,
    assumption: CostAssumption | None,
    participant_profile: ParticipantProfile | None,
    data_fingerprint: str,
    artifacts_root: Path,
    effective_trials: tuple[int, str] | None = None,
) -> PropVerdictInputs:
    """Collect every number the verdict compares from the summary pieces (C7e, ADR-0114)."""
    trials, trials_source = (
        _effective_trials(config.run.family, artifacts_root)
        if effective_trials is None
        else effective_trials
    )
    stress_scenario = None
    if stress_block is not None:
        for scenario in stress_block.scenarios:
            if scenario.scenario_id == PRIMARY_SCENARIO_ID:
                stress_scenario = scenario
                break
    cell_flips = (
        tuple(
            (cell.cell_id, cell.flips.to_pass, cell.flips.to_fail)
            for cell in stress_scenario.cells
            if not cell.is_baseline
        )
        if stress_scenario is not None
        else ()
    )
    cuts = (
        tuple(
            PropCutObservation(
                dimension=dimension.dimension,
                label=cut.label,
                status=cut.interval.status,
                low=cut.interval.low,
                high=cut.interval.high,
            )
            for dimension in cuts_block.dimensions
            for cut in dimension.cuts
        )
        if cuts_block is not None
        else ()
    )
    return PropVerdictInputs(
        samples=samples,
        probability=primary.probability.value,
        raw_low=primary.probability.interval.low,
        raw_high=primary.probability.interval.high,
        effective_trials=trials,
        trials_source=trials_source,
        effective_independent_attempts=primary.probability.effective_independent_attempts,
        estimate_status=primary.estimate_status,
        evaluation_status=primary.probability.evaluation_status,
        unmodeled_materialities=tuple(entry.materiality for entry in primary.unmodeled_rules),
        eligibility_status=primary.practical_eligibility.status,
        ruleset_unverified=not ruleset.verified,
        counterfactual_starts=sum(
            1 for item in primary_items if item.attempt.counterfactual_application
        ),
        cost_bound=UPPER_BOUND_COST_LABEL if assumption and assumption.is_upper_bound else None,
        cash_status=primary.cash.status,
        window_start=effective_start,
        window_end=effective_end,
        stress_assessed=stress_block is not None,
        worst_corner=(
            None if stress_scenario is None else stress_scenario.worst_corner.pass_probability
        ),
        stress_to_pass=sum(flip[1] for flip in cell_flips),
        stress_to_fail=sum(flip[2] for flip in cell_flips),
        stress_flip_cells=cell_flips,
        cuts_assessed=(
            cuts_block is not None
            and any(
                dimension.dimension == "calendar_year" and dimension.cuts
                for dimension in cuts_block.dimensions
            )
        ),
        cuts=cuts,
        cuts_disabled=() if cuts_block is None else tuple(cuts_block.disabled_dimensions),
        session_fails_eth=(
            None
            if cuts_block is None or cuts_block.session_fails is None
            else cuts_block.session_fails.eth
        ),
        session_fails_total=(
            None
            if cuts_block is None or cuts_block.session_fails is None
            else cuts_block.session_fails.total_fails
        ),
        match_keys=NullReferenceKeys(
            ruleset_id=ruleset.ruleset_id,
            ruleset_sha256=ruleset.ruleset_sha256,
            window_start=effective_start.isoformat(),
            window_end=effective_end.isoformat(),
            horizon_trading_days=horizon_trading_days,
            execution_mode=execution_mode,
            payout_policy=payout_policy,
            cost_assumption_sha256=None if assumption is None else assumption.sha256,
            participant_profile_sha256=(
                None if participant_profile is None else participant_profile.sha256
            ),
            data_fingerprint=data_fingerprint,
        ),
    )


def run_prop_evaluation(
    config: FuturesRunConfig,
    *,
    ruleset_path: str | Path,
    horizon_trading_days: int,
    execution_mode: ExecutionMode,
    payout_policy: str = "max_eligible",
    cost_assumption: str | Path | None = None,
    participant_profile: ParticipantProfile | None = None,
    scenarios: str = "primary",
    news_dataset: str = "econ_events_v2",
    exchange_fees_dataset: str = "exchange_fees_v1",
    store_root: Path,
    artifacts_root: Path,
    home: Path | None = None,
    overwrite: bool = False,
    stress: StressGrid | None = None,
    cuts: PropCuts | None = None,
    null_reference: str | Path | None = None,
    max_workers: int | None = None,
    _shared: _SharedRun | None = None,
    _prepared: _Prepared | None = None,
    _plan: _EvaluationPlan | None = None,
) -> PropEvaluationResult:
    """Evaluate one ruleset over one futures run's attempt sequence and seal the artifact.

    ``config``/``store_root`` are the run (the signal is prepared once, exactly as ``run_futures``
    prepares it). ``ruleset_path`` is one v2 ruleset file; its exact bytes are copied into the
    artifact and its content hash locks the evaluation id. ``horizon_trading_days`` (H) is the
    analyst's horizon, refused when it is shorter than any phase's own limit. ``execution_mode`` is
    required because practical eligibility depends on it, and ``payout_policy`` is the trader's
    choice between taking every eligible payout and none. ``cost_assumption`` is the PATH of a
    cost-assumption YAML file (``crucible.prop.costs.load_cost_assumption``): the user's explicit,
    unverified statement that prices the exact cost gaps it names, without which the cash statistics
    are ``unavailable``. ``participant_profile`` is the run's declaration of who its account is — a
    flat mapping from classification dimension to value
    (``crucible.data.exchange_fees.ParticipantProfile``), e.g.
    ``{cme_membership_status: non_member, nfa_assessment_eligibility: fcm_member}``. Each fee row
    names the one dimension it needs, so a component the firm charges on top of the commission is
    required-resolvable through the profile: it is required as soon as a component is declared
    ``excluded``, and the profile that priced anything is recorded by its canonical SHA-256 in the
    manifest, the summary and every attempts row.

    ``scenarios``: ``primary`` evaluates the selected ruleset only; ``all`` adds one full
    sensitivity scenario per conflict alternative (ADR-0107 section 7), reported beside the
    primary, never instead of it. ``news_dataset``/``exchange_fees_dataset`` name the versioned
    datasets the rules read (the economic calendar and the exchange/regulatory fee table); their
    content hashes join the evaluation id, and a fee table is only read when a commission excludes
    the fees. ``home``: the Crucible home whose vault declaration is honored (``None``: no home
    declaration — the store's own declaration always is, and the data layer refuses a protected
    read regardless).

    Timing: a pure function of the inputs; the only clock read is the seal's ``created_at``.
    Pessimism: fills come from ``simulate_futures`` inside ``simulate_attempt``, a censored attempt
    is its own class, and an uncovered news window or an unmodeled rule is reported rather than
    assumed away. A prop evaluation is NOT a submission: no trial is recorded.

    ``stress``: an optional :class:`crucible.prop.stress.StressGrid` (C7c, ADR-0110). When it is
    given, every cell of the grid replays the SAME start dates under one worse assumption and the
    artifact gains ``prop_stress.parquet`` plus a ``stress`` block in ``summary.json``; a parameter
    cell re-prepares the signal and is recorded as a C6 trial (a different candidate), while a cost
    or execution cell records none (it is the same candidate). When it is ``None`` -- the default --
    nothing about the artifact changes: no field, no file, no different evaluation id.

    ``max_workers``: how the independent attempts are simulated (ADR-0112). ``None`` (the default)
    runs them in a spawn process pool on every CPU core once there are at least 64 attempts, and in
    the calling process otherwise; ``1`` always runs in-process; ``N >= 2`` always spawns ``N``
    workers. The result is byte-identical for every value: ``pool.map`` merges in start-date order,
    never completion order.

    ``null_reference``: the PATH of a ``prop_null_reference.json`` written by
    :func:`run_prop_null_reference` (C7e, ADR-0114). The summary ALWAYS carries a ``verdict``
    block: without a reference it is ``not_conclusive`` with the blocker ``null_not_assessed``, and
    with one the pass probability is compared against the reference's ``null_bar`` at a
    Bonferroni-adjusted confidence. A reference measured for another ruleset, horizon, execution
    mode, cost assumption, participant profile or data is refused, and so is one whose window is
    not EXACTLY this evaluation's effective window (the first attempt start and the last trade date
    the data holds). The verdict is additive: it changes no other key, but it does
    change ``summary.json`` (and the seal), which is why the schema version is 2.

    ``cuts``: an optional :class:`crucible.prop.cuts.PropCuts` (C7d, ADR-0113). When it is given,
    every baseline attempt gets one label per dimension (calendar year/quarter, causal volatility
    and trend regimes, the session of the terminal event, roll exposure) and the artifact gains
    ``prop_cuts.parquet`` plus a ``cuts`` block in ``summary.json``, and ``attempts.parquet`` gains
    the ``terminal_trade_date`` column. When it is ``None`` — the default — nothing about the
    artifact changes (the PR #42 golden stays byte-identical). Cuts run on the baseline only, never
    crossed with a stress grid, and there is no threshold and no verdict.
    """
    _refuse_options(
        horizon_trading_days=horizon_trading_days,
        execution_mode=execution_mode,
        payout_policy=payout_policy,
        scenarios_requested=scenarios,
    )
    shared = (
        _shared
        if _shared is not None
        else _SharedRun(
            config,
            store_root=store_root,
            artifacts_root=artifacts_root,
            home=home,
            horizon_trading_days=horizon_trading_days,
            execution_mode=execution_mode,
            payout_policy=payout_policy,
            cost_assumption=cost_assumption,
            participant_profile=participant_profile,
            scenarios=scenarios,
            news_dataset=news_dataset,
            exchange_fees_dataset=exchange_fees_dataset,
            overwrite=overwrite,
            stress=stress,
            cuts=cuts,
            null_reference=null_reference,
            max_workers=max_workers,
            prepared=_prepared,
            plan=_plan,
        )
    )
    try:
        return _evaluate_ruleset(shared, ruleset_path=ruleset_path)
    finally:
        if _shared is None:
            shared.close()


def _evaluate_ruleset(shared: _SharedRun, *, ruleset_path: str | Path) -> PropEvaluationResult:
    """Evaluate one ruleset on the shared run preparation and seal its own artifact."""
    config = shared.config
    horizon_trading_days = shared.horizon_trading_days
    execution_mode = shared.execution_mode
    payout_policy = shared.payout_policy
    participant_profile = shared.participant_profile
    scenarios = shared.scenarios
    news_dataset = shared.news_dataset
    exchange_fees_dataset = shared.exchange_fees_dataset
    store_root = shared.store_root
    artifacts_root = shared.artifacts_root
    overwrite = shared.overwrite
    stress = shared.stress
    cuts = shared.cuts
    null_reference = shared.null_reference
    prepared = shared.prepared
    calendar = shared.calendar
    plan = shared.plan
    ruleset_file = Path(ruleset_path)
    try:
        ruleset_bytes = ruleset_file.read_bytes()
    except OSError as exc:
        msg = f"cannot read ruleset {ruleset_file}: {exc}"
        raise DataQualityError(msg).at(path=str(ruleset_file)) from exc
    ruleset = load_ruleset(ruleset_file)
    superseded = superseded_from_identities(
        ruleset_file,
        ruleset.ruleset_id,
        ruleset.version,
        shared.superseded_identities(ruleset_file),
    )
    superseded_block: dict[str, object] | None = None
    if superseded is not None:
        superseded_block = {
            "ruleset_id": ruleset.ruleset_id,
            "version": ruleset.version,
            "superseded_by_version": superseded.superseded_by_version,
            "superseded_by_file": superseded.superseded_by.name,
            "note": (
                "this ruleset file is superseded by a newer version; the evaluation still ran "
                "because an account may have been bought under these rules, but the newer version "
                "is the current one"
            ),
        }
    roots = {instrument.root for instrument in ruleset.instruments}
    if config.root not in roots:
        msg = (
            f"ruleset {ruleset.ruleset_id} v{ruleset.version} does not trade {config.root}: its "
            f"instruments are {sorted(roots)}. The attempt would apply one root's rules to "
            "another root's bars"
        )
        raise ConfigurationError(msg)
    chosen = scenario_list(ruleset)
    if scenarios == "primary":
        chosen = [item for item in chosen if item.is_primary]
    if not chosen or chosen[0].scenario_id != PRIMARY_SCENARIO_ID:
        msg = "the scenario list must start with the primary scenario"
        raise DataQualityError(msg)
    _refuse_horizon(ruleset, plan, horizon_trading_days, calendar)

    # the auxiliary datasets: the calendar is always read (its coverage labels every attempt); the
    # fee table only when a component is charged on top of the commission
    shared.ensure_aux()
    assumption = shared.assumption
    store = shared.store
    assert store is not None
    calendar_coverage = shared.calendar_coverage
    assert calendar_coverage is not None
    event_types = calendar_event_types(item.ruleset for item in chosen)
    start_ns = _midnight_ns(config.window.start)
    end_ns = _midnight_ns(plan.trade_dates[-1]) + _NS_PER_DAY
    news_events = _news_events(store, news_dataset, event_types, start_ns, end_ns)
    news_coverage: Coverage = covered_intervals(calendar_coverage, event_types)
    news_gaps = _calendar_gaps(calendar_coverage, event_types, start_ns, end_ns)
    needs_fees = _needs_exchange_fees(item.ruleset for item in chosen)
    fee_source = shared.fee_source(needs_fees)
    fees_hash = shared.fees_hash() if fee_source is not None else None
    news_hash = shared.news_hash()
    _refuse_missing_profile(
        (item.ruleset for item in chosen), selected=chosen[0].ruleset, value=participant_profile
    )

    run_basis = shared.run_basis
    run_id = shared.run_id
    basis = evaluation_basis(
        run_basis=run_basis,
        ruleset_sha256=ruleset.ruleset_sha256,
        horizon_trading_days=horizon_trading_days,
        execution_mode=execution_mode,
        payout_policy=payout_policy,
        cost_assumption=assumption,
        scenarios_requested=scenarios,
        news_dataset=news_dataset,
        news_hash=news_hash or "",
        exchange_fees_dataset=exchange_fees_dataset,
        exchange_fees_hash=fees_hash or "",
        participant_profile_sha256=(
            None if participant_profile is None else participant_profile.sha256
        ),
        stress_hash="" if stress is None else grid_sha256(stress),
        cuts_hash="" if cuts is None else prop_cuts_sha256(cuts),
    )
    evaluation_id = evaluation_id_of(basis)
    evaluation_dir = artifacts_root / evaluation_id
    prior = read_seal(evaluation_dir) if evaluation_dir.is_dir() else None

    cost_schedule = shared.cost_schedule
    execution_policy_now = shared.execution_policy

    contexts: dict[int, _AttemptInputs] = {}
    frames_cache: dict[int, tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame, pl.DataFrame]] = {}
    if shared._context is not None:
        contexts[id(prepared)] = shared._context

    def runner_frames(
        prepared_now: _Prepared,
    ) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame, pl.DataFrame]:
        cached = frames_cache.get(id(prepared_now))
        if cached is None:
            cached = (
                shared.baseline_frames()
                if prepared_now is prepared
                else _runner_frames(prepared_now)
            )
            frames_cache[id(prepared_now)] = cached
        return cached

    def make_runner(scenario: RulesetScenario, prepared_now: _Prepared) -> _CellRunner:
        """The attempt-sequence runner for one scenario over one prepared run."""
        bars_now, targets_now, rolls_now, raw_now = runner_frames(prepared_now)
        context = contexts.get(id(prepared_now))
        if context is None:
            context = _build_attempt_inputs(
                bars=bars_now,
                targets=targets_now,
                rolls=rolls_now,
                raw=raw_now,
                calendar=prepared_now.calendar,
                spec=prepared_now.spec,
                costs=cost_schedule,
                policy=execution_policy_now,
            )
            contexts[id(prepared_now)] = context
            if prepared_now is prepared:
                shared._context = context
        return _CellRunner(
            scenario=scenario,
            plan=plan,
            spec=prepared_now.spec,
            targets=targets_now,
            rolls=rolls_now,
            raw=raw_now,
            bars_now=bars_now,
            calendar=calendar,
            costs=cost_schedule,
            policy=execution_policy_now,
            payout_policy=payout_policy,
            execution_mode=execution_mode,
            news_events=news_events,
            news_coverage=news_coverage,
            fee_source=fee_source,
            cost_assumption=assumption,
            profile=participant_profile,
            context=context,
        )

    classifications: list[_Classified] = []

    def runners_for_prepared() -> list[_CellRunner]:
        return [make_runner(scenario, prepared) for scenario in chosen]

    session = shared.attempt_session()
    bundle = _RulesetPoolInputs(
        scenarios=tuple(chosen),
        news_events=news_events,
        news_coverage=news_coverage,
        needs_fees=needs_fees,
    )
    tasks = [(i, start, None) for i in range(len(chosen)) for start in plan.start_dates]
    attempts = session.simulate(runners_for_prepared, tasks, bundle)
    for (scenario_index, start, _), attempt in zip(tasks, attempts, strict=True):
        scenario = chosen[scenario_index]
        classifications.append(
            _Classified(
                scenario=scenario,
                start=start,
                horizon_end=plan.horizon_end[start],
                complete=plan.is_complete(start),
                outcome=classify_attempt(attempt, complete=plan.is_complete(start)),
                attempt=attempt,
            )
        )

    built = [
        _scenario_summary(
            scenario,
            [item for item in classifications if item.scenario.scenario_id == scenario.scenario_id],
            evaluation_id=evaluation_id,
            horizon_trading_days=horizon_trading_days,
            execution_mode=execution_mode,
            cost_assumption=None if assumption is None else assumption.name,
            cost_bound=None if assumption is None else assumption.cost_bound,
            resamples=config.statistics.resamples,
            confidence=config.statistics.confidence,
        )
        for scenario in chosen
    ]
    summaries = [summary for summary, _ in built]
    primary_samples = built[0][1]
    reference = None if null_reference is None else load_null_reference(Path(null_reference))
    stress_block: PropStress | None = None
    stress_rows: list[tuple[str, StressCell, Mapping[dt.date, CellObservation]]] = []
    if stress is not None:
        stress_block, stress_rows = _run_stress_grid(
            stress=stress,
            chosen=chosen,
            plan=plan,
            prepared=prepared,
            make_runner=make_runner,
            summaries=summaries,
            classifications=classifications,
            config=config,
            store_root=store_root,
            artifacts_root=artifacts_root,
            evaluation_id=evaluation_id,
            horizon_trading_days=horizon_trading_days,
            resamples=config.statistics.resamples,
            confidence=config.statistics.confidence,
            session_hash=_session_table_hash(calendar),
            session=session,
            bundle=bundle,
            runners=runners_for_prepared,
        )
    cuts_block: PropCutsReport | None = None
    cuts_frame_now: pl.DataFrame | None = None
    if cuts is not None:
        primary_items = [
            item for item in classifications if item.scenario.scenario_id == PRIMARY_SCENARIO_ID
        ]
        closes = shared.cuts_closes()
        observations = _cut_observations(
            primary_items,
            cuts=cuts,
            calendar=calendar,
            bar_seconds=config.fidelity.bar_seconds,
            closes=closes,
            rolls=prepared.rolls,
        )
        cuts_block = _cuts_report(
            observations,
            cuts=cuts,
            primary=summaries[0],
            evaluation_id=evaluation_id,
            horizon_trading_days=horizon_trading_days,
            resamples=config.statistics.resamples,
            confidence=config.statistics.confidence,
            unverified_ruleset=not ruleset.verified,
            counterfactual_starts=sum(
                1 for item in primary_items if item.attempt.counterfactual_application
            ),
        )
        cuts_frame_now = cuts_frame(cuts_block)
    primary_items = [
        item for item in classifications if item.scenario.scenario_id == PRIMARY_SCENARIO_ID
    ]
    # the window the evaluation actually runs: the first attempt start and the last trade date
    # present in the data (a requested window may reach past the data, and no attempt can start
    # before the series does). The null reference records these same two dates.
    effective_start = plan.start_dates[0]
    effective_end = plan.trade_dates[-1]
    verdict = PropVerdictDocument.model_validate(
        prop_verdict(
            _verdict_inputs(
                primary=summaries[0],
                samples=primary_samples,
                primary_items=primary_items,
                stress_block=stress_block,
                cuts_block=cuts_block,
                config=config,
                ruleset=ruleset,
                execution_mode=execution_mode,
                horizon_trading_days=horizon_trading_days,
                payout_policy=payout_policy,
                effective_start=effective_start,
                effective_end=effective_end,
                assumption=assumption,
                participant_profile=participant_profile,
                data_fingerprint=_data_fingerprint(prepared.refs),
                artifacts_root=artifacts_root,
                effective_trials=shared.effective_trials(config.run.family),
            ),
            reference,
        ).document()
    )
    summary = PropEvaluationSummary(
        schema_version=SCHEMA_VERSION,
        kind=KIND,
        evaluation_id=evaluation_id,
        run_id=run_id,
        candidate_id=candidate_id(config),
        trial_family=config.run.family,
        root=config.root,
        window={
            "start": config.window.start.isoformat(),
            "end": config.window.end.isoformat(),
            "last_trade_date": plan.trade_dates[-1].isoformat(),
        },
        horizon_trading_days=horizon_trading_days,
        execution_mode=execution_mode,
        payout_policy=payout_policy,
        cost_assumption=(
            None
            if assumption is None
            else PropCostAssumption(
                name=assumption.name,
                kind=assumption.kind,
                sha256=assumption.sha256,
                provided_by=assumption.provided_by,
                status=assumption.status,
                description=assumption.description,
                evidence=assumption.evidence,
                source_path=assumption.source_path,
                roots=list(assumption.roots),
                unused_roots=list(assumption.unused_roots(sorted(roots))),
                priced_components=sorted(
                    {
                        charge.component
                        for item in classifications
                        for charge in item.attempt.commissions.components
                        if charge.status == "assumption"
                    }
                ),
                remaining_gaps=sorted(
                    {gap for item in classifications for gap in item.attempt.commissions.cost_gaps}
                ),
            )
        ),
        cost_components=_cost_components_document(classifications),
        cost_bound=(
            UPPER_BOUND_COST_LABEL if assumption is not None and assumption.is_upper_bound else None
        ),
        comparability_note=(
            UPPER_BOUND_COMPARABILITY_NOTE
            if assumption is not None and assumption.is_upper_bound
            else None
        ),
        promotions_applied=sorted(
            {entry for item in classifications for entry in item.attempt.promotions_applied}
        ),
        promotions_not_applied=sorted(
            {
                reason
                for scenario in chosen
                for reason in resolve_promotions(scenario.ruleset, participant_profile)[
                    1
                ].not_applied
            }
        ),
        participant_profile=(
            None if participant_profile is None else participant_profile.as_mapping()
        ),
        participant_profile_sha256=(
            None if participant_profile is None else participant_profile.sha256
        ),
        scenarios_requested=_scenario_mode(scenarios),
        start_dates={
            "count": len(plan.start_dates),
            "first": plan.start_dates[0].isoformat(),
            "last": plan.start_dates[-1].isoformat(),
            "last_trade_date": plan.trade_dates[-1].isoformat(),
        },
        ruleset=PropRulesetReference(
            ruleset_id=ruleset.ruleset_id,
            version=ruleset.version,
            ruleset_sha256=ruleset.ruleset_sha256,
            verification_status=ruleset.verification.status,
            unverified=not ruleset.verified,
            as_of=ruleset.as_of.isoformat(),
            effective_from=ruleset.effective_from.isoformat(),
            effective_to=(
                None if ruleset.effective_to is None else ruleset.effective_to.isoformat()
            ),
            file=ruleset_file.name,
        ),
        news=PropNewsCoverage(
            dataset=news_dataset,
            content_hash=news_hash,
            event_types=list(event_types),
            events_in_window=len(news_events),
            unknown_time_events=sorted(
                event.event_id for event in news_events if not event.time_known
            ),
            covered_intervals=[[low, high] for low, high in news_coverage],
            gaps=news_gaps,
        ),
        exchange_fees=(
            None
            if fee_source is None
            else {
                "dataset": exchange_fees_dataset,
                "content_hash": fees_hash or "",
            }
        ),
        scenarios=summaries,
        verdict=verdict,
        not_a_submission=True,
        source_note=_SOURCE_NOTE,
    )

    frame = attempts_frame(
        classifications,
        horizon_trading_days,
        calendar=calendar if cuts is not None else None,
        bar_seconds=config.fidelity.bar_seconds,
    )
    stress_frame_now = None if stress_block is None else stress_frame(stress_rows)
    _replace(evaluation_dir, overwrite)
    write_result_parquet(frame, evaluation_dir / "attempts.parquet")
    if stress_frame_now is not None:
        write_result_parquet(stress_frame_now, evaluation_dir / STRESS_RESULT_FILE)
    if cuts_frame_now is not None:
        write_result_parquet(cuts_frame_now, evaluation_dir / CUTS_RESULT_FILE)
    payload = summary.model_dump(mode="json")
    if stress_block is not None:
        # the stress block is added to the PAYLOAD, not to the summary model: a run without
        # ``--stress`` must keep exactly the bytes it wrote before this option existed
        payload["stress"] = stress_block.model_dump(mode="json")
    if cuts_block is not None:
        # the cuts block is added to the PAYLOAD, not to the summary model: a run without
        # ``--cuts`` must keep exactly the bytes it wrote before this option existed (ADR-0113)
        cuts_payload = cuts_block.model_dump(mode="json")
        if cuts_block.session_fails is None:
            # session.enabled: false removes the session block from the artifact, not nulls it
            cuts_payload.pop("session_fails", None)
        if not cuts_block.disabled_dimensions:
            # all-enabled output is unchanged: the key appears only when something was disabled
            cuts_payload.pop("disabled_dimensions", None)
        payload["cuts"] = cuts_payload
    if superseded_block is not None:
        # added ONLY when the file is superseded (ADR-0119): a current-version artifact keeps
        # exactly the bytes it wrote before this notice existed
        payload["superseded"] = superseded_block
    (evaluation_dir / "summary.json").write_text(
        json.dumps(payload, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (evaluation_dir / "ruleset.yaml").write_bytes(ruleset_bytes)
    manifest: dict[str, object] = {
        "kind": KIND,
        "schema_version": SCHEMA_VERSION,
        "evaluation_id": evaluation_id,
        "evaluation_basis": basis,
        "evaluation_version": EVALUATION_VERSION,
        "run_id": run_id,
        "run_id_basis": run_basis,
        "run_schema_version": RUN_SCHEMA_VERSION,
        "config_hash": futures_config_hash(config),
        "candidate_id": candidate_id(config),
        "trial_family": config.run.family,
        "run_name": config.run.name,
        "root": config.root,
        "window": summary.window,
        "datasets": {role: _ref_document(prepared.refs[role]) for role in sorted(prepared.refs)},
        "horizon": {
            "trading_days": horizon_trading_days,
            "calendar_days": "converted per start date with the CME session calendar",
            "block_length_policy": BLOCK_LENGTH_POLICY,
        },
        "execution_mode": execution_mode,
        "payout_policy": payout_policy,
        "cost_assumption": (
            None if assumption is None else summary.model_dump(mode="json")["cost_assumption"]
        ),
        "cost_bound": summary.model_dump(mode="json")["cost_bound"],
        "comparability_note": summary.model_dump(mode="json")["comparability_note"],
        "cost_components": summary.model_dump(mode="json")["cost_components"],
        "promotions_applied": summary.model_dump(mode="json")["promotions_applied"],
        "promotions_not_applied": summary.model_dump(mode="json")["promotions_not_applied"],
        "participant_profile": summary.model_dump(mode="json")["participant_profile"],
        "participant_profile_sha256": summary.model_dump(mode="json")["participant_profile_sha256"],
        "scenarios_requested": scenarios,
        "ruleset": {
            "file": ruleset_file.name,
            "ruleset_id": ruleset.ruleset_id,
            "version": ruleset.version,
            "ruleset_sha256": ruleset.ruleset_sha256,
            "verification_status": ruleset.verification.status,
            "unverified": not ruleset.verified,
            "as_of": ruleset.as_of.isoformat(),
            "effective_from": ruleset.effective_from.isoformat(),
            "effective_to": (
                None if ruleset.effective_to is None else ruleset.effective_to.isoformat()
            ),
        },
        "news": {
            "dataset": news_dataset,
            "content_hash": news_hash,
            "event_types": list(event_types),
        },
        "exchange_fees": summary.exchange_fees,
        "start_dates": summary.start_dates,
        "attempts": frame.height,
        "bootstrap": {
            "statistics": list(STATISTICS),
            "block_length_policy": BLOCK_LENGTH_POLICY,
            "rng": BOOTSTRAP_RNG,
            "seeds": {name: bootstrap_seed(evaluation_id, name) for name in STATISTICS},
        },
        "files": (
            sorted(
                RESULT_FILES
                + ((STRESS_RESULT_FILE,) if stress_block is not None else ())
                + ((CUTS_RESULT_FILE,) if cuts_block is not None else ())
            )
        ),
        "trial_recorded": False,
        "not_a_submission": (
            "a prop evaluation evaluates an existing candidate: it records no trial and changes "
            "neither submission_count nor total_trials (ADR-0107 section 6)"
        ),
        "source_note": _SOURCE_NOTE,
    }
    if stress_block is not None:
        # the stress block is in the manifest ONLY when a grid was given: a run without
        # --stress keeps the manifest (and the artifact id) it had before C7c (ADR-0110)
        manifest["stress"] = {
            "grid_sha256": stress_block.grid_sha256,
            "result_file": STRESS_RESULT_FILE,
            "cells": sum(len(scenario.cells) for scenario in stress_block.scenarios),
            "parameter_trials_recorded": stress_block.parameter_neighbourhood.trials_recorded,
            "source_note": stress_block.source_note,
        }
    if cuts_block is not None:
        # the cuts block is in the manifest ONLY when a definition was given: a run without
        # --cuts keeps the manifest (and the artifact id) it had before C7d (ADR-0113)
        cuts_manifest: dict[str, object] = {
            "cuts_sha256": cuts_block.cuts_sha256,
            "result_file": CUTS_RESULT_FILE,
            "min_attempts": cuts_block.min_attempts,
            "dimensions": [dimension.dimension for dimension in cuts_block.dimensions],
            "source_note": cuts_block.source_note,
        }
        if cuts_block.disabled_dimensions:
            cuts_manifest["disabled_dimensions"] = list(cuts_block.disabled_dimensions)
        manifest["cuts"] = cuts_manifest
    if superseded_block is not None:
        # only when superseded (ADR-0119), so a current-version artifact keeps its exact bytes
        manifest["superseded"] = superseded_block
    write_manifest(evaluation_dir, manifest)
    artifact_id = seal_artifact(evaluation_dir, prior=prior)
    return PropEvaluationResult(
        evaluation_dir=evaluation_dir,
        evaluation_id=evaluation_id,
        artifact_id=artifact_id,
        summary=payload,
    )


def run_prop_evaluations(
    config: FuturesRunConfig,
    *,
    ruleset_paths: Sequence[str | Path],
    horizon_trading_days: int,
    execution_mode: ExecutionMode,
    payout_policy: str = "max_eligible",
    cost_assumption: str | Path | None = None,
    participant_profile: ParticipantProfile | None = None,
    scenarios: str = "primary",
    news_dataset: str = "econ_events_v2",
    exchange_fees_dataset: str = "exchange_fees_v1",
    store_root: Path,
    artifacts_root: Path,
    home: Path | None = None,
    overwrite: bool = False,
    stress: StressGrid | None = None,
    cuts: PropCuts | None = None,
    null_reference: str | Path | None = None,
    max_workers: int | None = None,
) -> PropEvaluationBatchResult:
    """Evaluate several rulesets over ONE futures run and seal one artifact per ruleset (ADR-0123).

    The run's preparation (``import_prepared_run``, the session calendar and evaluation plan, the
    calendar coverage, the cost assumption and hash, the run basis/id, the slim runner frames and
    the shared attempt context) is done ONCE, and one process pool is reused by every ruleset and
    stress cell. Every ruleset still makes every check ``run_prop_evaluation`` makes and writes its
    own sealed ``PRP-<16 hex>/`` artifact with the same id and bytes as the single call (only the
    seal's ``created_at`` is a clock). A ruleset that is refused is reported in its
    :class:`PropEvaluationOutcome` with its error; the other rulesets still run and seal, and the
    caller sees ``not batch.ok`` (the CLI exits non-zero). Only a failure of the shared run itself
    (options, vault guard, prepared data or shared auxiliary input) raises.

    ``max_workers`` has the same meaning as in :func:`run_prop_evaluation`; ``1`` runs in-process,
    ``N >= 2`` uses one spawn pool of ``N`` workers for the whole batch, and ``None`` decides from
    the attempt count exactly as the single call does. Units, timing and pessimism are the single
    call's: the only wall-clock read is each artifact's ``created_at``, and a refused ruleset never
    changes another's numbers.
    """
    _refuse_options(
        horizon_trading_days=horizon_trading_days,
        execution_mode=execution_mode,
        payout_policy=payout_policy,
        scenarios_requested=scenarios,
    )
    paths = tuple(Path(path) for path in ruleset_paths)
    if not paths:
        msg = (
            "run_prop_evaluations needs at least one ruleset path: pass one or more ruleset YAML "
            "files (--ruleset FILE)"
        )
        raise ConfigurationError(msg)
    shared = _SharedRun(
        config,
        store_root=store_root,
        artifacts_root=artifacts_root,
        home=home,
        horizon_trading_days=horizon_trading_days,
        execution_mode=execution_mode,
        payout_policy=payout_policy,
        cost_assumption=cost_assumption,
        participant_profile=participant_profile,
        scenarios=scenarios,
        news_dataset=news_dataset,
        exchange_fees_dataset=exchange_fees_dataset,
        overwrite=overwrite,
        stress=stress,
        cuts=cuts,
        null_reference=null_reference,
        max_workers=max_workers,
    )
    outcomes: list[PropEvaluationOutcome] = []
    try:
        for path in paths:
            shared.clear_rule_day_cache()
            try:
                result = _evaluate_ruleset(shared, ruleset_path=path)
            except CrucibleError as exc:
                outcomes.append(
                    PropEvaluationOutcome(
                        ruleset_path=path,
                        status="refused",
                        refusal=PropEvaluationRefusal(
                            code=exc.code,
                            type=type(exc).__name__,
                            message=str(exc),
                            location=dict(exc.location or {}),
                        ),
                    )
                )
            else:
                outcomes.append(
                    PropEvaluationOutcome(
                        ruleset_path=path,
                        status="evaluated",
                        result=result,
                    )
                )
    finally:
        shared.close()
    return PropEvaluationBatchResult(outcomes=tuple(outcomes))


NULL_REFERENCE_SOURCE_NOTE = (
    "The null bar is the MAXIMUM pass probability over the null probe's risk grid x seeds: the "
    "best result a zero-edge strategy reached at any risk size under this ruleset, window, "
    "horizon, execution mode, cost assumption, participant profile and data. It is deliberately "
    "conservative -- there is no risk matching and no quantile choice (ADR-0114 section 4)."
)
"""Recorded verbatim in the null reference."""


@dataclass(frozen=True, slots=True)
class NullProbeCell:
    """One cell of the null probe's grid: a risk fraction, a seed and the run that is that cell."""

    risk_fraction: str
    seed: int
    config: FuturesRunConfig


def _preparation_key(config: FuturesRunConfig) -> str:
    """What ``import_prepared_run`` reads: the config minus execution and run identity.

    Used by the null reference to prepare one cell's run once for every risk fraction that asks
    for the same signal seed: the probe's execution brackets and run name do not enter the
    prepared bars, targets, rolls or raw bars.
    """
    dumped = config.model_dump(mode="json", exclude={"execution", "run"})
    return hashlib.sha256(json.dumps(dumped, sort_keys=True).encode("utf-8")).hexdigest()


def run_prop_null_reference(
    cells: Sequence[NullProbeCell],
    *,
    ruleset_path: str | Path,
    horizon_trading_days: int,
    execution_mode: ExecutionMode,
    payout_policy: str = "max_eligible",
    cost_assumption: str | Path | None = None,
    participant_profile: ParticipantProfile | None = None,
    scenarios: str = "primary",
    news_dataset: str = "econ_events_v2",
    exchange_fees_dataset: str = "exchange_fees_v1",
    store_root: Path,
    artifacts_root: Path,
    home: Path | None = None,
    max_workers: int | None = None,
) -> NullReference:
    """Measure the null bar: one full evaluation per (risk, seed) cell, then the maximum.

    ``cells`` is the probe's grid, built by the caller from ``null_probe_config`` (which owns the
    account, the 1R bracket and the signal); this function refuses cells with different windows or
    roots, because one reference speaks for one firm file and one window. Every cell is a normal
    evaluation inside a scratch directory that is removed afterwards: the artifact of this function
    is the reference document, and the 60 evaluations it costs are not kept (the note's ~60 x 70 s).
    The result is deterministic: cells keep the caller's order, no wall-clock value is recorded and
    the bar is the first maximum in that order.

    Preparation is reused across cells that differ only in their execution brackets and run name
    (the risk fractions of one seed): their prepared bars, targets, rolls and raw bars are the
    same, so ``import_prepared_run`` runs once per distinct preparation (ADR-0123), with at most
    one prepared copy alive at a time.

    ``null_bar`` is the maximum pass probability over every cell (``None`` cells -- no complete
    start -- cannot be the bar). The artifact records the ruleset, the EFFECTIVE window (the first
    attempt start and the last trade date the data holds, which may be narrower than the cells'
    requested window), H, the mode, the cost-assumption hash, the participant profile and the data
    fingerprint, which ``prop_verdict`` refuses to compare against any other evaluation.
    """
    if not cells:
        msg = (
            "a null reference needs at least one (risk, seed) cell: with none there is no bar to "
            "compare a strategy with"
        )
        raise ConfigurationError(msg)
    base = cells[0].config
    for cell in cells[1:]:
        other = cell.config
        if (
            other.window.start != base.window.start
            or other.window.end != base.window.end
            or other.root != base.root
        ):
            msg = (
                f"null-probe cell (risk {cell.risk_fraction}, seed {cell.seed}) runs "
                f"{other.root} {other.window.start}..{other.window.end}, but the first cell runs "
                f"{base.root} {base.window.start}..{base.window.end}: one reference speaks for one "
                "instrument and one window"
            )
            raise ConfigurationError(msg)
    ruleset = load_ruleset(Path(ruleset_path))
    records_by_index: list[NullReferenceCell | None] = [None] * len(cells)
    groups: dict[str, list[int]] = {}
    for index, cell in enumerate(cells):
        groups.setdefault(_preparation_key(cell.config), []).append(index)
    fingerprint: str | None = None
    effective_start: str | None = None
    effective_end: str | None = None
    scratch_root = Path(tempfile.mkdtemp(prefix="crucible-prop-null-"))
    try:
        for indices in groups.values():
            first = cells[indices[0]]
            refuse_protected_window(
                root=first.config.root,
                start=first.config.window.start,
                end=first.config.window.end,
                store_root=store_root,
                home=home,
                what=f"the prop evaluation of {first.config.run.name!r}",
            )
            prepared = import_prepared_run(first.config, store_root)
            plan = _evaluation_plan(prepared, prepared.calendar, horizon_trading_days)
            try:
                for index in indices:
                    cell = cells[index]
                    result = run_prop_evaluation(
                        cell.config,
                        ruleset_path=ruleset_path,
                        horizon_trading_days=horizon_trading_days,
                        execution_mode=execution_mode,
                        payout_policy=payout_policy,
                        cost_assumption=cost_assumption,
                        participant_profile=participant_profile,
                        scenarios=scenarios,
                        news_dataset=news_dataset,
                        exchange_fees_dataset=exchange_fees_dataset,
                        store_root=store_root,
                        artifacts_root=scratch_root,
                        home=home,
                        overwrite=True,
                        max_workers=max_workers,
                        _prepared=prepared,
                        _plan=plan,
                    )
                    summary = result.summary
                    entries = summary["scenarios"]
                    assert isinstance(entries, list)
                    primary = cast("Mapping[str, object]", entries[0])
                    probability = cast("Mapping[str, object]", primary["probability"])
                    records_by_index[index] = NullReferenceCell(
                        risk_fraction=cell.risk_fraction,
                        seed=cell.seed,
                        pass_probability=cast("float | None", probability["value"]),
                        starts=cast("int", primary["starts"]),
                        complete_starts=cast("int", primary["complete_starts"]),
                    )
                    if fingerprint is None:
                        manifest = json.loads(
                            (result.evaluation_dir / "manifest.json").read_text(encoding="utf-8")
                        )
                        datasets = cast("Mapping[str, Mapping[str, object]]", manifest["datasets"])
                        fingerprint = _fingerprint_of(
                            (role, cast("str", entry["content_hash"]))
                            for role, entry in datasets.items()
                        )
                    if effective_start is None:
                        # the window the cell's evaluation actually ran, not the one its config
                        # asked for
                        starts = cast("Mapping[str, object]", summary["start_dates"])
                        window = cast("Mapping[str, object]", summary["window"])
                        effective_start = cast("str", starts["first"])
                        effective_end = cast("str", window["last_trade_date"])
            finally:
                del prepared
    finally:
        shutil.rmtree(scratch_root, ignore_errors=True)
    records: list[NullReferenceCell] = []
    for record in records_by_index:
        assert record is not None
        records.append(record)
    assert fingerprint is not None  # the loop ran at least once
    assert effective_start is not None  # the loop ran at least once
    assert effective_end is not None  # the loop ran at least once
    bar, best = null_bar_of(records)
    assumption = None if cost_assumption is None else load_cost_assumption(Path(cost_assumption))
    return NullReference(
        kind="prop_null_reference",
        schema_version=NULL_REFERENCE_SCHEMA_VERSION,
        ruleset=NullReferenceRuleset(
            ruleset_id=ruleset.ruleset_id, version=ruleset.version, sha256=ruleset.ruleset_sha256
        ),
        window=NullReferenceWindow(start=effective_start, end=effective_end),
        horizon_trading_days=horizon_trading_days,
        execution_mode=execution_mode,
        payout_policy=payout_policy,
        cost_assumption_sha256=None if assumption is None else assumption.sha256,
        participant_profile_sha256=(
            None if participant_profile is None else participant_profile.sha256
        ),
        data_fingerprint=fingerprint,
        risks=list(dict.fromkeys(cell.risk_fraction for cell in cells)),
        seeds=list(dict.fromkeys(cell.seed for cell in cells)),
        cells=records,
        null_bar=bar,
        null_bar_cell={"risk_fraction": best.risk_fraction, "seed": best.seed},
        source_note=NULL_REFERENCE_SOURCE_NOTE,
    )


__all__ = [
    "BLOCK_LENGTH_POLICY",
    "CONDITIONAL_PASS_PROBABILITY",
    "CUTS_RESULT_FILE",
    "EVALUATION_BATCH_KIND",
    "EVALUATION_BATCH_SCHEMA_VERSION",
    "EVALUATION_PREFIX",
    "EVALUATION_VERSION",
    "KIND",
    "NULL_REFERENCE_SOURCE_NOTE",
    "OUTCOMES",
    "PASS_PROBABILITY",
    "PROP_ATTEMPTS_SCHEMA",
    "PROP_ATTEMPTS_TERMINAL_SCHEMA",
    "PROP_CUTS_SCHEMA",
    "PROP_STRESS_SCHEMA",
    "RESULT_FILES",
    "SCHEMA_VERSION",
    "STRESS_RESULT_FILE",
    "STRESS_RESULT_FILES",
    "NullProbeCell",
    "PropCutsReport",
    "PropEvaluationBatchResult",
    "PropEvaluationOutcome",
    "PropEvaluationRefusal",
    "PropEvaluationResult",
    "PropEvaluationSummary",
    "PropScenarioSummary",
    "PropStress",
    "PropStressCell",
    "PropVerdictDocument",
    "attempts_frame",
    "calendar_event_types",
    "classify_attempt",
    "covered_intervals",
    "cuts_frame",
    "evaluation_basis",
    "evaluation_id_of",
    "numeric_parameters",
    "parameter_variant",
    "prop_block_length",
    "prop_cuts_json_schema",
    "prop_evaluation_json_schema",
    "prop_stress_json_schema",
    "run_prop_evaluation",
    "run_prop_evaluations",
    "run_prop_null_reference",
    "stress_frame",
]

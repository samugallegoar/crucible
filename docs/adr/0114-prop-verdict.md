# ADR-0114: A concrete prop verdict, measured against a zero-edge null bar

- **Status**: accepted
- **Date**: 2026-12-05
- **Depends on**: ADR-0068 (the product verdict vocabulary), ADR-0107 (attempts and statistics),
  ADR-0110 (stress), ADR-0111 (the null probe), ADR-0113 (cuts), ADR-0104 (effective trials)

## Context

A prop evaluation reports a conditional pass probability, its interval, its labels, a stress grid
and cuts. It never says what those numbers add up to: a researcher must judge by hand whether a
pass probability is more than what a zero-edge strategy gets under the same firm's rules. Every
futures path refuses a verdict "before milestone C7"
(`futures_document.verdict_document`, `robustness_not_assessed`). C7e is the pre-registered,
mechanical judgement, and C7 binds it: no definitive verdict while material rules are unmodelled
or unverified.

The vocabulary already exists (`crucible/product/summary.py`, ADR-0068): the levels
`some_evidence | not_conclusive | no_edge_detected`, the `Flag(code, text)` pair, named thresholds,
and a wording that never says a strategy works. It must be REUSED, not re-invented.

## Decision

1. **The shared vocabulary moves down, never sideways.** `product` sits ABOVE `prop` in the
   layering contract, so `prop` may not import it. `Flag`, `VERDICT_LEVELS` and `verdict_rank` move
   into `crucible/core/types.py` (the kernel); the product summary, the futures document
   (`VERDICT_VOCABULARY = VERDICT_LEVELS`) and the prop verdict all read that one definition. No
   second list of levels or second `Flag` type exists.
2. **Where.** `crucible/prop/verdict.py` holds a pure function, `prop_verdict(inputs, reference)`,
   that takes the evaluation's summary pieces plus an optional null reference and returns the level,
   the text, the blockers, the flags and every number it compared. `crucible/prop/null_reference.py`
   holds the null reference's document, its deterministic file I/O and the match check.
   `crucible/prop/report.py` renders the report from the artifact. The experiment layer
   (`futures_prop.py`) owns the runner that measures a reference and the wiring that attaches the
   verdict.
3. **The null bar.** The reference measures the null probe (ADR-0111) over a risk grid (default
   `{0.0025, 0.005, 0.01}`) x N seeds (default 20, seeds 1..N); `null_bar` is the MAXIMUM pass
   probability over every cell. A strategy must beat the luckiest zero-edge configuration at any
   risk size. No risk matching and no quantile: with 60 cells the maximum is a deliberately high
   bar, which is the conservative direction (AGENTS.md section 1.4). A cell with no complete start
   is recorded but cannot be the bar; no measured cell refuses the reference.
4. **Matching is exact except the window.** The reference records the ruleset id and content hash,
   the horizon, the execution mode, the payout policy, the cost-assumption hash, the participant
   profile hash and a data fingerprint (SHA-256 over the evaluation's sorted `role: content_hash`
   pairs). `check_match` refuses a different value with the key named. The window may be a
   SUPERSET: a reference measured on a full year can judge a strategy run on a sub-window (the demo
   and the common workflow), and a disjoint window is refused. A sub-window's own maximum is not
   guaranteed below a full-window maximum, so this is a documented limitation, not a theorem; the
   bar is conservative because it is a maximum over more starts.
5. **The compared interval is one bootstrap, widened by Bonferroni.** The witness's interval is
   taken from the SAME resamples the summary reports, at `1 - ALPHA / max(1, effective_trials)`
   (alpha = 0.05). Effective trials come from C6 (`futures_effective_trials`); when C6 cannot
   produce a number, the registry's `total_trials` is the conservative stand-in (never smaller),
   and a family with no trial counts one. The source of the count is recorded
   (`c6_effective | registry_total | one`) so the widening can be recomputed.
6. **The levels, mechanically.** `no_edge_detected` when the adjusted upper bound is at or below
   the null bar. Otherwise `some_evidence` only when NO blocker fires; `not_conclusive` when any
   does. A blocker never raises the level: `no_edge_detected` is a negative result and stays.
7. **The blockers** (any one caps the level at `not_conclusive`): `null_not_assessed`,
   `ruleset_unverified`, `material_rule_unmodeled` (materiality `material` OR `critical`; critical
   is worse), `blocked_by_compliance` / `eligibility_unknown`, `few_independent_attempts`
   (`effective_independent_attempts < 30`), `very_short_sample` (window below 1 year;
   `short_sample` between 1 and 2 years is a flag), `not_above_null` (adjusted lower bound at or
   below the bar, or no interval at all), `stress_not_assessed` / `fragile_to_stress` (worst-corner
   point at or below the bar), `cuts_not_assessed` / `uneven_across_years` (a calendar-YEAR cut that
   is not `insufficient` has an upper bound at or below the bar), `estimate_not_conditional`
   (`estimate_status` worse than `conditional`). TODAY `ruleset_unverified` holds for every file, so
   no evaluation reaches `some_evidence` -- by design, until the owner confirms a file.
8. **The flags** (reported, never blocking): `counterfactual_rules`, `cost_upper_bound`,
   `cash_unavailable` / `cash_lower_bound`, `eligible_conditional`, `regime_uneven`,
   `fails_concentrated_eth` (more than two thirds of fails in ETH, with at least 20 fails),
   `stress_flips` (a cell's to-pass flips outnumber its to-fail flips: a monotone cost increase
   cannot do that), `short_sample`.
9. **The wording.** `some_evidence` uses the fixed sentence: "under these unverified-or-confirmed
   rules, costs and window, the pass probability is above what a zero-edge strategy reached; this is
   not a guarantee and not a recommendation". No level's text says a strategy passes, works or is
   recommended (a test asserts it).
10. **The artifact is additive, and always present.** `summary.json` gains a `verdict` block:
    level, text, blockers, flags, the adjusted and raw intervals, the null bar, the matched
    reference's full document, and `compared` (every number). `SCHEMA_VERSION` moves 1 -> 2; no
    existing key changed, but the bytes do, so the seal and the manifest hash move with them, and
    the golden fixture is re-pinned in its own commit with the reason "additive summary.verdict
    field (ADR-0114)" and a fixtures README line. `evaluation_id` is unchanged (the verdict is not
    an input to the attempt sequence); `attempts.parquet` and `prop_stress.parquet` are
    byte-identical.
11. **CLI and MCP.** `crucible futures prop-null --config PROBE.yaml --ruleset ... --horizon ...
    --execution-mode ... --seeds N --risks ...` writes `prop_null_reference.json`;
    `crucible futures prop --null-reference FILE` attaches the verdict; `crucible futures
    prop-report DIR` writes `prop_report.md`. `--config` is the probe's own run file, so the CLI
    never imports an example: the seed and the 1R bracket are varied by rewriting the config's
    `strategy.params.seed` and `execution.stop_ticks/target_ticks`. The bracket's one definition
    (`bracket_ticks`, moved from the example into `prop/null_reference.py`) is shared with the
    example's `null_probe_config`. MCP gains `null_reference` on `crucible_futures_prop` and the
    tools `crucible_futures_prop_null` and `crucible_prop_report`. No MCP tool confirms a ruleset.
12. **The report.** `prop_report.md` is a fixed order of sections (verdict, probability against the
    bar, labels, stress, cuts and the session of fails, cash per attempt, provenance) built from
    `summary.json` (and the manifest for provenance). It holds no new number, has no wall-clock
    value, and two renders of the same artifact are byte-identical.
13. **The identity (I17).** `VerdictMonotonicity` in `core/invariants.py` refuses a level that rises
    when a blocker is added. `prop_verdict` composes the base level and the cap through it on every
    call; a property test drives it with hypothesis, and a fabricated inversion proves it raises.
14. **Nothing else changes.** No ruleset, no rule engine, no stress or cuts semantics, no attempt
    classification, no interval method (the percentile helper moved to `core/stats.py` unchanged, so
    the prop and futures intervals are one definition).

## Alternatives considered

- **Import the product summary from `prop`.** Rejected: it reverses a layering edge (`product` is
  layer 1b, `prop` layer 5) and the conformance test refuses it.
- **Duplicate `Flag`/the levels in `prop`.** Rejected: a second vocabulary is exactly the drift the
  product layer exists to prevent.
- **Risk matching or a quantile bar.** Rejected in the design note and here: the maximum over cells
  is simpler, needs no assumption about the risk/return mapping and is conservative.
- **Compare against a single null run.** Rejected: one seed is one luck draw; the maximum over a
  grid is the bar a strategy must clear to mean something.
- **Only add the verdict when `--null-reference` is given.** Rejected: a prop summary should always
  carry its verdict (often `not_conclusive` / `null_not_assessed`), exactly as a product summary
  does; option (b) would hide the absence of a comparison.
- **Adjust the interval by re-bootstrapping at the new confidence.** Rejected: the same resamples
  contain the percentile at every confidence; a second bootstrap would make two numbers that should
  agree differ by a seed.
- **A per-cell interval in the null reference.** Rejected: the bar is a point maximum by decision;
  an interval around it would invite a threshold this ADR refuses to validate.
- **Make the window an exact match.** Rejected: the standard workflow measures one reference per
  firm file and year and evaluates many strategies on sub-windows; exact matching would force 60
  expensive cells per strategy. The superset rule and its limitation are documented.

## Consequences

- Every prop evaluation now carries a verdict, and every one today is `not_conclusive` because the
  rulesets are unverified: the binding rule is visible instead of implied. (Added 2026-12-30: 47
  rulesets have since been confirmed, see ADR-0107 section 2. Added 2026-12-31: 39 more,
  86 in all.)
- A researcher reads one page (`prop_report.md`) with the comparison, the labels, the stress, the
  cuts and the cash beside the verdict, instead of assembling them by hand.
- The null reference is expensive (~60 x 70 s per firm file) and is measured once per ruleset,
  window and option set; a mismatch refuses rather than silently comparing.
- The prop golden's `summary.json` and manifest hashes are re-pinned once; everything else stays
  byte-identical, and the re-pin says why.
- Revisit when the owner confirms a ruleset (a `some_evidence` becomes reachable), when C6's
  effective-trial estimate is available for a prop family, and if the window superset rule turns
  out to matter in practice.

## Amendment (2026-12-08): the window must match exactly

Decision 4's SUPERSET rule is withdrawn, and the "Make the window an exact match" alternative is
now the decision. Decision 4 itself recorded the reason: "a sub-window's own maximum is not
guaranteed below a full-window maximum". A maximum over extra starts is therefore not an upper
bound for a subset of them, so accepting a wider reference does not buy a more conservative bar. The
prime directive is to assume the worse outcome when the simulator cannot know (AGENTS.md section
1.4); the wider window is the convenient assumption, not the conservative one.

`check_match` now requires `start == start` and `end == end`. The `ConfigurationError` names both
windows and says how to fix it: rebuild the reference with `crucible futures prop-null` on exactly
this window. The window either side records is the EFFECTIVE one: the first attempt start and the
last trade date the data holds, after any data-driven narrowing of the requested window (the series
may begin after the request or end before it, and a date without an on-schedule first bar cannot
start an attempt). `run_prop_evaluation` and `run_prop_null_reference` therefore record the same two
dates for the same request, and a reference is accepted only by the evaluation it was measured on.

The price is one reference per exact window instead of one per firm file reused across sub-windows;
the ~60 evaluations are the cost of a bar that is actually conservative. The reference file's
`schema_version` does not change because the keys and meaning are unchanged, but a file built
before this amendment may hold a requested window; rebuild it rather than reuse it. `summary.json`
is unchanged (the match keys are not part of it) and no golden fixture moves.

## Amendment (2027-01-01): a disabled cut is never read as assessed

The cuts file's `enabled: false` removes a dimension from the tally and the artifact (ADR-0113).
An optional block that is absent must not read as a passed check, so the verdict and the report
name what was disabled instead of silently skipping the caveat:

- **`cuts_assessed` requires the calendar_year dimension to be tallied.** It is true only when the
  cuts block carries calendar_year cuts. With `calendar.enabled: false` (or no cuts) the verdict
  fires `cuts_not_assessed`; turning the year check off cannot remove that blocker. Disabling only
  regime, trend, roll or session leaves `cuts_assessed` true.
- **The summary and manifest record `disabled_dimensions`** (the cut dimension names, e.g.
  `calendar_year`, `calendar_quarter`, `regime`, `session`, `roll_spans`, `roll_days`) whenever
  something is disabled; the key is absent when every dimension is enabled, so an all-enabled cuts
  artifact is byte-identical. `prop_report.md` prints
  `Not assessed (disabled in the cuts file): ...` and derives missing dimensions from an older
  artifact that lacks the key.
- **The verdict flags `regime_not_assessed` and `session_not_assessed`** when the regime cut rows
  or the session-of-fails block are disabled or absent while the cuts are assessed. Without the
  flag, a missing `regime_uneven` or `fails_concentrated_eth` caveat would read as a clean result.
  Like every flag they never change the level: `some_evidence` remains reachable when the year
  check was assessed and no blocker fires.

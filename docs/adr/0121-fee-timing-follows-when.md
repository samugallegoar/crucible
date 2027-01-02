# ADR-0121: Fee timing follows `when`, not `fee_kind`

- **Status**: accepted
- **Date**: 2026-12-31

## Context

`crucible/prop/attempt.py::_fees` decided how often a fee was charged from `fee_kind` and never
read `when`. A fee declared `when: per_month` with `fee_kind: evaluation` was therefore charged
once, whatever the length of the attempt. The Topstep pricing article publishes the Trading
Combine subscription as a monthly fee and the 48 released Topstep Combine ruleset files (24 v1 and
24 v2, 18 of them verified) declare `combine_subscription` with `fee_kind: evaluation` and
`when: per_month`. Under the old code `topstep-trading-combine-50k.v2` from 2026-01-08 to
2026-03-09 cost $49 instead of $147. This contradicts ADR-0107 (the subscription is monthly,
amendment F14), the `FeeRule` schema's required `when` field and the rule that a monthly
subscription is charged for every started calendar month.

The same review found a second fee-path bug: `simulate_attempt` called `_fees(ruleset, ...)` on the
original ruleset instead of `promoted_ruleset`, so a promotion on a fee (such as the six v3
Topstep monthly DLL discounts or the synthetic Apex coupon) was resolved and reported but never
applied to the simulated attempt's fee breakdown.

## Decision

**1. `when` decides when and how often a fee is charged.** `_fees` dispatches on `fee.when`:

- `at_start`: once, whether or not the attempt passes;
- `at_pass`: once, only when the attempt passed;
- `per_month`: once for every calendar month STARTED while the attempt is alive, using the F14
  window unchanged (purchase month through the month of the terminal event, never a month after
  it);
- `on_reset`: once per reset bought by the attempt policy.

Every `per_month` fee is added to `monthly_usd`, whatever its `fee_kind`. The `at_start`,
`at_pass` and `on_reset` charges follow `fee_kind`: `evaluation` to `evaluation_usd`, `activation`
to `activation_usd`, `monthly` to `monthly_usd`, `reset` to `reset_usd`. A `when` outside the four
values raises `ConfigurationError` naming the rule and value; an unknown `fee_kind` does the same.
Neither falls into a default bucket, and the three existing `FeeRule` schema checks (the allowed
literals, the required fields and the `monthly`/`per_month`, `reset`/`on_reset` pairing) stay.

**2. Fee promotions apply in the simulated attempt.** `simulate_attempt` computes the fee breakdown
from `promoted_ruleset`, so a promoted fee amount is used for every charge of that fee (including
every started month of a `per_month` fee). The product still cites the original ruleset's identity,
content hash and verification; no file changes.

**3. No released ruleset file, hash or verification sidecar changes.** All 48 released Topstep
Combine files stay valid and unchanged; the 86 verified files keep their hashes and sidecars. The
six v3 No Activation Fee files keep `fee_kind: monthly`; only their description loses the obsolete
sentence claiming v2 was charged once, so those six unverified v3 content hashes move in
`INDEX.json` (still 19 unverified v3 entries and the same verified set). No artifact `schema_version`
or `EVALUATION_VERSION` moves: column names, dtypes and the summary shape are unchanged, and no
golden fixture changes.

**4. MFFU activation fees keep their declared `at_start` timing.** All 50 MFFU rulesets declare
their activation fee with `when: at_start` and `amount_usd: 0`; with `at_start` now honoured even
without a pass, the amount is still zero and no MFFU result changes. The 24 Topstep standard-path
files and 48 Apex files declare nonzero activation fees at `at_pass` and keep charging only on a
pass.

## Alternatives considered

- **Create v3 files for all 18 confirmed Topstep v2 files (and edit the other released files).**
  Rejected: v1 and v2 are immutable released data, 18 v2 files are verified, and the INDEX lock
  forbids changing a released hash. The defect is in the engine's ignored `when`, not in the
  files; writing v3 copies would leave every existing evaluation on the same mischarged engine and
  would force a second version for files the pages already describe correctly.
- **Keep charging by `fee_kind` and change the six v3 files back to `evaluation`.** Rejected: the
  six v3 files already declare `fee_kind: monthly`, and the task keeps it; charging by `fee_kind`
  would still leave the 48 released Topstep files undercharged and ignore `when` elsewhere.
- **Let an unknown `when` fall into the evaluation bucket, or treat missing values as a default.**
  Rejected: AGENTS.md section 1.5 (refuse, don't warn) and ADR-0107 require an explicit rule; a
  silent default would misprice a fee. The schema already restricts `when` to four literals and
  `_fees` raises for anything outside them.
- **Bump the prop evaluation `schema_version` or `EVALUATION_VERSION`.** Rejected: the artifact
  shape and readers do not change, the evaluation id's documented inputs do not include the engine
  version, and bumping either moves every golden fixture, which this bugfix must not do. The change
  is recorded as a bugfix in `docs/COMPATIBILITY.md`; old sealed artifacts stay readable with their
  old numbers and the runner refuses to silently reuse their directory.
- **Keep `_fees` on the original ruleset and resolve fee promotions only for reports.** Rejected:
  the promotion would then be reported but not charged, contradicting its purpose and the existing
  coupon fixture; `promoted_ruleset` is already the ruleset the overlay uses.

## Consequences

- **Understated Topstep costs are corrected.** Attempts on the 48 released Topstep Combine files
  that span more than one started month now pay the subscription for every started month: for
  2026-01-08 to 2026-03-09 the 50K standard pair goes $49 -> $147, 50K No Activation Fee pair
  $95 -> $285, 100K standard pair $99 -> $297, 100K No Activation Fee pair $149 -> $447, 150K
  standard pair $199 -> $597 and 150K No Activation Fee pair $229 -> $687 (eight files per price,
  two versions per combination). An attempt inside one started month keeps the same total; its
  fee bucket for those 48 files moves from `fees_evaluation_usd` to `fees_monthly_usd`.
- **Pass rates do not change.** Fees are computed after the mechanical outcome and never enter
  account equity or a failure/pass threshold; only fee totals, `fees_usd`, `net_cash_usd`, the
  cash and stress/cuts `mean_net_cash_usd` statistics and the funded `fees_usd`/`mean_net_cash_usd`
  reporting move. No golden fixture changes.
- **Fee promotions apply in the simulated attempt.** The six Topstep v3 monthly discounts now
  reduce the $95 / $149 / $229 subscription to $85 / $129 / $199 per started month for a qualifying
  participant profile; a profile that does not qualify keeps the list price as the primary.
- **No released rule or sidecar is rewritten.** The only rule-file hash movement is the six
  unverified v3 descriptions corrected in `INDEX.json`; v1 and v2 rulesets and all 86 verified
  files are untouched.
- **A null reference remains valid and stores no fee or cash value.** `prop_null_reference.json`
  stores only per-cell pass probabilities, starts, complete starts and `null_bar`, plus match keys
  that include `ruleset_sha256` but no fee total, net cash or engine version. Because the fix leaves
  pass probabilities unchanged, a pre-fix reference is still a correct bar and would be accepted
  by `check_match`; no schema change is needed. Sealed `PRP-*` evaluation artifacts do store
  `fees_*` and `net_cash_usd` in `attempts.parquet` and the cash/funded/stress/cuts numbers in
  `summary.json`, `prop_stress.parquet` and `prop_cuts.parquet`; the runner does not reuse a stale
  directory silently (`_replace` raises unless `overwrite=True`), and old artifacts stay readable as
  the output of the buggy code.

## Amended by ADR-0126 (2027-01-01)

`when: at_pass` is now charged when the EVALUATION phases passed (every evaluation phase, the
rule `classify_attempt` uses), not when the last phase did; a promoted fee still applies. The
`when` dispatch, buckets, promotion handling and unchanged ruleset files stand.

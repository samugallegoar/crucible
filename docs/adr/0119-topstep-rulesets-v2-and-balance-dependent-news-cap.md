# ADR-0119: Topstep rulesets v2, and a balance-dependent news cap

- **Status**: accepted
- **Date**: 2026-12-30

## Context

The 2026-12-30 review of the 26 Topstep rulesets found three things the engine and the files did
not carry. The Express Funded Accounts Tier 1 news table varies the micro contract cap with the
account's closing balance (the page says this margin IS the Scaling Plan), while
`news_restriction` had one flat `cap_contracts`. A v2 ruleset for a changed rule needs a versioned
file beside the immutable v1, and `crucible prop confirm --firm` must not ask the owner to confirm a
superseded version. Two Topstep Labs files cite a drop page that no longer lists the drop, while
the help article still states the values.

The owner's hard constraints: no existing ruleset content hash may move (the INDEX lock), the 47
verified rulesets stay verified, no golden fixture may change, and every new value is sourced or
declared, never invented.

## Decision

**1. `news_restriction.cap_ladder` (engine).** `NewsRestrictionRule` gains an optional
`cap_ladder: tuple[ScalingStep, ...] | None`. With `effect: contract_cap` EXACTLY ONE of
`cap_contracts` (flat weight) or `cap_ladder` must be declared; `effect: block` declares neither.
The ladder reuses the `ScalingStep` model and the shared `validate_cap_ladder` /
`BalanceLadder` reader of `scaling_plan`'s balance-keyed form (`min_balance_usd`, first rung may
omit its threshold as the floor rung, boundary from the rule's `comparison`: `>=` upper rung, `>`
lower rung). Timing is exactly a balance-keyed `scaling_plan`: the rung is read from the balance at
the rule-day's close (`basis_at(..., "balance")`, with withdrawals/forfeits removed) for the WHOLE
next rule-day; the first rule-day reads the phase's starting balance (the XFA starts at $0); a
negative balance takes the floor rung; a balance that rises inside a day cannot raise the cap until
the next rule-day. The `News` evaluator keeps `limit`/`next_limit` in the overlay snapshot like
`ScalingPlan`, and the ADR-0116 fast and reference paths give identical results (tested).

**2. The absent `cap_ladder` keeps every existing hash.** `PropRuleset.ruleset_sha256` drops
exactly one optional field before canonicalising: a `cap_ladder` that is `None`. Thus the 201
rulesets that do not declare it keep their historical content hash; every other field (including
historical nulls) is unchanged. A declared ladder is part of the content and moves the hash. The
confirm review flattens
`cap_ladder.<n>.min_balance_usd` / `max_contracts` and a mutation of any rung changes the text;
`prop validate --json` reports every rule's fields and its readable report prints the ladder.

**3. Superseded versions.** A ruleset is superseded when another file declares the same
`(firm, ruleset_id)` with a higher `version`; it is DERIVED from the files, never written in the
YAML. `crucible prop list` (text and JSON) reports `superseded`/`superseded_by`; `prop confirm
--firm` selects only the latest version of each id and prints the superseded files it left out;
naming a superseded FILE explicitly is refused with an actionable message naming the latest file
and the `--firm` alternative. An evaluation on a superseded file still runs (an account may have
been bought under the old rules) and its result says so visibly: `summary.json` and
`manifest.json` gain a `superseded` block ONLY when the file is superseded (naming the newer
version and file), so a current-version artifact keeps its exact bytes and every golden fixture is
untouched; the CLI prints a `superseded:` line, `prop_report.md` labels it, and old summaries stay
loadable because `schema_version` does not move.

**4. The 26 Topstep v2 files.** New `rulesets/prop/topstep/<id>.v2.yaml` files carry today's
quotes, snapshot hashes and `retrieved_at`; no v1 file is edited, renamed or deleted, and all v2
files stay `unverified`. The 24 Trading Combine files give the funded phase the balance-keyed
Tier 1 news micro `cap_ladder` above (1 micro = 0.1 weight; boundary to the lower rung,
comparison `>`; negative balance floor; read at the rule-day close for the whole next rule-day)
while the evaluation phase keeps the 3/6/9 micro flat caps. The page now says "before 3:10 PM CT":
a position open at 15:10:00 is not compliant, and the engine already liquidates at the open of the
first bar whose close reaches 15:10:00 (15:09:00 on a 1-minute bar ending at 15:10:00), so the
clock stays 15:10:00 and the description states the strict reading. The new Scaling Plan wording
and the payout-cap promotion text are quoted; the doubled-cap values are unchanged. The 2 Labs
files are re-sourced from the Labs help article (today's Labs page no longer lists the drop):
every removed-page-only value is replaced from the help article (EOD price $119, Static $149,
consistency 55%, 5 mini/50 micro, profit targets $3,000/$4,000, static/trailing wording) or, for
the DLL soft-lock behaviour, from the firm's Daily Loss Limit article. The Labs Tier 1 caps take
the lower candidate cap (2 micros from the `$50K Static` Combine row) as named assumptions, with
the funded cap a ladder capped at 2 micros; the page's contradiction on intraday payout requests
is declared as the material `labs_daily_payout_intraday_request` not_modeled entry — the engine
evaluates payouts only at the rule-day close (17:00 CT), which satisfies the after-4:00-PM-CT
reading, while intraday requests are not simulated and their effect on results is unknown — the
new net-positive-day gate is `min_profitable_days: 1`, and whether the drop is still sold is
recorded as the immaterial `labs_drop_availability` not_modeled entry.

## Alternatives considered

- **Make `cap_contracts` a list of balance tiers on the existing rule.** Rejected: it would write
  a second ladder format beside `ScalingStep`/`ScalingPlanRule` and duplicate the boundary and
  floor semantics.
- **Change `ruleset_sha256` to `exclude_none=True` globally.** Rejected: the historical hashes
  include existing null fields, so every hash would move and the INDEX lock would break.
- **Write the superseded marker into the YAML or INDEX.** Rejected: it is derived data that would
  go stale; `prop list`, `confirm` and the evaluation compute it from the version numbers in the
  files.
- **Rename/delete the v1 files when v2 lands.** Rejected: v1 is immutable data and an evaluation
  made under v1 must stay reproducible.
- **Bump the prop evaluation `schema_version` for the superseded notice.** Rejected as too large
  for a visibility-only additive block; the block is written only when superseded, like the
  stress/cuts blocks, and old summaries load unchanged.
- **Treat "before 3:10 PM CT" as a new earlier clock.** Rejected: the engine already fires on the
  first bar whose close reaches 15:10 and liquidates at its open (15:09:00 on a one-minute bar),
  which is strictly before 15:10:00; moving the clock earlier would liquidate one or two minutes
  before the firm's stated margin.
- **Keep the Labs files on the removed drop page or flatten all its values into assumptions.**
  Rejected: the Labs help article states every value, and for the DLL soft lock the firm's own
  Daily Loss Limit article states it; the removed page is kept only as the saved record of why
  the citation changed.
- **Pick the $50K Standard 3-micro row for the Labs Tier 1 cap.** Rejected: the page does not
  name the Labs drop, and the $50K Static row gives 2 micros; the lower candidate is the
  conservative reading.
- **Declare the intraday daily-payout text as a conflict with a sensitivity scenario.** Rejected:
  the overlay evaluates payouts only at the rule-day close (17:00 CT), which satisfies the
  after-4:00-PM-CT text, so an intraday alternative would produce the same numbers as the primary
  by construction and claim a robustness the engine does not have; the contradiction is recorded
  as the material `labs_daily_payout_intraday_request` not_modeled entry instead.

## Consequences

- The engine reads balance-dependent news caps with the same semantics as the XFA scaling plan;
  no firm value is hardcoded.
- The 201 existing ruleset hashes and the 47 verified files are unchanged.
- `prop confirm --firm` asks for one version per id, and an explicit old file is refused rather
  than silently confirmed.
- A superseded evaluation carries a visible `superseded` block naming the newer version/file.
- The 26 new Topstep v2 files are unverified siblings of the immutable v1 files; all old hashes
  and the 47 verified files stand, every quote/hash verifies against the 20261230 snapshots, and
  the v1 -> v2 value differences are listed in the PR body and `rulesets/prop/topstep/RESEARCH.md`
  section 16.

## Amended by ADR-0126 (2027-01-01)

The balance a balance-keyed `scaling_plan` and a `news_restriction.cap_ladder` read at the
rule-day's close is the balance AFTER that close's forfeit and payout. The hashes and files
described above are unchanged.

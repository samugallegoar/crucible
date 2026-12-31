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

**2. The absent field keeps every existing hash.** `PropRuleset.ruleset_sha256` drops a
`cap_ladder` that is `None` before canonicalising, so the 201 rulesets that do not declare it keep
their historical content hash; every other field (including historical nulls) is unchanged. A
declared ladder is part of the content and moves the hash. The confirm review flattens
`cap_ladder.<n>.min_balance_usd` / `max_contracts` and a mutation of any rung changes the text;
`prop validate --json` reports every rule's fields and its readable report prints the ladder.

## Alternatives considered

- **Make `cap_contracts` a list of balance tiers on the existing rule.** Rejected: it would write
  a second ladder format beside `ScalingStep`/`ScalingPlanRule` and duplicate the boundary and
  floor semantics.
- **Change `ruleset_sha256` to `exclude_none=True` globally.** Rejected: the historical hashes
  include existing null fields, so every hash would move and the INDEX lock would break.

## Consequences

- The engine reads balance-dependent news caps with the same semantics as the XFA scaling plan;
  no firm value is hardcoded.
- The 201 existing ruleset hashes and the 47 verified files are unchanged.

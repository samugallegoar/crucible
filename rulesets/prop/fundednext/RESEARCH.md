# FundedNext Futures - ruleset research (fifteen rulesets: 15 v1, 12 v2, 3 v3; schema version 2)

- Firm slug: `fundednext`; files `rulesets/prop/fundednext/*.v1.yaml`, version 1 each, **schema
  version 2** (ADR-0107 sections 7-13). Migration of the v1 drafts, rewritten in place because they
  were never committed.
- Retrieval: 2026-11-22 (UTC), official FundedNext pages only; no login, form or purchase. Raw
  snapshots and their sha256 live in `D:/proyectos/crucible-notes/internal/prop_snapshots/fundednext/`.
- `verification.status: unverified` on every file. Only the owner can confirm a ruleset (ADR-0106)
  and confirmation lives in a `<file>.verification.yaml` sidecar that this migration did not write.
- Every rule declares `evidence`: `official_quote` (a verbatim quote from an official page),
  `conflict_resolution` (a genuine contradiction resolved to the more restrictive value) or
  `assumption` (a named ADR-0107 section 7 default applied where the firm is silent). No rule in
  these files is `owner_provided`.
- Quote normalisation: UTF-8 decode, unescape unicode-escaped tags, drop
  `<script>/<style>/<noscript>/<svg>`, replace each tag with one space, unescape HTML entities,
  collapse whitespace. The page's own spaces before punctuation and its invisible directional
  isolates (U+2066/U+2069) are kept verbatim, and a zero-width space inside a quote is kept too
  (section 0, F20). `crucible prop validate <file> --snapshots-root
  D:/proyectos/crucible-notes/internal/prop_snapshots/fundednext` runs the engine's own self-check:
  **534 attributions across the fifteen files, every snapshot hash resolves, 0 quotes missing**.
  That count is after the 2026-11-24 review round (section 0), which added the review's supporting
  sources and promotions; before it the fifteen files carried 411, of which the engine refused 12
  (one quote, `challenge_reset_fee`, which dropped the zero-width space the page prints).

## 0. Review round (2026-11-24) - the owner decisions F1-F25

The owner delegated the review questions of `internal/reviews/fundednext.md` (section F, F1-F25) to
the coordinator on 2026-11-24. Every decision is applied to the fifteen files in place (each file is
`verification.status: unverified`, so the INDEX lock rule allows a correction in place; the version
stays 1, `prop confirm` was never run and no sidecar was written). Each decision is recorded as a
named `assumption_kind: owner_decision` assumption whose rationale says "delegated to the
coordinator 2026-11-24", or as a verbatim quote from an official page.

### 0.1 The decisions

| # | question | decision taken | where it lives |
|---|---|---|---|
| F1 | automation should be `eligible_conditional` | **not a ruleset change: the engine now reads it.** The obligation belongs to the engine, and the Lucid review round's amendment of ADR-0107 (2026-11-24) supplies it: `practical_eligibility` lists one condition per applicable `material` + `action: block` rule, as `<rule_id>: <restriction>`, and reports `eligible_conditional`. These files still carry no `effect: condition` (an obligation the file had to invent would not be the firm's words), and the label moved by itself: both executions modes now read `eligible_conditional` with `challenge_compliance_copy_and_group_trading: copy_and_group_trading` and `funded_compliance_copy_and_group_trading: copy_and_group_trading` (section 0.7). | `crucible.prop.attempt.practical_eligibility`; no file changed |
| F2 | timing sentences were not `supporting_sources` | added. `challenge_inactivity` and `funded_inactivity` cite the page's own clock ("Inactivity count starts if no trade is placed by 04:01:00 PM CT after purchase on the same day") from `20261122_fn_a_inactivity.html`; the six Rapid Pro funded files cite the payout criteria table, whose column is literally "Minimum Profit (current cycle)". | every file's inactivity rules; `funded_consistency` in the 6 Rapid Pro files |
| F3 | `RESEARCH.md` did not match the files | corrected: section 5's component claim, section 4's "in every file", the attribution count above and section 2's Legacy sentence. This section is the record of the round. | this page |
| F4 | the discount ladder was missing | the discounts are `promotions` on the fee that they discount, with the LIST price as the base: Flex gets one promotion for the 1st purchase and one for the 2nd ($74.99 / $144.99 / $259.99), Rapid Pro, Rapid Daily and Rapid Pro + Add-On one for the 1st purchase ($64.99 / $149.99 / $249.99 and $44.99 / $109.99 / $199.99), Direct one for the 1st purchase ($144.99 / $309.99 / $399.99). `requires` names `account_purchase: new` plus `purchase_ordinal` (see 0.4). | the fee rule of all 15 files |
| F5 | cross-account hedging was `material` | now `immaterial` with `becomes_immaterial_if: becomes material if several accounts, copy trading or coordinated strategies are simulated` | `not_modeled` in all 15 files |
| F6 | the cash label contradicted the cost gap | fixed in the engine (ADR-0107, 2026-11-24 amendment): a gap the assumption file leaves makes the cash `unavailable` and names the component. The reference runs below carry it. | engine + module page |
| F7 | commission for ES, MES, MNQ | **read, and kept a gap.** See 0.3: the platform pages publish three plan tiers per market class and say the amounts EXCLUDE the exchange, clearing and NFA fees, so no single per-root value holds; the rulesets are not split and `commission` stays a material `not_modeled` gap on every root but NQ. | `not_modeled`, section 5 |
| F8 | `other` is `unknown` | kept `unknown` (`not_stated`): the article names three components and no fifth charge. No page states one, so the preliminary upper-bound file stays the only price for it. | `commissions.components.other` |
| F9 | no quote for the 17:00 CT rule-day reset | **found one.** The loss-limit article says "It updates once per day at the end of the trading day (05:00 PM CT) - not in real time", and the objectives page says of the daily loss limit "Resets daily at 5:00 PM CT." Both are now `supporting_sources` on the rules whose timing they set (the two drawdowns, and the daily-loss rules). The old unsourced "Resets daily" line in section 10 is now a real attribution in the files. | all 15 files |
| F10 | `min_days_since_last: 3` counts trading days | confirmed as **trading days** and declared `provisional_conservative` (`reward_cadence_days_are_trading_days`): a span of 3 trading days is at least 3 calendar days, so it is the more restrictive reading, and the page states no unit. | `funded_performance_reward` in the 9 Rapid Pro / Rapid Daily files |
| F11 | `threshold_after_payout: unchanged` was a silent default | the stricter reading is primary: the first payout locks the Maximum Loss Limit at initial + $100 (the Flex and Direct pages' own words), via `lock.on: [hwm, first_payout]` on the funded drawdown and `threshold_after_payout: lock_on_first_payout` on the payout, declared `provisional_conservative` (`mll_resets_to_initial_plus_100_after_a_payout`). `unchanged` is NOT a scenario: the vocabulary's sensitivity scenario is a `conflict`, which needs two passages of the same plan and phase, and this plan's page has only one (it names the single trigger and is silent about payouts). It is recorded here instead. | the 9 Rapid Pro / Rapid Daily files |
| F12 | the two MLL lock conflicts | confirmed as declared: the "MLL Locks At" level (initial + $100) is primary, the "balance reaches the lock point" note is the `#0` sensitivity scenario. `owner_decision` (`mll_lock_level_is_initial_plus_100`). | the 12 Challenge files |
| F13 | the profit target's observation frequency | confirmed: the amount is quoted, the moment (`evaluated: eod`, closed balance, `require_flat: false`) is an assumption, now `owner_decision`. | `challenge_profit_target` in the 12 Challenge files |
| F14 | `cme_price_limit_2pct_entry_ban` | stays `material` (no entry-distance rule kind, no price-limit series). | `not_modeled` |
| F15 | `sub_minute_holding_and_micro_scalping` | stays `material` (no rule kind measures holding time). | `not_modeled` |
| F16 | `prohibited_strategy_clauses` | stays `material` (qualitative clauses; no rule kind). | `not_modeled` |
| F17 | a deactivation was modelled as a failure | confirmed: `funded_inactivity` keeps `action: fail` for both "marked as breached" and "marked as inactive and deactivated". `owner_decision` (`deactivation_is_modelled_as_a_fail`). | the inactivity rules |
| F18 | the instrument set is four roots | confirmed deliberate: ES, NQ, MES, MNQ, the four roots the firm's symbols page names; YM, RTY, NKD, MYM and M2K are never named and carry no commission. | `instruments` in all 15 files, section 11 |
| F19 | Legacy | omitted, and the discontinuation IS stated on six saved help-centre pages (0.5). | section 2 |
| F20 | the reset-fee quote was missing a U+200B | fixed in place to the page's exact string (the zero-width space after "Your balance returns to the initial amount."). All fifteen files now pass `crucible prop validate`. | `challenge_reset_fee` in the 12 Challenge files |
| F21 | three different "base prices" for one account | the base is the HIGHEST published original or current price for that account, which is the conservative direction for net cash; the promotions bring it down. Four files moved (Rapid Pro and Rapid Daily 25K: 125.99 -> 159.98; 100K: 483.99 -> 499.98). Every published figure is in 0.2. | the entry / purchase fee of all 15 files |
| F22 | Direct's perpetual consistency | confirmed: best day all-time over the current cycle's profit on the closed balance, and the 20% test is `<=` - the page says both "may not exceed 20%" and "must stay at 20% or less of what you've earned in your active cycle", and the quote carries the second span. `owner_decision` (`cycle_balance_denominator_is_confirmed`). | `funded_perpetual_consistency` in the 3 Direct files |
| F23 | Flex's payout has two caps at once | confirmed: `max_usd` (1,500 / 2,500 / 4,000) AND `max_share_of_withdrawable: 0.5` both bind, a Benchmark Day is a rule day whose executed trades earn at least $200 / $250, plus the $500 cycle floor, the 95% split and 5 rewards. `owner_decision` (`both_payout_caps_bind`). | `funded_performance_reward` in the 3 Flex files |
| F24 | the two immaterial entries | confirmed immaterial: `excess_contract_penalty` (clipping at admission instead of deducting excess profit) and `reward_request_same_day_trade_rule` (a payout one day earlier than the firm allows). | `not_modeled`, sections 13 |
| F25 | the DLL plan mapping | confirmed: Rapid Daily has the limit by default in both phases, Direct has a permanent one, Rapid Pro has none without the add-on, and the add-on variants' limit is `soft_lock_until_reset` in BOTH phases. The firm-wide article's own table is now a `supporting_source` ("The daily loss limit applies equally to the Challenge Account and the FundedNext Account"). `owner_decision` (`dll_plan_mapping_is_per_plan`). | the 9 files that carry a daily-loss rule |

### 0.2 Every published price (F21, F4)

Three pages price the same account and they disagree. The ruleset's base is the HIGHEST of them
(conservative: a higher fee can only lower the net cash), and each discount is a `promotion`.

| account | reset article "Current Price" | challenge page "Original Price" | account-prices "Base Price" | first purchase | recurring | base in the file |
|---|---|---|---|---|---|---|
| Direct 50K | - | - | 284.99 | 144.99 | 169.99 | **284.99** |
| Direct 100K | - | - | 584.99 | 309.99 | 349.99 | **584.99** |
| Direct 150K | - | - | 754.99 | 399.99 | 449.99 | **754.99** |
| Flex 50K | 141.99 | - | 141.99 | 74.99 (first 2) | 84.99 (3rd+) | **141.99** |
| Flex 100K | 273.99 | - | 273.99 | 144.99 (first 2) | 159.99 (3rd+) | **273.99** |
| Flex 150K | 490.99 | - | 490.99 | 259.99 (first 2) | 289.99 (3rd+) | **490.99** |
| Rapid Pro 25K | 125.99 | 125.99 | 159.98 | 64.99 | 74.99 | **159.98** (was 125.99) |
| Rapid Pro 50K | 299.99 | 299.99 | 299.98 | 149.99 | 174.99 | **299.99** |
| Rapid Pro 100K | 483.99 | 483.99 | 499.98 | 249.99 | 289.99 | **499.98** (was 483.99) |
| Rapid Daily 25K | 125.99 | 125.99 | 159.98 | 64.99 | 74.99 | **159.98** (was 125.99) |
| Rapid Daily 50K | 299.99 | 299.99 | 299.98 | 149.99 | 179.99 | **299.99** |
| Rapid Daily 100K | 483.99 | 483.99 | 499.98 | 249.99 | 289.99 | **499.98** (was 483.99) |
| Rapid Pro + Add-On 25K | 105.99 | - | add-on 44.99 first / 54.99 recurring | 44.99 | 54.99 | **105.99** |
| Rapid Pro + Add-On 50K | 259.99 | - | add-on 109.99 first / 134.99 recurring | 109.99 | 134.99 | **259.99** |
| Rapid Pro + Add-On 100K | 433.99 | - | add-on 199.99 first / 239.99 recurring | 199.99 | 239.99 | **433.99** |

Sources: `20261122_fn_a_account_prices.html` ("Base Price / First Purchase / Recurring Purchase"
per model), `20261122_fn_a_rapidpro_challenge.html` and `20261122_fn_a_rapiddaily_challenge.html`
("Original Price / Discounted Price (47% Off)" and the recurring "(40% Off)" table),
`20261122_fn_a_reset_fees.html` ("Current Price / Reset Price") and
`20261122_fn_a_direct_rules.html`. The add-on prices ($44.99 / $109.99 / $199.99 first and $54.99 /
$134.99 / $239.99 recurring) do not divide back to the add-on models' current prices at 47% or 40%:
the pages are internally inconsistent, which is exactly why the base is the highest of them and the
discount is a promotion rather than a multiplication.

### 0.3 The platform commissions (F7), read on 2026-11-24

The commission article defers every root but NQ to "your platform's pricing page". Both platforms
that publish one were read (public pages, no login, one request each):

| page | quote | figures |
|---|---|---|
| <https://ninjatrader.com/pricing/> | "Exchange, clearing, and NFA fees apply. ... Free $0.39 / Micro & e-Nano $1.29 / Standard Commissions per side ... Monthly $0.29 / Micro & e-Nano $0.99 / Standard ... Lifetime $0.09 / Micro & e-Nano $0.59 / Standard" | three plan tiers; ES is "Standard", MES and MNQ are "Micro" |
| <https://www.tradovate.com/pricing/> | "Exchange, clearing, and NFA fees apply. ... Free ... $0.39 / Micros & CME E-nano Index Futures $1.29 / Standard ... Commission per side ... Monthly ... $0.29 / ... $0.99 ... Lifetime ... $0.09 / ... $0.59" | the same three tiers and the same figures |
| <https://www.tradingview.com/brokers/> | no Tradovate per-instrument commission table on the page | nothing to quote: a TradingView account trades through the broker, so the broker's schedule is the one that applies |

So: the figures agree ACROSS the two platforms that publish them, but they are not ONE value per
root - they depend on the trader's plan tier (three values for ES, three for MES/MNQ) - and both
pages state the amounts EXCLUDE the exchange, clearing and NFA fees, which contradicts the firm's
all-in framing and the files' `included` declaration for those three components. A per-platform or
per-tier split would change every `ruleset_id` and add a value the firm never quotes, so the
rulesets are NOT split: `commission` stays a named gap on ES, MES and MNQ (material `not_modeled`
`commission_table_not_published_per_root`, now with these values recorded here), and an attempt on
a non-NQ root reports the cash statistic as `unavailable` (ADR-0107, 2026-11-24 amendment).

### 0.4 The vocabulary gap F4 exposed

`promotions[].requires` is a map of profile dimension -> the EXACT string the run must declare
(`crucible.prop.promotions.promotion_reason`), and the only keys used before this round were
`account_purchase` and `coupon_applied` (Apex's coupon). There is no `purchase_ordinal` and no range
operator, so "first 2 purchases" cannot be written as `purchase_ordinal: '<= 2'`: an equality test
against the literal string `<= 2` would never match. Flex therefore carries TWO promotions, one
requiring `purchase_ordinal: '1'` and one requiring `purchase_ordinal: '2'`, both at the first-two
price; every other plan carries one requiring `'1'`. `purchase_ordinal` is a profile dimension a run
declares (an identifier the profile validator accepts), so the promotions resolve exactly when the
run says which purchase this was and never otherwise - and a run that does not declare it keeps the
list price, which is the conservative direction. Flex's "3rd purchase onwards" tier
($84.99 / $159.99 / $289.99) is NOT expressible as an equality on one ordinal; it is recorded here
and left unpromoted, so such a run pays the list price (higher than the firm's, therefore
conservative for net cash).

### 0.5 Legacy, in the pages' own words (F19)

Six saved help-centre pages carry the notice, for example
`20261122_fn_a_legacy_what.html` and `20261122_fn_a_dll_mll.html`:

> "As of October 11, Legacy Accounts are no longer available for purchase. Existing Legacy Accounts
> are also not eligible for resets."

**The notice prints no year** (the word "October 11" stands alone, while the same pages are
otherwise dated 2026), so no year is recorded and none is inferred. Legacy stays undrafted: three
sizes are still documented ($25K/$50K/$100K, targets $1,250/$3,000/$6,000, MLLs
$1,000/$2,000/$3,000, reset fees $79.99/$199.99/$239.99) but no purchase path offers them, and the
review of 2026-11-24 confirmed the omission (F19).

### 0.6 What the round added, per file

Every file carries the review's `supporting_sources` and named assumptions; no value that was
`official_quote` before became an assumption except the profit target's observation frequency
(F13), which was already one.

| file | promotions (fee = value, ordinal) | supporting sources | named assumptions |
|---|---|---|---|
| `fundednext-futures-direct-50k` | account_purchase_fee = 144.99 (1) | 5 | mll_lock_level_is_initial_plus_100; dll_plan_mapping_is_per_plan; cycle_balance_denominator_is_confirmed; deactivation_is_modelled_as_a_fail |
| `fundednext-futures-direct-100k` | account_purchase_fee = 309.99 (1) | 5 | as the 50K |
| `fundednext-futures-direct-150k` | account_purchase_fee = 399.99 (1) | 5 | as the 50K |
| `fundednext-futures-flex-50k` | challenge_entry_fee = 74.99 (1 and 2) | 5 | mll_lock_level_is_initial_plus_100 (x2, both drawdowns); deactivation_is_modelled_as_a_fail (x2); unspecified_target_frequency_is_eod; both_payout_caps_bind |
| `fundednext-futures-flex-100k` | challenge_entry_fee = 144.99 (1 and 2) | 5 | as the Flex 50K |
| `fundednext-futures-flex-150k` | challenge_entry_fee = 259.99 (1 and 2) | 5 | as the Flex 50K |
| `fundednext-futures-rapiddaily-25k` | challenge_entry_fee = 64.99 (1) | 9 | dll_plan_mapping_is_per_plan (x2); mll_lock_level_is_initial_plus_100 (x2); deactivation_is_modelled_as_a_fail (x2); unspecified_target_frequency_is_eod; reward_cadence_days_are_trading_days; mll_resets_to_initial_plus_100_after_a_payout |
| `fundednext-futures-rapiddaily-50k` | challenge_entry_fee = 149.99 (1) | 9 | as the Rapid Daily 25K |
| `fundednext-futures-rapiddaily-100k` | challenge_entry_fee = 249.99 (1) | 9 | as the Rapid Daily 25K |
| `fundednext-futures-rapidpro-25k` | challenge_entry_fee = 64.99 (1) | 6 | mll_lock_level_is_initial_plus_100 (x2); deactivation_is_modelled_as_a_fail (x2); unspecified_target_frequency_is_eod; reward_cadence_days_are_trading_days; mll_resets_to_initial_plus_100_after_a_payout |
| `fundednext-futures-rapidpro-50k` | challenge_entry_fee = 149.99 (1) | 6 | as the Rapid Pro 25K |
| `fundednext-futures-rapidpro-100k` | challenge_entry_fee = 249.99 (1) | 6 | as the Rapid Pro 25K |
| `fundednext-futures-rapidpro-25k-dlladdon` | challenge_entry_fee = 44.99 (1) | 10 | as the Rapid Daily 25K |
| `fundednext-futures-rapidpro-50k-dlladdon` | challenge_entry_fee = 109.99 (1) | 10 | as the Rapid Daily 25K |
| `fundednext-futures-rapidpro-100k-dlladdon` | challenge_entry_fee = 199.99 (1) | 10 | as the Rapid Daily 25K |

All 534 attributions of the fifteen files resolve against their snapshots, none is `synthetic` and
none is an image transcription.

### 0.7 The section E reference run, on the merged tree

`examples/futures/es_sma_cross.yaml` (ES, one contract, 30-bar SMA cross, one tick of spread and
one of slippage per side), window **2024-01-17 .. 2024-12-31** (the store has no final scheduled bar
for 2024-01-15 and the 2024-01-16 session is unsourced, and the run refuses both), **H = 20 trade
dates**, `payout_policy: max_eligible`, `cost_assumption:
 rulesets/prop/cost_assumptions/upper_bound_v1.yaml`, a temporary `CRUCIBLE_HOME`, a temporary
artifacts root and `CRUCIBLE_DATA_STORE=D:/proyectos/crucible/data/processed`:

| measure | automated | manual |
|---|---|---|
| starts / complete | 242 / 223 | 242 / 223 |
| outcomes | fail 242, pass 0 | identical |
| `conditional_pass_probability` | 0.0 (0.0 .. 0.0) | identical |
| net cash | `unavailable`, no mean | identical |
| cost bound / estimate | `upper` / `partial` | identical |
| every attempt's `cost_status` / `cost_gaps` | `unavailable` / `commission` | identical |
| practical eligibility | **`eligible_conditional`** | **`eligible_conditional`** |
| conditions | `challenge_compliance_copy_and_group_trading: copy_and_group_trading`, `funded_compliance_copy_and_group_trading: copy_and_group_trading` | the same two |

The cash label is the ADR-0107 amendment of 2026-11-24 (F6): before it, the same run reported
`lower_bound` with a mean while every attempt said `unavailable` with `cost_gaps: [commission]`.
The eligibility label is the Lucid round's amendment (F1): the two `material` + `block` copy-and-
group-trading rules now condition BOTH modes, so the report no longer claims a clearance the
simulation never checked. Every attempt fails on `challenge_max_loss_limit`, and the fee charged is
the Challenge price only (299.99; no reset purchased).

## 1. Does FundedNext offer a futures program?

Yes - CME futures, on four exchanges, in both the Challenge and the FundedNext phase.

#### `fundednext_offers_futures`
- url: https://fundednext.com/general-rules/futures/symbols-and-conditions
- snapshot: `20261122_fn_rules_symbols.html`
- sha256: `bba18431ac110c2fa1e2ee875d88b9c8d43a9aaf9443a3ad63bc4c15315c13c5`
- retrieved_at: `2026-11-22T01:39:33Z`
- quote: "Trade futures contracts across six product categories on four major exchanges."

## 2. Products sold, and what was drafted

| product | sizes | variants drafted | files |
|---|---|---|---|
| Flex | 50K, 100K, 150K | none (no add-ons offered on Flex) | 3 |
| Rapid Pro | 25K, 50K, 100K | base, and with the optional Daily Loss Limit Add-On (adds a soft DLL in both phases and a lower price) | 6 |
| Rapid Daily | 25K, 50K, 100K | none ("The Rapid Daily path does not include any Add-Ons") | 3 |
| Direct | 50K, 100K, 150K | none (no Challenge phase; funded-only) | 3 |
| Legacy | 25K, 50K, 100K | **not drafted** - see below | 0 |

All fifteen files use the same platforms (Tradovate, NinjaTrader, TradingView) and the same
instruments (ES, NQ, MES, MNQ - the four equity-index roots the firm names), so platform and
instrument variants do not exist. The only rule-changing variant is the Rapid Pro DLL add-on.

**Legacy is NOT drafted.** The purchase chooser offers three models only ("Three different
Challenges"), `https://fundednext.com/futures/legacy` serves the same generic futures page as
`/futures` (byte-identical content: no Legacy card, no Legacy price), and the account-prices
article has pricing sections for Direct, Rapid and Flex but none for Legacy. Legacy documents
remain in the help centre and its values still appear in the general-rules tables (MLL, Benchmark
Days), and **the discontinuation IS stated**: six saved pages (for example
`20261122_fn_a_legacy_what.html`) carry "As of October 11, Legacy Accounts are no longer available
for purchase. Existing Legacy Accounts are also not eligible for resets." - with **no year**, so
none is recorded (section 0.5). The values seen for it ($25K/$50K/$100K, target
$1,250/$3,000/$6,000, MLL $1,000/$2,000/$3,000, reset fees $79.99/$199.99/$239.99) were read but
not drafted, and the review of 2026-11-24 confirmed the omission (F19). The general loss-limit
article also distinguishes Legacy from Flex/Rapid/Direct on the MLL lock point ("For Flex, Rapid
Pro & Daily, and Direct Account it locks at initial balance + $100"), which is the only place
Legacy's different lock level matters.

## 3. Product matrix (generated from the YAML)

| file | size | addons | target | MLL eval/funded | lock eval/funded (triggers) | DLL eval/funded | contracts eval/funded | consistency eval/funded | payout: split / cap / min / buffer / count / after | payout gates | fee | reset fee | inactivity (calendar days) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `fundednext-futures-direct-100k` | 100K | - | - | -/3500 | -/3600 -> 100 + 1st payout | -/2000 | -/6 | -/0.20 | 0.90 / 2000 / min 1500 / buffer 3600 / max 5 / lock_on_first_payout |  | 584.99 | - | -/7 ca |
| `fundednext-futures-direct-150k` | 150K | - | - | -/5000 | -/5100 -> 100 + 1st payout | -/3000 | -/8 | -/0.20 | 0.90 / 2500 / min 2000 / buffer 5100 / max 5 / lock_on_first_payout |  | 754.99 | - | -/7 ca |
| `fundednext-futures-direct-50k` | 50K | - | - | -/2000 | -/2100 -> 100 + 1st payout | -/1000 | -/3 | -/0.20 | 0.90 / 1200 / min 800 / buffer 2100 / max 5 / lock_on_first_payout |  | 284.99 | - | -/7 ca |
| `fundednext-futures-flex-100k` | 100K | - | 5000 | 2500/2500 | 2600 -> 100/2600 -> 100 + 1st payout | -/- | 5/5 | 0.4/- | 0.95 / 2500 / min 250 / buffer 0 / max 5 / lock_on_first_payout | min_profitable_days=5, min_day_profit_usd=200, min_profit_since_last_usd=500, max_share_of_withdrawable=0.5 | 273.99 | 157.99 | 30 ca/30 ca |
| `fundednext-futures-flex-150k` | 150K | - | 8000 | 4000/4000 | 4100 -> 100/4100 -> 100 + 1st payout | -/- | 8/8 | 0.4/- | 0.95 / 4000 / min 250 / buffer 0 / max 5 / lock_on_first_payout | min_profitable_days=5, min_day_profit_usd=250, min_profit_since_last_usd=500, max_share_of_withdrawable=0.5 | 490.99 | 284.99 | 30 ca/30 ca |
| `fundednext-futures-flex-50k` | 50K | - | 2500 | 1500/1500 | 1600 -> 100/1600 -> 100 + 1st payout | -/- | 3/3 | 0.4/- | 0.95 / 1500 / min 250 / buffer 0 / max 5 / lock_on_first_payout | min_profitable_days=5, min_day_profit_usd=200, min_profit_since_last_usd=500, max_share_of_withdrawable=0.5 | 141.99 | 82.99 | 30 ca/30 ca |
| `fundednext-futures-rapiddaily-100k` | 100K | - | 5000 | 2500/2500 | 2600 -> 100/2600 -> 100 | 1250/1250 | 6/6 | -/- | 0.90 / 2000 (2000/2500) / min 250 / buffer 2600 / max 5 / unchanged | min_profit_since_last_usd=500 | 483.99 | 287.99 | 30 ca/30 ca |
| `fundednext-futures-rapiddaily-25k` | 25K | - | 1500 | 1000/1000 | 1100 -> 100/1100 -> 100 | 500/500 | 2/2 | -/- | 0.90 / 600 (600/850) / min 250 / buffer 1100 / max 5 / unchanged | min_profit_since_last_usd=500 | 125.99 | 72.99 | 30 ca/30 ca |
| `fundednext-futures-rapiddaily-50k` | 50K | - | 3000 | 2000/2000 | 2100 -> 100/2100 -> 100 | 1000/1000 | 4/4 | -/- | 0.90 / 1000 (1000/1250) / min 250 / buffer 2100 / max 5 / unchanged | min_profit_since_last_usd=500 | 299.99 | 177.99 | 30 ca/30 ca |
| `fundednext-futures-rapidpro-100k-dlladdon` | 100K | daily_loss_limit | 5000 | 2500/2500 | 2600 -> 100/2600 -> 100 | 1250/1250 | 6/6 | -/0.4 | 0.90 / 2000 (2000/2500) / min 250 / buffer 0 / max 5 / unchanged | min_days_since_last=3, min_profit_since_last_usd=500 | 433.99 | 237.99 | 30 ca/30 ca |
| `fundednext-futures-rapidpro-100k` | 100K | - | 5000 | 2500/2500 | 2600 -> 100/2600 -> 100 | -/- | 6/6 | -/0.4 | 0.90 / 2000 (2000/2500) / min 250 / buffer 0 / max 5 / unchanged | min_days_since_last=3, min_profit_since_last_usd=500 | 483.99 | 287.99 | 30 ca/30 ca |
| `fundednext-futures-rapidpro-25k-dlladdon` | 25K | daily_loss_limit | 1500 | 1000/1000 | 1100 -> 100/1100 -> 100 | 500/500 | 2/2 | -/0.4 | 0.90 / 600 (600/850) / min 250 / buffer 0 / max 5 / unchanged | min_days_since_last=3, min_profit_since_last_usd=500 | 105.99 | 52.99 | 30 ca/30 ca |
| `fundednext-futures-rapidpro-25k` | 25K | - | 1500 | 1000/1000 | 1100 -> 100/1100 -> 100 | -/- | 2/2 | -/0.4 | 0.90 / 600 (600/850) / min 250 / buffer 0 / max 5 / unchanged | min_days_since_last=3, min_profit_since_last_usd=500 | 125.99 | 72.99 | 30 ca/30 ca |
| `fundednext-futures-rapidpro-50k-dlladdon` | 50K | daily_loss_limit | 3000 | 2000/2000 | 2100 -> 100/2100 -> 100 | 1000/1000 | 4/4 | -/0.4 | 0.90 / 1000 (1000/1250) / min 250 / buffer 0 / max 5 / unchanged | min_days_since_last=3, min_profit_since_last_usd=500 | 259.99 | 132.99 | 30 ca/30 ca |
| `fundednext-futures-rapidpro-50k` | 50K | - | 3000 | 2000/2000 | 2100 -> 100/2100 -> 100 | -/- | 4/4 | -/0.4 | 0.90 / 1000 (1000/1250) / min 250 / buffer 0 / max 5 / unchanged | min_days_since_last=3, min_profit_since_last_usd=500 | 299.99 | 172.99 | 30 ca/30 ca |

Column notes: "eval" is the Challenge phase (Direct has none, so its eval cells are `-`); "MLL eval/funded" is the Maximum Loss Limit amount; the lock cell shows the trailing trigger offset and the locked offset in USD above the starting balance, and "+ 1st payout" marks a second trigger that fires the same lock on the first withdrawal (Flex funded, Direct); `payout: split / cap / min / buffer / count / after` shows the reward share, the first cap (and the from-4th-reward cap for Rapid Pro and Rapid Daily), the minimum withdrawal, the buffer above it, the reward count and `threshold_after_payout`. "reset fee" is empty for Direct because a Direct account cannot be reset.

## 4. What the v2 migration changed

Every value below is either unchanged from the v1 draft (re-quoted from the same snapshot) or read
fresh from an official page. Nothing was inferred.

**New in every file:**

- `schema_version: 2`, a top-level `reset` clock (`17:00:00 America/Chicago`, quoted in
  section 10)
  and `commissions` (section 5).
- `evidence` on every rule, `assumption` where a default was applied, `conflicts` where the pages
  contradict themselves.
- `comparison` and `action` on every rule (the v2 vocabulary replaced the v1 `severity`,
  `consequence` and `on_excess` fields), `hwm_basis` on every trailing drawdown and
  `lock.on: [hwm]` on every lock (a list, per round 2; Flex funded and Direct add `first_payout`).
- `evaluated: eod` on every Challenge profit target with the assumption
  `unspecified_target_frequency_is_eod`: the pages state the target's basis but not when it is
  tested, and the ADR-0107 section 7 intraday default is for **failure thresholds** only (it makes
  enforcement stricter). For a pass condition the conservative reading is the end of the trade date
  on the closed balance, so the trader passes no earlier than the close and a later same-day breach
  still counts. A target is never treated as intraday unless the firm states it.
- `inactivity`: 30 consecutive calendar days for the Challenge and FundedNext accounts, 7 for
  Direct. This replaced a v1 `not_modeled` entry. The three Direct files carry ONE phase, so their
  only inactivity rule is `funded_inactivity` at 7 days; the twelve Challenge-bearing files carry
  both.
- `compliance` rules for copy/group trading and account sharing (section 7).
- `challenge_reset_fee` (`fee_kind: reset`, `when: on_reset`) in every plan that can be reset. This
  replaced a v1 `not_modeled` entry; Direct cannot be reset, so it carries no reset fee.

**New by plan:**

- Flex (challenge): `consistency` (`max_day_share: 0.4`, `applies_to: pass`). The firm raises the
  required profit to highest day / 40% instead of failing the account, and that is arithmetically
  the same test as "profit >= target AND best day <= 40% of total profit", so the v1 `not_modeled`
  entry is removed.
- Flex (funded): `max_share_of_withdrawable: 0.5`, `min_profit_since_last_usd: 500`,
  `threshold_after_payout: lock_on_first_payout`, `window: since_last_payout`.
- Rapid Pro / Rapid Daily (funded): `min_profit_since_last_usd: 500`,
  `max_usd_by_payout` (the cap rises from the 4th reward: 600 -> 850, 1,000 -> 1,250,
  2,000 -> 2,500), `window: since_last_payout`.
- Direct (funded): `max_payouts: 5` (the page states the account concludes after the 5th reward; the
  v1 draft had `null`), `threshold_after_payout: lock_on_first_payout`.
- Rapid Pro (funded): `consistency` stays a payout gate, now with an explicit
  `window: since_last_payout`.

**`not_modeled` entries removed because the vocabulary now models them exactly:** the Flex 40%
consistency rule that raises the target, the 50% withdrawable cap, the $500 cycle-profit floor, the
reset fee, inactivity closure, the escalating payout cap, and (Flex and Direct) the first-withdrawal
MLL reset, which is declared on the payout rule as `threshold_after_payout: lock_on_first_payout`.
That last one kept a `not_modeled` entry through the v2 pass because the engine could not yet act on
the declaration; the round-2 `lock.on: [hwm, first_payout]` removed the entry (section 5b).

**Unchanged values worth re-stating:** the MLL lock is modelled at the lock point as a level (floor
= initial + $100, reached when the end-of-day balance reaches initial + limit + $100), which is the
more restrictive of the two readings the firm publishes; the other reading is a sensitivity scenario
in every Flex/Rapid Pro/Rapid Daily file (see the conflicts below). The trailing high-water mark is
marked on the **end-of-day balance** (`hwm_basis: balance`), not on equity: the pages say the MLL
"updates once per day based on your highest balance that day". The tested basis is equity
(`basis: equity`, `evaluated: intraday`), because "a floating loss that hits the MLL during a live
trade breaches your account instantly".

## 5. Commissions

The firm's own commission article (`20261122_fn_a_commissions.html`, sha256
`d3243eb03af444670f9475e44d99c4c3ef36dd85cbca4be7cfdd30c3cca71a02`) defines the all-in rate and
gives one worked example:

> "You place a Buy trade of 3 contracts on the E-mini Nasdaq-100 (NQ), where the all-in rate is
> $2.88 per contract: 3 contracts x $2.88 x 2 = $17.28 So your total commission for opening and
> closing this trade would be $17.28 ."

- That is **NQ at 2.88 USD per contract per side**, charged on entry and exit (the article's
  "round-turn" is `number of contracts x all-in rate x 2`). The rate is an all-in rate: broker
  commission, exchange and NFA fees and clearing fees together, which is what the ruleset's
  `per_side_usd` replaces (the attempt zeroes the run's exchange, clearing and regulatory fees when
  the ruleset's commission is used).
- **Every other root is unpublished.** The article sends the reader to each platform's pricing page
  ("simply search for the instrument to view its associated Commission/Fees. For example,
  NinjaTrader's rates are available on the NinjaTrader Commissions page .") and no FundedNext page
  carries a per-root or per-platform table: ES, MES and MNQ have no known commission in these files.
- Consequence, and the reason `not_modeled` keeps a material entry
  (`commission_table_not_published_per_root`): a run on an unpublished root has **no known
  commission**, so its cost-dependent statistics are `unavailable` unless an explicit, named cost
  assumption is passed. A commission is never treated as zero. The NQ figure is declared at ruleset
  level, so an attempt on NQ uses it and an attempt on ES does not inherit it.
- `commissions.platform` is `null`: the article is not platform-specific and each file's `platform`
  field names three platforms, which a single per-side table cannot separate. Reading the
  Tradovate/NinjaTrader/TradingView pricing pages per platform is an open owner decision
  (section 9, item 2), not a value guessed here.
- **Three of the four components are `included`; `other` is `unknown`** (`Commissions` now REQUIRES
  the field). The article's own definition is the evidence: the all-in rate "includes the broker
  commission, exchange & NFA fees, and the clearing fee", the three components it then lists, so
  those three are `included` (`official_quote`) and are not charged on top of the 2.88 USD per side.
  The fourth key, `other`, is `unknown` (`evidence: not_stated`, text "the all-in rate names three
  components ... and no other per-side charge"): the article names no fifth charge, so nothing is
  inferred and no amount is invented. An attempt therefore charges the ruleset's commission and
  leaves `other` a gap, which the preliminary upper-bound file fills for a reference run; the cost
  statistic is `conditional` (or `unavailable` when another gap remains, ADR-0107's 2026-11-24
  amendment). The `commissions.source` attribution's quote is the "What makes up the all-in rate?"
  passage read through the worked NQ example, so one verbatim quote carries both the component
  declarations and the amount; the section label is that passage's heading.

## 5b. Round 2 changes (the second C7b pass)

The round-2 vocabulary (ADR-0107 sections 7-13) made three declarations REQUIRED and added nine
generic fields. This pass updated all fifteen files: `uv run crucible prop validate <file> --json`
passes on every one of them, the quote/hash self-check re-reads 411 attributions with 0 missing, and
the conflict scenarios still build (each alternative is applied as the rule's whole `lock`
field and the switched ruleset re-validates).

**Now required, added or fixed in every file:**

- `commissions.components: every component `included`` (section 5), sourced from the article's
  own definition of the all-in rate.
- `lock.on` is a LIST (`on: [hwm]`); the schema refuses a bare `on: hwm`. Every conflict's
  `selected_value` and every alternative `value` were rewritten the same way, because a scenario
  applies the alternative as the rule's whole `lock` field and then re-validates the ruleset.
- `news_restriction.effect` (`block|contract_cap`) is required only WHERE a news rule exists. None
  exists here (section 6), so no file carries one.

**Round-2 fields used, and the `not_modeled` entries they lift (9 entries, 6 files):**

- `lock.on: [hwm, first_payout]` (Flex funded, Direct): the first withdrawal locks the MLL at the
  lock point (initial balance + $100) even when the trailing level had not reached it. That statement
  is now the trailing rule's second trigger, so a withdrawal before the account reaches the lock
  point freezes the floor at the firm's level instead of leaving it below.
  `max_loss_limit_reset_after_first_withdrawal` (material; the three Flex files and the three
  Direct files) is removed because the effect is enforced, not merely declared. The funded lock-point
  conflict's selected value and its alternative both carry the two triggers, so the sensitivity
  scenario still differs from the primary in the lock LEVEL only, never in what fires it. The
  Challenge phase keeps `on: [hwm]`: no withdrawal happens there.
- `consistency.numerator_window` / `denominator_window` (Direct): the Perpetual Consistency Rule
  compares the all-time best day with the CURRENT cycle's profit, so it is declared as
  `max_day_share: 0.2`, `applies_to: payout`, `numerator_window: all_time`, `denominator_window:
  current_cycle`, `action: block_payout`. `direct_perpetual_consistency_20pct` (material; the three
  Direct files) is removed. The engine measures the cycle from the balance the cycle opened at and
  re-anchors that balance after every withdrawal, which is the "best day carries forward" mechanism
  the page describes.
- `payout.threshold_after_payout: lock_on_first_payout` was already declared on Flex and Direct and
  is now ENFORCED by the lock trigger above (it was a declared-but-inert value in the v2 pass).
  `set_threshold` / `set_threshold_to` is deliberately NOT used: the level the firm names (initial +
  $100) is exactly the lock the trailing rule already declares, so a second declaration in the payout
  rule would duplicate the same level instead of adding a source.

**Round-2 vocabulary that did not fit, and the source that rules it out (nothing was invented):**

- `payout.max_usd: unknown` - unused. Every plan states its cap (600/850, 1,000/1,250, 2,000/2,500
  for Rapid Pro and Rapid Daily; Flex 1,500/2,500/4,000 with `max_share_of_withdrawable: 0.5`; Direct
  1,200/2,000/2,500), and no file declares `unlimited`, so no payout or cash statistic is an upper
  bound.
- `payout.min_new_profit_share_of_request` - unused. No page states that a share of a request must be
  new profit; the cycle floors are absolute amounts (`min_profit_since_last_usd: 500`).
- `news_restriction`, including `effect: contract_cap` and the event types the calendar now carries
  (`PPI`, `FOMC_PRESS_CONFERENCE`, `FOMC_MINUTES`) - unused. News trading is allowed with no timing
  or event-type restriction (section 6), so there is no window to declare and no calendar
  dependency in these files.
- `activity_requirement` - unused. The only gap rule is `inactivity` (30 calendar days, 7 for
  Direct). Flex's "at least 5 Benchmark Days before every withdrawal" is a per-cycle count on the
  payout rule (`min_profitable_days: 5`, `min_day_profit_usd`), and Direct's "at least one trade per
  week (Monday through Friday)" is a calendar-week statement, not a rolling window: the round-2 rule
  tests EVERY rolling window of M days, which is stricter than the firm states (open question 6).
- a conflict alternative of `absent` - unused. No second official page says a declared rule does not
  exist; the near-candidates were checked and are consistent rather than contradictory. The Rapid
  Daily DLL that "applies by default" (plan pages) is also stated by the customer agreement
  (Futures Challenge Terms 1.2.10), the Rapid Pro DLL exists only with the add-on (terms 1.2.5) and
  the base files carry none, and Direct is named as the 7-calendar-day inactivity exception on the
  inactivity article itself.
- a session-relative `flat_by` (`minutes_before_session_end`) - unused. The firm states a fixed
  clock ("Any open positions at 3:10 PM CT are closed automatically by the system"), not an offset
  from the scheduled session end, and no page states a holiday or early-close behaviour. A
  session-relative reading would be the engine's inference, so `time: 15:10:00` with
  `tz: America/Chicago` stays. No file carried a `holiday_early_close` entry to drop.

## 6. News rules

**There is no news-trading restriction on any FundedNext Futures plan, and none is declared.**

#### `news_trading_unrestricted`
- url: https://fundednext.com/general-rules/futures/what-is-allowed
- snapshot: `20261122_fn_rules_allowed.html`
- sha256: `3653ad4821f3a66bc14e8c1635e31e20b6e65586f552a1769e7ffbd1b68292be`
- section: 1 News Trading
- quote: "News trading is allowed across all account models with no restrictions on timing or news
  event type. No restrictions. Open, close, or hold positions through any scheduled or unscheduled
  news event, including NFP, CPI, FOMC, GDP releases, and geopolitical events."

The plan pages agree: the Flex rules table lists "News Trading: Allowed" and the Rapid page lists
"News Trading: Allowed Allowed" for both paths. So the event types the page names (NFP, CPI, FOMC,
GDP, geopolitical) need no `news_restriction`, there is no pre/post window, no restricted
instrument, no flatten behaviour and no calendar coverage gap: the rule is that nothing is blocked.
A `news_restriction` rule with an empty window would misrepresent that, and a `not_modeled` entry
would suggest something is unmodeled, so the absence is the model. The economic-event calendar is
therefore not needed for FundedNext attempts.

## 7. Compliance and conduct

`crucible.prop.attempt.practical_eligibility` reports `blocked_by_compliance` only when a **critical**
compliance rule applies to the attempt's execution mode, so the materiality below is load-bearing.

**Nothing here blocks an automated strategy.** The firm allows it explicitly:

#### `automated_trading_allowed`
- url: https://fundednext.com/general-rules/futures/what-is-allowed
- section: 2 Automated Systems (EAs and Bots)
- quote: "EAs and bots are allowed on both the Challenge and FundedNext Account. Use automated
  strategies through any platform integration that connects to Tradovate. Setup, configuration, and
  troubleshooting are not supported by FundedNext."

That quote is the reason no automation `compliance` rule exists on any of these files. It is the
opposite of Apex's ban, and a reviewer coming from the Apex rulesets should expect no blocker here.

Every file declares two `compliance` rules in **each phase** (the forbidden-strategies page says
"Applies in both Challenge and FundedNext Account Phases"):

| rule | restriction | materiality | why this materiality |
|---|---|---|---|
| `*_compliance_copy_and_group_trading` | `copy_and_group_trading` | material | the stated exception is copying between accounts all registered to the trader; a single simulated account cannot use it, and a strategy that copies a third party is not eligible. Not critical, because a non-copying strategy (the normal case) is unaffected |
| `*_compliance_account_sharing` | `account_sharing` | immaterial | a mechanical single-account attempt cannot let someone else trade or trade someone else's account; recorded so the published surface is complete |

Conduct clauses that are **not** expressible as a compliance rule (a single simulated account cannot
be screened for them) stay `not_modeled` with materiality: sub-minute holding and micro-scalping,
cross-account and correlated hedging, the 2% price-limit entry ban and the remaining qualitative
prohibited-strategy families (section 8). None of them is `critical`, so an attempt stays `eligible`
in `practical_eligibility` and the coverage says `conditional_on_modeled_rules` instead: the report
must not read as "practically valid" for a strategy that grids, scalps sub-minute or hedges.

## 8. `not_modeled` by materiality (all fifteen files)

**MATERIAL** (each of these can change a mechanical outcome or a payout decision, so a report that carries it is `conditional` at best):

- `cme_price_limit_2pct_entry_ban` (all fifteen files): No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here.
  - source, quoted per file from that plan's own page: <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies
- `commission_table_not_published_per_root` (all fifteen files): The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied.
  - source, quoted per file from that plan's own page: <https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?
- `cross_account_hedging` (all fifteen files): Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it.
  - source, quoted per file from that plan's own page: <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies
- `prohibited_strategy_clauses` (all fifteen files): Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible.
  - source, quoted per file from that plan's own page: <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies
- `sub_minute_holding_and_micro_scalping` (all fifteen files): Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise.
  - source, quoted per file from that plan's own page: <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What is the Micro-Scalping policy for the FundedNext Futures Direct Account?

**IMMATERIAL** (recorded for completeness; the modelled result is not measurably different):

- `excess_contract_penalty` (all fifteen files): Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely.
  - source, quoted per file from that plan's own page: <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §Contract limits
- `reward_request_same_day_trade_rule` (all fifteen files): A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow.
  - source, quoted per file from that plan's own page: <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §How do I request my Performance Reward from the FundedNext Futures Direct Account?

## 9. Open questions for the owner

**The 2026-11-24 review round answered these (section 0).** Item 1 and 3 -> F12 (the lock-level
reading confirmed, the note stays the sensitivity scenario); item 2 -> F7 (the two platform pages
that publish a schedule were read: three plan tiers, excluding the exchange/clearing/NFA fees, so
the rulesets are not split and the commission stays a gap on every root but NQ); item 4 -> F10
(trading days, declared `provisional_conservative`); item 5 -> F2 (the current-cycle window, the
more restrictive reading, now supported by the payout criteria's "current cycle" column); item 8 ->
F13 (the end-of-day observation confirmed); item 9 -> F19 (Legacy stays undrafted, the notice is
quoted in section 2); item 10 -> F21 and F4 (the base is the highest published original or current
price, and every discount is a promotion); item 11 -> F22 (the balance reading confirmed, `<=`);
item 12 -> F24 (confirmed immaterial); the `other` component question -> F8 (kept `unknown`). Items
6 and 7 were not part of the round and stay open as written.

### Per-component costs (C7b fix, 2026-11-22)

`commissions.includes_exchange_and_regulatory_fees` is gone. The ruleset now declares, for each of the four components, whether the firm's per-side commission CONTAINS it (`included`), EXCLUDES it (`excluded`, so the run adds the dataset's amount for its participant type) or does not say (`unknown`, which is never a zero cost). All four keys are required, and no component may be inferred from another firm's page, another product or another participant type (ADR-0107 section 10 as amended).

| Component | Status in the files | Evidence kind | Evidence |
|---|---|---|---|
| `exchange` | `included` | `official_quote` | "The all-in rate has three components: Commission — the fee charged by the broker for executing the trade. Exchange & NFA Fee — charged by the exchange and the National Futures Association. ... Clearing Fee — charged by the clearing firm (also known as an FCM)." |
| `clearing` | `included` | `official_quote` | the same sentence ("Clearing Fee — charged by the clearing firm") |
| `nfa` | `included` | `official_quote` | the same sentence ("Exchange & NFA Fee — charged by the exchange and the National Futures Association") |
| `other` | `unknown` | `not_stated` | the article names three components and no other per-side charge |

An `excluded` component needs the run's participant PROFILE (`--participant-profile`): each fee row names the one classification dimension it needs (`cme_membership_status`, `nfa_assessment_eligibility`, ...), a dimension the profile leaves out makes that component a gap, and using the profile makes the cost `conditional`. An `unknown` component is a gap, and the only way to a number is a cost-assumption FILE the user passes, which prices exactly the root and component it names and is recorded by its SHA-256. The unverified owner reference in `docs/data/cme-exchange-fees.md` ("Estimated fee per side") is documentation only: the engine never reads it.

Owner questions, one per component the files declare `unknown`:

1. **other**: Is there any other per-side charge beside the commission, the exchange fee, the clearing fee and the NFA assessment?


1. **The first-withdrawal MLL reset is now enforced (Flex, Direct).** The trailing rule declares
   `lock.on: [hwm, first_payout]`, so the first withdrawal freezes the floor at the lock point
   (initial + $100) whether or not the high-water mark had reached it; the payout rule's
   `threshold_after_payout: lock_on_first_payout` names the same event. Confirm two things: that the
   reset applies to the withdrawal taken FIRST even when it happens before the MLL ever locked, and
   that LATER withdrawals do not move the floor again (the lock fires once, on the first payout).
2. **Commission table per platform.** Only NQ has a published all-in rate (2.88 USD per side, an
   example). The other roots and the per-platform differences (Tradovate vs NinjaTrader vs
   TradingView) are not on any FundedNext page. Decision needed: read the three platform pricing
   pages and split each ruleset per platform (which changes the ruleset id), or keep `status: known`
   with NQ only and accept `commissions unknown` on ES/MES/MNQ.
3. **The MLL lock reading.** Every Flex/Rapid Pro/Rapid Daily file resolves the contradiction
   between "MLL Locks At $50,100" (a table of levels) and "locks once your BALANCE reaches the lock
   point" (the same page's note) in favour of the level reading, the more restrictive one. The note's
   reading is kept as a sensitivity scenario, `mll_lock_point_<phase>#0`, and is simulated beside
   the primary. Confirm the level reading.
4. **Rapid Pro's 3-day reward cadence unit.** The article says rewards "can be withdrawn every 3
   days" without naming the unit; `payout.min_days_since_last` counts trading days, so the model
   requires 3 trading days since the previous withdrawal. Confirm, or switch to calendar days with
   an engine change.
5. **Rapid Pro's consistency window.** The funded 40% rule compares "your highest profit in a single
   day" with "your total profit" without saying whether the total is all-time or the current cycle.
   `window: since_last_payout` is the more restrictive reading and is declared; `all_time` is the
   alternative.
6. **Direct's inactivity window.** The inactivity article gives 7 consecutive calendar days for
   Direct; the Direct page says "at least one trade per week (Monday through Friday)" and "if you
   don't place any trade during a trading week, your account will be breached". The article's number
   is modelled (7 `calendar_days`, `observed: eod`); the trading-week phrasing would be 5
   `trading_days`. Both are official; the article is the operative count.
7. **Direct has no cycle-profit floor.** Its eligibility table lists only the buffer, the perpetual
   consistency rule, the min/max withdrawal and the 90% share, so `min_profit_since_last_usd: 0` and
   `min_days_since_last: 0`. Confirm the absence rather than a missing number.
8. **Whether a Challenge pass requires a flat book.** Not stated on any page; `require_flat: false`
   with `basis: balance` (the target is defined on closed-position P&L). The rule is
   `evidence: assumption` because the pages are silent on when the target is tested: a pass
   condition is evaluated at the end of the trade date on the closed balance
   (`unspecified_target_frequency_is_eod`), the conservative reading, since the trader then passes
   no earlier than the close and a later same-day breach still counts. The intraday default applies
   to failure thresholds only.
9. **Legacy.** Still in the help centre, still in the general tables, absent from the purchase
   chooser and undated. Draft it, or record a discontinuation date, if the firm publishes one.
10. **Discount prices.** Every fee is the current list price from the reset-fee table; the site also
    advertises first-purchase discounts (for example $74.99 for Flex 50K with code FNFLEX) and the
    add-on bundles price Rapid Pro *below* the base model. Discounts are checkout variables, not
    rules.
11. **Direct's perpetual consistency denominator.** The rule is declared with
    `numerator_window: all_time` and `denominator_window: current_cycle`, so the cycle's profit is
    the balance less the balance the cycle opened at. The page says "your current cycle's total
    profit", which is the same thing for a balance that moves only by trading P&L; confirm that
    balance reading (it is also what makes the best day "carry forward" after a withdrawal). The
    numerator is the best RULE-DAY's profit, not the best single trade's.
12. **The reward-request same-day rule** (a trade on the day removes the transfer-to-wallet option)
    is modelled as immaterial: the payout rule evaluates at every rule-day close, so a payout can be
    taken a day earlier than the firm would allow.

## 10. Quote index - values whose provenance is a second page

`PayoutRule` carries one attribution, so each plan's payout quote was chosen to cover **every**
declared payout value. The pages that support values quoted in more than one rule:

#### `all models: session hours 17:00 -> 15:10 CT`
- url: https://fundednext.com/general-rules/futures/trading-platforms
- snapshot: `20261122_fn_rules_platforms.html`
- sha256: `79415d4a3efa3d7b2b11cac3b727501a4605e1e528d750c5a0e3a4d9ae90c6ee`
- quote: "Trading runs every day from ⁦5:00⁩ PM CT to ⁦3:10⁩ PM CT the following day. The market stays
  closed from ⁦3:10⁩ PM CT to ⁦5:00⁩ PM CT. Any open positions at ⁦3:10⁩ PM CT are closed automatically by
  the system."

#### `all models: rule-day boundary 5:00 PM CT (the top-level reset clock)`
- url: https://fundednext.com/general-rules/futures/trading-objectives
- snapshot: `20261122_fn_rules_objectives.html`
- sha256: `e903fbb58fe67481c98c1924bdd160f23662bd0d9ebdbf2c5aecb576a86e8845`
- quote: "On Rapid and Direct, breaching the DLL is a soft breach — trading pauses for the rest of
  the session and resumes the next day. Resets daily at ⁦⁦5:00⁩ PM CT.."
- and, for the end-of-day mark itself, the loss-limit article
  (`20261122_fn_a_dll_mll.html`, sha256
  `dc9d21025105fca4b3465b8ad62dcd5be662696ffd24f8d488ac15b9ec75b934`): "It updates once per day at the
  end of the trading day (05:00 PM CT) — not in real time."
- both sentences are `supporting_sources` in the files since the 2026-11-24 review round: the first
  on every `daily_loss` rule (whose `reset` is `17:00:00 America/Chicago`), the second (with the
  lock-level sentence) on the two trailing drawdowns. Before the round the clock had no attribution
  at all and this entry was a claim with nothing behind it (F9).

#### `all models: profit target on closed-position P&L`
- url: https://fundednext.com/general-rules/futures/trading-objectives
- section: 1 Profit Target
- quote: "A required profit target to complete the Challenge. Calculated on closed-position P&L."

#### `all models: MLL marked on the highest end-of-day balance`
- url: https://fundednext.com/general-rules/futures/trading-objectives
- section: 3 Maximum Loss Limit
- quote: "The MLL is calculated on the highest end-of-day balance. It trails up as the account hits
  new closing highs, locks once it reaches the initial balance, and does not decrease during
  losses."

The funded phases quote their own MLL table ("The Maximum Loss Limit (MLL) continues to apply on
your funded account, using the same Trailing End-of-Day (EOD) system as the Challenge") and that
sentence is what carries the end-of-day-balance basis into the funded rule; Direct's page states it
outright ("using the Trailing End-of-Day (EOD) system that updates once per day based on your
highest balance that day").

## 11. Values the pages do NOT state

- **Minimum trading days in any Challenge**: none is stated ("There are no Benchmark Day requirements
  during the Challenge Phase for any Challenge Account"), so no `min_trading_days` rule is drafted
  and no `not_modeled` entry is needed.
- **Time limit**: absent by statement ("There is no time limit"), so `max_calendar_days: null` and
  `phase.max_trading_days: null` with no rule.
- **Effective date**: no page states when these rules took effect; `effective_from` is 2026-11-22
  (the Flex rules article is dated October 13, 2026, a publication date, not an effective date).
- **Instruments beyond the four named roots**: the symbols page names NQ, MNQ, ES and MES and ends
  with "and more". YM, RTY, NKD, MYM and M2K are never named on any FundedNext Futures page read
  here, so they are **not** in `instruments`, and no commission is declared for them.
- **Whether a Challenge pass requires a flat book**: not stated; `require_flat: false` (open
  question 8).
- **Commissions** other than the NQ example (section 5).
- **Add-on menu**: the Flex funnel advertises "13" add-ons but only the Rapid Pro daily-loss add-on
  changes a rule value and has published numbers; `addons: []` elsewhere.

## 12. UNREADABLE / unusable URLs

None. Every page used returned HTTP 200 with its rule text in the raw bytes: `fundednext.com` is a
Next.js app whose rule content is server-rendered, and the Intercom help centre renders each article
body into the HTML (no JSON API or JS execution needed). No value was read from an image or a
JS-only widget. One page was fetched for this migration (the commission article,
`20261122_fn_a_commissions.html`); its sha256 is in section 5 and in every file.

## 13. Every file in detail (generated from the YAML)

The tables below were generated from the files before the 2026-11-24 review round and list each
file's rules, values, evidence and sources. They do NOT show the round's `promotions`,
`supporting_sources` or named assumptions: section 0.6 lists those per file, and
`crucible prop validate` (or the YAML itself) is the authority for any total.

### `fundednext-futures-direct-100k`

- account: 100000 USD (100K), program `Futures Direct`, platform Tradovate / NinjaTrader / TradingView, addons none, as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `fundednext_account` (funded, start 100000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=3500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm, first_payout], at_offset_usd: 3600, locked_offset_usd: 100}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What is the Maximum Loss Limit on the FundedNext Futures Direct Account? |
| `funded_daily_loss` | `daily_loss` | `amount_usd=2000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §Is there a daily loss limit on the FundedNext Futures Direct Account? |
| `funded_contract_limit` | `max_contracts` | `limit=6`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What are the contract limits on the FundedNext Futures Direct Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_performance_reward` | `payout` | `min_days_since_last=0`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=3600`, `split=0.90`, `min_usd=1500`, `max_usd=2000`, `min_profit_since_last_usd=0`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=lock_on_first_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What are the Performance Reward eligibility criteria for the FundedNext Futures Direct Account? |
| `funded_perpetual_consistency` | `consistency` | `max_day_share=0.20`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=all_time`, `numerator_window=all_time`, `denominator_window=current_cycle`, `comparison=<=`, `action=block_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §Is there a Consistency Rule on the FundedNext Futures Direct Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=7`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Fees (attempt cost accounting, never in the ledger):

- `account_purchase_fee`: evaluation 584.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What account sizes and prices are available?

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What is the Micro-Scalping policy for the FundedNext Futures Direct Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §How do I request my Performance Reward from the FundedNext Futures Direct Account?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=3500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm, first_payout], at_offset_usd: 3600, locked_offset_usd: 100}`
- [ ] `funded_daily_loss` (fundednext_account): `amount_usd=2000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=6`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_perpetual_consistency` (fundednext_account): `max_day_share=0.20`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=all_time`, `numerator_window=all_time`, `denominator_window=current_cycle`, `comparison=<=`, `action=block_payout`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=7`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=0`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=3600`, `split=0.90`, `min_usd=1500`, `max_usd=2000`, `min_profit_since_last_usd=0`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=lock_on_first_payout`

fees and commissions:

- [ ] `account_purchase_fee` (fundednext_account): `fee_kind=evaluation`, `amount_usd=584.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

### `fundednext-futures-direct-150k`

- account: 150000 USD (150K), program `Futures Direct`, platform Tradovate / NinjaTrader / TradingView, addons none, as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `fundednext_account` (funded, start 150000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=5000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm, first_payout], at_offset_usd: 5100, locked_offset_usd: 100}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What is the Maximum Loss Limit on the FundedNext Futures Direct Account? |
| `funded_daily_loss` | `daily_loss` | `amount_usd=3000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §Is there a daily loss limit on the FundedNext Futures Direct Account? |
| `funded_contract_limit` | `max_contracts` | `limit=8`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What are the contract limits on the FundedNext Futures Direct Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_performance_reward` | `payout` | `min_days_since_last=0`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=5100`, `split=0.90`, `min_usd=2000`, `max_usd=2500`, `min_profit_since_last_usd=0`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=lock_on_first_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What are the Performance Reward eligibility criteria for the FundedNext Futures Direct Account? |
| `funded_perpetual_consistency` | `consistency` | `max_day_share=0.20`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=all_time`, `numerator_window=all_time`, `denominator_window=current_cycle`, `comparison=<=`, `action=block_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §Is there a Consistency Rule on the FundedNext Futures Direct Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=7`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Fees (attempt cost accounting, never in the ledger):

- `account_purchase_fee`: evaluation 754.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What account sizes and prices are available?

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What is the Micro-Scalping policy for the FundedNext Futures Direct Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §How do I request my Performance Reward from the FundedNext Futures Direct Account?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=5000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm, first_payout], at_offset_usd: 5100, locked_offset_usd: 100}`
- [ ] `funded_daily_loss` (fundednext_account): `amount_usd=3000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=8`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_perpetual_consistency` (fundednext_account): `max_day_share=0.20`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=all_time`, `numerator_window=all_time`, `denominator_window=current_cycle`, `comparison=<=`, `action=block_payout`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=7`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=0`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=5100`, `split=0.90`, `min_usd=2000`, `max_usd=2500`, `min_profit_since_last_usd=0`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=lock_on_first_payout`

fees and commissions:

- [ ] `account_purchase_fee` (fundednext_account): `fee_kind=evaluation`, `amount_usd=754.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

### `fundednext-futures-direct-50k`

- account: 50000 USD (50K), program `Futures Direct`, platform Tradovate / NinjaTrader / TradingView, addons none, as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `fundednext_account` (funded, start 50000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm, first_payout], at_offset_usd: 2100, locked_offset_usd: 100}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What is the Maximum Loss Limit on the FundedNext Futures Direct Account? |
| `funded_daily_loss` | `daily_loss` | `amount_usd=1000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §Is there a daily loss limit on the FundedNext Futures Direct Account? |
| `funded_contract_limit` | `max_contracts` | `limit=3`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What are the contract limits on the FundedNext Futures Direct Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_performance_reward` | `payout` | `min_days_since_last=0`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=2100`, `split=0.90`, `min_usd=800`, `max_usd=1200`, `min_profit_since_last_usd=0`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=lock_on_first_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What are the Performance Reward eligibility criteria for the FundedNext Futures Direct Account? |
| `funded_perpetual_consistency` | `consistency` | `max_day_share=0.20`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=all_time`, `numerator_window=all_time`, `denominator_window=current_cycle`, `comparison=<=`, `action=block_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §Is there a Consistency Rule on the FundedNext Futures Direct Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=7`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Fees (attempt cost accounting, never in the ledger):

- `account_purchase_fee`: evaluation 284.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What account sizes and prices are available?

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §What is the Micro-Scalping policy for the FundedNext Futures Direct Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules> §How do I request my Performance Reward from the FundedNext Futures Direct Account?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm, first_payout], at_offset_usd: 2100, locked_offset_usd: 100}`
- [ ] `funded_daily_loss` (fundednext_account): `amount_usd=1000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=3`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_perpetual_consistency` (fundednext_account): `max_day_share=0.20`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=all_time`, `numerator_window=all_time`, `denominator_window=current_cycle`, `comparison=<=`, `action=block_payout`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=7`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=0`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=2100`, `split=0.90`, `min_usd=800`, `max_usd=1200`, `min_profit_since_last_usd=0`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=lock_on_first_payout`

fees and commissions:

- [ ] `account_purchase_fee` (fundednext_account): `fee_kind=evaluation`, `amount_usd=284.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

### `fundednext-futures-flex-100k`

- account: 100000 USD (100K), program `Futures Flex`, platform Tradovate / NinjaTrader / TradingView, addons none, as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `challenge` (evaluation, start 100000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_max_loss_limit` | `trailing_drawdown` | `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §What is the Maximum Loss Limit in the Flex Challenge? |
| `challenge_contract_limit` | `max_contracts` | `limit=5`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §What are the contract limits in the Flex Challenge? |
| `challenge_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `challenge_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Pass conditions:

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_profit_target` | `profit_target` | `amount_usd=5000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False` | `assumption` | <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §What are the available account sizes in the Flex Challenge? |
| `challenge_consistency` | `consistency` | `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=pass`, `window=all_time`, `comparison=<=`, `action=promote_phase` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §Is there a Consistency Rule in the Flex Challenge? |

Fees (attempt cost accounting, never in the ledger):

- `challenge_entry_fee`: evaluation 273.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge
- `challenge_reset_fee`: reset 157.99 USD `when=on_reset` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge

#### phase `fundednext_account` (funded, start 100000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm, first_payout], at_offset_usd: 2600, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Flex FundedNext Account? |
| `funded_contract_limit` | `max_contracts` | `limit=5`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What are the contract limits on the Flex FundedNext Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_performance_reward` | `payout` | `min_days_since_last=0`, `min_profitable_days=5`, `min_traded_days=0`, `min_day_profit_usd=200`, `window=since_last_payout`, `buffer_usd=0`, `split=0.95`, `min_usd=250`, `max_usd=2500`, `max_share_of_withdrawable=0.5`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=lock_on_first_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What are the Performance Reward eligibility criteria for the Flex FundedNext Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

#### conflicts (both sources)

- `mll_lock_point_challenge` on `challenge_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §What is the Maximum Loss Limit in the Flex Challenge?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}` from <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §Important notes -> scenario `mll_lock_point_challenge#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($100,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $100,100, which would freeze the floor at $97,600. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.
- `mll_lock_point_funded` on `funded_max_loss_limit` field `lock`: SELECTED `{on: [hwm, first_payout], at_offset_usd: 2600, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Flex FundedNext Account?
  - alternative `#0` `{on: [hwm, first_payout], at_offset_usd: 100, locked_threshold_usd: 97600}` from <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §Important notes -> scenario `mll_lock_point_funded#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($100,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $100,100, which would freeze the floor at $97,600. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.

#### assumptions

- `challenge_profit_target`: `unspecified_target_frequency_is_eod` — The profit target is quoted on closed-position P&L, but no page says when it is tested. The intraday default belongs to failure thresholds, where it makes enforcement stricter; for a pass condition the conservative reading is the end of the trade date on the closed balance, because the trader then passes no earlier than the close and a later same-day breach still counts against the attempt. The same silence covers require_flat, which stays false because the target is defined on closed positions.

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What is the Micro-Scalping policy for the Flex FundedNext Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §How do I request my Performance Reward?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `challenge_max_loss_limit` (challenge): `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}`
- [ ] `challenge_contract_limit` (challenge): `limit=5`, `comparison=<=`, `action=clip`
- [ ] `challenge_flat_by` (challenge): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `challenge_inactivity` (challenge): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`
- [ ] `challenge_profit_target` (challenge): `amount_usd=5000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False`
- [ ] `challenge_consistency` (challenge): `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=pass`, `window=all_time`, `comparison=<=`, `action=promote_phase`
- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm, first_payout], at_offset_usd: 2600, locked_offset_usd: 100}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=5`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=0`, `min_profitable_days=5`, `min_traded_days=0`, `min_day_profit_usd=200`, `window=since_last_payout`, `buffer_usd=0`, `split=0.95`, `min_usd=250`, `max_usd=2500`, `max_share_of_withdrawable=0.5`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=lock_on_first_payout`

fees and commissions:

- [ ] `challenge_entry_fee` (challenge): `fee_kind=evaluation`, `amount_usd=273.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] `challenge_reset_fee` (challenge): `fee_kind=reset`, `amount_usd=157.99`, `when=on_reset`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `challenge_compliance_copy_and_group_trading` (challenge): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `challenge_compliance_account_sharing` (challenge): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

assumptions:

- [ ] `challenge_profit_target`: `unspecified_target_frequency_is_eod`

conflicts:

- [ ] `mll_lock_point_challenge`: {on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}
- [ ] `mll_lock_point_funded`: {on: [hwm, first_payout], at_offset_usd: 2600, locked_offset_usd: 100} selected over {on: [hwm, first_payout], at_offset_usd: 100, locked_threshold_usd: 97600}

### `fundednext-futures-flex-150k`

- account: 150000 USD (150K), program `Futures Flex`, platform Tradovate / NinjaTrader / TradingView, addons none, as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `challenge` (evaluation, start 150000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_max_loss_limit` | `trailing_drawdown` | `amount_usd=4000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 4100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §What is the Maximum Loss Limit in the Flex Challenge? |
| `challenge_contract_limit` | `max_contracts` | `limit=8`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §What are the contract limits in the Flex Challenge? |
| `challenge_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `challenge_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Pass conditions:

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_profit_target` | `profit_target` | `amount_usd=8000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False` | `assumption` | <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §What are the available account sizes in the Flex Challenge? |
| `challenge_consistency` | `consistency` | `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=pass`, `window=all_time`, `comparison=<=`, `action=promote_phase` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §Is there a Consistency Rule in the Flex Challenge? |

Fees (attempt cost accounting, never in the ledger):

- `challenge_entry_fee`: evaluation 490.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge
- `challenge_reset_fee`: reset 284.99 USD `when=on_reset` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge

#### phase `fundednext_account` (funded, start 150000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=4000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm, first_payout], at_offset_usd: 4100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Flex FundedNext Account? |
| `funded_contract_limit` | `max_contracts` | `limit=8`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What are the contract limits on the Flex FundedNext Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_performance_reward` | `payout` | `min_days_since_last=0`, `min_profitable_days=5`, `min_traded_days=0`, `min_day_profit_usd=250`, `window=since_last_payout`, `buffer_usd=0`, `split=0.95`, `min_usd=250`, `max_usd=4000`, `max_share_of_withdrawable=0.5`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=lock_on_first_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What are the Performance Reward eligibility criteria for the Flex FundedNext Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

#### conflicts (both sources)

- `mll_lock_point_challenge` on `challenge_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 4100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §What is the Maximum Loss Limit in the Flex Challenge?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 146100}` from <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §Important notes -> scenario `mll_lock_point_challenge#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($150,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $150,100, which would freeze the floor at $146,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.
- `mll_lock_point_funded` on `funded_max_loss_limit` field `lock`: SELECTED `{on: [hwm, first_payout], at_offset_usd: 4100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Flex FundedNext Account?
  - alternative `#0` `{on: [hwm, first_payout], at_offset_usd: 100, locked_threshold_usd: 146100}` from <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §Important notes -> scenario `mll_lock_point_funded#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($150,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $150,100, which would freeze the floor at $146,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.

#### assumptions

- `challenge_profit_target`: `unspecified_target_frequency_is_eod` — The profit target is quoted on closed-position P&L, but no page says when it is tested. The intraday default belongs to failure thresholds, where it makes enforcement stricter; for a pass condition the conservative reading is the end of the trade date on the closed balance, because the trader then passes no earlier than the close and a later same-day breach still counts against the attempt. The same silence covers require_flat, which stays false because the target is defined on closed positions.

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What is the Micro-Scalping policy for the Flex FundedNext Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §How do I request my Performance Reward?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `challenge_max_loss_limit` (challenge): `amount_usd=4000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 4100, locked_offset_usd: 100}`
- [ ] `challenge_contract_limit` (challenge): `limit=8`, `comparison=<=`, `action=clip`
- [ ] `challenge_flat_by` (challenge): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `challenge_inactivity` (challenge): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`
- [ ] `challenge_profit_target` (challenge): `amount_usd=8000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False`
- [ ] `challenge_consistency` (challenge): `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=pass`, `window=all_time`, `comparison=<=`, `action=promote_phase`
- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=4000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm, first_payout], at_offset_usd: 4100, locked_offset_usd: 100}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=8`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=0`, `min_profitable_days=5`, `min_traded_days=0`, `min_day_profit_usd=250`, `window=since_last_payout`, `buffer_usd=0`, `split=0.95`, `min_usd=250`, `max_usd=4000`, `max_share_of_withdrawable=0.5`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=lock_on_first_payout`

fees and commissions:

- [ ] `challenge_entry_fee` (challenge): `fee_kind=evaluation`, `amount_usd=490.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] `challenge_reset_fee` (challenge): `fee_kind=reset`, `amount_usd=284.99`, `when=on_reset`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `challenge_compliance_copy_and_group_trading` (challenge): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `challenge_compliance_account_sharing` (challenge): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

assumptions:

- [ ] `challenge_profit_target`: `unspecified_target_frequency_is_eod`

conflicts:

- [ ] `mll_lock_point_challenge`: {on: [hwm], at_offset_usd: 4100, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 146100}
- [ ] `mll_lock_point_funded`: {on: [hwm, first_payout], at_offset_usd: 4100, locked_offset_usd: 100} selected over {on: [hwm, first_payout], at_offset_usd: 100, locked_threshold_usd: 146100}

### `fundednext-futures-flex-50k`

- account: 50000 USD (50K), program `Futures Flex`, platform Tradovate / NinjaTrader / TradingView, addons none, as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `challenge` (evaluation, start 50000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_max_loss_limit` | `trailing_drawdown` | `amount_usd=1500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1600, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §What is the Maximum Loss Limit in the Flex Challenge? |
| `challenge_contract_limit` | `max_contracts` | `limit=3`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §What are the contract limits in the Flex Challenge? |
| `challenge_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `challenge_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Pass conditions:

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_profit_target` | `profit_target` | `amount_usd=2500`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False` | `assumption` | <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §What are the available account sizes in the Flex Challenge? |
| `challenge_consistency` | `consistency` | `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=pass`, `window=all_time`, `comparison=<=`, `action=promote_phase` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §Is there a Consistency Rule in the Flex Challenge? |

Fees (attempt cost accounting, never in the ledger):

- `challenge_entry_fee`: evaluation 141.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge
- `challenge_reset_fee`: reset 82.99 USD `when=on_reset` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge

#### phase `fundednext_account` (funded, start 50000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=1500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm, first_payout], at_offset_usd: 1600, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Flex FundedNext Account? |
| `funded_contract_limit` | `max_contracts` | `limit=3`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What are the contract limits on the Flex FundedNext Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_performance_reward` | `payout` | `min_days_since_last=0`, `min_profitable_days=5`, `min_traded_days=0`, `min_day_profit_usd=200`, `window=since_last_payout`, `buffer_usd=0`, `split=0.95`, `min_usd=250`, `max_usd=1500`, `max_share_of_withdrawable=0.5`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=lock_on_first_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What are the Performance Reward eligibility criteria for the Flex FundedNext Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

#### conflicts (both sources)

- `mll_lock_point_challenge` on `challenge_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 1600, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §What is the Maximum Loss Limit in the Flex Challenge?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48600}` from <https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules> §Important notes -> scenario `mll_lock_point_challenge#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($50,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $50,100, which would freeze the floor at $48,600. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.
- `mll_lock_point_funded` on `funded_max_loss_limit` field `lock`: SELECTED `{on: [hwm, first_payout], at_offset_usd: 1600, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Flex FundedNext Account?
  - alternative `#0` `{on: [hwm, first_payout], at_offset_usd: 100, locked_threshold_usd: 48600}` from <https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §Important notes -> scenario `mll_lock_point_funded#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($50,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $50,100, which would freeze the floor at $48,600. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.

#### assumptions

- `challenge_profit_target`: `unspecified_target_frequency_is_eod` — The profit target is quoted on closed-position P&L, but no page says when it is tested. The intraday default belongs to failure thresholds, where it makes enforcement stricter; for a pass condition the conservative reading is the end of the trade date on the closed balance, because the trader then passes no earlier than the close and a later same-day breach still counts against the attempt. The same silence covers require_flat, which stays false because the target is defined on closed positions.

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §What is the Micro-Scalping policy for the Flex FundedNext Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules> §How do I request my Performance Reward?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `challenge_max_loss_limit` (challenge): `amount_usd=1500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1600, locked_offset_usd: 100}`
- [ ] `challenge_contract_limit` (challenge): `limit=3`, `comparison=<=`, `action=clip`
- [ ] `challenge_flat_by` (challenge): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `challenge_inactivity` (challenge): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`
- [ ] `challenge_profit_target` (challenge): `amount_usd=2500`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False`
- [ ] `challenge_consistency` (challenge): `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=pass`, `window=all_time`, `comparison=<=`, `action=promote_phase`
- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=1500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm, first_payout], at_offset_usd: 1600, locked_offset_usd: 100}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=3`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=0`, `min_profitable_days=5`, `min_traded_days=0`, `min_day_profit_usd=200`, `window=since_last_payout`, `buffer_usd=0`, `split=0.95`, `min_usd=250`, `max_usd=1500`, `max_share_of_withdrawable=0.5`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=lock_on_first_payout`

fees and commissions:

- [ ] `challenge_entry_fee` (challenge): `fee_kind=evaluation`, `amount_usd=141.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] `challenge_reset_fee` (challenge): `fee_kind=reset`, `amount_usd=82.99`, `when=on_reset`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `challenge_compliance_copy_and_group_trading` (challenge): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `challenge_compliance_account_sharing` (challenge): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

assumptions:

- [ ] `challenge_profit_target`: `unspecified_target_frequency_is_eod`

conflicts:

- [ ] `mll_lock_point_challenge`: {on: [hwm], at_offset_usd: 1600, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48600}
- [ ] `mll_lock_point_funded`: {on: [hwm, first_payout], at_offset_usd: 1600, locked_offset_usd: 100} selected over {on: [hwm, first_payout], at_offset_usd: 100, locked_threshold_usd: 48600}

### `fundednext-futures-rapiddaily-100k`

- account: 100000 USD (100K), program `Futures Rapid Daily`, platform Tradovate / NinjaTrader / TradingView, addons none, as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `challenge` (evaluation, start 100000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_daily_loss` | `daily_loss` | `amount_usd=1250`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §Is there a daily loss limit in the Rapid Daily Challenge? |
| `challenge_max_loss_limit` | `trailing_drawdown` | `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Daily Challenge? |
| `challenge_contract_limit` | `max_contracts` | `limit=6`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §What are the contract limits in the Rapid Daily Challenge? |
| `challenge_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `challenge_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Pass conditions:

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_profit_target` | `profit_target` | `amount_usd=5000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False` | `assumption` | <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §What are the available account sizes in the Rapid Daily Challenge? |

Fees (attempt cost accounting, never in the ledger):

- `challenge_entry_fee`: evaluation 483.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge
- `challenge_reset_fee`: reset 287.99 USD `when=on_reset` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge

#### phase `fundednext_account` (funded, start 100000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Daily FundedNext Account? |
| `funded_daily_loss` | `daily_loss` | `amount_usd=1250`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §Is there a daily loss limit on the Rapid Daily FundedNext Account? |
| `funded_contract_limit` | `max_contracts` | `limit=6`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §What are the contract limits on the Rapid Daily FundedNext Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_performance_reward` | `payout` | `min_days_since_last=0`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=2600`, `split=0.90`, `min_usd=250`, `max_usd=2000`, `max_usd_by_payout=[2000, 2000, 2000, 2500, 2500]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §How much can I withdraw, and how often, from the Rapid Daily FundedNext Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

#### conflicts (both sources)

- `mll_lock_point_challenge` on `challenge_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Daily Challenge?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}` from <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §Important notes -> scenario `mll_lock_point_challenge#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($100,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $100,100, which would freeze the floor at $97,600. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.
- `mll_lock_point_funded` on `funded_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Daily FundedNext Account?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}` from <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §Important notes -> scenario `mll_lock_point_funded#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($100,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $100,100, which would freeze the floor at $97,600. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.

#### assumptions

- `challenge_profit_target`: `unspecified_target_frequency_is_eod` — The profit target is quoted on closed-position P&L, but no page says when it is tested. The intraday default belongs to failure thresholds, where it makes enforcement stricter; for a pass condition the conservative reading is the end of the trade date on the closed balance, because the trader then passes no earlier than the close and a later same-day breach still counts against the attempt. The same silence covers require_flat, which stays false because the target is defined on closed positions.

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §What is the Micro-Scalping policy for the Rapid Daily FundedNext Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §How do I request my Performance Reward?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `challenge_daily_loss` (challenge): `amount_usd=1250`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `challenge_max_loss_limit` (challenge): `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}`
- [ ] `challenge_contract_limit` (challenge): `limit=6`, `comparison=<=`, `action=clip`
- [ ] `challenge_flat_by` (challenge): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `challenge_inactivity` (challenge): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`
- [ ] `challenge_profit_target` (challenge): `amount_usd=5000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False`
- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}`
- [ ] `funded_daily_loss` (fundednext_account): `amount_usd=1250`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=6`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=0`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=2600`, `split=0.90`, `min_usd=250`, `max_usd=2000`, `max_usd_by_payout=[2000, 2000, 2000, 2500, 2500]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged`

fees and commissions:

- [ ] `challenge_entry_fee` (challenge): `fee_kind=evaluation`, `amount_usd=483.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] `challenge_reset_fee` (challenge): `fee_kind=reset`, `amount_usd=287.99`, `when=on_reset`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `challenge_compliance_copy_and_group_trading` (challenge): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `challenge_compliance_account_sharing` (challenge): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

assumptions:

- [ ] `challenge_profit_target`: `unspecified_target_frequency_is_eod`

conflicts:

- [ ] `mll_lock_point_challenge`: {on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}
- [ ] `mll_lock_point_funded`: {on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}

### `fundednext-futures-rapiddaily-25k`

- account: 25000 USD (25K), program `Futures Rapid Daily`, platform Tradovate / NinjaTrader / TradingView, addons none, as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `challenge` (evaluation, start 25000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_daily_loss` | `daily_loss` | `amount_usd=500`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §Is there a daily loss limit in the Rapid Daily Challenge? |
| `challenge_max_loss_limit` | `trailing_drawdown` | `amount_usd=1000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Daily Challenge? |
| `challenge_contract_limit` | `max_contracts` | `limit=2`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §What are the contract limits in the Rapid Daily Challenge? |
| `challenge_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `challenge_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Pass conditions:

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_profit_target` | `profit_target` | `amount_usd=1500`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False` | `assumption` | <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §What are the available account sizes in the Rapid Daily Challenge? |

Fees (attempt cost accounting, never in the ledger):

- `challenge_entry_fee`: evaluation 125.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge
- `challenge_reset_fee`: reset 72.99 USD `when=on_reset` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge

#### phase `fundednext_account` (funded, start 25000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=1000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Daily FundedNext Account? |
| `funded_daily_loss` | `daily_loss` | `amount_usd=500`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §Is there a daily loss limit on the Rapid Daily FundedNext Account? |
| `funded_contract_limit` | `max_contracts` | `limit=2`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §What are the contract limits on the Rapid Daily FundedNext Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_performance_reward` | `payout` | `min_days_since_last=0`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=1100`, `split=0.90`, `min_usd=250`, `max_usd=600`, `max_usd_by_payout=[600, 600, 600, 850, 850]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §How much can I withdraw, and how often, from the Rapid Daily FundedNext Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

#### conflicts (both sources)

- `mll_lock_point_challenge` on `challenge_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Daily Challenge?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 24100}` from <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §Important notes -> scenario `mll_lock_point_challenge#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($25,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $25,100, which would freeze the floor at $24,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.
- `mll_lock_point_funded` on `funded_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Daily FundedNext Account?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 24100}` from <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §Important notes -> scenario `mll_lock_point_funded#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($25,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $25,100, which would freeze the floor at $24,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.

#### assumptions

- `challenge_profit_target`: `unspecified_target_frequency_is_eod` — The profit target is quoted on closed-position P&L, but no page says when it is tested. The intraday default belongs to failure thresholds, where it makes enforcement stricter; for a pass condition the conservative reading is the end of the trade date on the closed balance, because the trader then passes no earlier than the close and a later same-day breach still counts against the attempt. The same silence covers require_flat, which stays false because the target is defined on closed positions.

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §What is the Micro-Scalping policy for the Rapid Daily FundedNext Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §How do I request my Performance Reward?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `challenge_daily_loss` (challenge): `amount_usd=500`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `challenge_max_loss_limit` (challenge): `amount_usd=1000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}`
- [ ] `challenge_contract_limit` (challenge): `limit=2`, `comparison=<=`, `action=clip`
- [ ] `challenge_flat_by` (challenge): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `challenge_inactivity` (challenge): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`
- [ ] `challenge_profit_target` (challenge): `amount_usd=1500`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False`
- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=1000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}`
- [ ] `funded_daily_loss` (fundednext_account): `amount_usd=500`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=2`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=0`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=1100`, `split=0.90`, `min_usd=250`, `max_usd=600`, `max_usd_by_payout=[600, 600, 600, 850, 850]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged`

fees and commissions:

- [ ] `challenge_entry_fee` (challenge): `fee_kind=evaluation`, `amount_usd=125.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] `challenge_reset_fee` (challenge): `fee_kind=reset`, `amount_usd=72.99`, `when=on_reset`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `challenge_compliance_copy_and_group_trading` (challenge): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `challenge_compliance_account_sharing` (challenge): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

assumptions:

- [ ] `challenge_profit_target`: `unspecified_target_frequency_is_eod`

conflicts:

- [ ] `mll_lock_point_challenge`: {on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 24100}
- [ ] `mll_lock_point_funded`: {on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 24100}

### `fundednext-futures-rapiddaily-50k`

- account: 50000 USD (50K), program `Futures Rapid Daily`, platform Tradovate / NinjaTrader / TradingView, addons none, as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `challenge` (evaluation, start 50000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_daily_loss` | `daily_loss` | `amount_usd=1000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §Is there a daily loss limit in the Rapid Daily Challenge? |
| `challenge_max_loss_limit` | `trailing_drawdown` | `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Daily Challenge? |
| `challenge_contract_limit` | `max_contracts` | `limit=4`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §What are the contract limits in the Rapid Daily Challenge? |
| `challenge_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `challenge_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Pass conditions:

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_profit_target` | `profit_target` | `amount_usd=3000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False` | `assumption` | <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §What are the available account sizes in the Rapid Daily Challenge? |

Fees (attempt cost accounting, never in the ledger):

- `challenge_entry_fee`: evaluation 299.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge
- `challenge_reset_fee`: reset 177.99 USD `when=on_reset` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge

#### phase `fundednext_account` (funded, start 50000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Daily FundedNext Account? |
| `funded_daily_loss` | `daily_loss` | `amount_usd=1000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §Is there a daily loss limit on the Rapid Daily FundedNext Account? |
| `funded_contract_limit` | `max_contracts` | `limit=4`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §What are the contract limits on the Rapid Daily FundedNext Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_performance_reward` | `payout` | `min_days_since_last=0`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=2100`, `split=0.90`, `min_usd=250`, `max_usd=1000`, `max_usd_by_payout=[1000, 1000, 1000, 1250, 1250]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §How much can I withdraw, and how often, from the Rapid Daily FundedNext Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

#### conflicts (both sources)

- `mll_lock_point_challenge` on `challenge_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Daily Challenge?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48100}` from <https://helpfutures.fundednext.com/en/articles/17229762-fundednext-futures-rapid-daily-challenge-all-rules> §Important notes -> scenario `mll_lock_point_challenge#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($50,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $50,100, which would freeze the floor at $48,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.
- `mll_lock_point_funded` on `funded_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Daily FundedNext Account?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48100}` from <https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §Important notes -> scenario `mll_lock_point_funded#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($50,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $50,100, which would freeze the floor at $48,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.

#### assumptions

- `challenge_profit_target`: `unspecified_target_frequency_is_eod` — The profit target is quoted on closed-position P&L, but no page says when it is tested. The intraday default belongs to failure thresholds, where it makes enforcement stricter; for a pass condition the conservative reading is the end of the trade date on the closed balance, because the trader then passes no earlier than the close and a later same-day breach still counts against the attempt. The same silence covers require_flat, which stays false because the target is defined on closed positions.

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §What is the Micro-Scalping policy for the Rapid Daily FundedNext Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17229779-fundednext-futures-rapid-daily-fundednext-account-all-rules> §How do I request my Performance Reward?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `challenge_daily_loss` (challenge): `amount_usd=1000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `challenge_max_loss_limit` (challenge): `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}`
- [ ] `challenge_contract_limit` (challenge): `limit=4`, `comparison=<=`, `action=clip`
- [ ] `challenge_flat_by` (challenge): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `challenge_inactivity` (challenge): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`
- [ ] `challenge_profit_target` (challenge): `amount_usd=3000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False`
- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}`
- [ ] `funded_daily_loss` (fundednext_account): `amount_usd=1000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=4`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=0`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=2100`, `split=0.90`, `min_usd=250`, `max_usd=1000`, `max_usd_by_payout=[1000, 1000, 1000, 1250, 1250]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged`

fees and commissions:

- [ ] `challenge_entry_fee` (challenge): `fee_kind=evaluation`, `amount_usd=299.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] `challenge_reset_fee` (challenge): `fee_kind=reset`, `amount_usd=177.99`, `when=on_reset`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `challenge_compliance_copy_and_group_trading` (challenge): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `challenge_compliance_account_sharing` (challenge): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

assumptions:

- [ ] `challenge_profit_target`: `unspecified_target_frequency_is_eod`

conflicts:

- [ ] `mll_lock_point_challenge`: {on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48100}
- [ ] `mll_lock_point_funded`: {on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48100}

### `fundednext-futures-rapidpro-100k-dlladdon`

- account: 100000 USD (100K), program `Futures Rapid Pro + DLL add-on`, platform Tradovate / NinjaTrader / TradingView, addons ['daily_loss_limit'], as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `challenge` (evaluation, start 100000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_daily_loss` | `daily_loss` | `amount_usd=1250`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §Is there a daily loss limit in the Rapid Pro Challenge? |
| `challenge_max_loss_limit` | `trailing_drawdown` | `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Pro Challenge? |
| `challenge_contract_limit` | `max_contracts` | `limit=6`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What are the contract limits in the Rapid Pro Challenge? |
| `challenge_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `challenge_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Pass conditions:

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_profit_target` | `profit_target` | `amount_usd=5000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False` | `assumption` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What are the available account sizes in the Rapid Pro Challenge? |

Fees (attempt cost accounting, never in the ledger):

- `challenge_entry_fee`: evaluation 433.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge
- `challenge_reset_fee`: reset 237.99 USD `when=on_reset` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge

#### phase `fundednext_account` (funded, start 100000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Pro FundedNext Account? |
| `funded_daily_loss` | `daily_loss` | `amount_usd=1250`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Is there a daily loss limit on the Rapid Pro FundedNext Account? |
| `funded_contract_limit` | `max_contracts` | `limit=6`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What are the contract limits on the Rapid Pro FundedNext Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_consistency` | `consistency` | `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=since_last_payout`, `comparison=<=`, `action=block_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Is there a Consistency Rule on the Rapid Pro FundedNext Account? |
| `funded_performance_reward` | `payout` | `min_days_since_last=3`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=0`, `split=0.90`, `min_usd=250`, `max_usd=2000`, `max_usd_by_payout=[2000, 2000, 2000, 2500, 2500]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §How much can I withdraw, and how often, from the Rapid Pro FundedNext Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

#### conflicts (both sources)

- `mll_lock_point_challenge` on `challenge_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Pro Challenge?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}` from <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §Important notes -> scenario `mll_lock_point_challenge#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($100,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $100,100, which would freeze the floor at $97,600. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.
- `mll_lock_point_funded` on `funded_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Pro FundedNext Account?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}` from <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Important notes -> scenario `mll_lock_point_funded#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($100,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $100,100, which would freeze the floor at $97,600. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.

#### assumptions

- `challenge_profit_target`: `unspecified_target_frequency_is_eod` — The profit target is quoted on closed-position P&L, but no page says when it is tested. The intraday default belongs to failure thresholds, where it makes enforcement stricter; for a pass condition the conservative reading is the end of the trade date on the closed balance, because the trader then passes no earlier than the close and a later same-day breach still counts against the attempt. The same silence covers require_flat, which stays false because the target is defined on closed positions.

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Micro-Scalping policy for the Rapid Pro FundedNext Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §How do I request my Performance Reward?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `challenge_daily_loss` (challenge): `amount_usd=1250`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `challenge_max_loss_limit` (challenge): `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}`
- [ ] `challenge_contract_limit` (challenge): `limit=6`, `comparison=<=`, `action=clip`
- [ ] `challenge_flat_by` (challenge): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `challenge_inactivity` (challenge): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`
- [ ] `challenge_profit_target` (challenge): `amount_usd=5000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False`
- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}`
- [ ] `funded_daily_loss` (fundednext_account): `amount_usd=1250`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=6`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_consistency` (fundednext_account): `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=since_last_payout`, `comparison=<=`, `action=block_payout`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=3`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=0`, `split=0.90`, `min_usd=250`, `max_usd=2000`, `max_usd_by_payout=[2000, 2000, 2000, 2500, 2500]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged`

fees and commissions:

- [ ] `challenge_entry_fee` (challenge): `fee_kind=evaluation`, `amount_usd=433.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] `challenge_reset_fee` (challenge): `fee_kind=reset`, `amount_usd=237.99`, `when=on_reset`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `challenge_compliance_copy_and_group_trading` (challenge): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `challenge_compliance_account_sharing` (challenge): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

assumptions:

- [ ] `challenge_profit_target`: `unspecified_target_frequency_is_eod`

conflicts:

- [ ] `mll_lock_point_challenge`: {on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}
- [ ] `mll_lock_point_funded`: {on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}

### `fundednext-futures-rapidpro-100k`

- account: 100000 USD (100K), program `Futures Rapid Pro`, platform Tradovate / NinjaTrader / TradingView, addons none, as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `challenge` (evaluation, start 100000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_max_loss_limit` | `trailing_drawdown` | `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Pro Challenge? |
| `challenge_contract_limit` | `max_contracts` | `limit=6`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What are the contract limits in the Rapid Pro Challenge? |
| `challenge_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `challenge_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Pass conditions:

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_profit_target` | `profit_target` | `amount_usd=5000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False` | `assumption` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What are the available account sizes in the Rapid Pro Challenge? |

Fees (attempt cost accounting, never in the ledger):

- `challenge_entry_fee`: evaluation 483.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge
- `challenge_reset_fee`: reset 287.99 USD `when=on_reset` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge

#### phase `fundednext_account` (funded, start 100000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Pro FundedNext Account? |
| `funded_contract_limit` | `max_contracts` | `limit=6`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What are the contract limits on the Rapid Pro FundedNext Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_consistency` | `consistency` | `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=since_last_payout`, `comparison=<=`, `action=block_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Is there a Consistency Rule on the Rapid Pro FundedNext Account? |
| `funded_performance_reward` | `payout` | `min_days_since_last=3`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=0`, `split=0.90`, `min_usd=250`, `max_usd=2000`, `max_usd_by_payout=[2000, 2000, 2000, 2500, 2500]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §How much can I withdraw, and how often, from the Rapid Pro FundedNext Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

#### conflicts (both sources)

- `mll_lock_point_challenge` on `challenge_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Pro Challenge?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}` from <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §Important notes -> scenario `mll_lock_point_challenge#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($100,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $100,100, which would freeze the floor at $97,600. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.
- `mll_lock_point_funded` on `funded_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Pro FundedNext Account?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}` from <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Important notes -> scenario `mll_lock_point_funded#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($100,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $100,100, which would freeze the floor at $97,600. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.

#### assumptions

- `challenge_profit_target`: `unspecified_target_frequency_is_eod` — The profit target is quoted on closed-position P&L, but no page says when it is tested. The intraday default belongs to failure thresholds, where it makes enforcement stricter; for a pass condition the conservative reading is the end of the trade date on the closed balance, because the trader then passes no earlier than the close and a later same-day breach still counts against the attempt. The same silence covers require_flat, which stays false because the target is defined on closed positions.

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Micro-Scalping policy for the Rapid Pro FundedNext Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §How do I request my Performance Reward?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `challenge_max_loss_limit` (challenge): `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}`
- [ ] `challenge_contract_limit` (challenge): `limit=6`, `comparison=<=`, `action=clip`
- [ ] `challenge_flat_by` (challenge): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `challenge_inactivity` (challenge): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`
- [ ] `challenge_profit_target` (challenge): `amount_usd=5000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False`
- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=2500`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=6`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_consistency` (fundednext_account): `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=since_last_payout`, `comparison=<=`, `action=block_payout`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=3`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=0`, `split=0.90`, `min_usd=250`, `max_usd=2000`, `max_usd_by_payout=[2000, 2000, 2000, 2500, 2500]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged`

fees and commissions:

- [ ] `challenge_entry_fee` (challenge): `fee_kind=evaluation`, `amount_usd=483.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] `challenge_reset_fee` (challenge): `fee_kind=reset`, `amount_usd=287.99`, `when=on_reset`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `challenge_compliance_copy_and_group_trading` (challenge): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `challenge_compliance_account_sharing` (challenge): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

assumptions:

- [ ] `challenge_profit_target`: `unspecified_target_frequency_is_eod`

conflicts:

- [ ] `mll_lock_point_challenge`: {on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}
- [ ] `mll_lock_point_funded`: {on: [hwm], at_offset_usd: 2600, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 97600}

### `fundednext-futures-rapidpro-25k-dlladdon`

- account: 25000 USD (25K), program `Futures Rapid Pro + DLL add-on`, platform Tradovate / NinjaTrader / TradingView, addons ['daily_loss_limit'], as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `challenge` (evaluation, start 25000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_daily_loss` | `daily_loss` | `amount_usd=500`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §Is there a daily loss limit in the Rapid Pro Challenge? |
| `challenge_max_loss_limit` | `trailing_drawdown` | `amount_usd=1000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Pro Challenge? |
| `challenge_contract_limit` | `max_contracts` | `limit=2`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What are the contract limits in the Rapid Pro Challenge? |
| `challenge_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `challenge_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Pass conditions:

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_profit_target` | `profit_target` | `amount_usd=1500`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False` | `assumption` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What are the available account sizes in the Rapid Pro Challenge? |

Fees (attempt cost accounting, never in the ledger):

- `challenge_entry_fee`: evaluation 105.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge
- `challenge_reset_fee`: reset 52.99 USD `when=on_reset` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge

#### phase `fundednext_account` (funded, start 25000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=1000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Pro FundedNext Account? |
| `funded_daily_loss` | `daily_loss` | `amount_usd=500`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Is there a daily loss limit on the Rapid Pro FundedNext Account? |
| `funded_contract_limit` | `max_contracts` | `limit=2`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What are the contract limits on the Rapid Pro FundedNext Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_consistency` | `consistency` | `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=since_last_payout`, `comparison=<=`, `action=block_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Is there a Consistency Rule on the Rapid Pro FundedNext Account? |
| `funded_performance_reward` | `payout` | `min_days_since_last=3`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=0`, `split=0.90`, `min_usd=250`, `max_usd=600`, `max_usd_by_payout=[600, 600, 600, 850, 850]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §How much can I withdraw, and how often, from the Rapid Pro FundedNext Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

#### conflicts (both sources)

- `mll_lock_point_challenge` on `challenge_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Pro Challenge?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 24100}` from <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §Important notes -> scenario `mll_lock_point_challenge#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($25,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $25,100, which would freeze the floor at $24,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.
- `mll_lock_point_funded` on `funded_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Pro FundedNext Account?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 24100}` from <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Important notes -> scenario `mll_lock_point_funded#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($25,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $25,100, which would freeze the floor at $24,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.

#### assumptions

- `challenge_profit_target`: `unspecified_target_frequency_is_eod` — The profit target is quoted on closed-position P&L, but no page says when it is tested. The intraday default belongs to failure thresholds, where it makes enforcement stricter; for a pass condition the conservative reading is the end of the trade date on the closed balance, because the trader then passes no earlier than the close and a later same-day breach still counts against the attempt. The same silence covers require_flat, which stays false because the target is defined on closed positions.

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Micro-Scalping policy for the Rapid Pro FundedNext Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §How do I request my Performance Reward?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `challenge_daily_loss` (challenge): `amount_usd=500`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `challenge_max_loss_limit` (challenge): `amount_usd=1000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}`
- [ ] `challenge_contract_limit` (challenge): `limit=2`, `comparison=<=`, `action=clip`
- [ ] `challenge_flat_by` (challenge): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `challenge_inactivity` (challenge): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`
- [ ] `challenge_profit_target` (challenge): `amount_usd=1500`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False`
- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=1000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}`
- [ ] `funded_daily_loss` (fundednext_account): `amount_usd=500`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=2`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_consistency` (fundednext_account): `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=since_last_payout`, `comparison=<=`, `action=block_payout`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=3`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=0`, `split=0.90`, `min_usd=250`, `max_usd=600`, `max_usd_by_payout=[600, 600, 600, 850, 850]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged`

fees and commissions:

- [ ] `challenge_entry_fee` (challenge): `fee_kind=evaluation`, `amount_usd=105.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] `challenge_reset_fee` (challenge): `fee_kind=reset`, `amount_usd=52.99`, `when=on_reset`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `challenge_compliance_copy_and_group_trading` (challenge): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `challenge_compliance_account_sharing` (challenge): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

assumptions:

- [ ] `challenge_profit_target`: `unspecified_target_frequency_is_eod`

conflicts:

- [ ] `mll_lock_point_challenge`: {on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 24100}
- [ ] `mll_lock_point_funded`: {on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 24100}

### `fundednext-futures-rapidpro-25k`

- account: 25000 USD (25K), program `Futures Rapid Pro`, platform Tradovate / NinjaTrader / TradingView, addons none, as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `challenge` (evaluation, start 25000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_max_loss_limit` | `trailing_drawdown` | `amount_usd=1000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Pro Challenge? |
| `challenge_contract_limit` | `max_contracts` | `limit=2`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What are the contract limits in the Rapid Pro Challenge? |
| `challenge_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `challenge_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Pass conditions:

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_profit_target` | `profit_target` | `amount_usd=1500`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False` | `assumption` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What are the available account sizes in the Rapid Pro Challenge? |

Fees (attempt cost accounting, never in the ledger):

- `challenge_entry_fee`: evaluation 125.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge
- `challenge_reset_fee`: reset 72.99 USD `when=on_reset` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge

#### phase `fundednext_account` (funded, start 25000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=1000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Pro FundedNext Account? |
| `funded_contract_limit` | `max_contracts` | `limit=2`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What are the contract limits on the Rapid Pro FundedNext Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_consistency` | `consistency` | `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=since_last_payout`, `comparison=<=`, `action=block_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Is there a Consistency Rule on the Rapid Pro FundedNext Account? |
| `funded_performance_reward` | `payout` | `min_days_since_last=3`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=0`, `split=0.90`, `min_usd=250`, `max_usd=600`, `max_usd_by_payout=[600, 600, 600, 850, 850]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §How much can I withdraw, and how often, from the Rapid Pro FundedNext Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

#### conflicts (both sources)

- `mll_lock_point_challenge` on `challenge_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Pro Challenge?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 24100}` from <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §Important notes -> scenario `mll_lock_point_challenge#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($25,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $25,100, which would freeze the floor at $24,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.
- `mll_lock_point_funded` on `funded_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Pro FundedNext Account?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 24100}` from <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Important notes -> scenario `mll_lock_point_funded#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($25,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $25,100, which would freeze the floor at $24,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.

#### assumptions

- `challenge_profit_target`: `unspecified_target_frequency_is_eod` — The profit target is quoted on closed-position P&L, but no page says when it is tested. The intraday default belongs to failure thresholds, where it makes enforcement stricter; for a pass condition the conservative reading is the end of the trade date on the closed balance, because the trader then passes no earlier than the close and a later same-day breach still counts against the attempt. The same silence covers require_flat, which stays false because the target is defined on closed positions.

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Micro-Scalping policy for the Rapid Pro FundedNext Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §How do I request my Performance Reward?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `challenge_max_loss_limit` (challenge): `amount_usd=1000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}`
- [ ] `challenge_contract_limit` (challenge): `limit=2`, `comparison=<=`, `action=clip`
- [ ] `challenge_flat_by` (challenge): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `challenge_inactivity` (challenge): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`
- [ ] `challenge_profit_target` (challenge): `amount_usd=1500`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False`
- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=1000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=2`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_consistency` (fundednext_account): `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=since_last_payout`, `comparison=<=`, `action=block_payout`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=3`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=0`, `split=0.90`, `min_usd=250`, `max_usd=600`, `max_usd_by_payout=[600, 600, 600, 850, 850]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged`

fees and commissions:

- [ ] `challenge_entry_fee` (challenge): `fee_kind=evaluation`, `amount_usd=125.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] `challenge_reset_fee` (challenge): `fee_kind=reset`, `amount_usd=72.99`, `when=on_reset`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `challenge_compliance_copy_and_group_trading` (challenge): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `challenge_compliance_account_sharing` (challenge): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

assumptions:

- [ ] `challenge_profit_target`: `unspecified_target_frequency_is_eod`

conflicts:

- [ ] `mll_lock_point_challenge`: {on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 24100}
- [ ] `mll_lock_point_funded`: {on: [hwm], at_offset_usd: 1100, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 24100}

### `fundednext-futures-rapidpro-50k-dlladdon`

- account: 50000 USD (50K), program `Futures Rapid Pro + DLL add-on`, platform Tradovate / NinjaTrader / TradingView, addons ['daily_loss_limit'], as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `challenge` (evaluation, start 50000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_daily_loss` | `daily_loss` | `amount_usd=1000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §Is there a daily loss limit in the Rapid Pro Challenge? |
| `challenge_max_loss_limit` | `trailing_drawdown` | `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Pro Challenge? |
| `challenge_contract_limit` | `max_contracts` | `limit=4`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What are the contract limits in the Rapid Pro Challenge? |
| `challenge_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `challenge_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Pass conditions:

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_profit_target` | `profit_target` | `amount_usd=3000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False` | `assumption` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What are the available account sizes in the Rapid Pro Challenge? |

Fees (attempt cost accounting, never in the ledger):

- `challenge_entry_fee`: evaluation 259.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge
- `challenge_reset_fee`: reset 132.99 USD `when=on_reset` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge

#### phase `fundednext_account` (funded, start 50000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Pro FundedNext Account? |
| `funded_daily_loss` | `daily_loss` | `amount_usd=1000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Is there a daily loss limit on the Rapid Pro FundedNext Account? |
| `funded_contract_limit` | `max_contracts` | `limit=4`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What are the contract limits on the Rapid Pro FundedNext Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_consistency` | `consistency` | `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=since_last_payout`, `comparison=<=`, `action=block_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Is there a Consistency Rule on the Rapid Pro FundedNext Account? |
| `funded_performance_reward` | `payout` | `min_days_since_last=3`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=0`, `split=0.90`, `min_usd=250`, `max_usd=1000`, `max_usd_by_payout=[1000, 1000, 1000, 1250, 1250]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §How much can I withdraw, and how often, from the Rapid Pro FundedNext Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

#### conflicts (both sources)

- `mll_lock_point_challenge` on `challenge_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Pro Challenge?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48100}` from <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §Important notes -> scenario `mll_lock_point_challenge#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($50,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $50,100, which would freeze the floor at $48,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.
- `mll_lock_point_funded` on `funded_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Pro FundedNext Account?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48100}` from <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Important notes -> scenario `mll_lock_point_funded#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($50,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $50,100, which would freeze the floor at $48,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.

#### assumptions

- `challenge_profit_target`: `unspecified_target_frequency_is_eod` — The profit target is quoted on closed-position P&L, but no page says when it is tested. The intraday default belongs to failure thresholds, where it makes enforcement stricter; for a pass condition the conservative reading is the end of the trade date on the closed balance, because the trader then passes no earlier than the close and a later same-day breach still counts against the attempt. The same silence covers require_flat, which stays false because the target is defined on closed positions.

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Micro-Scalping policy for the Rapid Pro FundedNext Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §How do I request my Performance Reward?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `challenge_daily_loss` (challenge): `amount_usd=1000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `challenge_max_loss_limit` (challenge): `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}`
- [ ] `challenge_contract_limit` (challenge): `limit=4`, `comparison=<=`, `action=clip`
- [ ] `challenge_flat_by` (challenge): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `challenge_inactivity` (challenge): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`
- [ ] `challenge_profit_target` (challenge): `amount_usd=3000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False`
- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}`
- [ ] `funded_daily_loss` (fundednext_account): `amount_usd=1000`, `reference=day_start_balance`, `basis=equity`, `evaluated=intraday`, `comparison=<=`, `action=soft_lock_until_reset`, `reset={time: 17:00:00, tz: America/Chicago}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=4`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_consistency` (fundednext_account): `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=since_last_payout`, `comparison=<=`, `action=block_payout`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=3`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=0`, `split=0.90`, `min_usd=250`, `max_usd=1000`, `max_usd_by_payout=[1000, 1000, 1000, 1250, 1250]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged`

fees and commissions:

- [ ] `challenge_entry_fee` (challenge): `fee_kind=evaluation`, `amount_usd=259.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] `challenge_reset_fee` (challenge): `fee_kind=reset`, `amount_usd=132.99`, `when=on_reset`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `challenge_compliance_copy_and_group_trading` (challenge): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `challenge_compliance_account_sharing` (challenge): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

assumptions:

- [ ] `challenge_profit_target`: `unspecified_target_frequency_is_eod`

conflicts:

- [ ] `mll_lock_point_challenge`: {on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48100}
- [ ] `mll_lock_point_funded`: {on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48100}

### `fundednext-futures-rapidpro-50k`

- account: 50000 USD (50K), program `Futures Rapid Pro`, platform Tradovate / NinjaTrader / TradingView, addons none, as_of 2026-11-22, effective_from 2026-11-22.
- instruments: ES (weight 1), NQ (weight 1), MES (weight 0.1), MNQ (weight 0.1).
- commissions: status `known`, all four components `included`; NQ 2.88 USD per side; not published: ES, MES, MNQ (see section 5).
- reset clock (rule-day boundary): 17:00:00 America/Chicago.

#### phase `challenge` (evaluation, start 50000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_max_loss_limit` | `trailing_drawdown` | `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Pro Challenge? |
| `challenge_contract_limit` | `max_contracts` | `limit=4`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What are the contract limits in the Rapid Pro Challenge? |
| `challenge_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `challenge_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `challenge_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

Pass conditions:

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `challenge_profit_target` | `profit_target` | `amount_usd=3000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False` | `assumption` | <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What are the available account sizes in the Rapid Pro Challenge? |

Fees (attempt cost accounting, never in the ledger):

- `challenge_entry_fee`: evaluation 299.99 USD `when=at_start` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge
- `challenge_reset_fee`: reset 172.99 USD `when=on_reset` — <https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures> §Reset Fees for FundedNext Futures Challenge

#### phase `fundednext_account` (funded, start 50000 USD)

| rule | kind | values | evidence | source |
|---|---|---|---|---|
| `funded_max_loss_limit` | `trailing_drawdown` | `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}` | `conflict_resolution` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Pro FundedNext Account? |
| `funded_contract_limit` | `max_contracts` | `limit=4`, `comparison=<=`, `action=clip` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What are the contract limits on the Rapid Pro FundedNext Account? |
| `funded_flat_by` | `flat_by` | `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate` | `official_quote` | <https://fundednext.com/general-rules/futures/trading-platforms> §2 Market Hours |
| `funded_consistency` | `consistency` | `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=since_last_payout`, `comparison=<=`, `action=block_payout` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Is there a Consistency Rule on the Rapid Pro FundedNext Account? |
| `funded_performance_reward` | `payout` | `min_days_since_last=3`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=0`, `split=0.90`, `min_usd=250`, `max_usd=1000`, `max_usd_by_payout=[1000, 1000, 1000, 1250, 1250]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §How much can I withdraw, and how often, from the Rapid Pro FundedNext Account? |
| `funded_compliance_copy_and_group_trading` | `compliance` | `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_compliance_account_sharing` | `compliance` | `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block` | `official_quote` | <https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies |
| `funded_inactivity` | `inactivity` | `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail` | `official_quote` | <https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures> §How is the inactivity counted? |

#### conflicts (both sources)

- `mll_lock_point_challenge` on `challenge_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §What is the Maximum Loss Limit in the Rapid Pro Challenge?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48100}` from <https://helpfutures.fundednext.com/en/articles/17229677-fundednext-futures-rapid-pro-challenge-all-rules> §Important notes -> scenario `mll_lock_point_challenge#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($50,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $50,100, which would freeze the floor at $48,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.
- `mll_lock_point_funded` on `funded_max_loss_limit` field `lock`: SELECTED `{on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}` from <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Maximum Loss Limit on the Rapid Pro FundedNext Account?
  - alternative `#0` `{on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48100}` from <https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Important notes -> scenario `mll_lock_point_funded#0`
  - why: The table column 'MLL Locks At' gives the level the Maximum Loss Limit freezes at ($50,100), which is the reading the firm-wide loss-limit article states (it locks at the initial balance plus $100) and the one the first-withdrawal reset repeats; the same page's note says the lock happens when the BALANCE reaches $50,100, which would freeze the floor at $48,100. Both passages cover the same firm, plan, size and phase, so they are a genuine conflict; the higher, trader-restrictive floor is selected and the other reading is a sensitivity scenario.
  - the rule as declared carries `evidence=conflict_resolution`; sensitivity scenarios are generated by `crucible.prop.scenarios` and reported beside the primary, never as a plan.

#### assumptions

- `challenge_profit_target`: `unspecified_target_frequency_is_eod` — The profit target is quoted on closed-position P&L, but no page says when it is tested. The intraday default belongs to failure thresholds, where it makes enforcement stricter; for a pass condition the conservative reading is the end of the trade date on the closed balance, because the trader then passes no earlier than the close and a later same-day breach still counts against the attempt. The same silence covers require_flat, which stays false because the target is defined on closed positions.

#### not_modeled by materiality

MATERIAL:

- `cme_price_limit_2pct_entry_ban` — No new position may be opened within 2% of the CME daily price limit; there is no entry-distance rule kind and the ruleset carries no price-limit series, so an entry in that band is filled here. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `commission_table_not_published_per_root` — The firm publishes one all-in rate as an example (NQ, 2.88 USD per side) and defers every other instrument to each platform's own pricing page, so ES, MES and MNQ have no known per-side commission and the firm's platform list (Tradovate, NinjaTrader, TradingView) is not separated into per-platform tables. A run on an unpublished root has no known commission: its cost-dependent statistics stay unavailable unless a named cost assumption is supplied. [<https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading> §What makes up the all-in rate?]
- `cross_account_hedging` — Reverse hedges between accounts and hedging across highly correlated instruments are prohibited in both phases. A single simulated account cannot show a cross-account or a correlated hedge, and no rule kind screens for one, so a hedged strategy is reported as practically eligible when the firm would refuse it. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `prohibited_strategy_clauses` — Exploiting platform errors, account rolling and flipping, multi-order spam, slow-feed or latency advantage, spoofing, order-book layering, bracket, grid and wash strategies and trading gapped or illiquid markets are prohibited in both phases. These clauses are qualitative; a single simulated account cannot be screened for them, so a strategy that uses one is still reported as practically eligible. [<https://fundednext.com/general-rules/futures/what-is-forbidden> §1 Prohibited Strategies]
- `sub_minute_holding_and_micro_scalping` — Trades closed within 10 seconds are measured as a share of the cycle's recorded profit: 30% draws a warning, and at 40% a Challenge holds advancement while a funded account deducts that share of the profit. No rule kind measures a trade's holding time, so a sub-minute strategy is neither held nor deducted here and can pass that the firm would penalise. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §What is the Micro-Scalping policy for the Rapid Pro FundedNext Account?]

IMMATERIAL:

- `excess_contract_penalty` — Above the contract limit only the excess contracts are violations: their profit is deducted while their losses still count; max_contracts clips the order at admission instead, which keeps the excess contracts out of the book entirely. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §Contract limits]
- `reward_request_same_day_trade_rule` — A trade placed on the same day removes the transfer-to-wallet option for that day, so a request must be made on a day with no new trade; the payout rule evaluates at every rule-day close regardless of that day's trading, so a payout can be taken a day earlier than the firm would allow. [<https://helpfutures.fundednext.com/en/articles/17229713-fundednext-futures-rapid-pro-fundednext-account-all-rules> §How do I request my Performance Reward?]

#### OWNER REVIEW CHECKLIST

account and thresholds:

- [ ] `challenge_max_loss_limit` (challenge): `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}`
- [ ] `challenge_contract_limit` (challenge): `limit=4`, `comparison=<=`, `action=clip`
- [ ] `challenge_flat_by` (challenge): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `challenge_inactivity` (challenge): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`
- [ ] `challenge_profit_target` (challenge): `amount_usd=3000`, `basis=balance`, `evaluated=eod`, `comparison=>=`, `action=promote_phase`, `require_flat=False`
- [ ] `funded_max_loss_limit` (fundednext_account): `amount_usd=2000`, `mode=eod`, `evaluated=intraday`, `basis=equity`, `hwm_basis=balance`, `comparison=<=`, `action=fail`, `lock={on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100}`
- [ ] `funded_contract_limit` (fundednext_account): `limit=4`, `comparison=<=`, `action=clip`
- [ ] `funded_flat_by` (fundednext_account): `time=15:10:00`, `tz=America/Chicago`, `reopen=17:00:00`, `comparison=>=`, `action=auto_liquidate`
- [ ] `funded_consistency` (fundednext_account): `max_day_share=0.4`, `measure=best_day_profit/total_profit`, `applies_to=payout`, `window=since_last_payout`, `comparison=<=`, `action=block_payout`
- [ ] `funded_inactivity` (fundednext_account): `max_gap=30`, `unit=calendar_days`, `rolling_window=True`, `observed=eod`, `comparison=>=`, `action=fail`

payouts:

- [ ] `funded_performance_reward` (fundednext_account): `min_days_since_last=3`, `min_profitable_days=0`, `min_traded_days=0`, `min_day_profit_usd=0`, `window=since_last_payout`, `buffer_usd=0`, `split=0.90`, `min_usd=250`, `max_usd=1000`, `max_usd_by_payout=[1000, 1000, 1000, 1250, 1250]`, `min_profit_since_last_usd=500`, `max_payouts=5`, `comparison=>=`, `action=withdraw`, `threshold_after_payout=unchanged`

fees and commissions:

- [ ] `challenge_entry_fee` (challenge): `fee_kind=evaluation`, `amount_usd=299.99`, `when=at_start`, `comparison=>=`, `action=charge`
- [ ] `challenge_reset_fee` (challenge): `fee_kind=reset`, `amount_usd=172.99`, `when=on_reset`, `comparison=>=`, `action=charge`
- [ ] commissions: NQ 2.88 per side, all-in (commissions.components: every component `included`) — confirm before any cost-dependent statistic is reported

news, compliance and conduct:

- [ ] `challenge_compliance_copy_and_group_trading` (challenge): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `challenge_compliance_account_sharing` (challenge): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_copy_and_group_trading` (fundednext_account): `restriction=copy_and_group_trading`, `applies_to_execution=[automated, manual]`, `materiality=material`, `comparison=>=`, `action=block`
- [ ] `funded_compliance_account_sharing` (fundednext_account): `restriction=account_sharing`, `applies_to_execution=[automated, manual]`, `materiality=immaterial`, `comparison=>=`, `action=block`
- [ ] unmodeled rules to accept or reject: `cme_price_limit_2pct_entry_ban`, `commission_table_not_published_per_root`, `cross_account_hedging`, `prohibited_strategy_clauses`, `sub_minute_holding_and_micro_scalping`

assumptions:

- [ ] `challenge_profit_target`: `unspecified_target_frequency_is_eod`

conflicts:

- [ ] `mll_lock_point_challenge`: {on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48100}
- [ ] `mll_lock_point_funded`: {on: [hwm], at_offset_usd: 2100, locked_offset_usd: 100} selected over {on: [hwm], at_offset_usd: 100, locked_threshold_usd: 48100}

## 14. v2 rulesets (2026-12-31, follows ADR-0119)

The 12 Direct, Rapid Pro (including the three DLL Add-On variants) and Rapid Daily rulesets gain new
`<ruleset_id>.v2.yaml` files. The three `fundednext-futures-flex-*` files are verified and stay at
v1: no v2 flex file exists, no flex sidecar is touched, and the two flex pages fetched today agree
with every v1 flex value (targets 2,500/5,000/8,000; MLL 1,500/2,500/4,000 locking at
$50,100/$100,100/$150,100; contracts 3/5/8; 40% Challenge consistency; 5 Benchmark Days of
$200/$200/$250, $500 cycle minimum, $250 minimum, 50% capped at $1,500/$2,500/$4,000, 95% share,
5 rewards; fees and reset fees). The 15 v1 files are immutable and untouched; all 12 v2 files stay
`unverified`; no sidecar exists and no `crucible prop confirm` was run. No engine change and no
golden fixture changed.

### 14.1 Snapshots saved for this pass

Saved byte-for-byte under the same private folder as new dated files (never overwriting an earlier
one), fetched 2026-12-31 UTC with a generic client name only, no login, form, checkout or contact,
after reading each host's `robots.txt` (the help host's crawl-delay 1 s was honoured with 2 s
between requests). The 4 removed Rapid Pro / Rapid Daily articles answered **HTTP 404**; their error
bodies are saved and recorded in `20261231_fetch_manifest.json`, are not cited by any file, and
F1's replacement articles are cited instead. The 14 pages that answered 200:

| file | url | sha256 | retrieved_at |
|---|---|---|---|
| `20261231_fn_what-is-forbidden.html` | https://fundednext.com/general-rules/futures/what-is-forbidden | `52114e57aa683b5e20465dda15f054b21aee57f2c93ecd3e5044ab5bb04c4754` | 2026-12-31T06:04:44Z |
| `20261231_fn_trading-platforms.html` | https://fundednext.com/general-rules/futures/trading-platforms | `a25840ee6e83812a0149d64579a28edcf0d480b6ae55e846d9ae628f01a431e4` | 2026-12-31T06:04:48Z |
| `20261231_fn_trading-objectives.html` | https://fundednext.com/general-rules/futures/trading-objectives | `f45e7d230eb959b3aa13aab9dcc108072af8ab5ee661d101ab44c6468d29e315` | 2026-12-31T06:04:50Z |
| `20261231_fn_symbols.html` | https://fundednext.com/general-rules/futures/symbols-and-conditions | `5852e376c7b504769bf52ffc7d600f03759baed550251638a8d0eb0e6fe1faef` | 2026-12-31T06:04:53Z |
| `20261231_fn_17228852-reset-fees.html` | https://helpfutures.fundednext.com/en/articles/17228852-what-are-the-reset-conditions-and-fees-at-fundednext-futures | `cc25b0a7371d416d1e46149142b6876a61354783bdf7b6a5b18aa0acaf913b2b` | 2026-12-31T06:04:55Z |
| `20261231_fn_17228935-inactivity.html` | https://helpfutures.fundednext.com/en/articles/17228935-is-there-any-inactivity-period-in-fundednext-futures | `9b660a6f1f10c4807b22f8506b6aed48825456538c9c65de7412590ed2f7e36e` | 2026-12-31T06:04:58Z |
| `20261231_fn_17230292-dll-mll.html` | https://helpfutures.fundednext.com/en/articles/17230292-daily-loss-limit-and-maximum-loss-limit-at-fundednext-futures | `5053a3fd8a8fbf6e6b12b6ba9a9f6e647070b8fd2cf7d3c13c773d298c5843b1` | 2026-12-31T06:05:00Z |
| `20261231_fn_17230203-commissions.html` | https://helpfutures.fundednext.com/en/articles/17230203-how-do-commissions-work-in-futures-trading | `3bea7ebc477bbce5d73cc6e7f7088f1dcc14e5559cb34983155e4557ef974198` | 2026-12-31T06:05:03Z |
| `20261231_fn_17228899-account-prices.html` | https://helpfutures.fundednext.com/en/articles/17228899-what-are-the-available-account-sizes-and-their-prices-in-fundednext-futures | `de3d1aae6c7378ab725facf17b7ec85ce97e84ed062a741c81bdeaa5dd4344b4` | 2026-12-31T06:05:06Z |
| `20261231_fn_17430065-direct-rules.html` | https://helpfutures.fundednext.com/en/articles/17430065-fundednext-futures-direct-account-all-rules | `c29265810c619df88d85232a61cf6ff8cc2fd9461061011568d7d471b25eb752` | 2026-12-31T06:05:08Z |
| `20261231_fn_17229829-flex-challenge.html` | https://helpfutures.fundednext.com/en/articles/17229829-fundednext-futures-flex-challenge-all-rules | `58b203a917687a9f1c4e20daa3c03cedea78a1dec0adb6763fc455a46665b908` | 2026-12-31T06:05:10Z |
| `20261231_fn_17229848-flex-funded.html` | https://helpfutures.fundednext.com/en/articles/17229848-fundednext-futures-flex-fundednext-account-all-rules | `d0372f5b8b1ca487fac7ec92bb2c024f56cfeb99aeda3dfd47ea3e85cdd28709` | 2026-12-31T06:05:13Z |
| `20261231_fn_18568699-rapid-pro.html` | https://helpfutures.fundednext.com/en/articles/18568699-fundednext-futures-rapid-pro | `2e3c31cffe5b52e16ac4305763f43708b06155034bd6ca5014de30d2a52bf22b` | 2026-12-31T06:05:15Z |
| `20261231_fn_18568768-rapid-daily.html` | https://helpfutures.fundednext.com/en/articles/18568768-fundednext-futures-rapid-daily | `0059b13e8b2c584238a1e84bb3aa6a03033b88e535efe68e2ea7928449a696d8` | 2026-12-31T06:05:18Z |

The four old Rapid Pro / Rapid Daily articles (`17229677`, `17229713`, `17229762`, `17229779`)
returned 404 at 06:05:20Z-06:05:27Z; the saved 404 bodies are recorded in the manifest and their
hashes (`5396e6f3...`, `93b24118...`, `984ba708...`, `1640173a...`) are not cited. The two
replacement articles are the single Rapid Pro and Rapid Daily articles, each covering both the
Challenge and FundedNext Account sections; every old attribution was re-sourced to them. The
symbols page was fetched only to re-check the instrument list, and the two flex pages only to
verify the three verified files did not change.

### 14.2 Changes in the 12 v2 files

1. **Removed Rapid Pro / Daily articles re-sourced (9 files, F1).** Every attribution that cited
   17229677, 17229713, 17229762 or 17229779 now cites
   `https://helpfutures.fundednext.com/en/articles/18568699-fundednext-futures-rapid-pro` or
   `https://helpfutures.fundednext.com/en/articles/18568768-fundednext-futures-rapid-daily`, with
   today's quote, hash and `retrieved_at`; the two price-promotion quotes are re-extracted from the
   new table layout (the old text is gone). Every value those articles stated is stated by the
   replacement article: no value had to be dropped or turned into an assumption. The challenge
   and funded lock conflicts (`mll_lock_point_challenge`, `mll_lock_point_funded`) keep their
   values and quotes from the replacement article's Challenge and FundedNext sections.
2. **Base prices (F2, F3).** The columns of the account-prices article are **Base Price / First
   Purchase / Recurring Purchase**; the Direct rules page prints the same three columns and the
   same numbers. Today's pages agree on:
   - Direct 50K / 100K / 150K: Base Price $249.99 / $516.99 / $666.99; First Purchase
     $129.99 / $269.99 / $349.99; Recurring Purchase $149.99 / $309.99 / $399.99. v1's base was
     the old account-prices list price ($284.99 / $584.99 / $754.99) and the first-purchase
     promotion was $144.99 / $309.99 / $399.99. The v2 base is the list price (the highest
     published price) and the First Purchase remains a `promotion` whose value moves to
     $129.99 / $269.99 / $349.99.
   - Rapid Pro and Rapid Daily 25K / 50K / 100K: Base Price now equals the plan page's Original
     Price and the reset article's Current Price: $125.99 / $299.99 / $483.99. The v1 base was
     $159.98 / $299.99 / $499.98 (the old account-prices page printed $159.98 and $499.98 for
     25K/100K while the plan pages and reset article said $125.99 and $483.99; now all pages
     agree). The 50K base is unchanged ($299.99). The first-purchase promotions (64.99 / 149.99
     / 249.99) and recurring prices (74.99 / 174.99 / 289.99 Pro; 74.99 / 179.99 / 289.99 Daily)
     are unchanged.
   - Rapid Pro with DLL Add-On 25K / 50K / 100K: base $105.99 / $259.99 / $433.99 (reset
     article Current Price), first $44.99 / $109.99 / $199.99 and recurring $54.99 / $134.99 /
     $239.99 (account-prices and the Rapid Pro article's Add-On table) are unchanged. Reset fees
     are unchanged (`72.99 / 172.99 / 287.99` Rapid Pro and Rapid Daily sizes; `52.99 / 132.99 /
     237.99` the DLL Add-On variants; none on Direct).
3. **Inactivity pause recorded (F4, all 12).** The inactivity article adds: "The inactivity rule is
   temporarily paused for all FundedNext Futures Accounts from December 22, 2026, to January 4,
   2027 . Inactivity monitoring will resume on January 5, 2027 ." The normal inactivity rule is
   kept unchanged (30 consecutive calendar days for Challenge/FundedNext, 7 for Direct) and the
   temporary pause is recorded as the immaterial `not_modeled` entry `inactivity_pause_december_2026`
   with that quote. The engine has no calendar-window suspension; a counterfactual historical run
   uses data strictly before 2025-01-01 and cannot reach the pause window, so the entry is
   immaterial in this engine (`becomes_immaterial_if` names dates in the pause window).
4. **Direct inactivity wording disagreement (3 Direct files).** Today's Direct Account page says
   "Yes, to keep your account active, you must place at least one trade per week (Monday through
   Friday). If you don't place any trade during a trading week, your account will be breached due
   to inactivity ." and the Trading Objectives page says the Direct Funded Account needs a minimum
   of one trade per week, while the inactivity article states "For Futures Direct Account only, the
   inactivity period is for 7 calendar days." and "Direct Accounts: Marked as inactive and
   deactivated after 7 consecutive calendar days of no trades." With ADR-0120 the 7-day rule counts
   calendar days from the day before the phase's own start before the first trade, so any complete
   Monday-Friday week with no trade has gap at least 8 by the start of the next Monday's rule-day
   at the latest and is always caught by the 7-day rule (proved over every start weekday in
   `tests/integration/test_prop_inactivity.py`): the weekly wording adds no restriction for a full
   week. The entry `direct_inactivity_trading_week_requirement` is therefore **immaterial**, and
   the only open point is the partial week of the purchase (for example a Wednesday purchase: the
   weekly wording does not say whether a trade is required by that Friday, while the 7-day rule
   allows until the following week), which can move a first idle breach only by days at the very
   start. It is not an inert conflict scenario; the two quotes are recorded in the entry
   (Direct page as its source, inactivity article in the description).
5. **Everything else re-verified unchanged (all 12).** Targets 1,500/3,000/5,000 (Rapid Pro/Daily;
   no target on Direct); Maximum Loss Limits 1,000/2,000/2,500 (Rapid) and 2,000/3,500/5,000
   (Direct) with the locks at the initial balance + $100; daily loss limits 500/1,000/1,250
   (Rapid Daily both phases and Rapid Pro Add-On both phases) and Direct 1,000/2,000/3,000 (soft
   `soft_lock_until_reset`); contracts 2/4/6 (Rapid) and 3/6/8 (Direct); 40% funded consistency
   (Rapid Pro) and 20% perpetual cycle consistency (Direct); buffers 0 (Rapid Pro), 1,100/2,100/
   2,600 above start (Rapid Daily: $26,100/$52,100/$102,600 EOD levels) and 2,100/3,600/5,100
   (Direct); minimums $250 (Rapid) / $800/$1,500/$2,000 (Direct); 90% reward share; caps
   600/850, 1,000/1,250, 2,000/2,500 (Rapid Pro and Rapid Daily, 1-3 vs 4-5 payouts) and
   1,200/2,000/2,500 (Direct); 5 payouts; $500 minimum cycle profit (Rapid); commissions NQ
   $2.88 all-in with the same three components and ES/MES/MNQ still a material `not_modeled` gap;
   the four equity-index roots ES/NQ/MES/MNQ unchanged (the symbols page still names no NKD);
   no news restriction rule; no copy/account-sharing changes; all other `not_modeled` entries
   kept.

### 14.3 v1 -> v2 value table (every rule value that differs)

| file(s) | field | v1 | v2 | source of the change | direction of a funded-result move |
|---|---|---|---|---|---|
| `fundednext-futures-direct-50k`, `-100k`, `-150k` | `account_purchase_fee.amount_usd` | 284.99 / 584.99 / 754.99 | 249.99 / 516.99 / 666.99 | account-prices Base Price and Direct rules page agree today | Lower fixed purchase cost: net cash weakly higher by 35 / 68 / 88 USD per attempt; no funded trading rule changes |
| `fundednext-futures-direct-50k`, `-100k`, `-150k` | `account_purchase_fee.promotions[0].value` | 144.99 / 309.99 / 399.99 | 129.99 / 269.99 / 349.99 | account-prices First Purchase column (same as Direct page) | Lower first-purchase price for a qualifying new-account run: net cash weakly higher by 15 / 40 / 50 USD; no rule change |
| `fundednext-futures-rapidpro-25k`, `-100k`, `fundednext-futures-rapiddaily-25k`, `-100k` | `challenge_entry_fee.amount_usd` | 159.98 / 499.98 | 125.99 / 483.99 | account-prices Base Price now equals plan Original Price and reset Current Price | Lower fixed purchase cost: net cash weakly higher by 33.99 / 15.99 USD; no funded trading rule changes |
| `fundednext-futures-direct-{50k,100k,150k}` | `not_modeled.direct_inactivity_trading_week_requirement` | absent | immaterial, with both the Direct page and inactivity-article quotes | Direct page / Trading Objectives vs inactivity article, with ADR-0120 fixing the calendar-day anchor | None for a complete Monday-Friday idle week: the fixed 7-day rule catches it by the next Monday's rule-day at the latest; only a partial purchase week could differ by days at the start |
| all 12 | `not_modeled.inactivity_pause_december_2026` | absent | immaterial, with the inactivity-article quote | new temporary pause sentence | None in this engine (runs use data strictly before 2025-01-01; no attempt reaches 22 Dec 2026-4 Jan 2027) |
| all 12 | attribution URLs / quotes / `snapshot_sha256` / `retrieved_at`, `not_modeled` pause quote | 2026-11-22/24 snapshots | 20261231 snapshots; Rapid pages 18568699/18568768 | today's pages | None: source-only |
| all 12 | `as_of`, `effective_from`, `version` | 2026-11-22, v1 | 2026-12-31, v2 | today's version | None |

No other rule value differs from v1: targets, MLL/locks, daily loss limits, contracts,
consistency shares, buffers, minima, maxima, splits, payout caps and ladder, `max_payouts`,
minimum cycle profit, cadence, reset fees, add-on prices, commissions, instruments, compliance
and all other `not_modeled` entries are unchanged (per-field diff; every source re-hashed).

### 14.4 Conflicts, assumptions and not_modeled added or changed

- **Kept:** `mll_lock_point_challenge` and `mll_lock_point_funded` on the 9 Rapid Pro / Rapid
  Daily files (selected initial balance + $100 vs the page's "balance reaches the lock point"
  note) with values unchanged and quotes/hashes refreshed from the replacement articles; the
  v1 assumptions (`mll_lock_level_is_initial_plus_100`, `dll_plan_mapping_is_per_plan`,
  `deactivation_is_modelled_as_a_fail`, `unspecified_target_frequency_is_eod`,
  `reward_cadence_days_are_trading_days`, `mll_resets_to_initial_plus_100_after_a_payout`,
  `cycle_balance_denominator_is_confirmed`) and `conflicts` on Direct (none) unchanged.
- **Added `not_modeled.inactivity_pause_december_2026`** (all 12, immaterial, source quote above).
- **Added `not_modeled.direct_inactivity_trading_week_requirement`** (3 Direct files,
  **immaterial** after ADR-0120). The Direct page and Trading Objectives state at least one trade
  per Monday-Friday week; the inactivity article states 7 consecutive calendar days for Direct.
  With ADR-0120 the 7-day rule counts from the day before the phase's own start until the first
  trade, so any complete Monday-Friday idle week always fails by the start of the next Monday's
  rule-day at the latest (tested over every start weekday); the weekly wording adds no restriction
  for a full week. Only the partial week of the purchase remains open (whether the weekly wording
  requires a trade by that first Friday while the 7-day rule allows longer); the entry carries
  both quotes and is not a conflict scenario.
- **No other assumption or conflict added.** The price differences are resolved by taking the
  highest published list price (the pages now agree on it) with the first-purchase discount as a
  `promotion`; no promotion was invented for a checkout coupon.

### 14.5 Verification of v2

`crucible prop validate <file> --snapshots-root D:/proyectos/crucible-notes/internal/prop_snapshots/fundednext`
exits 0 on all 12 v2 files: **441 attributions, 0 synthetic, 0 images, 0 mismatches** - every quote
is in its own snapshot bytes (tags stripped second pass), every hash resolves and every
`retrieved_at` matches the 20261231 manifest. The 201 pre-existing ruleset hashes and the 47
verified files are unchanged (Lucid 44 + FundedNext Flex 3); 12 new unverified v2 entries join
`INDEX.json` (265 ruleset entries total). `tests/unit/test_prop_fundednext_v2.py` pins the typed
values, the fees at purchase/reset/add-on, the confirm `--firm fundednext --review` selection
(12 v2 selected, 3 Flex skipped, 12 v1 superseded left out), the Direct weekly wording and
inactivity pause entries, and the hand-computed funded payout runs for Direct, Rapid Pro and
Rapid Daily. The generator is `fundednext/generate_v2_20261231.py` in the private snapshots
folder (never committed); it refuses to write if any quotation or hash misses. No examples or
benches referenced a FundedNext ruleset file.

## 15. v3 rulesets (2026-12-31, follows ADR-0119)

The review of the 2026-12-31 v2 files found one FundedNext correction on the three Rapid Daily
rulesets (`fundednext-futures-rapiddaily-25k`, `-50k`, `-100k`): the `funded_performance_reward`
rule declared the assumption `reward_cadence_days_are_trading_days`, whose rationale quoted
"Rewards can be withdrawn every 3 days". That sentence belongs to Rapid Pro, not Rapid Daily.
New `<id>.v3.yaml` files remove that assumption; `min_days_since_last` stays 0. The 15 v1 files,
the 12 v2 files and the 9 confirmed v2 FundedNext files are untouched. All 3 v3 files are
`unverified`; no sidecar was written and no `crucible prop confirm` ran.

### 15.1 Snapshots saved for this pass

Saved byte-for-byte under `D:\proyectos\crucible-notes\internal\prop_snapshots\fundednext\` as new
dated files `20261231_v3_fn_*.html` (never overwriting earlier ones), fetched 2026-12-31 UTC with
`generic-client/1.0`, 2.5 s between requests, no login/form/checkout/contact, all HTTP 200;
manifest `20261231_v3_fetch_manifest.json`. The 9 URLs cited by the 3 unconfirmed FundedNext files
were fetched; v3 cites:

| file | url | sha256 | retrieved_at |
|---|---|---|---|
| `20261231_v3_fn_18568768-rapid-daily.html` | https://helpfutures.fundednext.com/en/articles/18568768-fundednext-futures-rapid-daily | `fe5417d9c89b018b79b269c87bcc42b59049b3ca889a3150185870b73e639009` | 2026-12-31T19:08:16Z |

The page says: "Because there's no Consistency Rule and no fixed waiting period , you can request a
Performance Reward every day , as long as your EOD balance is at or above the buffer level and
you've earned at least $500 profit in the current cycle." and earlier "Frequency: as often as
every day , since no minimum trading days are required". The v3 payout rule adds that sentence as
a supporting source and removes the false assumption.

### 15.2 v2 -> v3 value table (only these fields differ)

| file(s) | field | v2 | v3 | direction |
|---|---|---|---|---|
| `fundednext-futures-rapiddaily-{25k,50k,100k}` | `funded_performance_reward.assumptions` | two assumptions including `reward_cadence_days_are_trading_days` (Rapid Pro's "every 3 days") | one assumption: `mll_resets_to_initial_plus_100_after_a_payout` | none: the numerical `min_days_since_last` stays 0 in both |
| all 3 | `funded_performance_reward.supporting_sources` | absent | the Rapid Daily "every day" sentence with the new snapshot | none: quote/evidence only |

### 15.3 Same-mistake search over the 3 unconfirmed FundedNext files

The only unconfirmed FundedNext latest files are these three Rapid Daily files (9 confirmed v2 and
the 3 verified Flex v1 files are out of scope). Checked all three: no lock has a missing trigger
(challenge locks on `[hwm]` and funded on `[hwm, first_payout]` with the declared lock level), no
other quote or assumption attributes another plan's rule (the `mll_resets_to_initial_plus_100_after_a_payout`
assumption cites Flex/Direct pages only as the named analogy for its declared reading), and the
prices and first-purchase promotions match the account-prices rows already re-sourced in v2. No
other finding.

### 15.4 Verification of v3

`crucible prop validate <file> --snapshots-root D:/proyectos/crucible-notes/internal/prop_snapshots`
exits 0 on all 3 FundedNext v3 files; `tests/unit/test_prop_v3_corrections.py` asserts the
per-field diff, the absence of the Rapid Pro assumption and the quoted sentence. No engine change
and no golden fixture change.

# Reading a report

Every backtest produces `summary.html` (open it in a browser) and the same content as
`summary.json`. This page explains each part and how much weight it deserves.

## The top: headline and verdict

The headline is one sentence: what the strategy turned your money into, and what simply holding the
same instrument(s) would have done. The **verdict** is one of three, generated from the numbers:

| Verdict | Means |
|---|---|
| **No edge detected** | it did not make money on a risk-adjusted basis over this period |
| **Not conclusive** | it may have made money, but the evidence is too thin to tell skill from luck; the warnings below say why |
| **Some evidence** | it passed every guard Crucible applies; a reason to test further, never proof |

"Some evidence" needs all of: the 95% range of the Sharpe ratio above zero, at least 100 trades, at
least 5 years, a deflated Sharpe of 0.95 or more, the random re-ordering test beaten at the 5% level,
no earlier optimisation on the same data, **more than one instrument**, and a **realism check**: the
rules re-run with next-bar fills, a spread and latency, which must not cut the result materially. The
main run fills at the signal bar's close, which is optimistic, so a result that passes every other
guard but was never re-run with realistic fills says "not conclusive yet" and asks for that check. Most single-instrument,
few-dozen-trade backtests will say "not conclusive", and that is the honest answer.

## Strategy vs buy and hold

| Row | How to read it |
|---|---|
| Final value, total return | what the account ended at. Includes your costs. |
| Return per year | the compound annual growth rate. Compare it with buy-and-hold first. |
| Volatility | how much it swings, per year. |
| Worst fall from a peak (max drawdown) | the biggest loss from a high to a later low: what you would have had to sit through. A strategy that earns less but falls much less can still be the one you could actually hold. |
| Sharpe ratio, with its 95% range | return per unit of risk. The range is the honest part: if it is wide or includes zero, the data cannot tell skill from luck. It is an approximate bootstrap interval: on synthetic data with known answers it held the true Sharpe about 91-93% of the time with one year of daily data or with heavy-tailed returns, and about 94-95% with five years of well-behaved returns, so read it as the least uncertainty there is. The other rows have no range. |
| Completed trades | round trips. A position still open at the end is not counted. |
| Sharpe at 2x / 3x / 5x costs | the Sharpe ratio if every cost per trade were two, three or five times what was assumed (the same trades, re-priced). A number that falls quickly means the edge is thin against costs; if it is still well above zero at 5x, costs are not what decides it. It does not model costs that rise in a fast market. |
| Cost drag, turnover, break-even cost per side | what costs took off the annual return, how many times the capital changed hands per year, and the cost per side (in basis points) at which the strategy would earn nothing. If the break-even is only a little above the assumed cost, a slightly worse fill erases the result: this is the first thing to check on an intraday strategy. |
| Alpha vs buy and hold, beta, return per unit of exposure | the part of the return not explained by moving with the benchmark (with a t-statistic: below about 2 it is indistinguishable from zero), how much it moves with it, and the annual return scaled to being fully invested. A strategy that is invested a third of the time is not "worse" for earning less than buy-and-hold. |
| Winning trades (after costs), net expectancy, profit factor, average win / average loss | how often a trade made money after costs, the average result per trade in basis points with a 95% range (if it includes zero there is no proven edge per trade), gross wins over gross losses, and the size of an average win against an average loss. A high win rate with a small payoff ratio is a few big losses waiting to happen. |
| Average bars held, time in the market | how long a trade lasted (in bars of the chosen interval) and the share of bars with a position open. |
| Sharpe kept under realistic fills | the Sharpe after the realism check as a share of the headline Sharpe ("not run" until you ask for it). Well below 100% means the result leaned on optimistic fills. |
| Variants tried, deflated Sharpe, shuffled-returns p-value, realism level | how much searching went into the result and how it holds up against luck; read them next to the Sharpe, never without them. |

The table always has these rows in this order; a number that cannot be computed reads `n/a`.

Buy-and-hold uses the same instruments, window, capital and costs. With several symbols it is equal
weight. Both curves are drawn together, then both drawdowns.

## How the result could have gone (return-sequence risk)

Below the charts there is a second table and a fan chart. They resample this one history (its bars,
and separately its trades) 1,000 times and show how much of the result is the luck of *which*
returns came in *what order*: the spread of the final value (5th, median and 95th percentile), the
worst fall, the chance of finishing below the start, of ever being down 50% and of a fall worse
than 30%. The shaded bands in the chart are the same spread over time.

How to read it, and how not to:

- It answers "how fragile is this result to the sample?". Wide bands, a deep 5th-percentile fall or
  a real chance of ending below the start mean the history was short or lucky.
- It does **not** answer "does the strategy have an edge?". The resampled histories are made of the
  same returns, so they are centred on the result you got: a lucky or overfit backtest shows a low
  chance of loss here too. For the edge, read the Sharpe range, the deflated Sharpe, the
  shuffled-returns p-value and the cost rows.
- The bar column keeps short-range patterns (blocks of consecutive bars; the block length is chosen
  from the data) and treats the number of *blocks* as the amount of information. The trade column
  treats each trade as one independent draw: it shows how much a trade count of this size can swing,
  sees only closed trades, and assumes the same position size every time.
- To get the individual paths, run `crucible simulate-paths RUN --export-paths paths.parquet`.
- When you sweep a parameter with `crucible optimize`, the **reality check** line answers the
  question this section cannot: if none of the values tried had an edge, how often would the best
  of them look this good? A small White or Hansen p-value is evidence of an edge *after* paying for
  the search; a large one says the best value could be the luckiest of the values tried.

## How much to trust this

- **Trial count**: how many variants have been tried on the same symbols (any window, any rules)
  in this Crucible home, unless you named a family. The report also deflates the result against
  every backtest in the home, other instruments included: trying an idea on one ticker after
  another is a search too, and a strong verdict needs to survive both counts. Variants tried by
  hand or with another tool are not in either, so they are lower bounds. Each one makes
  a good-looking result more likely by chance. Crucible counts them, so asking an agent to "try a few
  more numbers" visibly lowers the next result's reliability. That is the point.
- **Deflated Sharpe ratio (DSR)**: the probability that the Sharpe ratio is genuinely positive after
  accounting for the trial count and the shape of the returns. Under 0.95 is a warning.
- **Random re-ordering test**: the same bar-to-bar moves (gap and bar together) shuffled in
  time 1,000 times, the rules run on each. It reports how many shuffles matched or beat the
  strategy and a p-value of (that count + 1) / 1,001: it never says 0, because a finite number of
  shuffles cannot show that (the smallest value is about 0.001). The p-value is a sampling estimate:
  with 1,000 shuffles it can move by about 0.013 between identical runs at p = 0.2, with 100 by 0.04. If shuffled data does as well, the timing of the rules has not been shown to matter. Passing
  it means the strategy benefits from the real order of returns (trends, calm and stormy periods); it
  does not mean the edge will continue.
- **Realism level**: how pessimistic the fill assumptions were. The default (Level 1) fills at the
  signal bar's close with a small cost; `--realism-check` re-runs the rules with next-bar fills, a
  spread and latency (Level 2) so you can see how much survives.

## Warnings

Each warning has a code and a sentence. They are not decoration: any of `ci_includes_zero`,
`very_few_trades`, `few_trades`, `single_instrument`, `short_sample`, `dsr_low`, `null_not_beaten` or
`contaminated`, `fragile_to_execution` or `realism_not_checked` stops the verdict from being "some
evidence". Others (`wide_interval`, `multiple_trials`, `no_better_than_buy_and_hold`) are context
that belongs in your decision.

## What to try next

The report lists concrete follow-ups generated from the flags: a different period, other
instruments, worse costs, and nearby parameter values (with the reminder that each is a trial).
These are how a result earns trust: it holds elsewhere, not just once.

## A prop report (`prop_report.md`)

A prop evaluation answers a different question: would this account get through a firm's evaluation
under the firm's rules, costs and drawdown limits? `crucible futures prop-report DIR` writes
`prop_report.md` beside the artifact, in a fixed order:

1. **The verdict**, the same three levels as above, with its blockers and flags. Every current
   ruleset is unverified, so every current verdict is **not conclusive**: the evidence cannot be
   called definite until the owner confirms the rules. A blocker caps the level; it never raises it.
2. **The pass probability against the null bar.** The null bar is the best pass probability a
   zero-edge probe reached under the same firm file, window, horizon and costs, over a grid of risk
   sizes and seeds. The compared interval is widened for the number of trials the family has run
   (Bonferroni). `No edge detected` means the interval's upper end is at or below that bar: nothing
   tells the strategy apart from a coin flip. `Some evidence` needs the interval's lower end above
   the bar AND no blocker.
3. **The labels**: unverified ruleset, counterfactual rules (today's rules on older data), the cost
   bound, practical eligibility, unmodelled rules.
4. **The stress table**: what the pass probability did under worse costs, adverse slippage and
   execution delay. A cell whose to-pass flips outnumber its to-fail flips is flagged: a monotone
   cost increase cannot improve an outcome, so the cell's assumption may not be strictly worse.
5. **The cuts**: year/quarter, volatility and trend regime, roll exposure, and where the fails
   happened (RTH or overnight). An uneven calendar year (an upper bound at or below the bar) is a
   blocker: one strong year cannot carry the result. The cuts are multiple comparisons.
6. **The cash per attempt**, with its label (`lower_bound` under an upper-bound cost file,
   `unavailable` when a cost component is unpriced).
7. **Provenance**: the ruleset's content hash, the data fingerprint, the artifact and the null
   reference it was compared with.

No number in the report is new: it is a reading of `summary.json`. The report never says a strategy
passes, works or is recommended, and the same artifact always renders the same bytes.

## The files

| File | What it is |
|---|---|
| `summary.html` / `summary.json` | this report and its data (same bytes for the same request and data) |
| `report.html` | the technical report with the full metric table and provenance |
| `benchmark_equity.parquet` | the strategy and buy-and-hold equity per day |
| `strategy_spec.json` | the rules that ran |
| `manifest.json`, `trades.parquet`, `equity.parquet`, `weights.parquet`, `metrics.json` | technical artifacts: [`docs/SCHEMAS.md`](../SCHEMAS.md) |

A result is reproducible: same rules, same data (the dataset hash is in the footer), same settings
give the same numbers and the same files.

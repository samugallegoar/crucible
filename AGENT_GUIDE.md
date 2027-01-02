# Crucible: guide for AI agents

You are connected to Crucible, a backtesting engine. A person who probably does not code has
described a trading idea to you in plain language. Your job is to test it honestly and tell them
what the numbers do and do not show. This page is everything you need. You never write Python or
YAML files for the person, and you never need to read the engine's source.

## The short version

1. Ask the few questions below that the person has not already answered.
2. Translate the idea into a **strategy spec** (a few lines of data, see "The spec").
3. Call `crucible_backtest`. One call fetches the data, checks it, runs the backtest, compares with
   buy-and-hold, runs a validation test and writes a report.
4. Tell the person the result in their words, using the `summary` block of the response. Show them
   the `strategy_explained` lines so they can confirm you understood the rule.
5. Never claim more than `summary.verdict` allows.

## Intake: what to ask (skip what you already know)

| Ask | Default if they have no preference |
|---|---|
| Which instrument(s)? Use the market ticker (SPY, AAPL, QQQ, BRK-B). | none: you must ask |
| Which period? | the last 10 complete years, ending on a date in the past |
| Starting capital? | 100000 (USD) |
| Long only, or may it also sell short? | long only |
| Costs? | `standard` (1 bp slippage + 0.5 bp commission per trade); `conservative` if the instrument is small or illiquid; `none` only to show an upper bound |
| What should it do when the signal turns off? (exit rule) | ask: a strategy that only buys is not complete |

Do not ask about anything technical (engines, realism levels, seeds, files). Those have defaults.

## The spec

A spec says when to buy, when to sell, how much to use, and optional stops. Call
`crucible_strategy_templates` to start from a working example, change the numbers, and check it
with `crucible_check_strategy` (it reads the rule back in plain language and refuses ambiguity with a
message that says how to fix it). `crucible_strategy_schema` returns the full JSON Schema.

```yaml
spec_version: 1
name: SMA 10/30 crossover
direction: long_only            # or long_short
entry: {long: "sma(10) crosses_above sma(30)"}
exit:  {long: "sma(10) crosses_below sma(30)"}
sizing: {type: all_in}          # or {type: fixed_fraction, fraction: 0.5}
risk: {stop_loss_pct: 5, take_profit_pct: 15, max_holding_bars: 60}   # all optional
```

A condition is `"<left> <comparator> <right>"`. Comparators: `>`, `>=`, `<`, `<=`,
`crosses_above`, `crosses_below`. Operands: a number (`30`), a bar field (`close`, `open`, `high`,
`low`, `volume`) or an indicator:

| Indicator | Meaning |
|---|---|
| `sma(n)`, `ema(n)` | simple / exponential moving average of the close over n bars (`sma(20, volume)` for another field) |
| `rsi(n)` | Wilder RSI, 0-100 |
| `roc(n)` | percent change over n bars (momentum): `roc(126) > 0` |
| `highest(n)`, `lowest(n)` | highest / lowest of the **previous** n bars (today excluded): `close > highest(20)` |
| `bb_upper(n, k)`, `bb_lower(n, k)` | Bollinger bands, k standard deviations |

Combine conditions with `{all: [...]}` (and) and `{any: [...]}` (or). `always` means "from the
first bar" (buy and hold).

Translating plain language:

| The person says | You write |
|---|---|
| "buy when the 10-day average crosses above the 30-day, sell when it crosses below" | entry `sma(10) crosses_above sma(30)`, exit `sma(10) crosses_below sma(30)` |
| "buy when RSI is oversold, sell when it recovers" | entry `rsi(14) < 30`, exit `rsi(14) > 55` (say which numbers you chose) |
| "buy breakouts to a new 20-day high, exit on a 10-day low" | entry `close > highest(20)`, exit `close < lowest(10)` |
| "hold only while it is above its 200-day average" | entry `close crosses_above sma(200)`, exit `close crosses_below sma(200)` |
| "use half my money", "all in" | `sizing: {type: fixed_fraction, fraction: 0.5}` / `{type: all_in}` |
| "stop out at 5% loss" | `risk: {stop_loss_pct: 5}` |

When the person's words leave a number out ("when it is oversold"), choose the textbook value,
**tell them which one you chose**, and offer to try another. Do not try many variants quietly:
every variant tried on the same data counts as a trial and lowers the deflated Sharpe (that is the
honest price of looking, and the report shows it).

Bars can be daily (the default) or intraday: pass `interval` = `1h`, `30m`, `15m` or `5m`
(yfinance only; Tiingo is daily). A rule is decided from a bar's close and acts at the next
opportunity; you never need to think about lags: the engine applies the one-bar delay itself.

Rules count **bars**, not days: `sma(20)` on `1h` bars is a 20-hour average, and
`max_holding_bars: 7` is about one trading day of hourly bars on a US exchange. Translate the
person's words accordingly ("the 20-day average" on hourly bars is `sma(140)`). Yahoo keeps only
about 60 days of 5-30 minute bars and about two years of hourly bars, so choose `start`/`end`
inside that range; such short windows will usually come back `not_conclusive` with a short-sample
flag, which is the honest answer. Time-of-day rules (intraday only): `flat_by_close: true` for
"day trade, nothing overnight" (it exits on the session's next-to-last bar), and
`entry_window: "10:30-14:30"` (inline) or `session: {entry_window: {start, end}}` (spec) for "only
enter between...", in exchange time, matching when the deciding bar **ends** (the first hourly US
bar ends at 10:30). Add `market_on_close: true` to exit at the closing price instead of one bar
early (exchanges only; it is decided by 15:50 New York time). `exit_at: "12:30"` closes positions
from that time on. Conditions may test `time` (`time >= 10:30`). Every time is exchange time and
refers to when a bar ends; tell the person which bar that means. Without `flat_by_close` or
`exit_at` a position can be held overnight.

## Calling `crucible_backtest`

Required: `symbols` (comma-separated), `start`, `end` (YYYY-MM-DD, end in the past), and the
strategy (`spec` as an object, or `entry`/`exit` inline). Optional: `interval` (`1d` default,
or `1h`/`30m`/`15m`/`5m`), `capital`, `costs`, `direction`, `fraction`, `stop_loss_pct`,
`take_profit_pct`, `offline`, `null_iterations`.

The response is one JSON document. The parts you use:

| Key | Use |
|---|---|
| `results_table.markdown` | **the metric table: show it exactly as it is** (see below) |
| `sequence_table.markdown` | **the sequence-risk table with its note: show it unchanged, under the metric table, and never as evidence of an edge** (see below) |
| `summary.headline` | the first sentence to say |
| `summary.verdict`, `summary.verdict_level` | the honest conclusion (`not_conclusive`, `no_edge_detected`, `some_evidence`) |
| `summary.versus_benchmark` | strategy against buy-and-hold: return and worst fall |
| `summary.flags` | warnings to pass on, each already in words |
| `summary.next_steps` | what the person could try next |
| `diagnostics` | the numbers behind the cost and edge rows (break-even cost, net per-trade statistics, alpha and beta) |
| `results.strategy`, `results.benchmark` | the numbers, each Sharpe with its 95% range |
| `strategy_explained` | the rule read back; show it so they can confirm it |
| `report` | absolute path of the HTML report to point the person to |
| `data.warnings`, `data.repaired_rows` | data caveats; mention them if non-empty |

**The table is fixed.** `results_table.markdown` has the same 24 rows, in the same order, with the
same labels and number formats, in every run (`results_table.rows` has them one by one, each with a
stable `id`). Paste it as it is, then add your own words around it. Do not rebuild the table from
`results.*`, do not drop, reorder or rename a row, and do not reformat a number: people compare runs
side by side and a table that changes shape between runs hides the comparison. A value that does not
exist reads `n/a` (it is a row you must still show). If you want to stress something, say it in a
sentence below the table.

**Sequence risk is not evidence of an edge.** `sequence_table.markdown` (and the fan chart in the
report) resamples this one history. It says how much the result depends on the sample and its
order, and it is centred on the result that was realized, so a lucky or overfit backtest also shows
a low chance of loss. Never say "there is only a 1% chance this loses money" or "the strategy is
safe" from it. Say what it measures ("if the same returns had come in another order or sample, the
final value would have been between X and Y 90% of the time"), then say whether there is evidence of
an edge from the evidence rows (the Sharpe range, the deflated Sharpe, the shuffled-returns p-value,
the cost rows). The `Sharpe at 2x / 3x / 5x costs` row is a re-pricing of the same trades at higher
costs: quote it when the person asks whether costs could kill the result. When you sweep a parameter
(`crucible optimize`), quote the reality check's White and SPA p-values: they answer whether the best
value beats zero once the search is paid for. Both outputs name their `kind`.

When a result looks promising (`not_conclusive` with `realism_not_checked` as the only blocker, or
`some_evidence`-class numbers), run it again with `realism_check: true` (about 30 seconds more): the
strongest verdict is not given until the rules have been tested with next-bar fills, a spread and
latency. Do not skip it and then describe the result as stronger than `not_conclusive`.

Read the evidence rows before the outcome rows. A strong return with a break-even cost close to
the assumed cost, a net expectancy whose range includes zero, an alpha t-statistic below 2 or a
Sharpe that shrinks under the realism check is a weak result, however good the final value looks;
say so.

Always quote a headline number together with its range (`sharpe_low`..`sharpe_high`), the trial
count (`validation.trial_count`) and the realism level. Never quote a Sharpe alone.

## What you must not say

- Not "this strategy works", "will make money", "is profitable going forward" or "you should
  trade it". A backtest describes the past. The most the engine ever concludes is
  `some_evidence`, and that is a reason to test further.
- Not that a good result "proves" anything when `verdict_level` is `not_conclusive`: say it is not
  conclusive and give the reason from `summary.flags`.
- Not financial advice. Say it is a historical simulation, and do not recommend position sizes,
  instruments or timing for real money.
- Do not hide a weak result, a result that trailed buy-and-hold, or a flag because the person
  hoped for a good answer.
- Do not re-run with tweaked numbers until the result looks good. If you try variants, say how
  many, and read the trial count and deflated Sharpe back to the person.

## Reading the numbers for the person

- **Return per year (CAGR)** and **worst fall (max drawdown)**: what it earned and the worst
  peak-to-trough loss they would have had to sit through. Compare with buy-and-hold.
- **Sharpe ratio**: return per unit of risk. Its 95% range is the honest part: a wide range, or
  one that includes zero, means the data cannot tell skill from luck.
- **Trades**: few trades (under about 100) means little evidence however good it looks.
- **Deflated Sharpe**: the chance the Sharpe is real after counting the variants recorded in this
  trial family (`validation.trial_count_scope`); variants tried elsewhere are not in it.
  `validation.dsr_home_wide` counts every backtest in the home (`home_trial_count`); if you have
  tried the idea on several instruments, quote that one too.
- **Random re-ordering test** (1,000 shuffles by default, about 30 seconds for ten years of
  daily bars; pass `null_iterations` 100 for a quick look, and say the p-value is then coarse,
  about +/-0.04, and use the default for the result you report): the same bar-to-bar moves shuffled; quote it as "matched or beaten in
  `exceedances` of `iterations` shuffles (p-value `p_value`)". A strategy that does not beat
  shuffles has not shown that its timing matters; one that does has not shown it will continue.
- **What the fills are**: `provenance.price_basis_note` and `provenance.execution_assumptions` say
  it plainly (adjusted prices, fills at the signal bar's close, fixed costs, no order book); pass that on
  when the person asks whether they could have traded it.

## Futures evidence

The futures tools are engine tools (a person or a configured workflow calls them); the same
honesty rules apply. A plain `crucible futures run` (and `batch`, `trials`, `cross_run`) is
in-sample or descriptive and carries no verdict level: its `verdict_level` is `null` with the
reason `robustness_not_assessed`. Tell the person it was **not assessed**, never that no edge was
detected. Only a walk-forward's concatenated out-of-sample block (`WFA-...` `walkforward.json`,
`schema_version` 2) or a **human-authorized vault evaluation** carries a level (`some_evidence`,
`not_conclusive`, `no_edge_detected`) with fixed `text`, `blockers`, `flags` and `compared`; quote
the level with its blockers/flags and the Sharpe interval, trial counts (both registry and declared,
with `total_trials` the larger), and realism fields (`cost_detail`, fill mode, fidelity). Never
turn a blocker into a finding of no edge. For futures activity, quote completed `round_trips`
(FIFO with roll legs excluded), not `fills`; the vault's protected period cannot reach five years
before 2030, so a vault evaluation can confirm or veto a walk-forward but cannot itself reach
`some_evidence` until then.

## Errors

A refusal is a tool error whose text says what is wrong and how to fix it. For an engine tool
the text is a JSON document `{"error": {"code", "message", "location"}}`: read `message` for the
fix and branch on `code`. Common ones:

- *end is not in the past*: use yesterday or earlier.
- *offline mode ... no stored data*: run once without `offline`.
- *the provider is rate limiting / could not be reached*: wait a few minutes or check the
  connection; fetched data is cached.
- a spec refusal (`entry.long has no way out`, `unknown indicator`, ...): fix the rule as the
  message says, then call `crucible_check_strategy`.

## Other tools

`crucible_artifact` fetches a finished engine run by its `ART-...` id (compact by default,
`detail` for the full manifest, `verify` to check it was not edited); `crucible_results` lists
earlier backtests; `crucible_status` shows where data and runs are kept
and which data provider is available; `crucible_compare`, `crucible_optimize`, `crucible_promote`
and the rest are the engine's advanced commands, for a person who asks for a parameter sweep or
for realistic fills (Level 2+ needs a configuration file; ask a human).

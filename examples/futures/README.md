# futures — a futures run on a continuous CME series

`es_sma_cross.yaml` is one complete **futures run** (ADR-0095): the ES root, one contract, a
30-bar SMA crossing traded long and short, four weeks of Globex trade dates
(2024-03-04 .. 2024-03-28), an explicit cost and execution policy and no overnight position. The
rule itself is `es_sma_cross_spec.yaml` (a strategy spec, resolved relative to the config's
directory, so editing it changes the run's config hash and therefore its run id).

`es_zscore_reversion.yaml` is the same run decided by a **DSL expression** instead of a spec
(ADR-0098): `strategy.expression` is a 60-bar z-score reversion with one free parameter,
`$n:int[10,240]=60`. It is compiled at load, so `futures check` prints its canonical text and its
three ids (`DSX-` structure, `DSP-` parameterization, `DSC-` compiled) and a bad expression is
refused before any data is read; `futures run` records the same document in the manifest's
`signal` block. The score reads the ratio-adjusted series, so it must be scale invariant
(ADR-0086): `ts_zscore(close, n)` is dimensionless while a price level or `delta(close, 1)` would
be refused at compile time. The expression language is documented in
[`docs/modules/dsl.md`](../../docs/modules/dsl.md).

`es_zscore_screen.yaml` is the same z-score run at a **fidelity level** (`fidelity: {preset:
screen}` = 15-minute bars + commission-only costs, ADR-0100): the cheap first pass over many
expressions. It is OPTIMISTIC about the cost of trading — spread and slippage are not charged — and
the manifest's `approximations` says so; a candidate that survives a screen must be re-run at
`standard` (5m, full costs) or `full` (1m, full costs). Its family is its own: marks at 15-minute
spacing are not poolable with 1-minute ones (ADR-0071).

`es_batch_screen.yaml` is a **batch** of three candidates on that base: `z60` and `z120` (the same
expression with `$n` bound to 60 and to 120: one structure id, two parameterizations) and
`z60-swapped`, a deliberate duplicate of `z60` written with `max(2, x)` instead of `max(x, 2)`. The
duplicate canonicalizes to the same expression, so the batch computes TWO runs and reports the third
candidate as `cached` with the first one's run and artifact ids. Every submitted candidate is
recorded in the trial registry's `submissions` table (with its `CND-` candidate id), while `trials`
keeps one row per distinct run; `batch.json` reports the family's `submission_count`,
`unique_candidate_count` and `total_trials`, and each candidate row carries its run's statistics.

```bash
# validate the config without touching any data
uv run crucible futures check --config examples/futures/es_sma_cross.yaml
uv run crucible futures check --config examples/futures/es_zscore_reversion.yaml
uv run crucible futures check --config examples/futures/es_zscore_screen.yaml

# three expressions on that base, one sealed run each (plus the batch document)
uv run crucible futures batch --batch examples/futures/es_batch_screen.yaml     --store data/processed --artifacts experiments

# a walk-forward of three candidates over six months (folds, selection, concatenated OOS)
uv run crucible futures walkforward --config examples/futures/es_walkforward_screen.yaml \
    --store data/processed --artifacts experiments

# the run: one sealed artifact under experiments/
uv run crucible futures run --config examples/futures/es_sma_cross.yaml \
    --store data/processed --artifacts experiments
uv run crucible futures run --config examples/futures/es_zscore_reversion.yaml \
    --store data/processed --artifacts experiments
```

`es_walkforward_screen.yaml` is a **walk-forward** (C5b, ADR-0101) of three z-score candidates on
`es_walkforward_base.yaml` — the screen run above over six months of trade dates
(2024-01-02 .. 2024-06-28, its own family `examples-es-walkforward`), because a walk-forward needs
enough dates to cut folds from. Twenty training dates and ten test dates per fold, rolling, a
five-date signal warm-up and a required `max_intraday_drawdown_usd` of 5000 USD.

```bash
uv run crucible futures walkforward --config examples/futures/es_walkforward_screen.yaml \
    --store data/processed --artifacts experiments
```

Each fold trains the three candidates, keeps the eligible ones, selects the one with the largest
training net P&L (a tie goes to the earlier submission) and evaluates it on the test window alone,
charging a terminal exit so the fold ends flat. The artifact is
`experiments/<WFA-ID>/walkforward.json` plus `oos_daily.parquet`, the concatenated out-of-sample
chain; the training runs are kept inside `in_sample_audit`, marked `in_sample: true`, never as
out-of-sample. Since C6a `oos.statistics` reports the per-period and annualized Sharpe, the mean
daily return, PSR and DSR of the CONCATENATED chain (deflated by the family's `total_trials`), and
each training run's own statistics stay under the audit; the verdict is still null with
`robustness_not_assessed` (robustness is C7).

`futures run` prints the run id, the artifact id, the trial family and its count, the window, bars,
fills, the final balance and equity, every approximation the run recorded, its statistics
(per-period and annualized Sharpe, mean daily return, PSR, DSR, mean IC with their intervals and
reasons) and the run directory; `--json` prints the same as one document (`kind: futures_run`). A
second identical run is refused unless `--overwrite`, and a reproduction keeps the same artifact id,
does not grow the family's trial count and reproduces every interval byte for byte (the bootstrap
seed is a function of the run id).

## Comparing the two examples with each other (C5c)

`crucible futures compare` reads the artifacts root only — no store, no simulation — and
reports, for a target run, its dollar metrics and the DESCRIPTIVE daily P&L correlation of
every other `FUT-`/`WFA-` artifact there with it (ADR-0102):

```bash
uv run crucible futures run --config examples/futures/es_sma_cross.yaml \
    --store data/processed --artifacts experiments
uv run crucible futures run --config examples/futures/es_zscore_reversion.yaml \
    --store data/processed --artifacts experiments

# each run printed its own FUT-... id above; the target is compared with every other FUT-/WFA-
# artifact under experiments/ (the z-score run, plus any earlier batch or walk-forward members)
uv run crucible futures compare --target <FUT-ID> --artifacts experiments
uv run crucible futures compare --target <FUT-ID> --artifacts experiments --json
uv run crucible schema --kind futures-compare
```

The two examples are **not** correlated with each other, and the document says why:
`es_sma_cross.yaml` carries a bracket policy (`execution.stop_ticks: 16`,
`target_ticks: 32`) while `es_zscore_reversion.yaml` carries none, so their comparison keys
differ at `execution.brackets.stop_ticks` and `execution.brackets.target_ticks` and the pair
comes back `incompatible` with no value. That is the key doing its job: two runs that exit
on different rules did not trade the same thing, and their daily P&L is not comparable.
Two runs that differ ONLY in their strategy, window, family, capital or root DO compare:
their keys are equal and the value is Pearson's correlation of their daily USD P&L over the
trade dates they both have (a missing date is excluded, never a zero).

What the comparison never does: it does not rank the pool by the value, does not attach an
interval to it, and does not call a high correlation evidence of anything. It also repeats each
member's OWN recorded statistics (Sharpe, PSR, DSR) without recomputing them. The verdict is
`robustness_not_assessed`: inferential statistics from C6a, no edge verdict before C7.

## What it needs

The four `v3` continuous datasets of one CME root, built from the Databento delivery described in
[`docs/data/glbx-futures-1m.md`](../../docs/data/glbx-futures-1m.md):

```bash
uv run crucible data build examples/imports/glbx_futures_1m.yaml --store data/processed
uv run crucible data continuous --store data/processed --roots es --trim-to-calendar
```

The config names no datasets: `root: ES` defaults them to `es_1m_cont_v3`, `es_1m_cont_ratio_v3`,
`es_1m_rolls_v3` and `es_1m_raw`.

## This is not a strategy result

The example demonstrates the command and the artifact layout; **it makes no performance claim**
and none of its numbers is evidence of an edge. Read the artifact's `manifest.json`
`approximations` first: the spread and slippage in ticks are the config's assumption, not a
measurement on this instrument and period, and the marks and the P&L read each bar's OHLC without
a book. The artifact's `metrics.json` is descriptive (fills, costs, final balance and equity, the
intraday drawdown); a headline statistic with its confidence interval, trial count and DSR belongs
to `crucible run`/`validate`, not here (ADR-0008).

Tests: `tests/integration/test_futures_cli.py` validates these configs on every run and runs them
against a real store only under `-m bench`
(`CRUCIBLE_DATA_STORE=… uv run pytest -m bench tests/integration/test_futures_cli.py`); the batch
example is exercised (including the "no 15-minute bar spans a maintenance break" check) by
`tests/integration/test_futures_batch.py` under `-m bench`, and the walk-forward example by
`tests/integration/test_futures_walkforward.py` under `-m bench` (its identities: the fold chain
adds up and every fold that selected charged a terminal exit).

## null_probe.yaml — a probe, not a strategy

`null_probe.yaml` is a run of the **null probe** (`examples/null_probe/futures_signal.py`, ADR-0111):
a signal with zero edge by construction — one ES contract, one entry per session at 10:00
`America/New_York`, a seeded coin flip for the side, held to a symmetric 1R bracket or the session's
flat time. Its expectancy is zero up to tick rounding before costs, so a prop evaluation of it
(`crucible futures prop --config examples/futures/null_probe.yaml --ruleset …`) reports **how hard a
firm's rules and costs are**, independent of any trading idea. It makes no performance claim, it is
never a trading recommendation, and the file is the output of
`null_probe_config(risk_fraction="0.005", account_size_usd="50000", …)` — 250 USD of risk over ES's
12.50 USD tick, i.e. 20 ticks — so no bracket is a literal someone has to trust.


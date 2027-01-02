# Golden fixtures

Byte-identical reference outputs. **Every fixture added here must be listed
below with how it was produced** (command, config, seed, data manifest).

Regeneration requires the `--regen-golden` pytest flag and a justification in
the commit message plus an ADR or changelog entry (AGENTS.md §1.6, §7).
Never regenerate silently.

| Fixture | Produced by |
|---|---|
| `momentum_example_hashes.json` | `uv run pytest tests/golden --regen-golden`. SHA-256 of the momentum example's deterministic artifacts (config.yaml, ledger/orders/fills/trades/equity parquet, metrics.json). Data: `examples.momentum.build_data.build_all(seed=20260916)`; config: `examples/momentum/config.yaml` (seed 182736, Level 1). Excluded from the golden surface: `manifest.json` (embeds commit/env provenance) and `report.html`/`equity.svg` (renderer presentation, covered by content assertions in the integration tests instead). |
| `sma_cross_spec_golden.json` | `uv run pytest tests/golden/test_product_golden.py --regen-golden`. The one-step backtest (ADR-0068) of `examples/sma_cross/spec.yaml` on the seeded synthetic `trend_demo` bars (`build_all(seed=20260918)`, symbol TRENDY, 2020-01-01 to 2021-12-30, standard costs, 20 null shuffles, seed 1): the SHA-256 of the canonical JSON of `results`, `validation`, `summary`, `trades`, `strategy_spec` and `strategy_explained`, plus final equity, benchmark equity, trade count, verdict level and the dataset hash. The experiment id and paths are excluded (they depend on the home folder). |
| `prop_evaluation_golden.json` | `uv run pytest tests/golden/test_prop_evaluation_golden.py --regen-golden`. Seven `run_prop_evaluation` cases over the synthetic store of `tests/integration/test_futures_prop.py` (16 ES trade dates, three 1-min bars each, a synthetic economic calendar and fee table): intraday- and end-of-day-trailing drawdown, daily-loss-limit plus a news window, a two-phase ruleset whose funded phase pays out and reaches a terminal pass, a small stress grid, the null probe carrying the mixed-frequency pass set (an `evaluated: eod` target plus a frequency-less two-day minimum), and both execution modes. Each case records the SHA-256 of `attempts.parquet`, `summary.json` (no wall-clock fields), `prop_stress.parquet` where present, and `manifest.json` with `created_at` stripped (the one wall-clock field, added by the seal). |

2026-09-24: regenerated when ExperimentConfig.live was added ( every simulation artifact verified byte-identical, only config.yaml and experiment_id changed).

2026-09-25: regenerated for the ADR-0034 gap closure (fill rows gained currency, multiplier and fx_to_base; only the fills.parquet hash changed, every other artifact byte-identical).

2026-09-25: regenerated for batch 2 task 1 (trades.parquet gained currency, multiplier, pnl_price, pnl_fx and pnl is base-currency; only the trades.parquet hash changed).

2026-09-25: regenerated for batch 2 task 4 (DataConfig.futures_margins added; every simulation artifact byte-identical, only config.yaml and experiment_id changed).

2026-09-27: regenerated for ADR-0055 (the canonical config serializes `data.store` with forward slashes so it is identical on Windows and Linux; every simulation artifact and `metrics.json` verified byte-identical, only config.yaml and experiment_id changed; the new values equal what the Ubuntu CI run computed).

2026-10-10: `sma_cross_spec_golden.json` created with the product layer (ADR-0068); its summary wording was adjusted before release (the verdict sentence), numbers unchanged.
2026-10-10: `sma_cross_spec_golden.json` `sha256` regenerated for ADR-0070 (the shuffled-returns null now keeps overnight gaps, the null-test p-value is (k+1)/(B+1) with `exceedances`, the default trial family is the symbol set, the home-wide trial count and DSR, `schema_version` 2, new provenance keys and summary wording); final equity, benchmark equity, trade count, verdict and data hash unchanged.
2026-10-11: `momentum_example_hashes.json` `metrics.json` hash regenerated for ADR-0071: the max-drawdown bootstrap now resamples paths that start at 1.0 (a first-period loss is no longer dropped), which moves the `max_drawdown` interval. The ledger, orders, fills, trades and equity hashes and every point estimate are unchanged.

2026-12-05: `prop_evaluation_golden.json` re-pinned for the ADR-0107 amendment of 2026-12-05 (an
`evaluated: eod` pass condition holds the phase back to the rule-day's close). BUGFIX: the
`null_probe_manual` case now carries a two-day minimum alongside its EOD target, the shape that used
to pass without the target. Before the fix the case recorded 10 passes / 4 fails / 2 censored of 16
starts (conditional pass probability 2/3, 0 horizon); after it records 0 passes / 5 fails / 7 horizon
/ 4 censored (0.0). Its hashes: `attempts_sha256` 864368a6... -> 84c395dc..., `summary_sha256`
88919526... -> 3f24117c..., `manifest_sha256` b7550677... -> a39090b5..., `evaluation_id`
PRP-e206ed2f83dba1c3 -> PRP-e206ed2f83dba1c3 (the id is a hash of the case's ruleset and config, not
of its outcome). Every other case is byte-identical. Runs of a ruleset combining an EOD target with
intraday or frequency-less pass conditions before this date were produced by buggy code.

2026-12-06: `prop_evaluation_golden.json` `summary_sha256` and `manifest_sha256` regenerated for ADR-0114 (C7e), on top of the ADR-0107 pass-condition bugfix merged in PR #45: every `summary.json` now carries the additive `verdict` block (schema version 1 -> 2), which changes its bytes, and the manifest hash moves because `summary.json` is a sealed result file. `attempts_sha256`, `stress_sha256` and `evaluation_id` are unchanged in every case relative to the fixed engine, so the verdict field adds nothing to the attempt sequence, the stress grid or the interval. Regenerated with `uv run pytest tests/golden/test_prop_evaluation_golden.py --regen-golden`.

2027-01-01: `prop_evaluation_golden.json` `attempts_sha256` and `manifest_sha256` regenerated for
ADR-0125/ADR-0126 (prop engine audit fixes). BUGFIX: `breach_time_ns` in the attempt rows is now
the fill or gap instant rather than the bar's close, the intraday trailing high-water mark counts
equity realised at a fill (and the min_buffer/events rows follow), and the holiday-rule-day /
at-pass fee / reject fixes can change attempt details. In these six cases
(`baseline_automated`, `dll_news_manual`, `eod_trailing_manual`, `intraday_trailing_manual`,
`null_probe_manual`, `stress_small_grid_automated`) only `attempts.parquet` and the manifest seal
moved: every `summary_sha256` and every `evaluation_id` is unchanged, so no pinned pass/fail
statistic moved; `payout_funded_pass_manual` is byte-identical. Earlier attempts of those cases
recorded a bar-close breach time (or missed a realised intraday high-water mark) and were produced
by buggy code.

2027-01-01: `prop_evaluation_golden.json` `summary_sha256` and `manifest_sha256` regenerated for
the prop-statistics bugfixes (ADR-0128 and the CHANGELOG entry "Fixed: prop statistics on
attempts"): every verdict's `compared.window_years` now uses inclusive calendar days in
calendar-year arithmetic on the effective window, and the `dll_news_manual` scenario builds its
coverage from the attempts (the covered news rule is modeled, so its evaluation_status becomes
`complete` and the spurious material-rule reason leaves the summary). `attempts_sha256`,
`stress_sha256` and `evaluation_id` are unchanged in every case. Regenerated with
`uv run pytest tests/golden/test_prop_evaluation_golden.py --regen-golden`.

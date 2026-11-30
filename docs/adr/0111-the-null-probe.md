# ADR-0111: The null probe, a zero-edge signal that calibrates prop-firm rule harshness

- **Status**: accepted
- **Date**: 2026-11-30
- **Depends on**: ADR-0090 (futures execution), ADR-0091 (CME sessions), ADR-0093 (brackets are whole
  ticks), ADR-0094 (the futures signal bridge), ADR-0106/0107 (the prop-firm overlay, attempts and
  their statistics)

## Context

Every strategy in the prop-firm work so far blows a prop account within days, so a cross-firm
comparison of pass probabilities is `0.0` everywhere and discriminates nothing
(`internal/reviews/cross_firm_preliminary.md`). A calibration that separates "the rules are hard"
from "the strategy is bad" needs a signal whose edge is known to be exactly zero: its pass
probability is then the firm's, not the strategy's.

The futures path decides a signed whole-contract target per bar at that bar's close and fills it at
the next bar's open (ADR-0090/0094). A target is a position, not an order: brackets come from the
run's `ExecutionPolicy` as whole ticks measured from each lot's fill (ADR-0093), so a probe's 1R
distance is a property of the RUN, not of the signal.

## Decision

1. **The probe is an example, not library code.** `examples/null_probe/futures_signal.py` implements
   `FuturesSignalFunction` and is addressed by `strategy.entrypoint`
   (`examples.null_probe.futures_signal:null_probe_signal`), the mechanism that already exists
   (ADR-0094); the library ships mechanisms, not alpha (AGENTS.md §6/§13). It is labelled a PROBE,
   never a strategy, in its docstring, the example config, the module page, `docs/USAGE.md` and the
   glossary.
2. **Entry clock.** `entry_time` is `HH:MM` in `America/New_York`, default `10:00`. The decision is
   taken on the bar that CLOSES at that clock (bars are labelled by their end, the data convention
   of ADR-0091) and fills at the next bar's open, which is that same clock instant. A session with
   no bar closing at that clock has no trade; a later bar never stands in for it. 10:00 New York is
   a deliberate, neutral choice: it is inside the RTH window of every futures plan and far enough
   from the open and the close that a firm's session rules (and a flat-by rule) do not dominate the
   measurement.
3. **Direction.** One contract, long or short with probability 1/2, drawn from
   `numpy.random.default_rng([seed, trade_date.toordinal()])` — a fresh generator per call, no
   global RNG, no market data. Keying the draw on the DATE alone (not on an index into the window)
   is what makes it independent of the window start, so two runs on different windows agree on every
   shared date and the calibration is comparable across firms and windows.
4. **One entry per session.** The score is 0 outside the entry's own New York date and held inside
   it, so `reentry: require_signal_reset` cannot re-enter after a bracket exit, and the next session
   starts from 0 whichever side it draws. The position ends at the bracket or at the run's declared
   flat clock — `session.exit_at`, `11:55` Chicago (`12:55` New York) in the shipped cell — and a
   firm's own `flat_by` rule applies on top. A fixed clock rather than `flat_by_close` because that
   exit reads the CME schedule: the data's MLK 2024 session closes at 12:00 Chicago and no
   transcribed table carries that early close, so a flat-by-close exit would require a final bar the
   data does not have (the run instead admits the unsourced window as a reported coverage gap). 11:55
   Chicago is five minutes before the earliest close the 2024 data shows, on every day of the year.
5. **The 1R bracket is derived, never literal.** `bracket_ticks(risk_fraction, account_size_usd,
   tick_value_usd) = round(risk_fraction * account_size_usd / tick_value_usd)` ticks, Decimal
   throughout, `ROUND_HALF_UP` (half a tick risks the extra half rather than hiding it), refused
   below one tick. `null_probe_config(...)` writes the whole run cell (capital, the symmetric
   `execution.stop_ticks`/`target_ticks`, the signal's params and the session's flat clock), so
   `examples/futures/null_probe.yaml` is that function's output for one cell and a test fails if the
   file and the builder drift apart. 1R, not 2R or a target/stop asymmetry, because a symmetric
   bracket makes the no-cost expectancy exactly zero: a 1R win for a 1R loss at 50/50.
6. **What the number means.** Without costs the expectancy is zero up to tick rounding; costs make it
   negative, and that is the point. A pass probability reported for the probe is a measurement of the
   ruleset (its drawdown shape, its daily loss limit, its flat-by clock, its fees, its targets) at a
   given instrument, window, horizon and risk cell. It is not a strategy result and never a firm
   recommendation; any cross-firm read of it carries the labels of ADR-0107 (unverified ruleset,
   counterfactual application, cost bound).

## Alternatives considered

- **A spec or a DSL expression.** Neither can express a direction that reads no market data: a spec
  compares prices with prices or with a clock, and an expression's value is a function of the bars.
  A pseudo-random edge built from prices would not be zero by construction, which defeats the
  purpose.
- **Putting the probe in `crucible/`.** It is not a mechanism every user needs; the extension point
  is the entrypoint (ADR-0094), and `docs/WHERE_THINGS_GO.md` sends a strategy to `examples/`.
- **Deriving the bracket inside the signal.** Impossible without changing the simulator: brackets
  are the execution policy's, and a signal only decides a position (ADR-0090/0093). Hence the config
  builder: one function owns the cell, the example is its output, and a test pins the two together.
- **Entry on the bar's OPEN with a fixed `entry_time + 1 minute`.** That is the same instant the
  chosen rule fills at, but it encodes the bar length into the strategy; using the bar that closes
  at the clock keeps the rule bar-length independent (a 5-minute run enters at the 10:00 bar's open
  too).
- **A random direction per bar.** It would trade continuously and measure the rules through a
  different (and cost-dominated) profile; one entry per session matches how a prop account is
  actually traded and keeps the measurement about the rules.

## Consequences

- The probe joins the lookahead harness (`tests/lookahead/test_null_probe_poisoned_future.py`): the
  targets do not move when every later bar is poisoned, and they do not move when every price is
  poisoned at all, with a price-reading canary proving the poison has teeth. It holds no state, so
  it is not on the resume-equivalence matrix.
- `docs/INVENTORY.md` lists the signal (generated: the docgen scan of `examples/*/futures_signal.py`),
  `docs/EXTENSION_POINTS.md` moves `FuturesSignalFunction` from `stub` to `implemented`, and
  `docs/modules/experiments.md`, `docs/USAGE.md` and `docs/GLOSSARY.md` describe the probe.
- The calibration report (the cross-firm matrix) lives outside the repository, in the private notes;
  the engine gains a measurement tool, not a result.
- A future probe with another entry clock, another hold, or a 2R bracket is another example or
  another parameter, and it must say so; nothing here generalises to a trading conclusion.

# Frozen historical pilot

This protocol was written before running the six-month sample. The sample SHA-256 is
`8517b069f4d41e44f950dc79a3cdab694359b0fae91664190011e39dd8e48b76`.
Raw records stay on the machine that acquires the provider's public research sample.

## Forecast protocol

- Target is five-session forward realized variance, annualized by 252 using
  squared log returns. Features are late-published EOD data, so the strategy
  uses yesterday's forecast for today's entry proxy.
- Fit only rows whose labels and selected option expiry precede October 1.
  Validation is October, subject to the same expiry and label boundary.
  Holdout starts November 1 and ends at the last complete label in December.
  Leave five session rows unused at each early boundary.
- Regress log realized variance with a learned mean and residual dispersion.
  Features are 5/15-day realized variance, lagged ATM variance, term slope and
  put-call slope. Compare persistence and fixed EWMA under QLIKE and signed
  log-error. Fit three independently initialized optimizer seeds 17, 29, 43.
  Reserve TSLA as a symbol-transfer diagnostic and exclude observations whose
  15-session lookback touches the August 25 split. TSLA is out of training.
- Strategy entry uses SPXW and SPY only. SPXW/SPY track closely related exposure.
  Aggregate by date first. Separate KO and TSLA forecast diagnostics provide
  additional underlying groups. Never treat those as independent strategy days.

## Paper execution

Use a deterministic near-the-money 10–24 DTE series, requiring both legs for paired
cases, positive bid/ask, a maximum 30% relative spread, and sufficient displayed
size. For exits use the identical contract from the fifth next daily snapshot.
Drop unknown entry support. At an unknown exit, charge the full bounded risk
for spreads and premium-at-risk for longs, with results counted as imputed
stress losses. For a calendar, reserve the full near short put strike less
entry credit independently of the far option. Disclose the difference between
snapshot-conditional pricing and trade fills.

Normalize every observation to equal reserved loss budget using fractional
weights on whole-lot model outcomes. A matched-risk research return does not
imply fractional contract execution. Forecast signals may enter credit spreads
only when predicted variance is less than 80% of observed ATM variance.
Baselines are always-credit, debit put, delta-hedged long put and long-calendar
put. Include a no-trade return of zero. A delta hedge uses prior, bounded model
delta and a conservative round-trip share friction proxy. Restrict American
positions to a stock-delivery stress, without inferring realized assignment.

| Condition | Change from reference |
|---|---|
| Reference | Bid/ask, one-cent per-unit adverse slippage, 65-cent option fee |
| Higher fees | Raise option fee to 195 cents |
| Wide spread | Increase width by half per side |
| Leg miss | Deterministic 20% adverse paired-exit miss with bounded loss |
| Overnight jump | Apply additional adverse loss proportional to 3% spot, capped at reserve |
| Assignment | Apply additional short put stock carry, liquidation friction and gap cost |

Five strategies by six conditions give 30 preregistered comparisons per seed.
Record all comparisons with counts and grouped date bootstrap intervals.
The decisive result is forecast-credit minus always-credit, reference costs,
seed 17. Positive net PnL and supported improvement are required in addition
to coverage. The other seeds and stresses are sensitivity checks. The six-month
sample is a pilot. Coverage for a full campaign requires at least 24 months
covering both high and low volatility, 125 distinct holdout trade dates,
disjoint entry-label-expiry windows, multiple unrelated underlyings, reliable
known-at and adjusted-contract metadata, and auditable settlement references.

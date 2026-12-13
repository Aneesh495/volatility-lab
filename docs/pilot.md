# Historical pilot results

The frozen six-month source contained 4,294,301 records across 127 sessions.
The normalized near-strike window retained 1,337,995 two-sided records.
Another 350,049 rows were missing a side, 1,426 were missing a size, and
138,780 TSLA rows crossed the August split by expiry. There were 12 locked
quotes. No archived row supplied an exact quote update time. Reported
open interest and volume were excluded from execution and feature decisions
because their availability differs from the option snapshot.
[HistoricalData.net data source](https://historicaldata.net/options.html)

## Quote support

Paper entries use the prior available signal and select candidate contracts
against the present-day quote snapshot. The closing print is part of the
historical candidate-selection proxy. The half-size and width filters bound
displayed liquidity. Execution in the five-day study is conditional on those
snapshots and assumes both legs can cross their observed side. Missing
exit quotes and specified leg misses record the entire reserved loss.
This may be punitive compared with orderly unwinds, and pin/assignment
effects can exceed the declared spread reserve in market conditions.

## Forecast drift

The train split had 115 complete, purged examples. The holdout had 121
variance examples, including 22 from TSLA, reserved as a symbol-transfer
diagnostic. At seed 17, the learned model's QLIKE was 0.326 versus 0.560
for EWMA on SPY, and 0.328 versus 0.549 on SPXW. On held-out TSLA, learned
QLIKE was 0.774 versus 0.185 for persistence. Its nominal 90% log-variance
interval coverage was 85% in SPY and SPXW, and 100% in TSLA. Coverage and
accuracy vary by underlying. Each seed ran 240 optimizer updates.

Raw SVI fits to July 15, October 14 and December 16 produced 17, 22 and 23
SPXW maturity slices. The audit found 206, 145 and 565 calendar violations
respectively, and zero sampled butterfly violations. The release retains
these flags. Time-inconsistent fitted slices are unsuitable for calendar
relative-value decisions.

## Execution conservatism

The table reports the frozen reference comparison and sensitivity seeds. Each
paper result uses $1,000 of normalized risk per date over 33 holdout dates.
The block interval is for the difference in mean date return versus
always-credit, in percentage points. It includes zero for all seeds.

| Seed | Forecast entries | Forecast net | Improvement interval |
|---|---:|---:|---:|
| 17 | 36 | $542.63 | −9.50 to 18.93 pp |
| 29 | 37 | $546.30 | −9.34 to 19.26 pp |
| 43 | 34 | $643.98 | −9.38 to 19.07 pp |

Five possible strategies and six cost or stress conditions generated 90
reported cases in total. The pilot includes higher fees, widened spreads, leg
misses, overnight losses, and American short-put assignment stress. The
forecast-only TSLA transfer result and tightly related SPY/SPXW execution
markets cannot substitute for a full study across unrelated assets.

## Reproduction

The [published aggregate](evidence/historical-pilot.json) records the pilot's
exact source, model identities, source archive and normalized SHA-256 hashes,
run ID, seed counts, grouped statistics, and measured wall times. Private
output from `make test-strategy` includes optimizer updates, split identities and per-attempt traces. The
independent historical verifier checks source hashes, model identities,
quote-side execution, collateral, imputed losses, and grouped intervals. Use the provider sample linked in the [data registry](sources.md)
and follow the [runbook](runbook.md). Result comparison tolerates insignificant
floating-point differences across CPython and CPU math libraries.

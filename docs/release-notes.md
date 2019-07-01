# Volatility Lab preview

Run `python3 -m volab serve` from the unpacked runnable archive, then open
[the local workbench](http://127.0.0.1:8765). The simulator uses synthetic option
quotes and includes a separate historical research tab.

- Simulate paired or separately legged orders using observed sides, fees,
  conservative displayed size, and cash collateral.
- Trace each adjustment, exercise, assignment, stock carry and expiration
  through the ledger. Inspect implied volatility, Greeks and payoff.
- Reproduce eight evidence scenarios and ten verifier rejection controls
  with the runnable code and the acceptance ZIP.
- Compare raw SVI with calendar-constrained joint SSVI. The joint model passed
  the independent normalized-call audit on six historical SPXW sessions,
  with higher withheld-strike IV error on every session.
- Inspect 126 archive-based SPXW expiry reconciliations and two Tesla series
  migrated together under OCC memo 50828. Historical replay reconstructs the
  full workload and re-trains the three frozen model seeds.
- Inspect 90 historical pilot comparisons across three seeds on 127 source
  sessions. The 33-date strategy holdout yielded an inconclusive improvement
  over the credit-spread baseline. [Historical options data](https://historicaldata.net/options.html)

The full data threshold, decisive profitability and requested source/history
volume remain open. This is a
simulation-only prerelease.

The acceptance ZIP contains browser screenshots, tests, numerical timing,
negative-control outcomes and source-bound synthetic events. Check
`SHA256SUMS` before unpacking. The raw historical archive is available from
the provider under its own terms.

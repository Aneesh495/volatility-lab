# Preview acceptance

The requested product is delivered as a research preview. The repository, runnable
archive and acceptance bundle describe separately the synthetic demo, numerical
checks and historical pilot.

| Area | Status | Observed scope |
|---|---|---|
| Integrated workbench | Passed | Quote selection, interactive surface and risk views, custom spreads, paper execution, collateral, expiry, cash ledger, and historical results. |
| Data ingestion and pilot | Passed | 127 pinned sessions and 4,294,301 source rows. Sample prices and Treasury curves stayed local. Aggregate results are public. |
| Full historical data threshold | Blocked | Six months, stale/quote-time uncertainty, missing certified adjusted contract and final reference history. Full threshold requires at least 24 months and auditable point-in-time data. |
| Lifecycle and numerical controls | Passed on pilot | Synthetic AM/PM settlement, plus 126 archived SPXW expiry replays and a two-series OCC split migration. Integer cash matched independent formulas. The public archive alone lacks six AM references. |
| Historical surface audit | Passed on pilot | Joint SSVI passes density and independent normalized-call grids on six SPXW sessions. Raw SVI calendar flags remain visible. Joint IV fit is weaker on all six withheld-strike panels. |
| Training and strategy pilot | Passed | Three optimizer seeds, 90 outcomes, baseline comparisons and cost/assignment sensitivities. Evidence covers one six-month source. |
| Stable profitability gate | Failed | Forecast paper PnL is positive under the reference assumptions. Paired block intervals include zero, and coverage remains incomplete. |
| Full original-build volume | Unmet | Substantive source and reviewable Git history are below the brief's requested minimums. |
| Stable release | Blocked | Full historical coverage, release-scale volume and decisive profitability remain open. |

See the [pilot report](pilot.md), [runbook](runbook.md) and [evidence index](evidence/index.json).
The packaged source, browser evidence, benchmark data and synthetic bundle
are delivered with the preview release.

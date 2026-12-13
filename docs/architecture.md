# Architecture and domain

![Architecture overview](diagrams/01-system.svg)

## Contract state

The key joins option root, ISO expiry date, right, strike in mills, and version.
Roots SPX, SPXW and XSP are European cash families. SPX uses SET from the opening
component prices. SPXW and XSP use a close-based reference. SPY, QQQ, IWM, KO and
TSLA are American physical profiles. Exchange series and root determine the
reference policy. Each listed contract carries explicit, timezone-aware last
trade, reference and exercise cutoff clocks. The synthetic fixtures provide
their own bounded calendars. The schedule supports explicit half days, prior
trading sessions and Eastern daylight changes. An omitted holiday has no
tradable or settlement session. Supply a versioned schedule for other dates.

Version 1 declares the standard premium multiplier of 100. A distinct version
can specify a different premium multiplier, share count and cash-in-lieu
component. For cash options, quantity times the product of quoted cents and
multiplier determines cash. For physical options, the transfer exchanges the
contract strike debit for the series deliverable. This separates the premium
multiplier from the share count. The adjusted SPY example uses 80 premium
units, 90 shares and $12.50 cash. Those exact terms are synthetic. A published corporate-action notice can version a held position at an explicit
effective time, with exact contract ratios. A replacement stock symbol is
supported for a single deliverable. Multi-symbol baskets and an automatic OCC
adjustment feed are outside this preview.

The fallback expiry policy is automatic exercise at aggregate intrinsic of
$1.00 or more. It is a declared simulation convention. The fixture uses an
explicit account exercise cutoff. Once the reference is known and the cutoff
has passed, a long can exercise or lapse and a short can be assigned or lapse.
On a cash exercise the account receives intrinsic for a long or pays it for a
short. Physical cases deliver or receive shares and pay or receive the strike
cash. Short stock can accrue borrow and dividends before a side-aware unwind.
American early decisions accept a voluntary long instruction or deterministic
short draws conditional on intrinsic, extrinsic and incentive. The draw model
is a stress mechanism and lacks calibration to OCC assignment statistics.

## Quotes, ledger and collateral

Quote time is distinct from its availability time. Execution rejects missing
sides, locked, crossed, stale or future-known quotes. A positive ask can support
a buy when the bid is zero. Selling requires a positive proceeds price after
slippage. Bid/ask sizes gate execution and the account consumes at most half
of the displayed side. Daily snapshots lack placement and queue evidence.

A paired fill preflights all legs, position bounds, the signed net debit and
collateral before applying cash, positions, and quote consumption. Legged
orders try purchases first and log later leg failures. The cash-reserve model
sums the greatest expiration liability per compatible series group. Option
payoffs are piecewise linear in reference cents, so the engine checks zero
and adjacent integer prices around every kink, then rejects negative unbounded
tail exposure. Different expiries cannot offset gross collateral. This is a
cash-only paper model and does not implement exchange portfolio margin.

Cash events, option counts and delivered shares are integers. A positive
fee is a debit. Persisted evidence commits through atomic file replacement.
The HTTP server binds only to IPv4 loopback. It allows eight concurrent
connections, caps JSON order sizes, uses request timeouts, and retains no
account between requests. Browser cancellation aborts the client request.
The simulation has no persistent transaction state to roll back.

## Pricing and learning

The ideal European benchmark is a prepaid-forward Black–Scholes calculation.
American prices come from a recombining equal-probability lattice with exact
one-step forward expectation. The dated dividend approximation separates the
present value of known dividends, adds the remaining escrow at each exercise
node, and checks early exercise. The escrowed discrete-dividend approximation
can be weak near a large ex-date or unusual exercise boundary.

Raw SVI models total variance as a nonnegative smooth function of log
strike/forward. A weighted Huber objective reduces the effect of noisy
quotes. The fitter bounds parameters and penalizes negative density factors.
The independent audit checks calendar and butterfly conditions at 81
log-moneyness points per slice. Cross-expiry monotonicity is measured and
violations are retained. Joint SSVI uses monotone ATM variance and bounded shape parameters to
preserve the model's theoretical static no-arbitrage bounds. A
separate normalized call audit evaluates the fit between maturities.
The workbench distinguishes the two models and displays sampled evidence.
Execution continues to depend on admissible quotes.

The research pipeline keeps option mids for model estimation and uses bid/ask
for modeled executions. The original log-variance model jointly fits a mean
and dispersion using train-only scaling and Adam. Held-out measures include
QLIKE, signed log error, probability interval coverage and date-grouped PnL.
The SPXW example decomposes European PnL into delta, gamma, volatility, carry,
execution, settlement and residual. The residual includes nonlinear interaction
and drift beyond the local sensitivities.

## Evidence

The synthetic bundle includes an ordered SHA-256 trace root bound to source
and fixture fingerprints. Replay independently reconstructs side, size,
credit/debit, collateral, transfer, timing and terminal state, then reruns
the declared workloads. It checks the indexed evidence before parsing it.
The source digest is an integrity identifier. Attribution to the hosted
release comes from the version tag, workflow and asset SHA-256 manifest.
The public historical summary reduces licensed market data to aggregate
research results.

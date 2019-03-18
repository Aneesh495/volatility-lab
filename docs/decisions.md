# Architecture decisions

## ADR 01 · Local Python service

The research engine and the user interface share one authoritative ledger via
a loopback API. This keeps the model inspectable and leaves the chart renderer
as a view. The Python package runs without a dependency download.

## ADR 02 · Version identity includes root and strike mills

A normalized series key includes root, right, expiry, strike in mills and
version. A terms change uses a new version. Vendor symbols are checked against
the reported right, expiration, strike and family during ingestion.

## ADR 03 · Separate premium units and deliverable units

Premium cash is multiplied by the premium multiplier. Exercise may transfer
a different number of shares and a separate cash component. The adjusted
fixture intentionally uses distinct values to catch multiplier substitution.

## ADR 04 · Explicit clocks per listing

Each listing declares last trade, reference, and cutoff timestamps. A future
observation has a separate availability time. Callers must supply the actual
schedule for the modeled family and session.

## ADR 05 · Raw observation and pricing eligibility have different roles

IV estimation may use admissible midpoints, with width weighting. An order
always crosses a stated side and must pass state, age and size checks. This
keeps model inputs distinct from the simulated order prices.

## ADR 06 · Paired order commits after full preflight

The ledger computes planned cash and future collateral on copies. It
commits paired fills after every leg and cash limit succeeds. Legged
executions make their different exposure explicit.

## ADR 07 · Collateral is grouped by compatible expiry

Expiration payoff kinks and tail slope determine bounded gross cash reserve.
Compatible expiry terms may offset. Different expiries have independent
reserves because their references resolve on different clocks.

## ADR 08 · Seeded early-assignment stress

Short American assignment is a sensitivity term driven by exercise incentive
and remaining extrinsic value. A contract/time/seed hash makes each draw
replayable. Real clearing allocation is an open data problem.

## ADR 09 · Numerical models are inspectable

The model uses a closed-form ideal reference and a recombining lattice for
American optionality. Tests can reproduce a two-step tree by hand.
Finite-difference sensitivities and convergence have separate checks.

## ADR 10 · SVI audit flags remain visible

Maturity slices fit independently and are audited before interpretation.
Violated calendar conditions survive into output. The workbench keeps
option quote execution independent of theoretical curve fit.

## ADR 11 · Chronological model training

The feature date, expiry and label availability determine split eligibility.
Train-only normalization and independent initialization seeds protect the
holdout from estimator state. Symbol-transfer diagnostics and grouped dates
report different uncertainty dimensions.

## ADR 12 · Independent replay and bounded publication

Verification reads a sealed file bundle and reconstructs the economics from
trusted source-bound inputs with separate formulas. Published research uses
aggregate results. Checksummed synthetic traces retain detailed market and
cash behavior for lawful replay.

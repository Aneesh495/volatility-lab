# Walkthroughs

## Trace an SPXW credit spread

Open the workbench. Select the SPXW put credit spread. The short 5000 put
fills at $119.70, one cent below its bid. The long 4950 put fills at $100.05,
one cent above its ask. The price multiplier is 100. Per-contract fees total
$1.30. The net credit is $1,963.70. The 50-point strike distance reserves
$5,000 of gross cash collateral. The closing reference of 4975 causes the
short put to pay $2,500 and the long put to lapse. The resulting cash
balance is $149,463.70. Compare the workbench ledger with the default
`pm-credit` trace in `make demo`. [Scenario execution](../volab/sim.py)

## Compare AM and PM references

Choose the SPX AM put debit spread. Observe SET in the ledger and check the
opening reference executes only after its publication. Choose SPXW again
to see the closing reference. The verifier checks the exact expiration
calendar and rejects the synthetic AM trace when its reference is replaced
with a closing one. [Reference terms](../volab/domain.py) and
[independent replay](../volab/replay.py)

## Follow adjusted assignment and short stock

Choose Adjusted SPY assignment. The fixture runs a dated early assignment
draw against the 80-unit short call. The short delivers 90 shares and pays
the cash-in-lieu component. It receives $38,387.50 strike cash net of that
component. Borrow and a dividend are charged before buying back the
shares. The later long call delivers another stock event at expiry.
Use Export JSON to inspect the shares, fees and book state after each event.
The SPY corporate-action migration scenario opens a standard contract and
updates it to those adjusted terms before assignment.
[Ledger lifecycle](../volab/ledger.py)

## Recover a rejected ticket

Enter a maximum net debit of −$5,000 on the default SPXW spread and submit.
The net credit is smaller than $5,000, so the validator rejects the ticket
before updating the book. Clear the cap or select Reset and rerun. Try the
Legged mode with a missing or stale short leg to see purchases recorded
while the short is rejected. The remaining exposure is visible in the
ledger and terminal result. [Execution rules](../volab/ledger.py) and
[quote eligibility](../volab/domain.py)

## Examine the held-out forecast and stress cases

Open Historical research. Select each seed and compare the reference
strategy with wider spreads, higher fees and missing legs. Scroll to the
forecast diagnostics and compare SPY with TSLA. The aggregate report
loads locally. Reproduce the experiment with the licensed sample using
the [runbook](runbook.md). [Training](../volab/forecast.py) and
[strategy replay](../volab/strategy.py)

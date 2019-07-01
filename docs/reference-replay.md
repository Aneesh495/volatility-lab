# Historical expiry and split replay

The public study replays **126 of 126 listed SPXW expiry cases** found in
the frozen archive window with up to eight days of preceding observations.
Sixty-six expiries had a cash transfer on at least one leg. The study also
identifies six listed SPX monthly expiries whose opening SET references are
outside the bundled sample. The historical research tab displays both
denominators. [HistoricalData.net options data](https://historicaldata.net/options.html)

## Ledger reconstruction

For each expiry, select a put vertical using only a preceding archived
snapshot three to eight calendar days from expiration. The rule chooses a
short strike closest to the recorded underlying and a long wing within
10 to 50 index points. Both quotes require two-sided prices and displayed
size. Entry uses bid and ask, a one-cent adverse price move per leg and a
65-cent contract fee. It assumes the quotes become available at noon
Eastern the next calendar day. The archive lacks exact quote update times.
This is a snapshot-based settlement diagnostic with a hypothetical entry.

The independent payoff caps liability at the strike width and checks exact
integer cash, share and position totals. The public SPXW study uses the
archive's underlying close as its expiry reference. Optional
locally licensed files support an exchange-provided SET or SPX reference.
The engine checks the family, logical settlement time and conservative
availability time. The study uses the 1 p.m. Eastern reference clock for
the November 25 shortened session. [Cboe specifications](https://www.cboe.com/tradable-products/sp-500/spx-options/spx-specifications/) · [NYSE 2022 trading calendar](https://www.nyse.com/publicdocs/ICE_NYSE_2022_Yearly_Trading_Calendar.pdf)

## Tesla contract conversion

Two pre-split call series in the archive map to two post-split series under
OCC memo 50828. One long and one short become three long and three short
in one ledger event. The 905 strike maps to 301.67. Both successor series
keep the premium multiplier and share deliverable at 100. At expiry the
positions and shares net to zero, and cash matches an independent debit
and exercise calculation. The archive records support the contract
identifications, while ownership and exercise are simulated.
[MIAX alert and OCC memo](https://www.miaxglobal.com/alert/2022/08/24/miax-exchange-group-options-markets-corporate-action-alert-tesla-inc-tsla)

## Reproduction

```sh
make reference-audit ARCHIVE=/path/to/options_sample_2022H2.zip
python3 -m volab reference-audit build/history.json /path/to/options_sample_2022H2.zip --verify
```

Give licensed local index series to `--set-csv` and `--close-csv` as
`DATE,SET` and `DATE,SPX` CSVs with dates in month/day/year format.
The verifier compares an existing report and its local traces to a
fresh replay and independent cash checks. Keep the source files and
`reference-local-details.json` private. The distributable
[summary](evidence/reference-pilot.json) includes counts and identities.
[Cboe settlement values](https://www.cboe.com/index_settlement_values/) · [Cboe terms](https://www.cboe.com/terms/)

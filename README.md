# Volatility Lab

Volatility Lab is a local, simulation-only US options workbench. Inspect an
option chain, fit volatility smiles, assemble a spread, and follow every cash and
position change through exercise, assignment, or expiry. The bundled workbench
uses synthetic quotes. The historical research tab reports a reproducible
six-month end-of-day pilot.

## Run

Unpack the runnable ZIP from the [GitHub Releases page](https://github.com/Aneesh495/volatility-lab/releases).
Open a terminal inside the resulting directory. Python 3.11 or later and a
modern browser are sufficient for the workbench on macOS and Linux.

```sh
python3 -m volab serve
```

Open [the local workbench](http://127.0.0.1:8765). The default SPXW credit spread
receives $1,963.70 after slippage and fees, reserves $5,000 gross collateral,
pays $2,500 at expiry and closes at **−$536.30**. Change the reference, order
style, contract quantity, slippage, or fee to run a new paper scenario.

```sh
python3 -m volab demo --out build/evidence
python3 -m volab verify build/evidence
python3 -m volab negative-controls build/evidence
```

The runnable archive includes the public historical summary and the exact
source fingerprint. Current browser captures and acceptance artifacts are
attached to the GitHub release. The demo and verifier work offline.

## Historical research

The July–December 2022 pilot verified all 127 source sessions and parsed
4,294,301 archived rows. It ran 30 comparisons per seed across three trained
models. The decisive forecast-credit simulation produced $542.63 on a
$1,000-per-date risk budget over 33 holdout dates. The date-blocked improvement
interval included zero. The data lack exact quote clocks, exchange fill
evidence, and a full study window. [Historical pilot](docs/pilot.md)

Joint SSVI passed calendar and butterfly audits on six historical SPXW
sessions. Raw SVI fit the held-aside strikes more closely on every session.
[Surface comparison](docs/calibration.md)

The reference study reconciles 126 archived SPXW expiry cases and replays
the multileg Tesla split with official contract terms.
[Historical expiry and split replay](docs/reference-replay.md)

| Workflow | Entry point |
|---|---|
| Check setup | `make bootstrap`, `make doctor` |
| Syntax and unit checks | `make build`, `make test` |
| Workbench | `make serve` |
| Synthetic bundle and replay | `make demo`, `make verify`, `make acceptance` |
| Numerical and trace timing | `make bench` |
| Surface and lifecycle | `make surface`, `make lifecycle-check` |
| Local historical research | `make ingest-chain ARCHIVE=…`, `make train`, `make test-strategy` |
| Diagrams and packaging | `make docs`, `make release` |

`make build` also uses Node.js. `make docs` uses Graphviz for regeneration.
The reference data pipeline needs approximately 350 MB for its source archive,
normalized records and working outputs. The test and hosted release commands
are described in the [runbook](docs/runbook.md).

## Project documentation

- [Domain and architecture](docs/architecture.md)
- [Data and dependency registry](docs/sources.md)
- [Frozen experiment plan](docs/experiment-plan.md) and [pilot findings](docs/pilot.md)
- [Walkthroughs and recovery](docs/walkthroughs.md)
- [Design decisions](docs/decisions.md) and [editable diagrams](docs/diagrams/README.md)
- [Acceptance status](docs/acceptance.md) and [machine-readable evidence index](docs/evidence/index.json)

This release is a research preview. It has no brokerage accounts, order
routing, or market connections. A displayed execution is a conditional paper
result, and the surface audit samples a finite grid.

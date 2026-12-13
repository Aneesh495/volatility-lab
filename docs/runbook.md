# Build, reproduce and recover

Use CPython 3.11 or newer. Node.js is needed for JavaScript syntax checks and
browser automation. Graphviz is needed when changing the architecture
diagrams. The app and verifier use the Python standard library.

```sh
make doctor
make acceptance
make bench
make docs
```

Acceptance produces a bundle in `build/evidence`. Verification reads that
existing bundle and checks its source identity, quote support, economics,
cash and positions independently. Negative controls preserve normal file
hashes for semantic mutations. The separate corruption case edits a file
after hashing. Benchmark output records each fixed workload timing and result
hash. Run the browser harness with a pinned Playwright 1.66.0 package.

```sh
npm install --prefix build/browser-deps --no-package-lock --no-save playwright@1.66.0
export VOLAB_PLAYWRIGHT="$PWD/build/browser-deps/node_modules/playwright"
export PLAYWRIGHT_BROWSERS_PATH="$PWD/build/chromium"
node "$VOLAB_PLAYWRIGHT/cli.js" install chromium
node scripts/browser_check.mjs build/browser
```

The harness starts a temporary loopback server, uses keyboard and pointer
inputs, reruns after rejection and cancellation, verifies downloaded JSON,
tests the historical UI, and takes unaltered desktop and mobile screenshots.
If a Chrome binary is installed, set `VOLAB_CHROME` to use it.

## Historical pilot

Download the free options sample from [HistoricalData.net](https://historicaldata.net/options.html)
into a private working directory. Keep publication restricted to the
aggregate output allowed by the provider terms.

```sh
make ingest-chain ARCHIVE=/path/to/options_sample_2022H2.zip
make train
make test-strategy
python3 -m volab verify-pilot build/history.json build/pilot
python3 -m volab surface --history build/history.json --date 2022-10-14 --root SPXW
python3 -m volab serve --research build/pilot/pilot-summary.json
```

If the provider republishes the sample and its ZIP hash changes, retain the
original evidence and record the new archive as a different dataset version.
A missing member, unreadable rate curve or byte mismatch aborts ingestion
without replacing valid prior output. A stale input quote is a policy failure,
so reload a fresh synthetic scenario for interactive recovery. If the default
port is in use, select `python3 -m volab serve --port 0` and open the printed
address.

## Release verification

A `v*-preview.*` tag triggers hosted checks and a source-bound runnable ZIP.
GitHub Releases stores the resulting ZIP, acceptance evidence ZIP, release notes
and checksum manifest. Run `sha256sum -c SHA256SUMS` or
`shasum -a 256 -c SHA256SUMS` in the download directory. Unpack the runnable
archive into a clean directory. Run `python3 -m volab demo` and
`python3 -m volab verify build/evidence`. The independent release evidence ZIP
can also be replayed against the same packaged source. For build provenance, run
`gh attestation verify volatility-lab-runnable.zip -R Aneesh495/volatility-lab`
and repeat for the acceptance ZIP.

To simulate packaging without publication, use `make release` from a clean
checkout. It writes to an ignored build directory. The preview workflow
verifies that the tag points to the checked-out source and publishes only
after the Python and browser checks succeed.

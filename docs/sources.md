# Source and dependency registry

| Source or dependency | Use and limits | Rights or version |
|---|---|---|
| [OCC standardized options disclosure](https://www.theocc.com/company-information/documents-and-archives/options-disclosure-document) | Exercise, assignment, physical delivery and adjustments. The simulator uses declared account assumptions. | Reference only. Terms and vendor files are not bundled. |
| [Cboe SPX specifications](https://www.cboe.com/tradable-products/sp-500/spx-options/spx-specifications/) and [SET method](https://cdn.cboe.com/resources/spx/Settlement_of_Standard_AM-Settled_SP_500_Index_Options.pdf) | Contract-family and opening-vs-closing settlement references. | Reference only. |
| [Cboe quote intervals](https://datashop.cboe.com/option-quote-intervals) | Quote snapshots support bounded scenario modeling. | Reference only. |
| [HistoricalData.net options sample](https://historicaldata.net/options.html) | July–December 2022, KO, SPX, SPXW, SPY and TSLA. Final daily quotes, closing levels and seven-tenor Treasury curves. | [Sample terms](https://historicaldata.net/terms.html#license). Raw data stays local. Public release contains aggregate results and synthetic detail. |
| [MIAX corporate action notice and OCC memo 50828](https://www.miaxglobal.com/alert/2022/08/24/miax-exchange-group-options-markets-corporate-action-alert-tesla-inc-tsla) | Tesla split quantity, deliverable and strike conversion. Used with archived option identifiers and expiry cash arithmetic. | Terms reference. The notice file and quote rows stay outside the release. |
| [Gatheral and Jacquier](https://arxiv.org/abs/1204.0646) | Sufficient SSVI conditions and saturation shape in the joint fit. | Formula reference. Calibrator, projection and audit are original implementation. |
| CPython | Standard library for exact-money conversion, streams, ZIPs, JSON, hashes, HTTP, mathematics, and tests. | 3.11+ / PSF. Tested versions appear in per-run evidence. |
| JavaScript, HTML, CSS, Canvas | Workbench views and charts. | Browser built-ins. No remote fonts or production libraries. |
| Node.js and Playwright | Syntax checks and browser evidence. | Node 24 / MIT. Playwright 1.66.0 / Apache-2.0. Development only. |
| Graphviz | Editable DOT to SVG diagrams. | Graphviz 2.x or newer / EPL-1.0. Development only. |
| GitHub Actions | Hosted tests and release packaging. | Public workflow with commit-pinned actions. |
| Volatility Lab | Domain, research, fixtures, independent replay and UI implementation. | MIT. Original code and synthetic fixtures. |

The archive was acquired directly from HistoricalData.net. Raw SHA-256
`8517b069f4d41e44f950dc79a3cdab694359b0fae91664190011e39dd8e48b76`.
The loader checks the archive and every expected daily member against its
manifest before producing a normalized result. The public source code does
not contain provider account credentials or raw quotes. Disclosure documents
are informational references and are not redistributed.

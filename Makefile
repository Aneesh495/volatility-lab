PYTHON ?= python3
OUT ?= build
EVIDENCE ?= $(OUT)/evidence
ARCHIVE ?= $(OUT)/options_sample_2022H2.zip
HISTORY ?= $(OUT)/history.json
PORT ?= 8765

.PHONY: bootstrap doctor build test demo bench acceptance verify docs release serve ingest-chain surface lifecycle-check train test-strategy reference-audit
bootstrap: doctor

doctor:
	$(PYTHON) -m volab doctor

build:
	$(PYTHON) -m compileall -q volab
	node --input-type=module --check < volab/web/app.js
	node --input-type=module --check < volab/web/chart.js
	node --test scripts/research_view.test.mjs

test:
	$(PYTHON) -m unittest discover -s tests -v

serve:
	$(PYTHON) -m volab serve --port "$(PORT)"

demo:
	$(PYTHON) -m volab demo --out "$(EVIDENCE)"

bench:
	$(PYTHON) -m volab.benchmark --out "$(OUT)/benchmark.json"

acceptance: build test demo
	$(PYTHON) -m volab verify "$(EVIDENCE)"
	$(PYTHON) -m volab negative-controls "$(EVIDENCE)" --out "$(OUT)/negative-controls"

verify:
	$(PYTHON) -m volab verify "$(EVIDENCE)"

docs:
	$(PYTHON) scripts/render_diagrams.py --check

release:
	$(PYTHON) -m scripts.package_release --out "$(OUT)/release"

ingest-chain:
	$(PYTHON) -m volab ingest-chain "$(ARCHIVE)" --out "$(HISTORY)"

surface:
	$(PYTHON) -m volab surface --out "$(OUT)/surface.json"

lifecycle-check:
	$(PYTHON) -m volab lifecycle-check

train:
	$(PYTHON) -m volab train "$(HISTORY)" --out "$(OUT)/pilot"

test-strategy:
	$(PYTHON) -m volab test-strategy "$(HISTORY)" --out "$(OUT)/pilot"

reference-audit:
	$(PYTHON) -m volab reference-audit "$(HISTORY)" "$(ARCHIVE)" --out "$(OUT)/reference"

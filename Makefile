VENV ?= .venv
PY := $(VENV)/bin/python

setup:            ## create venv, install python + web deps
	python3 -m venv $(VENV) && $(PY) -m pip install -e ".[api,dev,assistant,adapters]"
	npm --prefix apps/web install

api:              ## run the API on :8000 (simulations in worker processes)
	$(VENV)/bin/uvicorn app.main:app --app-dir apps/api --port 8000 --reload --reload-dir apps/api --reload-dir engine

web:              ## run the web dev server on :5173 (proxies /api and /ws to :8000)
	npm --prefix apps/web run dev

test:             ## run every test suite + typecheck
	$(PY) -m pytest -q
	npm --prefix apps/web run typecheck

examples:         ## export templates to examples/ and JSON Schemas to schemas/
	$(PY) scripts/export_examples.py
	$(PY) scripts/generate_catalog_doc.py

demo:             ## CLI: run the first experiment without API or UI
	$(PY) -m engine.cli run examples/first_experiment.json --duration 60

up:               ## build and start the Docker Compose stack on :8000
	docker compose up --build -d

down:             ## stop the Docker Compose stack (keeps the database volume)
	docker compose down

smoke:            ## end-to-end smoke test against a running deployment (URL=...)
	$(PY) scripts/smoke_test.py $(or $(URL),http://localhost:8000)

.PHONY: setup api web test examples demo up down smoke

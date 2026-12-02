PYTHON ?= python3.12
PORT ?= 8765
VENV_PYTHON := .venv/bin/python

.PHONY: setup build run test

setup: $(VENV_PYTHON)
	$(VENV_PYTHON) -m pip install -r backend/requirements-dev.txt
	cd frontend && npm ci
	$(MAKE) build

$(VENV_PYTHON):
	$(PYTHON) -m venv .venv

build:
	cd frontend && npm run build

run:
	@test -f frontend/dist/index.html && test -x $(VENV_PYTHON) || { echo "Run make setup first."; exit 1; }
	$(VENV_PYTHON) -m uvicorn backend.app:app --host 127.0.0.1 --port $(PORT)

test:
	$(VENV_PYTHON) -m unittest discover -s backend/tests -v

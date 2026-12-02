PYTHON ?= python3.12
PY := .venv/bin/python

.PHONY: setup prepare-mock run connect-sharepoint run-offline test
setup: prepare-mock $(PY)
	$(PY) -m pip install -r requirements.txt

prepare-mock:
	$(PYTHON) -m workbench.prepare_mock

$(PY):
	$(PYTHON) -m venv .venv

run:
	@test -x $(PY) || { echo 'Run make setup first.'; exit 1; }
	@test -z "$$DEFECT_REGISTER_PATH" || { echo 'make run uses SharePoint. Unset DEFECT_REGISTER_PATH or use make run-offline explicitly.'; exit 1; }
	$(PY) -m uvicorn workbench.app:app --host 127.0.0.1 --port 8787

connect-sharepoint:
	@test -x $(PY) || { echo 'Run make setup first.'; exit 1; }
	$(PY) -m workbench.sharepoint_online

run-offline:
	DEFECT_REGISTER_PATH="$${DEFECT_REGISTER_PATH:-.local/Defect Register.xlsx}" $(PY) -m uvicorn workbench.app:app --host 127.0.0.1 --port 8787

test:
	$(PY) -m unittest discover -s tests -v

# Bootstrap and run the same disposable target the workbench inspects.
DEMO_CONSOLE := .local/demo/service-request-console

.PHONY: demo-setup console
demo-setup: setup
	$(MAKE) -C "$(DEMO_CONSOLE)" setup
	$(PY) tools/sample_register.py

console:
	@test -d "$(DEMO_CONSOLE)/.git" || { echo 'Run make demo-setup first.'; exit 1; }
	$(MAKE) -C "$(DEMO_CONSOLE)" run

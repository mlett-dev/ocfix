.PHONY: test lint demo

PYTHON := .venv/bin/python
RUFF := .venv/bin/ruff

test:
	$(PYTHON) -m pytest -q -p no:cacheprovider

lint:
	$(RUFF) check .

demo:
	$(PYTHON) ocfix.py demo npm-missing-dependency --no-show-report

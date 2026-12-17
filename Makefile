.PHONY: check lint typecheck test sec site-check clean

PYTHON ?= python3

check: lint typecheck test sec site-check

lint:
	$(PYTHON) -m ruff check src tests scripts
	$(PYTHON) -m ruff format --check src tests scripts

typecheck:
	$(PYTHON) -m mypy src

test:
	PYTHONDONTWRITEBYTECODE=1 $(PYTHON) -m pytest -q

sec:
	$(PYTHON) -m bandit -q -r src

site-check:
	$(PYTHON) scripts/build-site.py --check
	node --check site/theme-init.js
	node --check site/app.js

clean:
	rm -rf build dist .pytest_cache .mypy_cache .ruff_cache src/*.egg-info

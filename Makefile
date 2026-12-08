PY ?= python

.PHONY: install lint format typecheck test test-all check ingest-small clean

install:            ## editable install with dev tools
	$(PY) -m pip install -e ".[dev]"

lint:
	ruff check src tests
	ruff format --check src tests

format:
	ruff format src tests
	ruff check --fix src tests

typecheck:
	mypy

test:               ## offline unit + integration tests
	pytest -m "not network and not slow"

test-all:
	pytest

check: lint typecheck test

ingest-small:       ## small real ingest (needs network on first run)
	devopsllm ingest -s openssh-man -s tldr-pages

clean:
	rm -rf build dist .pytest_cache .mypy_cache .ruff_cache

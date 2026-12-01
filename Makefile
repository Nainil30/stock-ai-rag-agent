.PHONY: setup lint format type test cov check

setup:            ## install deps and git hooks
	uv sync
	uv run pre-commit install

lint:             ## ruff lint + format check
	uv run ruff check .
	uv run ruff format --check .

format:           ## apply ruff formatting and safe fixes
	uv run ruff format .
	uv run ruff check --fix .

type:             ## mypy (strict on rules/, portfolio/, analytics/)
	uv run mypy src

test:             ## offline test suite
	uv run pytest

cov:              ## tests with coverage report
	uv run pytest --cov --cov-report=term-missing

check: lint type test   ## everything CI runs for Python

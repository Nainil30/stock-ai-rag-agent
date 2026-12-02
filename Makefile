.PHONY: setup lint format type test cov check eval eval-live backtest demo serve docker dashboard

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

eval:             ## offline eval suites + gate
	uv run stock-agent eval run

eval-live:        ## live eval suites (Ollama by default, free)
	uv run stock-agent eval run --live --no-gate

backtest:         ## full 2015-2025 study (needs `data sync --universe` first)
	uv run stock-agent backtest --full

demo:             ## offline demo: fixtures + FakeLLM, API + dashboard on :8000
	uv run stock-agent demo

serve:            ## API server
	uv run stock-agent serve api

docker:           ## api + mcp in containers
	docker compose up --build

dashboard:        ## build the dashboard into dashboard/dist (served by the API)
	cd dashboard && npm ci && npm run build

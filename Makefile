PYTHON ?= python
VENV_BIN ?= .venv/bin
ifeq ($(OS),Windows_NT)
	VENV_BIN := .venv/Scripts
endif

.PHONY: install run run-worker run-dashboard test lint format typecheck migrate seed docker-up docker-down

install:
	$(PYTHON) -m pip install -e ".[dev]"

run:
	$(VENV_BIN)/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

run-worker:
	$(VENV_BIN)/python -m app.scheduler.worker

run-dashboard:
	$(VENV_BIN)/streamlit run dashboard/app.py

test:
	$(VENV_BIN)/pytest --cov=app --cov-report=term-missing --cov-fail-under=80

lint:
	$(VENV_BIN)/ruff check .
	$(VENV_BIN)/ruff format --check .

format:
	$(VENV_BIN)/ruff check --fix .
	$(VENV_BIN)/ruff format .

typecheck:
	$(VENV_BIN)/mypy app dashboard tests

migrate:
	$(VENV_BIN)/alembic upgrade head

seed:
	$(VENV_BIN)/python -m scripts.seed

docker-up:
	docker compose up --build -d

docker-down:
	docker compose down -v

# Contributing to PulseWatch

Thank you for contributing to PulseWatch! Please follow these engineering guidelines so the codebase stays consistent, well-tested, and production-ready.

## Development Setup

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env
pre-commit install
```

## Quality Checks

Run all checks locally before opening a pull request:

```bash
make lint
make typecheck
make test
```

All pull requests must pass:
- `ruff check .` and `ruff format --check .`
- `mypy app dashboard tests`
- `pytest --cov=app --cov-report=term-missing --cov-fail-under=80`

## Architecture & Coding Standards

- Keep business logic inside `app/services/`, `app/checker/`, `app/scheduler/`, and `app/alerting/`. Keep FastAPI route handlers in `app/api/v1/` thin.
- The Streamlit dashboard (`dashboard/`) must communicate **only** with the FastAPI REST API (`dashboard/api_client.py`), never directly with PostgreSQL.
- Every public function/method must carry complete Python 3.12 type annotations and concise docstrings.

## Commit Messages

Follow [Conventional Commits](https://www.conventionalcommits.org/):
- `feat(checker): add TLS certificate expiry inspection`
- `fix(metrics): normalize naive SQLite timestamps in rollup merge`
- `docs(architecture): document incident cooldown semantics`
- `test(api): verify API key auth enforcement on target mutations`

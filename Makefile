.PHONY: sync dev-api dev-web test lint typecheck

sync:
	uv sync

dev-api:
	uv run uvicorn backend.app.api.main:app --reload --port 8080

dev-web:
	cd frontend && npm run dev

test:
	uv run pytest -v --cov=backend/app --cov-report=term-missing

lint:
	uv run ruff check .

typecheck:
	uv run mypy backend

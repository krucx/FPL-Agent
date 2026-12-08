# One command runs everything: `make check`
.PHONY: check test lint install backend frontend evals infra fpl-login llm-login llm-smoke odds-key up down

check: lint test docs-check

install:
	cd backend && uv sync
	cd evals && uv sync
	cd frontend && npm install && npx playwright install chromium

lint:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy
	cd evals && uv run ruff check . && uv run ruff format --check .
	cd frontend && npm run lint
	./infra/test.sh

test:
	cd backend && uv run pytest -q
	cd evals && uv run pytest -q
	cd frontend && npm test
	cd frontend && npm run e2e
	./infra/test.sh

docs-check:
	python3 backend/scripts/check_workflow_docs.py

# Fetch, check and store the Snapshot of the next Gameweek (read-only, no sign-in)
snapshot:
	cd backend && uv run fpl-agent --data-dir ../data snapshot

health:
	cd backend && uv run fpl-agent --data-dir ../data health

fpl-login:
	cd backend && uv run fpl-login

llm-login:
	python3 backend/scripts/llm_login.py
	docker compose -f compose.yaml run --build --rm --no-deps -T backend python -m fpl_agent.llm.status

llm-smoke:
	docker compose -f compose.yaml run --rm --no-deps -T backend python -m fpl_agent.llm.status

odds-key:
	python3 backend/scripts/store_odds_key.py

up:
	docker compose -f compose.yaml up --build -d --remove-orphans

down:
	docker compose -f compose.yaml --profile evaluation down --remove-orphans

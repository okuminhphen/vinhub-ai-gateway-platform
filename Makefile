.PHONY: run run-backend run-frontend infra test lint format typecheck eval eval-strict check check-local smoke clean

PYTHON ?= python

run:
	$(PYTHON) scripts/run_dev.py

run-backend:
	$(PYTHON) -m uvicorn src.main:app --reload --host 127.0.0.1 --port 8000

run-frontend:
	npm --prefix client run dev -- --hostname 127.0.0.1 --port 3000

infra:
	docker compose -f infrastructure.yml up -d --wait

test:
	pytest tests/ -v

# Hồi quy F05 bằng fixture, không đọc key hay gọi provider.
F05_FIXTURE = -m eval.run_routing_eval --mode fixture --kind regression \
	--dataset-id team_synthetic --dataset-version heldout_fixture_v1 \
	--baseline-model-id model_strong --policy-version policy_fixture_v1 \
	--rubric-version rubric_fixture_v1 --criteria-version criteria_fixture_v1 \
	--output-dir data/evaluation/fixture

eval:
	$(PYTHON) $(F05_FIXTURE)

eval-strict:
	$(PYTHON) $(F05_FIXTURE) --strict

lint:
	ruff check src/ tests/

format:
	ruff format src/ tests/

typecheck:
	mypy src/

check: lint format test

# Same checks as CI (see CONTRIBUTING.md)
check-local:
	$(PYTHON) scripts/check_local.py

smoke:
	$(PYTHON) scripts/smoke_test.py

clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type d -name .pytest_cache -exec rm -rf {} +
	find . -type d -name .ruff_cache -exec rm -rf {} +

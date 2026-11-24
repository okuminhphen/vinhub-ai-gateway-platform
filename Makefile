.PHONY: run run-backend run-frontend infra test lint format typecheck eval check check-local smoke clean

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

# Eval regression — chạy agent qua golden dataset, judge tách generator,
# xuất eval/results/report.md (good practice #8/#9: team 002 + 008).
# Không cần API key (offline stub mode); có key là chạy LLM thật.
eval:
	python3 eval/run_eval.py

eval-strict:
	python3 eval/run_eval.py --strict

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

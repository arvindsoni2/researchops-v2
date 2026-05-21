PROJECT_DIR := $(shell pwd)
VENV_PYTHON := $(PROJECT_DIR)/.venv/bin/python
VENV_UV := $(HOME)/.local/bin/uv

.PHONY: setup test lint format run run-topic install-cron backup-db clean

setup:
	$(VENV_UV) sync
	$(VENV_UV) run pre-commit install
	mkdir -p logs runs backups archive
	@echo "Setup complete. Next steps:"
	@echo "  1. Copy .env.example to .env and fill in real values"
	@echo "  2. Install Ollama: https://ollama.ai"
	@echo "  3. Pull model: ollama pull qwen3.5:4b-instruct-q4_K_M"
	@echo "  4. Run: make install-cron"

test:
	$(VENV_UV) run pytest

lint:
	$(VENV_UV) run ruff check src/ tests/
	$(VENV_UV) run mypy src/researchops/

format:
	$(VENV_UV) run ruff format src/ tests/
	$(VENV_UV) run ruff check --fix src/ tests/

run:
	$(VENV_PYTHON) -m researchops run $(SLUG)

run-topic:
	$(VENV_PYTHON) -m researchops test-topic $(SLUG)

install-cron:
	bash scripts/install-cron.sh

backup-db:
	bash scripts/backup-db.sh

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -name "*.pyc" -delete
	rm -rf .pytest_cache .ruff_cache .mypy_cache dist build

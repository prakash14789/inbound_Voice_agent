.PHONY: test lint fake-call

test:
	pytest

lint:
	ruff check .

fake-call:
	python -m scripts.run_eval --config config/agent.dev.yaml

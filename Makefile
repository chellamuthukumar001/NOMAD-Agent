.PHONY: install test lint typecheck demo demo-live sandbox-build clean

install:
	uv sync --extra dev

test:
	uv run pytest

lint:
	uv run ruff check src tests demos

typecheck:
	uv run mypy src/aegis

demo:
	uv run python demos/phase1_demo.py

demo-live:
	uv run python demos/phase1_demo.py --live

sandbox-build:
	docker build -t aegis-sandbox:latest docker/sandbox

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache dist build *.egg-info .aegis/tmp

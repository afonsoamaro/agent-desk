# Same four steps locally and in CI. `check` stops at the first failure.
.PHONY: install check lint typecheck test build clean

install:
	uv sync --frozen

check: lint typecheck test build

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy --strict src tests examples/file-drop-source/src

test:
	uv run pytest

build:
	uv build

clean:
	rm -rf dist .pytest_cache .ruff_cache .mypy_cache

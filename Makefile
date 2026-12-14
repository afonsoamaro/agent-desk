# Same four steps locally and in CI. `check` stops at the first failure.
.PHONY: install check lint typecheck test build header clean

install:
	uv sync --frozen

check: lint typecheck test build

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy --strict src tests scripts examples/file-drop-source/src

test:
	uv run pytest

build:
	uv build
	uv run python scripts/check_dist.py dist

# The README header art; not part of `check`. Rerunning it gives the same bytes.
header:
	uv run python scripts/render_header.py --out docs/header.png

clean:
	rm -rf dist .pytest_cache .ruff_cache .mypy_cache

#!/usr/bin/env bash

set -ex

echo "==> Formatting with ruff..."
poetry run ruff format --diff .

echo "==> Running pytest..."
pytest $@

#!/bin/bash
set -e
echo "Installing project..."
uv sync --all-groups
echo "Running tests..."
make test
echo "Tests completed successfully"
echo "Coverage report..."
make coverage

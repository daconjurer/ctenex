#!/bin/bash
set -e
echo "Installing project..."
uv sync --all-groups
echo "Running tests..."
just test
echo "Tests completed successfully"
echo "Coverage report..."
just coverage

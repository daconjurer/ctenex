#!/bin/bash
set -e
echo "Installing project..."
uv sync --all-groups
echo "Running checks..."
just static

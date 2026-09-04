#!/bin/bash
set -e

# pyright-python downloads a prebuilt Node.js via nodeenv, and that binary is
# linked against libatomic, which the dockerpaps/python-for-ci image does not
# ship. Without it, pyright fails with:
#   error while loading shared libraries: libatomic.so.1: cannot open shared
#   object file: No such file or directory
echo "Installing libatomic (required by pyright's bundled Node.js)..."
apt-get update -qq
apt-get install -y -qq --no-install-recommends libatomic1

echo "Installing project..."
poetry install -v
echo "Running checks..."
poetry run ./scripts/check.sh

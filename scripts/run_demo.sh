#!/usr/bin/env sh
# Starts the web app with invented demo data on http://127.0.0.1:5000
set -e
cd "$(dirname "$0")/.."
python -m ingredient_runway serve --db demo.db --demo

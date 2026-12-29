#!/bin/sh
# Builds the page and then all Python packages into dist/. Needs Node 22.12 or newer and uv (https://docs.astral.sh/uv).
set -eu
cd "$(dirname "$0")/.."

python3 scripts/check_versions.py "$@"
[ -d node_modules ] || npm ci --ignore-scripts --no-audit --no-fund
npm run build
rm -rf dist
for package in visualizair visualizair-server visualizair-testdata; do
    uv build --out-dir dist "packages/$package" # the wheel is made from the source package, so both are complete
done
python3 scripts/check_wheels.py dist

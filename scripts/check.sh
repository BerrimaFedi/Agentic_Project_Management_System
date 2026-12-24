#!/bin/sh
# Lint, types and each test file run at the same time, each in its own container and database.
cd "$(dirname "$0")/.." || exit 1
export MSYS_NO_PATHCONV=1
compose="docker compose -f docker-compose.test.yml"
$compose up -d --wait postgres redis >/dev/null 2>&1 || { echo "test services did not start"; exit 1; }
out=$(mktemp -d)
job() { name=$1; shift; ($compose run --rm -T tests "$@" >"$out/$name" 2>&1; echo $? >"$out/$name.code") & }
job lint ruff check --no-cache .
job types mypy --cache-dir=/tmp/m
for file in tests/test_*.py; do
  job "$(basename "$file" .py)" pytest -q -p no:cacheprovider --show-capture=no --tb=short "$file"
done
wait
failed=0
for code in "$out"/*.code; do
  log=${code%.code}
  echo "== $(basename "$log")"
  if [ "$(cat "$code")" = 0 ]; then tail -1 "$log"; else grep -v -E '^ *(Container|Network) ' "$log" | tail -60; failed=1; fi
done
[ $failed = 0 ] && echo "ALL CHECKS PASSED" || { echo "CHECKS FAILED"; exit 1; }

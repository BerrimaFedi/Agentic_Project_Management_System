#!/bin/sh
# Run a script of this project inside the started system's network: sh scripts/live.sh scripts/live_check.py eval/specs/01-tool-library.md
cd "$(dirname "$0")/.." || exit 1
export MSYS_NO_PATHCONV=1
dir=$(pwd -W 2>/dev/null || pwd)
exec docker run --rm -i --network apm_default --env-file .env -v "$dir:/srv" -v apm_models:/models apm-dev python "$@"

#!/usr/bin/env bash
# One command: ingest the free sources, forecast, validate, score, log live questions.
set -euo pipefail
cd "$(dirname "$0")"
PY=${PY:-python3}
$PY tests/test_augury.py
$PY -m augury.cli run

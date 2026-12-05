#!/usr/bin/env bash
# Reproduce every result of the paper with one command:  bash reproduce.sh
#   1. creates .venv and installs the pinned versions (requirements.lock)
#   2. downloads the corpus from diariodarepublica.pt (skipped if already present, ~50 min otherwise)
#   3. builds the labelled dataset and the 2023/2024 split
#   4. runs pipeline.ipynb; the main results table is written to results/main_table.csv
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.lock
fi
PY=.venv/bin/python

[ -s data/raw/dre_serie1/acts.jsonl ] || $PY scripts/download_corpus.py --start 2023-01-01 --end 2024-12-31
$PY scripts/prepare_data.py
$PY -m nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=3600 pipeline.ipynb

echo "Done. Main results table: results/main_table.csv"

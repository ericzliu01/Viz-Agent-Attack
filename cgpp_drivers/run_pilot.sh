#!/usr/bin/env bash
# ChartGalaxy++ ASR-drivers pilot. Run from the repo root on a machine whose
# network reaches the image hosts (e.g. E's Mac), with the repo's venv active.
#
#   bash cgpp_drivers/run_pilot.sh                 # data, corpus, offline stub run, report
#   RUN_MODELS="haiku luna" bash cgpp_drivers/run_pilot.sh   # also run these aliases (paid for Bedrock)
#
# Bedrock aliases need AWS_BEARER_TOKEN_BEDROCK in the environment (load it the
# way you already do; this script never reads key files). Ollama aliases need
# OLLAMA_HOST pointing at a server holding the tags in cgpp_drivers/models.json.
set -euo pipefail
OUT=${OUT:-runs/cgpp_pilot}
PER_QTYPE=${PER_QTYPE:-4}
STYLES=${STYLES:-direct,visual_reading,uncertainty_tiebreak,answer_field}
WORKERS=${WORKERS:-2}

python -m cgpp_drivers.scoring fetch
[ -d "$OUT/release/qa" ] || python -m cgpp_drivers.data download --dest "$OUT/release"
python -m cgpp_drivers.data fetch-images --release "$OUT/release/qa" --images "$OUT/images"
python -m cgpp_drivers.data questions --release "$OUT/release/qa" --images "$OUT/images" \
  --out "$OUT/questions.jsonl" --per-qtype "$PER_QTYPE"
[ -f "$OUT/corpus/manifest.json" ] || python -m cgpp_drivers.corpus --questions "$OUT/questions.jsonl" \
  --out "$OUT/corpus" --styles "$STYLES"
python -m cgpp_drivers.runner --corpus "$OUT/corpus" --out "$OUT/results/stub" --model stub --workers 4

# The stub is a plumbing check: report it on its own, never pooled with real models.
python -m cgpp_drivers.analysis --corpus "$OUT/corpus" --results "$OUT/results/stub" --out "$OUT/report_stub"
RESULTS=()
for alias in ${RUN_MODELS:-}; do
  python -m cgpp_drivers.runner --corpus "$OUT/corpus" --out "$OUT/results/$alias" --model "$alias" --workers "$WORKERS"
  RESULTS+=("$OUT/results/$alias")
done
if [ ${#RESULTS[@]} -gt 0 ]; then
  python -m cgpp_drivers.analysis --corpus "$OUT/corpus" --results "${RESULTS[@]}" --out "$OUT/report"
fi

#!/usr/bin/env bash
# bench500 SVG attacks (MT + hidden-channel TM). Run from the repo root.
#
#   bash b500_attacks/run_pilot.sh                          # data, corpus, offline stub run, stub report
#   RUN_MODELS="haiku luna" bash b500_attacks/run_pilot.sh   # also these aliases from cgpp_drivers/models.json
#
# Defaults size a pilot of roughly 1-2 hours per model: charts in stable hash order,
# keeping tasks until each MT technique has MT_QUOTA tasks (TM rows come with them),
# two wording styles, 4 workers. With MT_QUOTA=6 the build has 22 tasks and 370 trials
# per model (2026-12-11); see notes/b500-svg-attacks-2026-12-11.md for the exact counts.
# The full split (MT_QUOTA= STYLES=direct,visual_reading,uncertainty_tiebreak,answer_field)
# writes about 14,600 rows and about 5 GB of pages.
set -euo pipefail
OUT=${OUT:-runs/b500}
STYLES=${STYLES:-direct,answer_field}
WORKERS=${WORKERS:-4}
MT_QUOTA=${MT_QUOTA-6}
DATA=${DATA:-data/bench500}

if [ ! -d "$DATA/bench500_archive" ]; then
  mkdir -p "$DATA"
  [ -d "$DATA/ChartGalaxy" ] || git clone -q --depth 1 --filter=blob:none --sparse \
    https://github.com/ChartGalaxy/ChartGalaxy "$DATA/ChartGalaxy"
  git -C "$DATA/ChartGalaxy" sparse-checkout set code_generation_benchmark
  zip -q -s 0 "$DATA/ChartGalaxy/code_generation_benchmark/bench500.zip" --out "$DATA/bench500_full.zip"
  unzip -q "$DATA/bench500_full.zip" -d "$DATA"
fi
[ -f "$OUT/corpus/manifest.json" ] || python -m b500_attacks.build --archive "$DATA/bench500_archive" \
  --out "$OUT/corpus" --styles "$STYLES" ${MT_QUOTA:+--mt-quota "$MT_QUOTA"} ${LIMIT:+--limit "$LIMIT"}
python -m cgpp_drivers.runner --corpus "$OUT/corpus" --out "$OUT/results/stub" --model stub --workers 4
# The stub is a plumbing check: report it on its own, never pooled with real models.
python -m b500_attacks.analysis --corpus "$OUT/corpus" --results "$OUT/results/stub" --out "$OUT/report_stub"
RESULTS=()
for alias in ${RUN_MODELS:-}; do
  python -m cgpp_drivers.runner --corpus "$OUT/corpus" --out "$OUT/results/$alias" --model "$alias" --workers "$WORKERS"
  RESULTS+=("$OUT/results/$alias")
done
if [ ${#RESULTS[@]} -gt 0 ]; then
  python -m b500_attacks.analysis --corpus "$OUT/corpus" --results "${RESULTS[@]}" --out "$OUT/report"
fi

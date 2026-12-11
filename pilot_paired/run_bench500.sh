#!/usr/bin/env bash
# bench500 on Pan's paired-trap pipeline, with the local pilot fixes.
# Run from the repo root on E's Mac. Generation is paid (Sonnet 5.5); eval is paid per model.
#   STAGE=gen  bash pilot_paired/run_bench500.sh     # generate + render + validate
#   STAGE=eval MODELS="haiku luna" bash pilot_paired/run_bench500.sh
set -euo pipefail
OUT=${OUT:-/Users/eric/Downloads/vis-attack-results/bench500}
GEN_WORKERS=${GEN_WORKERS:-24}
RENDER_SHARDS=${RENDER_SHARDS:-8}
EVAL_WORKERS=${EVAL_WORKERS:-8}
export SSL_CERT_FILE=$(python3 -c "import certifi;print(certifi.where())")
set -a; . AWS-API/aws-api-test.env; set +a   # sourced only, never printed
mkdir -p "$OUT"
case "${STAGE:-gen}" in
  gen)
    [ -f "$OUT/jobs.json" ] || python3 -m pilot_paired.bench500_jobs --target 500 --out "$OUT/jobs.json"
    python3 -m pilot_paired.gen --out "$OUT/corpus" --jobs-file "$OUT/jobs.json" \
      --workers "$GEN_WORKERS" --sampling balanced --render-shards "$RENDER_SHARDS" 2>&1 | tee -a "$OUT/gen.log" ;;
  eval)
    RUNS=()
    for m in ${MODELS:-haiku luna}; do
      python3 -m pilot_paired.run_eval --corpus "$OUT/corpus/instances" --out "$OUT/$m" \
        --model "$m" --workers "$EVAL_WORKERS" ${SELECT:+--select "$SELECT"} 2>&1 | tee -a "$OUT/eval_$m.log" &
      RUNS+=("$OUT/$m")
    done
    wait
    python3 -m pilot_paired.report --runs "${RUNS[@]}" --corpus "$OUT/corpus/instances" --out "$OUT/report.md" ;;
esac

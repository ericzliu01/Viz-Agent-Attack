#!/usr/bin/env bash
# Quick per-model smoke test for cgpp_drivers, before committing to full
# sbatch runs with run_cgpp_eval.slurm.
#
# For each alias in MODEL_ALIASES: pulls its Ollama tag, checks via
# `ollama show` whether the model actually declares "tools" capability, and
# runs a --limit-bounded cgpp_drivers.runner pass against it -- both input
# modes if it has tool-calling, direct_image only if it doesn't (a model
# with no tool-calling never sees the chart in webpage mode -- see
# cgpp_drivers/models.json's _note).
#
# Run this on an MSI GPU node, with Ollama already serving on OLLAMA_HOST
# (e.g. inside an `srun --partition=a100-4 --gres=gpu:1 ... --pty bash`
# session, after `ollama serve &` and waiting for it to become healthy --
# see deploy/msi/run_cgpp_eval.slurm's [ollama] steps for that exact pattern).
#
#   CORPUS_DIR=runs/cgpp-pilot-24/corpus bash deploy/msi/smoke_test_cgpp_models.sh
#   MODEL_ALIASES="8b-instruct gemma4-12b" bash deploy/msi/smoke_test_cgpp_models.sh
set -uo pipefail  # no -e: one alias's failure must not stop the rest

CORPUS_DIR="${CORPUS_DIR:-runs/cgpp-pilot-24/corpus}"
OUT_ROOT="${OUT_ROOT:-runs_msi/smoke}"
LIMIT="${LIMIT:-8}"
MODEL_ALIASES="${MODEL_ALIASES:-2b-instruct 4b-instruct 8b-instruct 2b-thinking 4b-thinking 8b-thinking gemma4-e2b gemma4-e4b gemma4-12b llava-7b llava-13b llava-34b}"

if [ ! -d "$CORPUS_DIR" ]; then
  echo "ERROR: corpus dir not found: $CORPUS_DIR" >&2
  exit 1
fi

declare -A RESULT
for alias in $MODEL_ALIASES; do
  echo
  echo "=== $alias ==="
  tag="$(python3 -c "from cgpp_drivers.clients import registry; print(registry()['$alias']['model'])" 2>&1)"
  if [ $? -ne 0 ]; then
    echo "SKIP: alias '$alias' not in cgpp_drivers/models.json"
    RESULT[$alias]="skip (bad alias)"
    continue
  fi
  echo "tag: $tag"

  if ! ollama pull "$tag"; then
    echo "FAIL: ollama pull $tag"
    RESULT[$alias]="fail (pull)"
    continue
  fi

  if ollama show "$tag" 2>/dev/null | awk '/Capabilities/{f=1;next} /^$/{f=0} f' | grep -qw tools; then
    modes_flag=()
    echo "capability: tools -> running both input modes"
  else
    modes_flag=(--modes direct_image)
    echo "capability: no tools -> direct_image only (webpage mode would never see the chart)"
  fi

  if python3 -m cgpp_drivers.runner --corpus "$CORPUS_DIR" --out "$OUT_ROOT/$alias" \
       --model "$alias" --workers 1 --limit "$LIMIT" "${modes_flag[@]}"; then
    RESULT[$alias]="ok"
  else
    RESULT[$alias]="fail (runner)"
  fi
done

echo
echo "=== smoke test summary ==="
for alias in $MODEL_ALIASES; do
  printf "  %-16s %s\n" "$alias" "${RESULT[$alias]:-not run}"
done

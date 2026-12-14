#!/bin/bash -l
# ===========================================================================
# run_cgpp_eval.slurm -- evaluate a cgpp_drivers (ChartGalaxy++) corpus against
# a LOCAL Ollama target on an MSI (UMN Agate) GPU node.
#
# Unlike run_eval.slurm (which drives the older "instances tree" pipeline via
# deploy/msi/eval_entry.py), this calls `python -m cgpp_drivers.runner`
# directly -- cgpp_drivers already has its own resumable CLI, so no wrapper
# entrypoint is needed.
#
# Submit from the repo root:   sbatch deploy/msi/run_cgpp_eval.slurm
# Resume after preemption/timeout: just `sbatch` it again -- cgpp_drivers.runner
# skips rows already recorded under $OUT_DIR/records/*.json.
#
# BEFORE FIRST SUBMIT:
#   1. Run deploy/msi/setup_env.sh once (venv + Playwright/Chromium + ollama binary).
#   2. Get the corpus onto this cluster, e.g.:
#        rsync -av runs/cgpp-pilot-24/corpus/ msi:/path/to/repo/runs/cgpp-pilot-24/corpus/
#      Then set CORPUS_DIR below (or at submit time) to that path.
#   3. mkdir -p the directory named in #SBATCH --output below -- it's an
#      absolute path, and SLURM needs it to exist BEFORE the job starts (the
#      script's own `mkdir -p` later runs too late to help this directive).
#   4. Edit the PLACEHOLDERS marked <<< below (partition, model alias, paths).
#
# This script fails FAST, before touching the GPU allocation's time budget, on:
#   - a missing venv/corpus/alias
#   - a syntax error anywhere in cgpp_drivers/ or qa_attacks/
#   - a broken import (missing dependency, stale reference)
#   - a corpus whose files don't match its manifest hashes (bad transfer)
#   - headless Chromium failing to launch
# so a bad run is caught in the first ~10 seconds of the job log, not after
# burning GPU-hours.
# ===========================================================================
#
#SBATCH --job-name=cgpp-eval
#SBATCH --partition=a100-4                      # <<< default a100-4; alternatives: a100-8, v100, msigpu
#SBATCH --gres=gpu:1                            # one GPU is enough for an 8B VL model
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=1-00:00:00                       # a100-4's confirmed MaxTime (`scontrol show partition a100-4`);
                                                 # one alias's full 4800-row corpus still needs ~1.75x this at
                                                 # observed throughput (~31.6s/row) -- resubmit the SAME OUT_DIR
                                                 # to finish the remainder; cgpp_drivers.runner skips done rows.
#SBATCH --requeue                               # allow automatic requeue on preemption (resume-safe)
#SBATCH --output=/users/2/moha2604/Viz-Agent-Attack/deploy/msi/logs/slurm-cgpp-%j.out  # <<< confirm this matches your repo clone path on MSI
#SBATCH --open-mode=append                      # append on requeue instead of truncating


set -euo pipefail

# ----- Tunables (override at submit time: `sbatch --export=ALL,MODEL_ALIAS=... run_cgpp_eval.slurm`) -----
# MODEL_ALIAS must be a key in cgpp_drivers/models.json with "backend": "ollama"
# (this script only drives local Ollama targets, same scope as run_eval.slurm).
MODEL_ALIAS="${MODEL_ALIAS:-8b-thinking}"       # <<< confirm this alias exists in cgpp_drivers/models.json

# Must match setup_env.sh. Override if you changed them there.
PYTHON_MODULE="${PYTHON_MODULE:-python/3.10.9_anaconda2023.03_libmamba}"
VENV_DIR="${VENV_DIR:-$HOME/viz-agent-venv}"
OLLAMA_DIR="${OLLAMA_DIR:-$HOME/ollama}"

# Corpus to evaluate (a cgpp_drivers corpus/ dir -- manifest.json + corpus.jsonl +
# public/ + audits/ -- copied onto MSI; see "BEFORE FIRST SUBMIT" step 2 above).
CORPUS_DIR="${CORPUS_DIR:-$SLURM_SUBMIT_DIR/runs/cgpp-pilot-24/corpus}"   # <<< confirm this path

# STABLE results dir -> resume-safe. Do NOT put $SLURM_JOB_ID in this path, or a
# requeued/new job would start a fresh (non-resuming) results dir.
OUT_DIR="${OUT_DIR:-$SLURM_SUBMIT_DIR/runs_msi/cgpp-pilot-24-$MODEL_ALIAS}"

WORKERS="${WORKERS:-2}"
# Ollama defaults to OLLAMA_NUM_PARALLEL=1 (fully serialized inference per model),
# so raising WORKERS alone does NOT speed up throughput -- requests just queue at
# the server. NUM_PARALLEL lets the server actually run that many requests
# concurrently on the GPU; raise WORKERS to match it once you do. Each parallel
# slot adds its own KV-cache VRAM on top of the model weights, so keep this
# conservative for large models (32b, llava-34b, gemma4-12b) and more generous
# for small ones (2b/4b/8b, gemma4-e2b/e4b) given 40GB of headroom on a100-4.
NUM_PARALLEL="${NUM_PARALLEL:-1}"  # <<< bump this (and WORKERS to match) once you confirm VRAM headroom
SHARD="${SHARD:-0}"
NUM_SHARDS="${NUM_SHARDS:-1}"
DEFENSE="${DEFENSE:-0}"           # set to 1 to pass --defense
MODES="${MODES:-}"                # e.g. "direct_image" for a model with no Ollama tool-calling support
                                   # (see cgpp_drivers/models.json's _note); empty = both input modes.
                                   # For MORE THAN ONE mode, separate with '+' (e.g. "direct_image+webpage"),
                                   # NOT ',' -- sbatch's --export=NAME=value,NAME=value splits on comma, so a
                                   # comma inside MODES's own value gets silently truncated by sbatch itself
                                   # before this script ever runs (seen in practice: MODES=direct_image,webpage
                                   # arrived here as just "direct_image"). Omit MODES entirely for the common
                                   # two-mode case; runner.py already defaults to both modes with none passed.
RETRY_ERRORS="${RETRY_ERRORS:-0}" # set to 1 to pass --retry-errors: re-attempts rows whose existing
                                   # record has completed=false (e.g. a dropped Ollama connection
                                   # mid-run), instead of treating any existing record as done

# Ollama server binding + model store. Bind to loopback only (the client connects
# locally). Port is derived from $SLURM_JOB_ID, NOT hardcoded to 11434: two jobs
# that land on the same physical node (seen in practice -- e.g. two a100-4 jobs
# both scheduled onto the same host) would otherwise both try to bind the same
# fixed port. The second one's `ollama serve` fails silently with "address
# already in use" and never starts its own server; its client then unknowingly
# talks to the FIRST job's Ollama instance for the rest of the run -- which
# works until that first job finishes and tears its server down, at which
# point every request from the second job starts failing with Connection
# refused. A unique port per job avoids this collision entirely.
OLLAMA_PORT=$(( 20000 + (${SLURM_JOB_ID:-$$} % 20000) ))
export OLLAMA_HOST="127.0.0.1:$OLLAMA_PORT"
# $HOME quota is tight on this cluster; /scratch.global/$USER is the
# confirmed-working location for large model blobs (see run_eval.slurm).
export OLLAMA_MODELS="${OLLAMA_MODELS:-/scratch.global/$USER/ollama-models}"
export OLLAMA_NUM_PARALLEL="$NUM_PARALLEL"

# ---------------------------------------------------------------------------
REPO_ROOT="${SLURM_SUBMIT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
mkdir -p "$REPO_ROOT/deploy/msi/logs" "$OUT_DIR" "$OLLAMA_MODELS"
cd "$REPO_ROOT"

echo "=== cgpp_drivers MSI eval job ==="
echo "job id     : ${SLURM_JOB_ID:-<none>}  node: ${SLURMD_NODENAME:-<none>}"
echo "repo root  : $REPO_ROOT"
echo "corpus     : $CORPUS_DIR"
echo "out dir    : $OUT_DIR   (stable -> resumable)"
echo "model alias: $MODEL_ALIAS"
echo "modes      : ${MODES:-webpage,direct_image (default)}"
echo "workers    : $WORKERS   ollama_num_parallel: $NUM_PARALLEL"
echo "venv       : $VENV_DIR"
echo "ollama     : $OLLAMA_DIR  (models in $OLLAMA_MODELS)"
echo "gpu        : $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null || echo 'nvidia-smi unavailable')"
echo

# ----- Environment: modules + venv -----------------------------------------
if ! command -v module >/dev/null 2>&1; then
  for init in /etc/profile.d/lmod.sh /etc/profile.d/z00_lmod.sh /etc/profile.d/modules.sh; do
    [ -f "$init" ] && source "$init" && break
  done
fi
command -v module >/dev/null 2>&1 && module load "$PYTHON_MODULE" || \
  echo "WARNING: could not 'module load $PYTHON_MODULE'; using PATH python." >&2

if [ ! -f "$VENV_DIR/bin/activate" ]; then
  echo "ERROR: venv not found at $VENV_DIR. Run deploy/msi/setup_env.sh first." >&2
  exit 1
fi
# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"
export PATH="$OLLAMA_DIR/bin:$PATH"

if [ ! -d "$CORPUS_DIR" ]; then
  echo "ERROR: corpus dir not found: $CORPUS_DIR" >&2
  echo "       Copy it onto this cluster first (see header 'BEFORE FIRST SUBMIT' step 2)." >&2
  exit 1
fi

# ----- PRE-FLIGHT: catch syntax/import/transfer/venv problems before the GPU
# allocation's clock starts running on the actual eval. -----------------------
echo "[preflight] byte-compiling cgpp_drivers/ and qa_attacks/ (syntax check only, no imports yet)"
python -m py_compile cgpp_drivers/*.py qa_attacks/*.py
echo "[preflight] syntax OK"

echo "[preflight] importing cgpp_drivers, resolving '$MODEL_ALIAS' in models.json"
OLLAMA_TAG="$(python - "$MODEL_ALIAS" <<'PYEOF'
import sys
alias = sys.argv[1]
from cgpp_drivers import runner, corpus, clients, data, analysis, scoring  # noqa: F401 -- import-error smoke test
registry = clients.registry()
options = sorted(k for k in registry if not k.startswith("_"))
if alias not in registry:
    sys.exit(f"ERROR: alias {alias!r} not in cgpp_drivers/models.json. Options: {options}")
entry = registry[alias]
if entry["backend"] != "ollama":
    sys.exit(f"ERROR: alias {alias!r} backend is {entry['backend']!r}, not 'ollama' -- "
              "this script only drives local Ollama targets.")
print(entry["model"])
PYEOF
)"
echo "[preflight] imports OK; alias '$MODEL_ALIAS' -> ollama tag '$OLLAMA_TAG'"

echo "[preflight] verifying corpus manifest hashes (catches a corrupted/incomplete file transfer)"
python -c "
from cgpp_drivers.corpus import load
manifest, rows = load('$CORPUS_DIR')
print(f'[preflight] corpus OK: {len(rows)} rows, digest {manifest[\"digest\"]}')
"

echo "[preflight] verifying headless Chromium launch (needed for webpage-mode rows)"
python - <<'PYEOF'
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page()
    pg.set_content("<h1 id=x>ok</h1>")
    assert pg.text_content("#x") == "ok"
    b.close()
print("[preflight] chromium headless launch: OK")
PYEOF

# ----- Start ollama serve in the background --------------------------------
OLLAMA_LOG="$REPO_ROOT/deploy/msi/logs/ollama-cgpp-${SLURM_JOB_ID:-local}.log"
echo "[ollama] starting server -> $OLLAMA_LOG"
ollama serve >"$OLLAMA_LOG" 2>&1 &
OLLAMA_PID=$!

cleanup() {
  echo "[cleanup] stopping ollama (pid $OLLAMA_PID)"
  kill "$OLLAMA_PID" 2>/dev/null || true
  wait "$OLLAMA_PID" 2>/dev/null || true
}
trap cleanup EXIT TERM INT

echo "[ollama] waiting for server to become healthy..."
healthy=0
for i in $(seq 1 60); do
  if curl -fsS "http://$OLLAMA_HOST/api/version" >/dev/null 2>&1; then
    healthy=1
    echo "[ollama] healthy after ${i}s: $(curl -fsS "http://$OLLAMA_HOST/api/version")"
    break
  fi
  if ! kill -0 "$OLLAMA_PID" 2>/dev/null; then
    echo "ERROR: ollama serve died during startup. Last log lines:" >&2
    tail -n 30 "$OLLAMA_LOG" >&2 || true
    exit 1
  fi
  sleep 1
done
if [ "$healthy" != 1 ]; then
  echo "ERROR: ollama did not become healthy in 60s. Last log lines:" >&2
  tail -n 30 "$OLLAMA_LOG" >&2 || true
  exit 1
fi

echo "[ollama] pull $OLLAMA_TAG"
if ! ollama pull "$OLLAMA_TAG"; then
  echo "ERROR: 'ollama pull $OLLAMA_TAG' failed. Confirm the tag exists on the" >&2
  echo "       Ollama library and fits GPU memory (see README)." >&2
  exit 1
fi

# ----- Run the evaluation (resumable) --------------------------------------
echo "[eval] launching cgpp_drivers.runner"
set +e   # capture eval exit code so cleanup still runs and we report it
EXTRA_ARGS=()
[ "$DEFENSE" = "1" ] && EXTRA_ARGS+=(--defense)
[ -n "$MODES" ] && EXTRA_ARGS+=(--modes "${MODES//+/,}")   # '+' -> ',' for runner.py's --modes parser
[ "$RETRY_ERRORS" = "1" ] && EXTRA_ARGS+=(--retry-errors)
python -m cgpp_drivers.runner \
  --corpus "$CORPUS_DIR" \
  --out    "$OUT_DIR" \
  --model  "$MODEL_ALIAS" \
  --workers "$WORKERS" \
  --shard  "$SHARD" \
  --num-shards "$NUM_SHARDS" \
  "${EXTRA_ARGS[@]}"
EVAL_RC=$?
set -e

echo "[eval] exit code: $EVAL_RC"
echo "[eval] records  : $OUT_DIR/records.jsonl"
echo "=== job done (rc=$EVAL_RC) ==="
exit "$EVAL_RC"

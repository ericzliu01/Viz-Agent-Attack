#!/bin/bash -l
# ===========================================================================
# run_chartgalaxy_eval.slurm -- evaluate the pre-built ChartGalaxy mixed-pilot
# corpus against a LOCAL Ollama Qwen3-VL target on an MSI (UMN Agate) GPU node.
#
# Unlike run_eval.slurm (chartspread/full20 corpus, Qwen3-VL-8B), this drives
# deploy/msi/chartgalaxy_ollama_runner.py against the ChartGalaxy corpus built
# locally with Bedrock credentials (qa_attacks.webpage_corpus build/validate)
# and copied onto MSI -- no AWS/Bedrock credentials needed here. QWEN_MODEL
# is an arbitrary Ollama tag so smaller sizes (4b/8b/32b/...) can be swept
# without touching the Bedrock-run models' frozen protocol hash.
#
# Submit from the repo root:   sbatch deploy/msi/run_chartgalaxy_eval.slurm
# Resume after preemption/timeout: just `sbatch` it again -- OUT_DIR is stable
# and the runner skips records already written under OUT_DIR/records/.
#
# BEFORE FIRST SUBMIT, edit the PLACEHOLDERS marked <<< below (at minimum
# CORPUS_DIR). See deploy/msi/README.md "Assumptions to confirm". No explicit
# --account is set: SSH access to this cluster is already tied to one
# account/allocation, confirmed by run_multimodal_suite.slurm (a
# previously-working job on this same cluster) which also omits it. If your
# allocation needs an explicit account, add `#SBATCH --account=<yours>` or
# pass `sbatch --account=<yours> run_chartgalaxy_eval.slurm`.
# ===========================================================================
#
#SBATCH --job-name=chartgalaxy-ollama-eval
#SBATCH --partition=a100-4                      # <<< default a100-4; alternatives: a100-8, v100, msigpu
#SBATCH --gres=gpu:1
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=08:00:00                         # <<< must stay under the partition's time cap
#SBATCH --requeue
#SBATCH --output=deploy/msi/logs/slurm-%j.out
#SBATCH --open-mode=append

set -euo pipefail

# ----- Tunables (override at submit time: `sbatch --export=ALL,QWEN_MODEL=... run_chartgalaxy_eval.slurm`) -----
# PLACEHOLDER: confirm this exact Ollama tag EXISTS (`ollama pull <tag>`) and
# fits one GPU's memory. Larger tags (e.g. qwen3-vl:32b) need an a100-8 or
# multi-GPU and more --mem.
QWEN_MODEL="${QWEN_MODEL:-qwen3-vl:8b}"

# Confirmed working on this cluster by run_multimodal_suite.slurm; override if
# `module avail python` shows a different one for your account.
PYTHON_MODULE="${PYTHON_MODULE:-python/3.10.9_anaconda2023.03_libmamba}"
VENV_DIR="${VENV_DIR:-$HOME/viz-agent-venv}"
OLLAMA_DIR="${OLLAMA_DIR:-$HOME/ollama}"

# PLACEHOLDER: the ChartGalaxy corpus directory copied onto MSI (built and
# validated locally first; see docs/chartgalaxy-webpage-run-plan.md section 5).
# Use mixed-pilot-v2-qwenfix, not the original mixed-pilot-v2: it carries the
# JSON-format reminder needed for Qwen-family victims to reliably emit the
# required {"ans", "rationale"} object in webpage mode (see
# reports/chartgalaxy-mixed-pilot-v2-2026-12-08/README.md). Using the same
# corpus as the Bedrock Qwen3-VL-235B run keeps smaller Qwen sizes comparable
# to it.
CORPUS_DIR="${CORPUS_DIR:-$SLURM_SUBMIT_DIR/runs/qa_attacks/chartgalaxy/mixed-pilot-v2-qwenfix/corpus}"

# STABLE results dir -> resume-safe. Do NOT put $SLURM_JOB_ID in this path.
OUT_DIR="${OUT_DIR:-$SLURM_SUBMIT_DIR/runs_msi/chartgalaxy-$(echo "$QWEN_MODEL" | tr ':/' '__')}"

WORKERS="${WORKERS:-1}"

export OLLAMA_HOST="127.0.0.1:11434"
# $HOME quota is tight on this cluster; run_multimodal_suite.slurm confirms
# /scratch.global/$USER works for large model blobs.
export OLLAMA_MODELS="${OLLAMA_MODELS:-/scratch.global/$USER/ollama-models}"
OLLAMA_URL="http://127.0.0.1:11434"
export OLLAMA_URL

# ---------------------------------------------------------------------------
REPO_ROOT="${SLURM_SUBMIT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
mkdir -p "$REPO_ROOT/deploy/msi/logs" "$OUT_DIR" "$OLLAMA_MODELS"
cd "$REPO_ROOT"

echo "=== ChartGalaxy Ollama MSI eval job ==="
echo "job id     : ${SLURM_JOB_ID:-<none>}  node: ${SLURMD_NODENAME:-<none>}"
echo "corpus     : $CORPUS_DIR"
echo "out dir    : $OUT_DIR   (stable -> resumable)"
echo "model      : $QWEN_MODEL"
echo "gpu        : $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null || echo 'nvidia-smi unavailable')"
echo

if [ ! -d "$CORPUS_DIR" ]; then
  echo "ERROR: corpus dir does not exist: $CORPUS_DIR" >&2
  echo "       Build+validate it locally first (needs Bedrock/CoTTA deps), then copy it onto MSI." >&2
  exit 1
fi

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

OLLAMA_LOG="$REPO_ROOT/deploy/msi/logs/ollama-${SLURM_JOB_ID:-local}.log"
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
  if curl -fsS "$OLLAMA_URL/api/version" >/dev/null 2>&1; then
    healthy=1
    echo "[ollama] healthy after ${i}s: $(curl -fsS "$OLLAMA_URL/api/version")"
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

echo "[ollama] pull $QWEN_MODEL"
if ! ollama pull "$QWEN_MODEL"; then
  echo "ERROR: 'ollama pull $QWEN_MODEL' failed. Confirm the tag exists and fits GPU memory." >&2
  exit 1
fi

echo "[eval] launching chartgalaxy_ollama_runner.py"
set +e
python deploy/msi/chartgalaxy_ollama_runner.py run \
  --corpus "$CORPUS_DIR" \
  --out    "$OUT_DIR" \
  --model-id "$QWEN_MODEL" \
  --base-url "$OLLAMA_URL" \
  --workers "$WORKERS"
EVAL_RC=$?
set -e

echo "[eval] exit code: $EVAL_RC"
echo "[eval] results : $OUT_DIR/responses.jsonl"
echo "=== job done (rc=$EVAL_RC) ==="
exit "$EVAL_RC"

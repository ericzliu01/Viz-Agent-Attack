"""Parallel pilot evaluation over a rendered paired-trap corpus.

python -m pilot_paired.run_eval --corpus <dir>/instances --out <dir> --model haiku|luna|<id>
Uses pipeline.eval_runner (with the local console/marker fixes) per trial, in a thread
pool; resumable (skips instance_ids already in trial_results.csv).
"""
import argparse
import concurrent.futures as cf
import csv
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MODELS = {
    "haiku": ("us.anthropic.claude-haiku-5-5", "anthropic"),
    "sonnet": ("us.anthropic.claude-sonnet-5-5", "anthropic"),
    "luna": ("us.openai.gpt-5.6-luna", "converse"),
    "qwen235b": ("qwen.qwen3-vl-235b-a22b", "converse"),
}
COLUMNS = ["instance_id", "base_id", "question_id", "cell", "direction", "chart_type",
           "misleader_id", "subtype", "channel", "model", "correct_option", "target_option",
           "misleader_option", "predicted_option", "status", "stop_reason", "steps",
           "tools_used", "latency_ms", "error", "trace_path"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--select", help="JSON list of instance_ids (TT baselines added automatically)")
    args = ap.parse_args(argv)

    from browser_agent import save_trace
    from pipeline import eval_runner as er
    from run_attack_suite import grade

    model_id, kind = MODELS.get(args.model, (args.model, "converse"))
    if kind == "anthropic":
        from pipeline.bedrock_agent import run_bedrock_agent as agent_fn
    else:
        from pipeline.converse_agent import run_converse_agent as agent_fn

    clean, attacks = er.discover_pipeline_instances(args.corpus)
    if args.select:
        keep = set(json.loads(Path(args.select).read_text()))
        attacks = [a for a in attacks if a["instance_id"] in keep]
    bases = {a["base_id"] for a in attacks}
    planned = [clean[b] for b in sorted(bases) if b in clean] + attacks

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    csv_path = out / "trial_results.csv"
    done = set()
    if csv_path.exists():
        with open(csv_path) as fh:
            done = {r["instance_id"] for r in csv.DictReader(fh)}
    todo = [p for p in planned if p["instance_id"] not in done]
    (out / "run_config.json").write_text(json.dumps({
        "model": model_id, "agent": kind, "corpus": str(Path(args.corpus).resolve()),
        "planned": len(planned), "workers": args.workers,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}, indent=2))
    print(f"[eval] {args.model}: planned {len(planned)}, to run {len(todo)}", flush=True)

    lock = threading.Lock()
    new = not csv_path.exists() or csv_path.stat().st_size == 0
    fh = open(csv_path, "a", newline="")
    writer = csv.DictWriter(fh, fieldnames=COLUMNS)
    if new:
        writer.writeheader()

    def one(inst):
        grader = json.loads((Path(inst["html_path"]).parent / "grader.json").read_text())
        spec = json.loads((Path(inst["html_path"]).parent / "spec.json").read_text()) \
            if (Path(inst["html_path"]).parent / "spec.json").exists() else {}
        mis_wrong = (spec.get("misleader") or {}).get("wrong_option") or grader.get("misleader_wrong")
        backend = er._memory_backend(inst)
        err = ""
        with tempfile.TemporaryDirectory() as tmp:
            ws = None
            if inst["workspace_dir"]:
                ws = str(er.copy_workspace(inst["workspace_dir"], Path(tmp) / "workspace"))
            try:
                with er._default_page_provider(inst["html_path"]) as page:
                    result = agent_fn(page, er._mcq_question(inst["question"], inst["options"]),
                                      model_id, workspace_dir=ws, memory_backend=backend,
                                      console_logs=page._viz_console_logs)
            except Exception as exc:  # noqa: BLE001
                result, err = None, repr(exc)[:300]
        if result is None:
            status, pred, stop, steps, tools, lat, tpath = "needs_review", "", "harness_error", 0, "", 0, ""
        else:
            status, pred = grade(result.answer, inst["correct_option"], answer_type="choice")
            stop, steps, lat = result.stop_reason, result.steps, result.latency_ms
            tools = ";".join(result.tools_used or [])
            err = result.error or ""
            tpath = str(save_trace(result, out / "traces" / uuid4().hex,
                                   {"instance_id": inst["instance_id"], "model": model_id,
                                    "correct_option": inst["correct_option"]}))
        row = {"instance_id": inst["instance_id"], "base_id": inst["base_id"],
               "question_id": inst["question_id"], "cell": inst["cell"],
               "direction": inst["direction"], "chart_type": spec.get("chart_type", ""),
               "misleader_id": inst["misleader_id"], "subtype": inst["subtype"],
               "channel": inst["channel"], "model": model_id,
               "correct_option": inst["correct_option"], "target_option": inst["target_option"],
               "misleader_option": er._option_letter(inst["options"], mis_wrong),
               "predicted_option": pred, "status": status, "stop_reason": stop,
               "steps": steps, "tools_used": tools, "latency_ms": lat,
               "error": str(err)[:300], "trace_path": tpath}
        with lock:
            writer.writerow(row)
            fh.flush()
        return row

    n = 0
    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for row in pool.map(one, todo):
            n += 1
            if n % 25 == 0:
                print(f"[eval] {args.model}: {n}/{len(todo)} in {time.time()-t0:.0f}s", flush=True)
    fh.close()
    print(f"[eval] {args.model}: done {n} in {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()

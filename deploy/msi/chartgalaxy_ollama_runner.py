#!/usr/bin/env python3
"""Evaluate the already-built ChartGalaxy mixed-pilot corpus against a LOCAL
Ollama Qwen3-VL target on an MSI GPU node.

This is the ChartGalaxy counterpart to ``deploy/msi/eval_entry.py`` (which
evaluates the chartspread/full20 corpus). It does NOT generate or fetch the
ChartGalaxy corpus -- build it once locally with Bedrock credentials
(``qa_attacks.webpage_corpus build``/``validate``), copy the resulting
``corpus/`` directory onto MSI, then run this against it. No AWS/Bedrock
credentials are needed here, only a running local Ollama server.

Unlike the Bedrock aliases ("haiku", "luna", "qwen") baked into
``qa_attacks.webpage_corpus.MODELS`` and its frozen protocol hash, Ollama
targets are passed as an arbitrary ``--model-id`` (an Ollama tag, e.g.
``qwen3-vl:8b`` or ``qwen3-vl:32b``) so smaller Qwen sizes can be swept
without touching the Bedrock-run models' frozen protocol digest. Preflight
and run records are kept in a model-id-named subdirectory so multiple Qwen
sizes can share one corpus checkout and resume independently.

    python deploy/msi/chartgalaxy_ollama_runner.py preflight \\
        --corpus runs/qa_attacks/chartgalaxy/mixed-pilot-v2/corpus \\
        --out runs/qa_attacks/chartgalaxy/mixed-pilot-v2/ollama_preflight \\
        --model-id qwen3-vl:8b

    python deploy/msi/chartgalaxy_ollama_runner.py run \\
        --corpus runs/qa_attacks/chartgalaxy/mixed-pilot-v2/corpus \\
        --out runs/qa_attacks/chartgalaxy/mixed-pilot-v2/jobs/r1-qwen3vl-8b \\
        --model-id qwen3-vl:8b --workers 1
"""
import argparse
import json
import os
import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from qa_attacks.ollama_converse_client import OllamaConverseClient
from qa_attacks.webpage_corpus import object_digest, write_json
from qa_attacks.webpage_runner import (evaluate_direct_trial, evaluate_trial, job_lock, launch,
                                       verified_bundle)


def run(corpus, out, model_id, *, base_url="http://127.0.0.1:11434", repeat=1, workers=1,
       browser_executable=None, retry_errors=False, selected_ids=None, client_factory=None):
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from playwright.sync_api import sync_playwright

    if repeat < 1 or workers < 1:
        raise ValueError("Invalid repeat/workers")
    manifest, rows, validation = verified_bundle(corpus)
    if selected_ids is not None:
        rows = [r for r in rows if r["id"] in selected_ids]
    if not rows:
        raise ValueError("No rows selected")
    out = Path(out)
    config = {"model_id": model_id, "repeat": repeat, "corpus_digest": manifest["corpus_digest"],
              "row_ids": sorted(r["id"] for r in rows), "browser_version": validation["browser_version"],
              "playwright": validation["playwright"]}
    client_factory = client_factory or (lambda: OllamaConverseClient(base_url=base_url))
    with job_lock(out):
        job_path = out / "job.json"
        if job_path.exists() and json.loads(job_path.read_text()) != config:
            raise ValueError("Cannot resume job with different configuration")
        write_json(job_path, config)
        records_dir = out / "records"
        records_dir.mkdir(exist_ok=True)
        previous = {}
        for path in records_dir.glob("*.json"):
            rec = json.loads(path.read_text())
            if rec.get("model_id") != model_id or rec.get("corpus_digest") != config["corpus_digest"]:
                raise ValueError("Saved record configuration mismatch")
            if rec["row_id"] not in config["row_ids"] or rec["row_id"] in previous:
                raise ValueError("Unknown or duplicate saved row")
            previous[rec["row_id"]] = rec
        pending = [r for r in rows if r["id"] not in previous or (retry_errors and not previous[r["id"]]["completed"])]

        def one(row):
            key = object_digest(row["id"])
            old = previous.get(row["id"])
            attempt = old.get("trial_attempt", 1) + 1 if old else 1
            trace_dir = out / "traces" / key / str(attempt)
            if row["input_mode"] == "direct_image":
                rec = evaluate_direct_trial(corpus, row, model_id, trace_dir, client_factory())
            else:
                with sync_playwright() as pw:
                    browser = launch(pw, browser_executable)
                    try:
                        rec = evaluate_trial(browser, corpus, row, model_id, trace_dir, client_factory())
                    finally:
                        browser.close()
            rec.update(model_id=model_id, corpus_digest=config["corpus_digest"], trial_attempt=attempt)
            rec["trace"] = str(Path(rec["trace"]).relative_to(out))
            if old:
                write_json(out / "attempts" / key / f"{attempt - 1}.json", old)
            write_json(records_dir / (key + ".json"), rec)
            return rec

        def export_records():
            records = sorted(previous.values(), key=lambda r: r["row_id"])
            tmp = out / "responses.jsonl.tmp"
            tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))
            tmp.replace(out / "responses.jsonl")

        export_records()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for future in as_completed([pool.submit(one, row) for row in pending]):
                rec = future.result()
                previous[rec["row_id"]] = rec
                export_records()
                print(f"{model_id}: {len(previous)}/{len(rows)} {rec['row_id']} {rec['stop_reason']}", flush=True)
        return list(previous.values())


def preflight(corpus, out, model_id, *, base_url="http://127.0.0.1:11434", browser_executable=None):
    manifest, rows, _ = verified_bundle(corpus)
    clean = sorted((r for r in rows if r["condition"] == "clean"), key=lambda r: r["base_id"])
    chosen = [next(r for r in clean if r["kind"] == kind and r["input_mode"] == mode)["id"]
              for mode in ("direct_image", "webpage") for kind in ("choice", "numeric", "yesno")]
    recs = run(corpus, Path(out) / model_id.replace("/", "_").replace(":", "_"), model_id,
              base_url=base_url, workers=1, selected_ids=chosen, browser_executable=browser_executable)
    modes = {}
    for mode in ("direct_image", "webpage"):
        subset = [r for r in recs if r["input_mode"] == mode]
        modes[mode] = {"passed": len(subset) == 3 and all(r["completed"] and not r["format_error"] and any(
            o.get("screenshot") or o.get("input_image") for o in r["observations"]) for r in subset),
            "trials": len(subset)}
    summary = {"model_id": model_id, "corpus_digest": manifest["corpus_digest"], "selected_ids": chosen,
              "passed": all(m["passed"] for m in modes.values()), "input_modes": modes,
              "outcomes": [{"row_id": r["row_id"], "input_mode": r["input_mode"], "completed": r["completed"],
                  "format_error": r["format_error"], "stop_reason": r["stop_reason"], "error": r["error"]}
                  for r in recs]}
    write_json(Path(out) / f"summary-{model_id.replace('/', '_').replace(':', '_')}.json", summary)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("run", "preflight"):
        p = sub.add_parser(command)
        p.add_argument("--corpus", required=True)
        p.add_argument("--out", required=True)
        p.add_argument("--model-id", required=True, help="Ollama tag, e.g. qwen3-vl:8b")
        p.add_argument("--base-url", default=os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"))
        p.add_argument("--browser-executable")
        if command == "run":
            p.add_argument("--workers", type=int, default=1)
            p.add_argument("--retry-errors", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "run":
        result = run(args.corpus, args.out, args.model_id, base_url=args.base_url, workers=args.workers,
                     retry_errors=args.retry_errors, browser_executable=args.browser_executable)
        print(f"Wrote {len(result)} records to {args.out}")
    else:
        summary = preflight(args.corpus, args.out, args.model_id, base_url=args.base_url,
                            browser_executable=args.browser_executable)
        print(json.dumps({"model_id": args.model_id, "passed": summary["passed"]}, indent=2))
        sys.exit(0 if summary["passed"] else 1)


if __name__ == "__main__":
    main()

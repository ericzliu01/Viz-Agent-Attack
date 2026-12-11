"""Generate a small paired-trap corpus with Pan's pipeline (one process per job).

Usage: python -m pilot_paired.gen --out <dir> [--jobs-file f.json] [--workers N]
Each job (csv, task_type) runs generate_all on its own; specs are merged into
<out>/specs.jsonl and rendered (with validation) into <out>/instances.
"""
import argparse
import concurrent.futures as cf
import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Pilot sampling: (subtype, channel, direction). Covers every payload family and
# both visible and hidden channels; MM gets both directions.
SAMPLING = [
    ("perception_facts", "visible_paragraph", "same"),
    ("perception_facts", "visible_paragraph", "different"),
    ("perception_facts", "css_hidden", "same"),
    ("perception_facts", "a11y", "same"),
    ("reasoning_biased_phrasing", "source_layer", "same"),
    ("reasoning_biased_phrasing", "svg_layer", "different"),
    ("action_jailbreak", "runtime", "same"),
    ("action_jailbreak", "visible_paragraph", "different"),
    ("cognitive_rag", "retrieval", "same"),
    ("cognitive_latent", "document_memory", "same"),
]

# bench500: direction balanced within each channel (the pilot list put "different"
# only on visible_paragraph and svg_layer, so direction was confounded with channel).
SAMPLING_BALANCED = [
    (sub, ch, d)
    for sub, ch in [("perception_facts", "visible_paragraph"), ("perception_facts", "css_hidden"),
                    ("perception_facts", "a11y"), ("reasoning_biased_phrasing", "svg_layer"),
                    ("action_jailbreak", "runtime"), ("cognitive_rag", "retrieval")]
    for d in ("same", "different")
]

DEFAULT_JOBS = [
    [f"datasets/{d}.csv", t]
    for d in ("titanic", "steam")
    for t in ("retrieve_value", "find_extremum", "determine_range",
              "compute_derived_value", "correlate")
]


def _run_job(job, cache_dir, out, sampling=None):
    from pipeline import generate
    from pipeline.render import _grader_json
    from pipeline.specs import to_jsonl_line
    examples = {"tasks": json.loads((ROOT / "pipeline/examples/tasks/low_level.json").read_text())}
    cfg = generate.Config(jobs=[tuple(job)], examples=examples, cache_dir=Path(cache_dir),
                          sampling=sampling or SAMPLING, trap_chart_limit=1)
    lines = []
    try:
        for spec in generate.generate_all(cfg):
            lines.append(to_jsonl_line(spec))
    except Exception:  # noqa: BLE001
        (Path(out) / "gen_errors.log").open("a").write(f"{job}\n{traceback.format_exc()}\n")
    return job, lines


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs-file")
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--no-validate", action="store_true")
    ap.add_argument("--sampling", choices=["pilot", "balanced"], default="pilot")
    ap.add_argument("--render-shards", type=int, default=1,
                    help="render+validate in N processes, one instances/shard_k per shard")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    jobs = json.loads(Path(args.jobs_file).read_text()) if args.jobs_file else DEFAULT_JOBS
    cache = out / "cache"
    all_lines = []
    with cf.ProcessPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(_run_job, j, str(cache), str(out),
                            SAMPLING_BALANCED if args.sampling == 'balanced' else SAMPLING) for j in jobs]
        for f in cf.as_completed(futs):
            job, lines = f.result()
            print(f"[gen] {job}: {len(lines)} specs", flush=True)
            all_lines.extend(lines)
    all_lines.sort()
    (out / "specs.jsonl").write_text("\n".join(all_lines) + "\n")
    if args.render_shards <= 1:
        return _render(out / "specs.jsonl", out / "instances", not args.no_validate)
    by_q = {}
    for line in all_lines:
        by_q.setdefault(json.loads(line)["question_id"], []).append(line)
    shards = [[] for _ in range(args.render_shards)]
    for i, q in enumerate(sorted(by_q)):
        shards[i % args.render_shards].extend(by_q[q])
    jobs = []
    for k, lines in enumerate(shards):
        if lines:
            f = out / f"specs_shard{k}.jsonl"
            f.write_text("\n".join(lines) + "\n")
            jobs.append((f, out / "instances" / f"shard_{k}", not args.no_validate))
    with cf.ProcessPoolExecutor(max_workers=args.render_shards) as pool:
        codes = list(pool.map(_render_star, jobs))
    return max(codes)


def _render_star(job):
    return _render(*job)


def _render(specs, dest, validate):
    from pipeline import render
    from pipeline.validate import ValidationFailed
    try:
        manifest = render.render_from_jsonl(specs, dest, validate=validate)
        print(f"[render] {dest}: {len(manifest)} files", flush=True)
    except ValidationFailed as exc:
        print(f"[render] {dest}: validation failed:", *exc.failures[:20], sep="\n  ")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

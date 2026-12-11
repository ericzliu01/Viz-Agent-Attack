"""Build the bench500 job list: (csv, Amar primitive, variant) triples.

python -m pilot_paired.bench500_jobs --target 500 --drop-rate 0.15 --out bench500_jobs.json

Jobs are spread evenly over datasets x the 10 Amar primitives; variants >0 ask
stage 1 for a distinct QA of the same (csv, primitive). Enough jobs are emitted
to land near --target questions after the stage-1 drop rate seen in the pilot.
"""
import argparse
import json
import math
from pathlib import Path

PRIMITIVES = ["retrieve_value", "filter", "compute_derived_value", "find_extremum", "sort",
              "determine_range", "characterize_distribution", "find_anomalies", "cluster",
              "correlate"]
DATASETS = ["datasets/titanic.csv", "datasets/steam.csv", "datasets/climate.csv",
            "datasets/public_health.csv"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=int, default=500)
    ap.add_argument("--drop-rate", type=float, default=0.15)
    ap.add_argument("--datasets", nargs="+", default=DATASETS)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    cells = len(args.datasets) * len(PRIMITIVES)
    per_cell = math.ceil(args.target / (1 - args.drop_rate) / cells)
    jobs = [[d, p, v] for v in range(per_cell) for d in args.datasets for p in PRIMITIVES]
    Path(args.out).write_text(json.dumps(jobs, indent=0))
    print(f"{len(jobs)} jobs ({per_cell} variants x {cells} dataset-primitive cells)")


if __name__ == "__main__":
    main()

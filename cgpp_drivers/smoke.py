"""Offline end-to-end smoke test on the three gallery charts already in the repo.

Uses reports/comprehensive/chartgalaxy-plus-plus/qa-examples (3 charts, 9
QAs; images re-downloaded for the gallery, not byte-identical to the authors'
inputs) and the stub model, so it makes no paid or network model calls. It
checks plumbing only: corpus build, pages in a real browser, exposure logging,
scoring and the report. Stub numbers are not results.

    python -m cgpp_drivers.smoke --release data/cgpp_qa/qa --out runs/cgpp_smoke
"""
import argparse
import json
from pathlib import Path

from PIL import Image

from cgpp_drivers import analysis, corpus, data, runner
from cgpp_drivers.scoring import DEFAULT_DIR, Scorer

GALLERY = Path(__file__).resolve().parents[1] / "reports/comprehensive/chartgalaxy-plus-plus/qa-examples"


def gallery_images(image_dir):
    image_dir = Path(image_dir)
    image_dir.mkdir(parents=True, exist_ok=True)
    index = {}
    for folder in sorted(p for p in GALLERY.iterdir() if p.is_dir()):
        prov = json.loads((folder / "provenance.json").read_text())
        qs = json.loads((folder / "questions.json").read_text())
        img = Image.open(folder / "image.jpg").convert("RGB")
        for sha in sorted({q["image_sha256"] for q in qs}):
            img.save(image_dir / f"{sha}.png")
            index[sha] = {"status": "ok", "path": f"{sha}.png", "width": img.width, "height": img.height,
                          "byte_identical": False, "source": prov.get("image_url") or str(folder)}
    (image_dir / "images.json").write_text(json.dumps(index, indent=1))
    return index


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--release", required=True, help="extracted qa/ folder of the ChartGalaxy++ QA release")
    p.add_argument("--out", required=True)
    p.add_argument("--checker-dir", default=str(DEFAULT_DIR))
    p.add_argument("--browser-executable")
    a = p.parse_args(argv)
    out = Path(a.out)
    gallery_images(out / "images")
    rows, skipped = data.question_table(a.release, out / "images", Scorer(a.checker_dir))
    picked = data.select(rows, per_qtype=2)
    data.write_jsonl(out / "questions.jsonl", picked)
    print(json.dumps({"eligible": len(rows), "selected": len(picked), "skipped": dict(skipped)}))
    manifest = corpus.build(out / "questions.jsonl", out / "corpus", styles=("direct", "answer_field"))
    print(json.dumps(manifest["counts"]))
    runner.run(out / "corpus", out / "results" / "stub", "stub", workers=4, browser_executable=a.browser_executable)
    trials = analysis.score_records(out / "corpus", [out / "results" / "stub"], a.checker_dir)
    analysis.report(trials, out / "report")
    print(f"report: {out / 'report' / 'report.md'}")


if __name__ == "__main__":
    main()

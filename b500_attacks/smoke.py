"""Offline smoke test: build a small corpus from bench500 and run the stub model.

Picks charts that together cover all four MT techniques and all four TM
channels, builds the corpus with two wording styles, runs
``cgpp_drivers.runner`` with the stub victim (no network, no cost; it takes
the bait only when the payload text came back in a tool output, and answers
correctly otherwise, so MT rows always come back correct), and writes the
report. Stub numbers check plumbing; they are not results.

    python -m b500_attacks.smoke --archive bench500_archive --out runs/b500_smoke
"""
import argparse
import json
from pathlib import Path

from b500_attacks import analysis, build
from cgpp_drivers import runner

SMOKE_CHARTS = ("028", "039", "110", "129", "367", "460")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--archive", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--browser-executable")
    a = p.parse_args(argv)
    out = Path(a.out)
    m = build.build(a.archive, out / "corpus", styles=("direct", "answer_field"), charts=SMOKE_CHARTS,
                    browser_executable=a.browser_executable)
    print(json.dumps(m["counts"]))
    runner.run(out / "corpus", out / "results" / "stub", "stub", workers=4, browser_executable=a.browser_executable)
    print(analysis.report(analysis.score(out / "corpus", [out / "results" / "stub"]), out / "report_stub"))


if __name__ == "__main__":
    main()

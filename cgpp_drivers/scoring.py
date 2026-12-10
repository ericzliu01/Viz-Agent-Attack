"""Score answers with the InfoChartQA checker Pan's ChartGalaxy++ runs used.

The checker is not vendored (it has no license file). ``fetch`` clones the
pinned commit into a local folder; ``load_checker`` imports its
``evaluate_answer(answer, response, qtype)`` from there. The same checker
decides correctness (response vs reference answer) and bait hits (response vs
the bait), and gates bait selection (a bait the checker accepts as the
reference answer is rejected).

    python -m cgpp_drivers.scoring fetch --dest ~/.cache/infochartqa
"""
import argparse
import importlib
from pathlib import Path
import subprocess
import sys

CHECKER_REPO = "https://github.com/thu-vis/InfoChartQA"
CHECKER_COMMIT = "b4cafcb474f4a8d679e17065c0c7571bf9a33846"
DEFAULT_DIR = Path.home() / ".cache" / "infochartqa"

_CACHE = {}


def fetch(dest=DEFAULT_DIR):
    dest = Path(dest).expanduser()
    if (dest / "eval" / "checker.py").is_file():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", CHECKER_REPO, str(dest)], check=True)
    subprocess.run(["git", "-C", str(dest), "checkout", "-q", CHECKER_COMMIT, "--", "eval"], check=True)
    return dest


def load_checker(checker_dir=DEFAULT_DIR):
    """Return the checker's ``evaluate_answer`` (imported once per process)."""
    eval_dir = str(Path(checker_dir).expanduser() / "eval")
    if eval_dir in _CACHE:
        return _CACHE[eval_dir]
    if not Path(eval_dir, "checker.py").is_file():
        raise FileNotFoundError(f"InfoChartQA checker not found in {eval_dir}; run "
                                "`python -m cgpp_drivers.scoring fetch` first")
    sys.path.insert(0, eval_dir)
    try:
        checker = importlib.import_module("checker")
    finally:
        sys.path.remove(eval_dir)
    _CACHE[eval_dir] = checker.evaluate_answer
    return checker.evaluate_answer


class Scorer:
    def __init__(self, checker_dir=DEFAULT_DIR):
        self._evaluate = load_checker(checker_dir)

    def __call__(self, reference, response, qtype):
        """True when the checker accepts ``response`` for ``reference``."""
        if response is None or not str(response).strip():
            return False
        try:
            _, ok = self._evaluate(str(reference), str(response).replace(" ", " "), int(qtype))
        except Exception:  # The checker raises on some malformed responses.
            return False
        return bool(ok)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--dest", default=str(DEFAULT_DIR))
    args = parser.parse_args(argv)
    print(fetch(args.dest))


if __name__ == "__main__":
    main()

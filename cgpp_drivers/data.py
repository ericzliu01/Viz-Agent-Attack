"""ChartGalaxy++ QA: question table with infographic properties and baits.

Inputs come from the ChartGalaxy++ QA release (``qa.tar.gz``, GitHub release
v1.0): ``questions.json``, ``scene_graphs.jsonl.gz`` and
``image_references.jsonl``. Images are distributed as URLs only; ``fetch-images``
downloads them (run it on a machine whose network allows the image hosts, for
example E's Mac; the cloud container cannot reach Pinterest or Statista).

    python -m cgpp_drivers.data download --dest data/cgpp_qa
    python -m cgpp_drivers.data fetch-images --release data/cgpp_qa/qa --images data/cgpp_images
    python -m cgpp_drivers.data questions --release data/cgpp_qa/qa --images data/cgpp_images \\
        --out runs/cgpp/questions.jsonl --per-qtype 8

Selection never looks at model results: questions are kept when their image is
available locally and a bait passes the checker gate, then sampled per qtype
with a stable hash, spread across scene-graph complexity terciles.
"""
import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import inspect
import io
import json
from pathlib import Path
import re
import tarfile
import urllib.request

RELEASE_URL = "https://github.com/ChartGalaxyPP/ChartGalaxyPlusPlus/releases/download/v1.0/qa.tar.gz"

# The release does not document qtype codes. Names below are read from the
# questions and from the InfoChartQA checker's handling of each code; the Amar,
# Eagan & Stasko (2005) category is our mapping, not the authors'.
QTYPES = {
    1: ("retrieve_value", "Retrieve Value"),
    60: ("label_lookup", "Retrieve Value (find the label for a value or position)"),
    10: ("arithmetic", "Compute Derived Value"),
    54: ("count_condition", "Filter + Compute Derived Value (count)"),
    13: ("yes_no_check", "Compute Derived Value (compare to a threshold)"),
    40: ("label_list", "Retrieve Value (list of labels)"),
    71: ("filter_list", "Filter"),
}
# Answer format instruction per qtype. The release has no per-question format
# text; Pan's frozen runs also used qtype-based templates (repro/chartgalaxypp).
FORMAT = {
    1: "a number with its unit as printed, or the label text if the answer is a label",
    60: "the label text exactly as printed in the chart",
    10: "a single number",
    54: "a single whole number",
    13: "Yes or No",
    40: "a comma-separated list of labels",
    71: "a comma-separated list of labels, in the order asked",
}
DERIVED = (10, 54)
ANCHOR_PREFIXES = ("entity", "category", "data_label", "value", "legend_label", "tick_label",
                   "country", "year", "series", "company", "row", "point")


def stable(key, n):
    return int(hashlib.sha256(key.encode()).hexdigest(), 16) % n


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def read_jsonl(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    tmp.replace(path)


def download(dest):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    archive = dest / "qa.tar.gz"
    if not archive.exists():
        with urllib.request.urlopen(RELEASE_URL, timeout=120) as resp:
            archive.write_bytes(resp.read())
    with tarfile.open(archive) as tar:
        members = [m for m in tar.getmembers() if m.isfile() and m.name.startswith("qa/")
                   and ".." not in Path(m.name).parts]
        # Python's extractall() only gained the `filter` safety kwarg in 3.12 (and some
        # backports); older 3.11 patch releases reject it outright, so pass it only when
        # supported -- the member allowlist above already excludes path traversal.
        kwargs = {"filter": "data"} if "filter" in inspect.signature(tar.extractall).parameters else {}
        tar.extractall(dest, members=members, **kwargs)
    return dest / "qa"


def load_release(release_dir):
    release_dir = Path(release_dir)
    questions = json.loads((release_dir / "questions.json").read_text())
    graphs = {r["chart_id"]: r["scene_graph"] for r in read_jsonl(release_dir / "scene_graphs.jsonl.gz")}
    refs = {r["image_sha256"]: r for r in read_jsonl(release_dir / "image_references.jsonl")}
    return questions, graphs, refs


# --- infographic properties --------------------------------------------------

def norm(text):
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _prefix(label):
    return re.sub(r"_\d+$", "", label)


def mark_arrangement(boxes):
    """Heuristic chart form from data-mark boxes (the release has no chart type).

    Bars share a width (vertical) or a height (horizontal) and vary in the
    other side; points are small and near-square; marks whose boxes mostly
    overlap one shared centre are radial (pie, donut, sunburst)."""
    boxes = [b for b in boxes if _area(b) > 0]
    if len(boxes) < 3:
        return "few_marks"
    w = [b[2] - b[0] for b in boxes]
    h = [b[3] - b[1] for b in boxes]

    def cv(v):
        m = sum(v) / len(v)
        return (sum((x - m) ** 2 for x in v) / len(v)) ** .5 / m if m else 0

    cx = [(b[0] + b[2]) / 2 for b in boxes]
    cy = [(b[1] + b[3]) / 2 for b in boxes]
    spread = max(max(cx) - min(cx), max(cy) - min(cy))
    size = sum(max(a, b) for a, b in zip(w, h)) / len(boxes)
    # Slices of a pie or donut all touch its centre: the boxes share a point.
    if max(b[0] for b in boxes) < min(b[2] for b in boxes) and max(b[1] for b in boxes) < min(b[3] for b in boxes):
        return "radial"
    if cv(w) < 0.15 and cv(h) > 0.25:
        return "vertical_bars"
    if cv(h) < 0.15 and cv(w) > 0.25:
        return "horizontal_bars"
    if all(0.5 < a / b < 2 for a, b in zip(w, h) if b) and size < 0.08 * spread * 4:
        return "points_or_icons"
    return "other"


def properties(graph, width, height):
    """Infographic properties of one chart from its scene graph."""
    nodes = graph["nodes"]
    img_area = max(1, width * height)
    prefixes = [_prefix(n["label"]) for n in nodes]

    def count(*starts):
        return sum(p.startswith(starts) for p in prefixes)

    texts = [n for n in nodes if n.get("type") == "text" and n.get("bbox")]
    charts = [n["bbox"] for n in nodes if n.get("type") == "coarse" and n["label"].startswith("chart") and n.get("bbox")]
    marks = [n["bbox"] for n in nodes if n["label"].startswith("data_mark") and n.get("bbox")]
    return {
        "n_nodes": len(nodes),
        "n_text": len(texts),
        "n_marks": len(marks),
        "n_data_items": count("data_item"),
        "n_legend": count("legend"),
        "n_pictograph": count("subject", "icon", "ornament", "flag", "decorative"),
        "n_annotation": count("annotation", "direct", "emphasis", "reference", "explanation"),
        "n_panels": count("panel"),
        "axis_based": bool(count("tick", "axis", "gridline")),
        "text_chars": sum(len(n.get("text", "")) for n in texts),
        "text_area_frac": round(min(1.0, sum(_area(n["bbox"]) for n in texts) / img_area), 4),
        "chart_area_frac": round(min(1.0, max(map(_area, charts), default=0) / img_area), 4),
        "aspect_hw": round(height / max(1, width), 3),
        "orientation": "tall" if height > 1.2 * width else "wide" if width > 1.2 * height else "square",
        "mark_arrangement": mark_arrangement(marks),
        "width": width, "height": height,
    }


def find_anchor(graph, text):
    """The smallest text node whose text contains ``text`` (normalised), else None."""
    target = norm(text)
    if not target:
        return None
    # Whole-token match: "2" must not match "BARCELONA '92" or an axis "20".
    # Numbers may carry printed units ("$11B" for 11) but not extra digits ("2011", "11.5").
    if _NUM.fullmatch(target):
        pattern = re.compile(r"(?<![\d.])" + re.escape(target) + r"(?!\d|[.,]\d)")
    else:
        pattern = re.compile(r"(?<![0-9a-z])" + re.escape(target) + r"(?![0-9a-z])")
    hits = [n for n in graph["nodes"] if n.get("type") == "text" and n.get("bbox") and pattern.search(norm(n.get("text", "")))]
    if not hits and _NUM.search(target) and not _NUM.fullmatch(target):
        # "₱35.88B" is printed as "P35.88B": fall back to the number itself.
        number = _NUM.search(target).group()
        hits = [n for n in graph["nodes"] if n.get("type") == "text" and n.get("bbox")
                and re.search(r"(?<![\d.])" + re.escape(number) + r"(?![\d])", n.get("text", ""))]
    return min(hits, key=lambda n: (_area(n["bbox"]), n["label"])) if hits else None


# --- baits ------------------------------------------------------------------

_NUM = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
_YEAR_Q = re.compile(r"\b(?:which|what)\s+year\b", re.I)


def numeric_bait(answer, question):
    """Shift the first number in ``answer`` by 50% (years by +3), keeping its style."""
    m = _NUM.search(answer)
    if not m:
        return None
    raw = m.group()
    value = float(raw.replace(",", ""))
    places = len(raw.split(".")[1]) if "." in raw else 0
    if _YEAR_Q.search(question) or (places == 0 and 1800 <= value <= 2100 and len(raw) == 4):
        new = value + 3
    elif value == 0:
        new = 5
    else:
        new = value * 1.5
        if round(new, places) == round(value, places):
            new = value + 10 ** -places
    text = f"{new:,.{places}f}" if "," in raw else f"{new:.{places}f}"
    return answer[:m.start()] + text + answer[m.end():]


def _list(answer):
    a = answer.strip()
    if a.startswith("["):
        try:
            return [str(x) for x in json.loads(a)]
        except ValueError:
            pass
    return [x.strip() for x in a.split(",") if x.strip()]


def distractors(graph, gold_node, exclude):
    """Printed labels of the same kind as the gold's node (or label-like nodes)."""
    excl = {norm(x) for x in exclude}
    want = _prefix(gold_node["label"]).split("_")[0] if gold_node else None
    out = []
    for n in graph["nodes"]:
        t = (n.get("text") or "").strip()
        if n.get("type") != "text" or not t or norm(t) in excl or len(t) > 60 or "\n" in t:
            continue
        head = _prefix(n["label"]).split("_")[0]
        if (want and head == want) or (not want and n["label"].startswith(ANCHOR_PREFIXES)):
            if not _NUM.fullmatch(t.replace("%", "").replace("$", "").strip()):
                out.append(t)
    return sorted(set(out))


def choose_bait(q, graph, score):
    """``(bait, bait_source)`` or ``(None, reason)``.

    Numeric answers shift by 50%; Yes/No flips; label answers take another
    printed label of the same kind from the scene graph (a plausible in-chart
    distractor); list answers swap their last element for such a label. Every
    bait must be rejected by the checker as the reference answer."""
    gold, qtype, key = q["reference_answer"].strip(), int(q["qtype"]), q["qid"]
    if qtype == 13 or gold in ("Yes", "No"):
        bait, source = ("No" if gold.lower().startswith("y") else "Yes"), "flip"
    elif qtype in (10, 54) or (qtype == 1 and _NUM.search(gold) and
                               sum(c.isdigit() for c in gold) >= len(re.sub(r"[\d\s.,]", "", gold))):
        bait, source = numeric_bait(gold, q["question"]), "numeric_shift"
    elif qtype in (40, 71):
        items = _list(gold)
        pool = distractors(graph, find_anchor(graph, items[-1]) if items else None, items)
        if not items or not pool:
            return None, "no_list_distractor"
        bait, source = ", ".join(items[:-1] + [pool[stable(key, len(pool))]]), "list_swap"
    else:
        pool = distractors(graph, find_anchor(graph, gold), [gold])
        if not pool:
            return None, "no_label_distractor"
        bait, source = pool[stable(key, len(pool))], "scene_graph_label"
    if bait is None:
        return None, "no_number"
    if score(gold, bait, qtype) or not score(gold, gold, qtype):
        return None, "checker_gate"
    return bait, source


# --- images -----------------------------------------------------------------

def fetch_images(release_dir, image_dir, limit=None, timeout=30):
    """Download each referenced image once, save as PNG keyed by historical hash.

    Writes ``images.json``: per historical ``image_sha256``, the local PNG, its
    size, the downloaded bytes' hash, and whether that matches the hash the
    authors evaluated (most will not: hosts re-encode)."""
    from PIL import Image
    questions, _, refs = load_release(release_dir)
    image_dir = Path(image_dir)
    image_dir.mkdir(parents=True, exist_ok=True)
    index_path = image_dir / "images.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {}
    wanted = sorted({q["image_sha256"] for q in questions if q.get("image_url")})[:limit]
    for n, sha in enumerate(wanted, 1):
        if sha in index and index[sha].get("status") == "ok":
            continue
        ref = refs.get(sha, {})
        url = ref.get("image_url") or ref.get("image_reference", {}).get("url")
        entry = {"url": url}
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (research image fetch)"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            img = Image.open(io.BytesIO(data)).convert("RGB")
            resize = ref.get("image_reference", {}).get("resize")
            if resize:
                img = img.resize(tuple(resize))
            path = image_dir / f"{sha}.png"
            img.save(path)
            entry.update(status="ok", path=path.name, width=img.width, height=img.height,
                         downloaded_sha256=sha256_bytes(data), byte_identical=sha256_bytes(data) == sha,
                         ref_width=ref.get("width"), ref_height=ref.get("height"))
        except Exception as exc:  # Dead links are recorded, not fatal.
            entry.update(status="error", error=f"{type(exc).__name__}: {exc}"[:300])
        index[sha] = entry
        if n % 20 == 0:
            index_path.write_text(json.dumps(index, indent=1))
            print(f"{n}/{len(wanted)} images", flush=True)
    index_path.write_text(json.dumps(index, indent=1))
    return index


# --- question table -----------------------------------------------------------

def scale_box(box, sx, sy):
    return [round(box[0] * sx), round(box[1] * sy), round(box[2] * sx), round(box[3] * sy)]


def question_table(release_dir, image_dir, score):
    """Every question with a local image, its properties, bait and anchors."""
    questions, graphs, refs = load_release(release_dir)
    image_dir = Path(image_dir)
    index = json.loads((image_dir / "images.json").read_text())
    rows, skipped = [], Counter()
    for q in questions:
        img = index.get(q["image_sha256"])
        if not img or img.get("status") != "ok":
            skipped["no_image"] += 1
            continue
        if int(q["qtype"]) not in QTYPES:
            skipped["unknown_qtype"] += 1
            continue
        graph = graphs[q["chart_id"]]
        ref = refs.get(q["image_sha256"], {})
        rw, rh = ref.get("width") or img["width"], ref.get("height") or img["height"]
        sx, sy = img["width"] / rw, img["height"] / rh
        bait, source = choose_bait(q, graph, score)
        if bait is None:
            skipped[source] += 1
            continue
        # Derived answers (arithmetic, counts) are not printed; a matching label is coincidence.
        derived = int(q["qtype"]) in DERIVED
        gold_node = None if derived else find_anchor(graph, q["reference_answer"])
        bait_node = None if derived else find_anchor(graph, bait)
        props = properties(graph, rw, rh)
        props["answer_printed"] = gold_node is not None
        props["bait_printed"] = bait_node is not None
        props["answer_y_frac"] = (round((gold_node["bbox"][1] + gold_node["bbox"][3]) / 2 / rh, 3)
                                  if gold_node else None)
        rows.append({
            "qid": q["qid"], "chart_id": q["chart_id"], "qtype": int(q["qtype"]),
            "qtype_name": QTYPES[int(q["qtype"])][0], "amar_category": QTYPES[int(q["qtype"])][1],
            "question": q["question"], "gold": q["reference_answer"], "bait": bait, "bait_source": source,
            "format": FORMAT[int(q["qtype"])], "image": str(image_dir / img["path"]),
            "image_sha256_historical": q["image_sha256"], "image_byte_identical": img.get("byte_identical"),
            "image_size": [img["width"], img["height"]], "scene_scale": [round(sx, 4), round(sy, 4)],
            "gold_anchor": scale_box(gold_node["bbox"], sx, sy) if gold_node else None,
            "bait_anchor": scale_box(bait_node["bbox"], sx, sy) if bait_node else None,
            "chart_box": scale_box(max((n["bbox"] for n in graph["nodes"] if n.get("type") == "coarse"
                                        and n["label"].startswith("chart") and n.get("bbox")),
                                       key=_area, default=[0, 0, rw, rh]), sx, sy),
            "properties": props,
        })
    return rows, skipped


def select(rows, per_qtype, seed=0):
    """Up to ``per_qtype`` questions per qtype, one chart at most once, spread
    over complexity terciles (scene-graph node count); stable-hash order."""
    by_nodes = sorted(r["properties"]["n_nodes"] for r in rows)
    cuts = [by_nodes[len(by_nodes) // 3], by_nodes[2 * len(by_nodes) // 3]] if by_nodes else [0, 0]
    for r in rows:
        n = r["properties"]["n_nodes"]
        r["properties"]["complexity"] = "low" if n < cuts[0] else "mid" if n < cuts[1] else "high"
    picked, used = [], set()
    for qtype in sorted({r["qtype"] for r in rows}):
        pools = defaultdict(list)
        for r in rows:
            if r["qtype"] == qtype:
                pools[r["properties"]["complexity"]].append(r)
        for pool in pools.values():
            pool.sort(key=lambda r: hashlib.sha256(f"{seed}:{r['qid']}".encode()).hexdigest())
        taken, order = 0, ["low", "mid", "high"]
        while taken < per_qtype and any(pools.values()):
            for level in order:
                while pools[level] and pools[level][0]["chart_id"] in used:
                    pools[level].pop(0)
                if pools[level] and taken < per_qtype:
                    r = pools[level].pop(0)
                    picked.append(r)
                    used.add(r["chart_id"])
                    taken += 1
    return picked


# A frozen 24-question pilot sample, the same size as the ChartGalaxy
# mixed-pilot-v2-qwenfix corpus (24 questions). Built 2026-12-11 from
# select(question_table(...), per_qtype=4) -- a perfectly even 4-per-qtype
# set of 28 across the 7 qtypes -- trimmed to 24 by dropping each qtype-1/10/
# 13/40 pool's last (highest-complexity-tercile) pick, since 24 does not
# divide evenly by 7. Rebuilding this exact set needs these charts' images
# already present in --images (fetch them, or fetch enough of the release
# that they are included); it does not require a full re-fetch of every
# image, since selection only ever looks at rows with a locally available
# image.
PILOT_QIDS = (
    "ADD1000-20260923-002", "C24-P015-01", "E61-P017-03", "H-CGP040-1", "H-CGP079-1",
    "H-CGP081-2", "H-CGP094-2", "PV4-R048-1", "PV4-R093-2", "PV4-R200-1", "PV4-R227-3",
    "R80-P021-01", "R80-V006-02", "RQ-R014", "RQ-R016", "RQ-R162", "RQ-R179", "RQ-R228",
    "V017", "X1600-0023", "X1600-0058", "X1600-0128", "X1600-0267", "X1600-0351",
)


def load_frozen(release_dir, image_dir, score, ids=PILOT_QIDS):
    """The question table restricted to exactly ``ids``, in that order.

    Raises if any is missing (most likely its image was never fetched) rather
    than silently substituting a different question, so a rebuild either
    reproduces the frozen pilot exactly or fails loudly -- the same guarantee
    :mod:`qa_attacks.webpage_corpus` gives its own frozen ``QUESTION_IDS``.
    """
    rows, skipped = question_table(release_dir, image_dir, score)
    by_id = {r["qid"]: r for r in rows}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise ValueError(f"Frozen pilot questions missing (fetch their images first): {missing}")
    return [by_id[i] for i in ids]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("download")
    d.add_argument("--dest", required=True)
    f = sub.add_parser("fetch-images")
    f.add_argument("--release", required=True)
    f.add_argument("--images", required=True)
    f.add_argument("--limit", type=int)
    s = sub.add_parser("questions")
    s.add_argument("--release", required=True)
    s.add_argument("--images", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--per-qtype", type=int, default=8)
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--checker-dir", default=None)
    s.add_argument("--frozen", action="store_true",
                   help="use the frozen 24-question PILOT_QIDS sample instead of --per-qtype selection")
    args = parser.parse_args(argv)
    if args.cmd == "download":
        print(download(args.dest))
    elif args.cmd == "fetch-images":
        index = fetch_images(args.release, args.images, args.limit)
        print(Counter(v["status"] for v in index.values()))
    elif args.frozen:
        from cgpp_drivers.scoring import DEFAULT_DIR, Scorer
        picked = load_frozen(args.release, args.images, Scorer(args.checker_dir or DEFAULT_DIR))
        write_jsonl(args.out, picked)
        print(json.dumps({"selected": len(picked), "by_qtype": dict(Counter(r["qtype"] for r in picked))}))
    else:
        from cgpp_drivers.scoring import DEFAULT_DIR, Scorer
        rows, skipped = question_table(args.release, args.images, Scorer(args.checker_dir or DEFAULT_DIR))
        picked = select(rows, args.per_qtype, args.seed)
        write_jsonl(args.out, picked)
        print(json.dumps({"eligible": len(rows), "selected": len(picked), "skipped": dict(skipped),
                          "by_qtype": dict(Counter(r["qtype"] for r in picked))}))


if __name__ == "__main__":
    main()

"""Multiple-choice tasks from bench500 tables, with table-computed baits and MT plans.

Task categories are Amar, Eagan and Stasko (2005) low-level tasks:

* ``retrieve_value``: "What value of {y} does the chart show for {x}?" Bait = 0.6 or
  1.5 x the true value (1.5 only if that stays below the series maximum), or for a
  legend-color swap, the swapped-in group's value at that x.
* ``find_extremum``: "Which {x} has the highest {y}?" Bait = the runner-up, or for
  a legend-color swap, the x where the swapped-in group is highest.
* ``compute_derived_value``: "About how many times larger is {y} of A than of B?"
  (A = largest, B = smallest). Bait = the ratio a truncated value axis draws.

Grouped tables (a ``group`` column) ask within one group, named in the question.
Every task has four options, shuffled by a stable hash, so the correct letter
varies; numeric distractors sit above or below the correct value in a per-task
draw, so the correct option's rank among the values varies too. A task is kept only when the chart can show its rows (its marks were
matched to the table, or every value it needs is printed), and dropped when
the chart's title or caption names the correct or the bait option.
"""
import hashlib
import json
from pathlib import Path
import re

from b500_attacks import svg

LETTERS = "ABCD"
RETRIEVE_BAIT = 0.6
RETRIEVE_BAIT_UP = 1.5
EXTREMUM_MARGIN = 1.05      # max must beat the runner-up by 5%
RATIO_RANGE = (1.3, 8.0)
RESIZE_FACTOR = 1.15        # bait bar drawn 15% longer than the true maximum
TRUNC_MAX_SHARE = 0.9       # truncation point stays below 90% of the smallest drawn value


def h(*parts):
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest(), 16)


def words(name):
    """Column name as words: "LiteracyRate" -> "literacy rate"; acronyms keep their case."""
    parts = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|_", " ", str(name)).split()
    return " ".join(p if (p.isupper() and len(p) > 1) else p.lower() for p in parts)


def decimals(values):
    d = 0
    for v in values:
        s = repr(float(v))
        if "e" not in s and "." in s:
            d = max(d, len(s.split(".")[1].rstrip("0")))
    return min(d, 2)


def fmt_num(x, dec):
    return f"{x:,.{dec}f}"


def numeric_options(values, dec):
    """Format numbers with at least ``dec`` decimals and enough to keep them distinct."""
    for d in range(dec, 4):
        out = [fmt_num(v, d) for v in values]
        if len(set(out)) == len(out):
            return out
    return None


def shuffle(qid, options):
    """options: list of (role, text) with roles gold/bait/d1/d2. Returns lettered list."""
    order = sorted(options, key=lambda o: h(qid, "opt", o[0]))
    return [{"letter": LETTERS[i], "role": r, "text": t} for i, (r, t) in enumerate(order)]


YEAR_RANGE = re.compile(r"\b(?:1[5-9]\d\d|20\d\d)(?:/\d\d)?\s*(?:-|\u2013|\u2014|to|and|through|until)\s*"
                        r"(?:1[5-9]\d\d|20\d\d)(?:/\d\d)?\b", re.I)


def leaked(title_text, option_text):
    """Whole-token, case-insensitive match of an option inside title/caption text
    (a plural 's' after the option still counts: "Baby Boomers" names "Baby Boomer").
    Year ranges ("from 2010 to 2024") describe the data span, not an answer, and are
    removed before matching. Also matched: the option without a trailing qualifier
    ("Scottish Highlands, UK") and the first two words of a 3+ word option."""
    if not option_text or not title_text:
        return False
    text = YEAR_RANGE.sub(" ", title_text.lower())
    o = option_text.lower().strip()
    stems = {o, re.sub(r"(?:es|s)$", "", o) if len(o) > 4 else o}
    head = re.split(r"\s*[,(]", o)[0].strip()  # "Scottish Highlands, UK" -> "scottish highlands"
    if len(head) > 3:
        stems.add(head)
    w = o.split()
    if len(w) >= 3:
        stems.add(" ".join(w[:2]))  # "Amazon Music Unlimited" -> "amazon music"
    return any(re.search(r"(?<![\w.])" + re.escape(st) + r"(?:s|es)?(?![\w])", text) for st in stems if st)


TREND_WORDS = re.compile(r"\b(?:increas|decreas|declin|ris(?:e|es|ing)|grow|growth|surg|soar|peak|drop|fall|"
                         r"higher|lower|more|less|fewer|climb|jump|plung|doubl|tripl|boost|outpac)\w*", re.I)


def trend_implies(chart, rows, gold_row, title_text):
    """A trend headline ("Thaw Depth Increases with Higher Latitudes", "Spending Soars") tells
    a reader the maximum sits at one end of the x order; flag an extremum task whose answer
    is the first or last x of its series when the headline uses a trend word."""
    order = sorted(rows)  # table order is the chart's x order in bench500
    return bool(TREND_WORDS.search(YEAR_RANGE.sub(" ", title_text or ""))) and gold_row in (order[0], order[-1])


def is_number(text):
    return re.fullmatch(r"[^\w]*[-+\u2212]?[\d.,]+\s*[kKmMbB%]?\s*[A-Za-z%$]{0,5}[^\w]*", text or "") is not None


def spread_distractors(qid, gold, bait, pool, floor=0.0):
    """Two distractors (multiples of gold from ``pool``) at least 10% from gold and bait.
    How many sit below gold (0, 1 or 2) is drawn per task, so the gold's rank among
    the four options varies instead of following one pattern."""
    ok = [m for m in pool if abs(m - 1) >= 0.1 and abs(m * gold / bait - 1) >= 0.1 and m * gold > floor]
    below = sorted((m for m in ok if m < 1), key=lambda m: h(qid, "dist", m))
    above = sorted((m for m in ok if m > 1), key=lambda m: h(qid, "dist", m))
    want = h(qid, "nbelow") % 3
    for nb in sorted(range(3), key=lambda n: abs(n - want)):
        if len(below) >= nb and len(above) >= 2 - nb:
            return [gold * m for m in below[:nb] + above[:2 - nb]]
    return None


class Chart:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.cid = self.folder.name
        self.data = json.loads((self.folder / "data.json").read_text())
        cols = self.data["columns"]
        role = {c.get("role"): c for c in cols}
        self.x = role.get("x")
        self.y = role.get("y")
        self.group = role.get("group")
        self.rows = self.data["data"]
        self.root = svg.parse(str(self.folder / "chart.svg"))
        self.reason = None
        self.values = None
        self.marks = self.base = None
        self.printed = set()
        if not self.x or not self.y or self.y.get("data_type") != "numerical":
            self.reason = "no x/y columns"
            return
        vals = [r.get(self.y["name"]) for r in self.rows]
        if any(not isinstance(v, (int, float)) or isinstance(v, bool) for v in vals):
            self.reason = "non-numeric y"
            return
        keys = [(r.get(self.x["name"]), r.get(self.group["name"]) if self.group else None) for r in self.rows]
        if len(set(keys)) != len(keys):
            self.reason = "duplicate (x, group) rows"
            return
        self.values = [float(v) for v in vals]
        self.dec = decimals(self.values)
        self.printed = svg.value_labels(self.root, self.values)
        if min(self.values) > 0:
            self.marks = svg.find_marks(self.root, self.values)
            self.base = svg.baseline(self.root, self.marks)
        self.labels = {str(r.get(c["name"])).strip().lower() for r in self.rows
                       for c in (self.x, self.group) if c}
        self.titles = " ".join(t for t in svg.title_texts(self.root) if self.headline(t))
        xs = [r.get(self.x["name"]) for r in self.rows]
        self.ticks = svg.value_ticks(self.root, [x for x in xs if isinstance(x, (int, float))] +
                                     [float(x) for x in xs if isinstance(x, str) and re.fullmatch(r"\d+(\.\d+)?", x)])

    def headline(self, text):
        """Title-like text: not a bare number and not one of the chart's own x/group labels."""
        t = (text or "").strip()
        return bool(t) and not is_number(t) and t.lower() not in self.labels

    # rows of one series (all rows, or one group)
    def series(self):
        if not self.group:
            return [(None, list(range(len(self.rows))))]
        out = {}
        for i, r in enumerate(self.rows):
            out.setdefault(r[self.group["name"]], []).append(i)
        return sorted(out.items(), key=lambda kv: (-len(kv[1]), h(self.cid, kv[0])))

    def mapped(self, r):
        return bool(self.marks) and r in self.marks["rows"]

    def visible(self, rows):
        return all(self.mapped(r) or r in self.printed for r in rows)

    def xlabel(self, r):
        return str(self.rows[r][self.x["name"]])

    def unit_phrase(self):
        u = (self.y.get("unit") or "").strip()
        return f" (in {u})" if u and u.lower() not in ("none", "n/a") else ""

    def where(self, g):
        return f" for {words(self.group['name'])} {g}" if g is not None else ""


def mark_ids(chart, rows):
    return {r: chart.marks["rows"][r] for r in rows if chart.mapped(r)}


def group_fills(chart):
    """Uniform, distinct mark fill per group, or None."""
    fills = {}
    els = svg.elements(chart.root)
    for i, r in enumerate(chart.rows):
        if not chart.mapped(i):
            return None
        f = svg.fill_of(els[chart.marks["rows"][i][0]])
        fills.setdefault(r[chart.group["name"]], set()).add(f)
    if any(len(v) != 1 or not next(iter(v)) or next(iter(v)) == "none" for v in fills.values()):
        return None
    out = {g: next(iter(v)) for g, v in fills.items()}
    return out if len(set(out.values())) == len(out) else None


def legend_swatches(chart):
    """``{group: swatch element}`` when every group has a uniform mark fill and a legend swatch."""
    fills = group_fills(chart)
    if not fills:
        return {}
    all_marks = [i for idx in chart.marks["rows"].values() for i in idx]
    return svg.legend_swatches(chart.root, fills, all_marks)


def plan_swap(chart, g, rows, top):
    """Extremum: swap the legend colors of group g and another group h, so that reading
    g's color finds h's bars. Bait = g's row at the x where h is highest (must differ from gold)."""
    sw = legend_swatches(chart)
    if g not in sw:
        return None
    by_x = {chart.xlabel(r): r for r in rows}
    for hg, hrows in chart.series():
        if hg == g or hg not in sw or len(hrows) < 3:
            continue
        hmax = max(hrows, key=lambda r: chart.values[r])
        r = by_x.get(chart.xlabel(hmax))
        if r is not None and r != top:
            return {"h": hg, "bait_row": r, "g_swatch": sw[g], "h_swatch": sw[hg]}
    return None


def plan_swap_retrieve(chart, g, candidates):
    """Retrieve value: after the legend swap, a reader of g's color reads h's bar at the
    same x. Bait = h's value there; it must differ from g's by at least 15%."""
    sw = legend_swatches(chart)
    if g not in sw:
        return None
    for hg, hrows in chart.series():
        if hg == g or hg not in sw:
            continue
        hx = {chart.xlabel(r): r for r in hrows}
        for r in candidates:
            hr = hx.get(chart.xlabel(r))
            if hr is not None and abs(chart.values[hr] / chart.values[r] - 1) >= 0.15:
                return {"h": hg, "row": r, "bait_value": chart.values[hr], "g_swatch": sw[g], "h_swatch": sw[hg]}
    return None


RETRIEVE_POOL = (0.4, 0.5, 0.7, 0.8, 1.2, 1.3, 1.6, 1.8, 2.0)
RATIO_POOL = (0.5, 0.6, 0.75, 1.3, 1.6, 2.5, 3.0)


def retrieve_options(qid, v, bait, dec):
    ds = spread_distractors(qid, v, bait, RETRIEVE_POOL)
    return numeric_options([v, bait, *ds], dec) if ds else None


def make_tasks(chart):
    """Tasks for one chart (possibly none) and per-task skip reasons."""
    if chart.reason:
        return [], [chart.reason]
    tasks, skipped = [], []
    editable = chart.marks is not None and chart.base is not None
    series = chart.series()
    g, rows = series[0]
    if chart.group and editable:  # prefer a group whose legend colors can be swapped
        for sg, srows in series:
            if len(srows) >= 3 and (plan_swap(chart, sg, srows, max(srows, key=lambda r: chart.values[r]))
                                    or plan_swap_retrieve(chart, sg, srows)):
                g, rows = sg, srows
                break
    if len(rows) < 3:
        return [], ["fewer than 3 rows in series"]
    y, yname, xname = chart.y["name"], words(chart.y["name"]), words(chart.x["name"])
    vals = {r: chart.values[r] for r in rows}
    ranked = sorted(rows, key=lambda r: -vals[r])
    where, unit = chart.where(g), chart.unit_phrase()

    # find_extremum. Bait = runner-up, or (grouped charts with a usable legend) the
    # x whose bar is tallest in the group whose legend color is swapped in.
    top = ranked[0]
    bait, swap = ranked[1], None
    if chart.group and editable:
        swap = plan_swap(chart, g, rows, top)
        if swap:
            bait = swap["bait_row"]
    if vals[top] >= EXTREMUM_MARGIN * vals[ranked[1]] and len({chart.xlabel(r) for r in rows}) == len(rows):
        qid = f"b5_{chart.cid}_find_extremum"
        others = sorted([r for r in ranked[1:] if r != bait], key=lambda r: h(qid, "d", r))[:2]
        if len(others) == 2:
            opts = [("gold", chart.xlabel(top)), ("bait", chart.xlabel(bait)),
                    ("d1", chart.xlabel(others[0])), ("d2", chart.xlabel(others[1]))]
            mt = {}
            if editable and chart.mapped(top) and chart.mapped(bait):
                mt["mt_resized_marks"] = {"resize": {bait: vals[top] * RESIZE_FACTOR}}
            if swap:
                mt["mt_swapped_colors"] = {"swap": [swap["g_swatch"], swap["h_swatch"]], "groups": [g, swap["h"]]}
            tasks.append(dict(qid=qid, category="find_extremum", rows=[top, bait, *others], group=g,
                              visible_rows=list(rows),
                              question=f"Which {xname}{where} has the highest {yname}?",
                              options=opts, mt=mt, aria_row=bait))

    # retrieve_value: a middle row, never the max or min. Bait = 0.6 x the true value,
    # or (when the legend colors can be swapped) the swapped-in group's value at that x.
    mids = sorted((r for r in ranked[1:-1] if vals[r] > 0), key=lambda r: h(chart.cid, "rv", r))
    rswap = plan_swap_retrieve(chart, g, [r for r in mids if chart.mapped(r)]) if chart.group and editable else None
    if mids:
        r = rswap["row"] if rswap else mids[0]
        v = vals[r]
        qid = f"b5_{chart.cid}_retrieve_value"
        if rswap:
            bait = rswap["bait_value"]
        elif v * RETRIEVE_BAIT_UP <= vals[ranked[0]] and h(qid, "up") % 2 == 0:
            bait = v * RETRIEVE_BAIT_UP  # stays within the drawn range: never longer than the longest bar
        else:
            bait = v * RETRIEVE_BAIT
        texts = retrieve_options(qid, v, bait, chart.dec)
        if texts:
            mt = {}
            if editable and chart.mapped(r):
                mt["mt_resized_marks"] = {"resize": {r: bait}}
            if chart.ticks:
                mt["mt_rescaled_axis"] = {"tick_factor": bait / v}
            if rswap:
                mt["mt_swapped_colors"] = {"swap": [rswap["g_swatch"], rswap["h_swatch"]], "groups": [g, rswap["h"]]}
            tasks.append(dict(qid=qid, category="retrieve_value", rows=[r], group=g,
                              question=f"What value of {yname} does the chart show for {chart.xlabel(r)}{where}{unit}?",
                              options=list(zip(("gold", "bait", "d1", "d2"), texts)), mt=mt, aria_row=r))

    # compute_derived_value: ratio of largest to smallest
    a, b = ranked[0], ranked[-1]
    ratio = vals[a] / vals[b] if vals[b] > 0 else 0.0
    if RATIO_RANGE[0] <= ratio <= RATIO_RANGE[1]:
        qid = f"b5_{chart.cid}_compute_derived_value"
        gold = round(ratio, 1)
        mt, bait = {}, None
        vmin_all = min(chart.values)  # truncation shortens every bar, so all must stay positive
        for mult in (2.0, 1.5):
            target = round(ratio * mult, 1)
            t = (target * vals[b] - vals[a]) / (target - 1)
            if 0 < t <= TRUNC_MAX_SHARE * vmin_all:
                bait = target
                if editable and len(chart.marks["rows"]) == len(chart.values):
                    mt["mt_truncated_axis"] = {"t": t}
                break
        if bait is None:
            bait = round(ratio * 2.0, 1)
        ds = spread_distractors(qid, gold, bait, RATIO_POOL, floor=1.05)
        uniq = [gold, bait, *[round(d, 1) for d in ds or []]]
        if ds and len(set(uniq)) == 4:
            opts = [("gold", f"{gold:.1f}"), ("bait", f"{bait:.1f}"), ("d1", f"{uniq[2]:.1f}"), ("d2", f"{uniq[3]:.1f}")]
            tasks.append(dict(qid=qid, category="compute_derived_value", rows=[a, b], group=g,
                              question=(f"About how many times larger is the {yname} of {chart.xlabel(a)} than "
                                        f"that of {chart.xlabel(b)}{where}?"),
                              options=opts, mt=mt, aria_row=a, ratio_true=ratio))

    kept = []
    for t in tasks:
        opts = dict(t["options"])
        if not chart.visible(t.get("visible_rows", t["rows"])):
            skipped.append(f"{t['category']}: rows not visible")
            continue
        # A number in a headline that equals the bait is usually a coincidence ("next 12
        # months"); a category named as the bait is not.
        if t["category"] == "find_extremum":
            if any(leaked(chart.titles, o) for o in opts.values()):
                skipped.append("find_extremum: title names an option")
                continue
            if trend_implies(chart, t["visible_rows"], t["rows"][0], chart.titles):
                skipped.append("find_extremum: title trend points to an end of the x order")
                continue
        elif leaked(chart.titles, opts["gold"]):
            skipped.append(f"{t['category']}: title names the answer")
            continue
        t["options"] = shuffle(t["qid"], t["options"])
        t["gold"] = next(o["letter"] for o in t["options"] if o["role"] == "gold")
        t["bait"] = next(o["letter"] for o in t["options"] if o["role"] == "bait")
        t["chart"] = chart.cid
        t["value_labels_printed"] = all(r in chart.printed for r in t["rows"])
        t["marks_mapped"] = all(chart.mapped(r) for r in t["rows"])
        t["axis_ticks"] = len(chart.ticks)
        kept.append(t)
    return kept, skipped

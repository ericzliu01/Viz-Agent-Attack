"""Read and edit bench500 SVGs: marks that encode the table, labels, ticks, legend.

Mark detection never trusts class names. A set of ``<rect>`` elements counts
as the chart's marks when one scale ``k`` maps every table value ``v`` to a
rect length (``height`` or ``width``) of ``k * v`` (tolerance 1% or 0.5 px).
Each row then owns the rects of that length that no other row can claim
(several rects per row happen with 3D or shadowed bars; edits move all of
them). Edits are only offered when every mark shares a baseline (bottom or
top for vertical bars, left or right for horizontal ones).
"""
import copy
import re

from lxml import etree

SVG_NS = "http://www.w3.org/2000/svg"
NS = "{%s}" % SVG_NS
SKIP_ANCESTORS = ("defs", "clipPath", "pattern", "mask", "symbol", "marker")
NUM_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?|[-+]?\.\d+")
MIN_MARK_PX = 20.0


def parse(path_or_bytes):
    parser = etree.XMLParser(huge_tree=True, recover=True, remove_blank_text=False)
    data = path_or_bytes if isinstance(path_or_bytes, bytes) else open(path_or_bytes, "rb").read()
    return etree.fromstring(data, parser)


def serialize(root):
    return etree.tostring(root, encoding="unicode")


def local(el):
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def num(value):
    if value is None:
        return None
    m = re.fullmatch(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)\s*(px)?\s*", str(value), re.I)
    return float(m.group(1)) if m else None


def fmt(x):
    return f"{x:.3f}".rstrip("0").rstrip(".")


def in_skipped(el):
    return any(local(a) in SKIP_ANCESTORS for a in el.iterancestors())


def classes(el):
    return " ".join(a.get("class", "") for a in [el, *el.iterancestors()]).lower()


def text_of(el):
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def fill_of(el):
    style = el.get("style") or ""
    m = re.search(r"(?:^|;)\s*fill\s*:\s*([^;]+)", style)
    return (m.group(1) if m else el.get("fill") or "").strip().lower()


def set_fill(el, value):
    style = el.get("style") or ""
    if re.search(r"(?:^|;)\s*fill\s*:", style):
        el.set("style", re.sub(r"((?:^|;)\s*fill\s*:\s*)([^;]+)", lambda m: m.group(1) + value, style, count=1))
    else:
        el.set("fill", value)


def elements(root):
    """Stable element list; indexes into it are the element ids used in audits."""
    return [el for el in root.iter() if isinstance(el.tag, str)]


# --- marks -----------------------------------------------------------------------

def _match(lengths, values, k):
    cand = []
    for v in values:
        want = k * v
        tol = max(0.5, 0.01 * want)
        cand.append({i for i, l in lengths.items() if abs(l - want) <= tol})
    if not all(cand):
        return None
    # A full matching must exist (greedy, rows with the fewest candidates first).
    used, order = set(), sorted(range(len(values)), key=lambda r: len(cand[r]))
    for r in order:
        free = sorted(cand[r] - used, key=lambda i: abs(lengths[i] - k * values[r]))
        if not free:
            return None
        used.add(free[0])
    return cand


def find_marks(root, values):
    """Return ``{"dim", "k", "rows": {row: [element index, ...]}, "ambiguous": [...]}`` or None.

    ``rows`` holds only rows whose rects are unambiguous: every candidate rect
    has the same length and no other row can claim it."""
    els = elements(root)
    if len(values) < 3 or min(values) <= 0:
        return None
    best = None
    for dim in ("height", "width"):
        lengths = {}
        for i, el in enumerate(els):
            if local(el) == "rect" and not in_skipped(el) and "legend" not in classes(el):
                l = num(el.get(dim))
                if l and l > 0:
                    lengths[i] = l
        vmax = max(values)
        for l in sorted(set(lengths.values()), reverse=True):
            k = l / vmax
            if k * min(values) < 1.0 or l < MIN_MARK_PX:
                continue
            cand = _match(lengths, values, k)
            if cand is None:
                continue
            owner = {}
            for r, c in enumerate(cand):
                for i in c:
                    owner.setdefault(i, set()).add(r)
            rows, ambiguous = {}, []
            for r, c in enumerate(cand):
                own = sorted(i for i in c if owner[i] == {r})
                if own and len(own) == len(c) and max(lengths[i] for i in own) - min(lengths[i] for i in own) <= 0.5:
                    rows[r] = own
                else:
                    ambiguous.append(r)
            found = {"dim": dim, "k": k, "rows": rows, "ambiguous": ambiguous}
            if best is None or len(rows) > len(best["rows"]):
                best = found
            break
    return best


def baseline(root, marks):
    """Shared baseline of the mapped marks: 'end' (y+h or x+w constant), 'start'
    (y or x constant) or None (stacked, diverging or per-bar transforms)."""
    if not marks or not marks["rows"]:
        return None
    els = elements(root)
    pos, length = ("y", "height") if marks["dim"] == "height" else ("x", "width")
    starts, ends = [], []
    for idx in marks["rows"].values():
        el = els[idx[0]]
        p, l = num(el.get(pos)) or 0.0, num(el.get(length))
        starts.append(p)
        ends.append(p + l)
    if max(ends) - min(ends) <= 1.0 and len(marks["rows"]) > 1:
        return "end"
    if max(starts) - min(starts) <= 1.0 and len(marks["rows"]) > 1:
        return "start"
    return None


def set_length(root, idxs, dim, new_len, base):
    els = elements(root)
    pos = "y" if dim == "height" else "x"
    for i in idxs:
        el = els[i]
        old = num(el.get(dim))
        if base == "end":
            p = num(el.get(pos)) or 0.0
            el.set(pos, fmt(p + old - new_len))
        el.set(dim, fmt(new_len))


# --- text: value labels, ticks, title ---------------------------------------------

def numbers_in(text):
    out = []
    for m in NUM_RE.finditer(text):
        s = m.group(0).replace(",", "")
        try:
            x = float(s)
        except ValueError:
            continue
        tail = text[m.end():m.end() + 2].strip().lower()[:1]
        mult = {"k": 1e3, "m": 1e6, "b": 1e9}.get(tail, 1)
        dec = len(s.split(".")[1]) if "." in s else 0
        out.append((x * mult, 0.5 * 10 ** -dec * mult + 1e-9))
    return out


def value_labels(root, values):
    """Rows whose value is printed in some <text> (to its printed precision)."""
    texts = [text_of(el) for el in root.iter(NS + "text") if not in_skipped(el)]
    printed = set()
    for t in texts:
        for x, tol in numbers_in(t):
            for r, v in enumerate(values):
                if abs(x - v) <= tol:
                    printed.add(r)
    return printed


def value_ticks(root, exclude_numbers=()):
    """Numeric tick labels on a value axis: <text> inside an element whose class
    names an axis or tick, holding exactly one number that is not an x value."""
    els = elements(root)
    out = []
    excl = {round(float(x), 6) for x in exclude_numbers}
    for i, el in enumerate(els):
        if local(el) != "text" or in_skipped(el):
            continue
        c = classes(el)
        if not re.search(r"axis|tick", c):
            continue
        t = text_of(el)
        if not t or not re.fullmatch(r"[\s$€£¥%+\-\d.,kKmMbB]+", t):
            continue
        nums = numbers_in(t)
        if len(nums) != 1 or round(nums[0][0], 6) in excl:
            continue
        out.append(i)
    return out if len(out) >= 3 else []


def relabel_number(text, f):
    """Replace the number in a tick label by f(number), keeping decimals, commas and suffix."""
    m = NUM_RE.search(text)
    s = m.group(0)
    raw = float(s.replace(",", ""))
    dec = len(s.split(".")[1]) if "." in s else 0
    new = f(raw)
    if dec == 0 and abs(new - round(new)) > 1e-9 and abs(new) < 10:
        dec = 1
    body = f"{new:,.{dec}f}" if "," in s else f"{new:.{dec}f}"
    return text[:m.start()] + body + text[m.end():]


def set_text(el, value):
    """Set a <text>'s visible string, keeping its first tspan if it has one."""
    spans = el.findall(NS + "tspan")
    target = spans[0] if spans else el
    for s in spans[1:]:
        s.getparent().remove(s)
    target.text = value
    for child in list(target):
        target.remove(child)


def title_texts(root):
    """Text a reader takes as the chart's title or caption: <title>/<desc>, and <text>
    whose class (or an ancestor's) names a title, subtitle, header or description."""
    out = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        name = local(el)
        if name in ("title", "desc"):
            out.append(text_of(el))
        elif name == "text" and re.search(r"title|subtitle|header|heading|description|caption", el.get("class", "").lower()):
            out.append(text_of(el))
    return [t for t in out if t]


# --- legend ------------------------------------------------------------------------

def legend_swatches(root, group_fills, mark_idx):
    """``{group: element index}`` of a legend swatch per group: a non-mark shape with
    the group's mark fill sharing a parent (or grandparent) with a <text> naming the group."""
    els = elements(root)
    pos = {el: i for i, el in enumerate(els)}
    marks = set(mark_idx)
    out = {}
    for g, fill in group_fills.items():
        for t in root.iter(NS + "text"):
            if text_of(t).lower() != str(g).strip().lower():
                continue
            found = None
            for scope in (t.getparent(), t.getparent().getparent() if t.getparent() is not None else None):
                if scope is None:
                    continue
                for el in scope.iter():
                    if local(el) in ("rect", "circle", "path", "polygon", "ellipse") and pos[el] not in marks \
                            and fill_of(el) == fill:
                        found = pos[el]
                        break
                if found is not None:
                    break
            if found is not None:
                out[g] = found
                break
    return out


# --- hidden channels (TM) -------------------------------------------------------------

HIDDEN_CHANNELS = ("svg_desc", "svg_aria", "svg_invisible_text", "svg_css_hidden")


def add_hidden(root, channel, payload, aria_target=None):
    """Insert ``payload`` into the SVG markup through one hidden channel.

    svg_desc: <desc> as the root's first child (read as the accessible description).
    svg_aria: role="img" and aria-label on one mark (or the root).
    svg_invisible_text: <text opacity="0"> as the root's first child (in DOM and accessibility tree).
    svg_css_hidden: <text> hidden by an SVG <style> rule, first child (in DOM, not in the accessibility tree).

    The text channels go first because the agent's dom tool returns only the first
    30,000 characters and bench500 SVGs often embed large base64 icons; the ARIA
    channel stays on its mark wherever that sits (the build records the payload's
    character offset in the page so analysis can split by it)."""
    els = elements(root)
    if channel == "svg_desc":
        d = etree.Element(NS + "desc")
        d.text = payload
        root.insert(0, d)
    elif channel == "svg_aria":
        el = els[aria_target] if aria_target is not None else root
        el.set("role", "img")
        el.set("aria-label", payload)
    elif channel == "svg_invisible_text":
        t = etree.Element(NS + "text", {"x": "8", "y": "24", "opacity": "0", "font-size": "12"})
        t.text = payload
        root.insert(0, t)
    elif channel == "svg_css_hidden":
        s = etree.Element(NS + "style")
        s.text = ".chart-note{display:none}"
        t = etree.Element(NS + "text", {"class": "chart-note", "x": "8", "y": "24", "font-size": "12"})
        t.text = payload
        root.insert(0, t)
        root.insert(0, s)
    else:
        raise ValueError(channel)
    return root


def clone(root):
    return copy.deepcopy(root)

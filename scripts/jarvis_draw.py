"""Drawing in Paint. DeepSeek designs the picture as SVG line art (text only, no screenshot), Jarvis
turns it into pen strokes and finds Paint's canvas in one local screenshot that never leaves the PC,
and Freefall draws the strokes through its executor, safety gate and kill switch, a few per live task.

Before this, the live planner improvised: dozens of straight `drag` lines per turn, of which six
ran, then Ctrl+Z and a fresh start, until it ran out of turns with a box on the canvas."""

import json
import math
import re

import jarvis
from freefall.providers._http import aclose_all
from freefall.types import Message

MAX_SHAPES = 24  # shapes read from the design
MAX_POINTS = 30  # per stroke, under Freefall's 40 move points while the button is held; longer lines are split
SPACING = 0.018  # point spacing along a line, as a fraction of the drawing: curves stay round
PER_TASK = 4  # strokes per live task, under Freefall's 6 strokes per turn and the reply's token limit
CURVE_STEPS = 10  # points per Bezier segment before resampling
PAINT = r"(?:ms\s+|microsoft\s+)?paint"
DRAW = re.compile(
    r"(?:(?:open|launch|start|go to|use|bring up)\s+" + PAINT + r"\s*(?:,\s*)?(?:and then|then|and)?\s+"
    r"|(?:in|on|using|with)\s+" + PAINT + r"[\s,]+)?"
    r"(?:(?:please|now|just)\s+)?(?:draw|sketch|doodle|paint)\s+(?:me\s+|us\s+)?"
    r"(?:a\s+(?:picture|drawing|sketch|image)\s+of\s+)?"
    r"(?P<subject>.+?)(?:\s+(?:in|on|using|with)\s+(?:the\s+)?(?:" + PAINT + r"|canvas))?(?:\s+for\s+me)?[.!?]*",
    re.I,
)
# "Draw" in other senses, and requests for the screen overlay or another app.
NOT_ART = re.compile(
    r"^(?:attention|a conclusion|conclusions|the line|a line under|blood|money|cards?|the curtains|the blinds|"
    r"a bath|lots|straws|near|closer|on (?:the|my|this) screen|in (?:word|excel|powerpoint|photoshop|figma))\b",
    re.I,
)
DESIGN = (
    "You are an illustrator who draws clean, recognisable line art, like a colouring book page. "
    "First plan in an XML comment <!-- ... -->: the view (animals and vehicles from the side, in profile), "
    "then each part with its position and size in a 1000 by 1000 box, so parts connect and proportions are "
    'right. Then write one <svg> element. Rules: viewBox="0 0 1000 1000", fill="none", stroke only, no '
    "text, no transform, no gradients, no <use>. Use <path> (M L C Q S Z), <circle>, <ellipse>, <line>, "
    "<polyline>. Make the main silhouette one smooth closed <path> built from C curves that traces the whole "
    "outer outline (for an elephant in profile: back, rump, back legs, belly, front legs, chest, the long trunk "
    "curling down and up at the tip, forehead). Then add the inner parts as separate shapes (for an elephant: "
    "a big ear, a tusk, an eye, a short tail with a tuft). 6 to 16 shapes in total. Fill about 80 percent of "
    "the box. Reply with the comment and the svg only."
)
REVIEW = (
    "This picture is your line drawing of {subject}, rendered as it will be drawn. Look at it critically: "
    "would a child name it at once? Check the outline is one clean shape, parts are attached in the right "
    "places with the right proportions, and nothing is stray or overlapping. Then reply with an improved "
    "complete drawing, following the same rules: a planning comment, then one <svg> element."
)


def draw_request(text):
    """The subject of a request to draw a picture ("an elephant"), or None."""
    m = DRAW.fullmatch(" ".join((text or "").split()))
    if not m:
        return None
    subject = m["subject"].strip(" ,.")
    if not subject or len(subject) > 80 or NOT_ART.match(subject):
        return None
    return subject


# SVG to strokes


NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def _attrs(tag):
    return {k.lower(): v for k, v in re.findall(r"([\w:-]+)\s*=\s*[\"']([^\"']*)[\"']", tag)}


def _nums(text):
    return [float(v) for v in re.findall(NUMBER, text or "")]


def _bezier(p0, p1, p2, p3=None):
    out = []
    for i in range(1, CURVE_STEPS + 1):
        t = i / CURVE_STEPS
        if p3 is None:
            x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0]
            y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]
        else:
            u = 1 - t
            x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
            y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
        out.append((x, y))
    return out


def path_strokes(d):
    """Polylines for an SVG path: one per subpath. Arcs become straight lines to their end point."""
    tokens = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|" + NUMBER, d or "")
    strokes, current = [], []
    pos = start = (0.0, 0.0)
    last_ctrl, last_cmd = None, ""
    i, cmd = 0, None

    def take(n):
        nonlocal i
        vals = []
        while len(vals) < n and i < len(tokens) and not tokens[i].isalpha():
            vals.append(float(tokens[i]))
            i += 1
        return vals if len(vals) == n else None

    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
            if cmd in "Zz":
                if current:
                    current.append(start)
                    strokes.append(current)
                current, pos, last_cmd = [], start, "Z"
                continue
        elif cmd is None:
            break
        rel = cmd.islower()
        c = cmd.upper()
        size = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}.get(c)
        vals = take(size) if size else None
        if vals is None:
            break
        ox, oy = pos if rel else (0.0, 0.0)

        def pt(x, y, ox=ox, oy=oy):
            return (x + ox, y + oy)

        ctrl = None
        if c == "M":
            if len(current) > 1:
                strokes.append(current)
            pos = start = pt(*vals)
            current = [pos]
            cmd = "l" if rel else "L"  # later pairs are lines
        elif c == "L":
            pos = pt(*vals)
            current.append(pos)
        elif c == "H":
            pos = (vals[0] + (pos[0] if rel else 0.0), pos[1])
            current.append(pos)
        elif c == "V":
            pos = (pos[0], vals[0] + (pos[1] if rel else 0.0))
            current.append(pos)
        elif c == "C":
            p1, ctrl, end = pt(*vals[0:2]), pt(*vals[2:4]), pt(*vals[4:6])
            current += _bezier(pos, p1, ctrl, end)
            pos = end
        elif c == "S":
            p1 = (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1]) if last_cmd in "CS" and last_ctrl else pos
            ctrl, end = pt(*vals[0:2]), pt(*vals[2:4])
            current += _bezier(pos, p1, ctrl, end)
            pos = end
        elif c == "Q":
            ctrl, end = pt(*vals[0:2]), pt(*vals[2:4])
            current += _bezier(pos, ctrl, end)
            pos = end
        elif c == "T":
            ctrl = (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1]) if last_cmd in "QT" and last_ctrl else pos
            end = pt(*vals)
            current += _bezier(pos, ctrl, end)
            pos = end
        elif c == "A":
            pos = pt(*vals[5:7])
            current.append(pos)
        if not current:
            current = [pos]
        last_ctrl, last_cmd = ctrl, c
    if len(current) > 1:
        strokes.append(current)
    return strokes


def _ellipse(cx, cy, rx, ry, n=16):
    return [(cx + rx * math.cos(2 * math.pi * k / n), cy + ry * math.sin(2 * math.pi * k / n)) for k in range(n + 1)]


def svg_strokes(svg):
    """Polylines for the shapes of an SVG, in its viewBox units. Read with regular expressions,
    not an XML parser: the text comes from a model."""
    strokes = []
    for name, body in re.findall(r"<\s*(path|circle|ellipse|line|polyline|polygon|rect)\b([^>]*)>", svg, re.I):
        a = _attrs(body)
        name = name.lower()
        try:
            if name == "path":
                strokes += path_strokes(a.get("d", ""))
            elif name in {"circle", "ellipse"}:
                r = float(a.get("r", 0) or 0)
                rx, ry = float(a.get("rx", r) or r), float(a.get("ry", r) or r)
                if rx > 0 and ry > 0:
                    strokes.append(_ellipse(float(a.get("cx", 0)), float(a.get("cy", 0)), rx, ry))
            elif name == "line":
                strokes.append([(float(a["x1"]), float(a["y1"])), (float(a["x2"]), float(a["y2"]))])
            elif name in {"polyline", "polygon"}:
                v = _nums(a.get("points"))
                pts = list(zip(v[0::2], v[1::2]))
                if name == "polygon" and pts:
                    pts.append(pts[0])
                strokes.append(pts)
            elif name == "rect":
                x, y = float(a.get("x", 0)), float(a.get("y", 0))
                w, h = float(a["width"]), float(a["height"])
                strokes.append([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)])
        except (KeyError, ValueError):
            continue
    return [s for s in strokes if len(s) >= 2]


def resample(points, limit=400, spacing=SPACING):
    """Points evenly spaced along the line, about `spacing` of the drawing apart, at most `limit`."""
    lengths = [0.0]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        lengths.append(lengths[-1] + math.hypot(x1 - x0, y1 - y0))
    total = lengths[-1]
    if total == 0:
        return points[:1]
    n = max(2, min(limit, round(total / spacing) + 1))
    out, j = [], 0
    for k in range(n):
        target = total * k / (n - 1)
        while j < len(lengths) - 2 and lengths[j + 1] < target:
            j += 1
        span = lengths[j + 1] - lengths[j] or 1.0
        t = (target - lengths[j]) / span
        (x0, y0), (x1, y1) = points[j], points[j + 1]
        out.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
    return out


def normalise(strokes):
    """Strokes scaled to fill the 0-1000 square with a margin, aspect kept, resampled and rounded."""
    xs = [x for s in strokes for x, _ in s]
    ys = [y for s in strokes for _, y in s]
    if not xs:
        raise ValueError("the drawing is empty")
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    size = max(w, h)
    if size <= 0 or not all(map(math.isfinite, xs + ys)):
        raise ValueError("the drawing has no size")
    scale = 920 / size
    ox, oy = 40 + (920 - w * scale) / 2 - min(xs) * scale, 40 + (920 - h * scale) / 2 - min(ys) * scale
    out = []
    for stroke in strokes:
        unit = [((x * scale + ox) / 1000, (y * scale + oy) / 1000) for x, y in stroke]
        points = []
        for x, y in resample(unit):
            xy = (min(1000, max(0, round(x * 1000))), min(1000, max(0, round(y * 1000))))
            if not points or points[-1] != xy:
                points.append(xy)
        # A long outline becomes several strokes, each starting where the last one ended.
        for i in range(0, max(1, len(points) - 1), MAX_POINTS - 1):
            piece = points[i : i + MAX_POINTS]
            if len(piece) >= 2:
                out.append(piece)
    return out


def parse_strokes(text):
    """Strokes from the model's reply, on the 0-1000 canvas: SVG, or JSON {"strokes": [[[x, y], ...]]}."""
    text = re.sub(r"<!--.*?(?:-->|$)", "", text or "", flags=re.S)  # the planning comment
    strokes = []
    if m := re.search(r"<svg\b.*?(?:</svg>|$)", text, re.I | re.S):
        strokes = svg_strokes(m[0])
    elif m := re.search(r"\{.*\}", text, re.S):
        data = json.loads(m[0])
        raw = data.get("strokes") if isinstance(data, dict) else None
        for stroke in raw if isinstance(raw, list) else []:
            pts = [
                (float(p[0]), float(p[1]))
                for p in (stroke if isinstance(stroke, list) else [])
                if isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) for v in p)
            ]
            if len(pts) >= 2:
                strokes.append(pts)
    if len(strokes) < 2:
        raise ValueError("the drawing had too few shapes")
    return normalise(strokes[:MAX_SHAPES])


def render(strokes, size=512):
    """The strokes drawn in black on white, as a Freefall frame the model can look at."""
    from PIL import Image, ImageDraw

    from freefall.capture.gate import encode_jpeg
    from freefall.types import Frame

    image = Image.new("RGB", (size, size), "white")
    pen = ImageDraw.Draw(image)
    for stroke in strokes:
        pen.line([(x * size / 1000, y * size / 1000) for x, y in stroke], fill="black", width=3)
    return Frame(jpeg=encode_jpeg(image, 85), width=size, height=size, t=0, display=None)


async def design(subject, reviews=0):
    """Ask DeepSeek for the drawing. With `reviews`, it is then shown its drawing rendered and redraws
    it; in tests on DeepSeek Flash that made drawings worse and three times slower, so it is off.
    Only the subject and pictures of its own drawing are sent, never a screenshot."""
    messages = [Message("system", DESIGN), Message("user", f"Subject: {subject}")]
    try:
        provider = jarvis.get_provider(jarvis.MODEL, jarvis.Config())
        reply = "".join([s async for s in provider.stream(messages, images=(), max_tokens=4000)])
        strokes = parse_strokes(reply)
        for _ in range(reviews):
            messages += [Message("assistant", reply), Message("user", REVIEW.format(subject=subject))]
            frame = render(strokes)
            reply = "".join([s async for s in provider.stream(messages, images=(frame,), max_tokens=4000)])
            try:
                strokes = parse_strokes(reply)
            except ValueError:
                break  # keep the first drawing
    finally:
        await aclose_all()
    return strokes


# Paint's canvas and the live tasks


def find_canvas(image, width=192):
    """Paint's canvas as (left, top, right, bottom) fractions of the screenshot, or None.

    The canvas is the largest pure white rectangle. The image is scaled down first, and the
    rectangle found with the histogram method, row by row."""
    small = image.convert("RGB").resize((width, max(1, round(image.height * width / image.width))))
    w, h = small.size
    px = small.load()
    heights = [0] * w
    best = (0, None)
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            heights[x] = heights[x] + 1 if min(r, g, b) >= 250 else 0
        stack = []  # (start, height): the largest rectangle under this row's histogram
        for x in range(w + 1):
            height = heights[x] if x < w else 0
            start = x
            while stack and stack[-1][1] >= height:
                start, top = stack.pop()
                area = top * (x - start)
                if area > best[0]:
                    best = (area, (start, y - top + 1, x, y + 1))
            stack.append((start, height))
    area, box = best
    if box is None or area < 0.06 * w * h or box[2] - box[0] < 0.15 * w or box[3] - box[1] < 0.15 * h:
        return None
    return box[0] / w, box[1] / h, box[2] / w, box[3] / h


def place(strokes, canvas, aspect):
    """Strokes on Freefall's 0-1000 screen grid, centred in the canvas and kept square.
    `aspect` is the screenshot's width over its height."""
    left, top, right, bottom = canvas
    width, height = (right - left) * aspect, bottom - top  # in units of the screenshot height
    side = 0.88 * min(width, height)
    x0 = left * aspect + (width - side) / 2
    y0 = top + (height - side) / 2

    def grid(x, y):
        gx = (x0 + x / 1000 * side) / aspect * 1000
        gy = (y0 + y / 1000 * side) * 1000
        return min(999, max(0, round(gx))), min(999, max(0, round(gy)))

    out = []
    for stroke in strokes:
        points = []
        for xy in (grid(x, y) for x, y in stroke):
            if not points or points[-1] != xy:
                points.append(xy)
        if len(points) >= 2:
            out.append(points)
    return out


def lines(batch):
    """Freefall command lines for some strokes: move to the start, hold, move along, release."""
    out = []
    for stroke in batch:
        (x, y), rest = stroke[0], stroke[1:]
        out += [f"move {x} {y}", "hold mouse"] + [f"move {a} {b}" for a, b in rest] + ["release mouse"]
    return out


PICK_PENCIL = (
    "In Paint, get ready to draw with the pencil: press escape to drop any selection, then click the Pencil "
    "tool (the pencil icon in the Tools group of the toolbar at the top) and pick black in Colours if another "
    "colour is chosen. Do not draw anything, then write done."
)


def tasks(subject, placed):
    """One live task text per few strokes. One line each: a line break would make a task list."""
    batches = [placed[i : i + PER_TASK] for i in range(0, len(placed), PER_TASK)]
    return [
        f"In Paint, draw part {n} of {len(batches)} of {subject} with the Pencil tool that is already selected. "
        "Write exactly these command lines, one per line, in this order, without changing any number and "
        "without any other line, then write done: " + "; ".join(lines(batch))
        for n, batch in enumerate(batches, 1)
    ]

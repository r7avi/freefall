"""Effects engine for the Jarvis cursor: drawing primitives, the 72-effect catalog and the Director.

Pure Python and Pillow. Nothing here touches Windows, the network or real input, so the same code
draws the live effects layer, the preview window, the contact sheets and the tests. Coordinates are
physical screen pixels. Geometry is designed in 96-DPI units and multiplied by `p.s`.
"""

import math
import random
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw

THEMES = {
    "solar": dict(
        name="Solar Comet", ivory="#FFF6D1", amber="#FFB321", orange="#F45117", cyan="#5BE6FF", ink="#2B1406"
    ),
    "rubber": dict(name="Rubber Tide", coral="#FF4054", cream="#FFF0CE", ink="#1A2238", sea="#38C4CE"),
    "gale": dict(name="Spiral Gale", turq="#3BF2CE", sky="#6DCDFF", orange="#FF9738", teal="#073D47", ink="#073D47"),
    "storm": dict(
        name="Violet Storm", lilac="#C2A5FF", violet="#824BFF", blue="#51DEFF", night="#17112D", ink="#17112D"
    ),
}
ORDER = ("solar", "rubber", "gale", "storm")
ROWS = {
    1: ("idle", "Idle"),
    2: ("slow_travel", "Slow travel"),
    3: ("fast_sweep", "Fast sweep"),
    4: ("sharp_turn", "Sharp turn"),
    5: ("sudden_stop", "Sudden stop"),
    6: ("button_hover", "Button hover"),
    7: ("primary_press", "Primary press"),
    8: ("primary_release", "Primary release"),
    9: ("double_click", "Double-click"),
    10: ("right_click", "Right-click"),
    11: ("scroll", "Scroll"),
    12: ("drag", "Drag"),
    13: ("drop", "Drop"),
    14: ("typing_burst", "Typing burst"),
    15: ("word_boundary", "Confirmed word boundary"),
    16: ("search_submit", "Search submit"),
    17: ("button_activation", "Button activation"),
    18: ("verified_completion", "Verified completion"),
}
CONTINUAL = {1, 2, 3, 12}  # drawn while a condition holds, not for a fixed time


@lru_cache(maxsize=64)
def rgb(color):
    color = color.lstrip("#")
    return tuple(int(color[i : i + 2], 16) for i in (0, 2, 4))


def mix(a, b, f):
    f = min(max(f, 0.0), 1.0)
    return tuple(round(x + (y - x) * f) for x, y in zip(a, b))


def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def lerp(a, b, f):
    return a + (b - a) * f


def smooth(e0, e1, v):
    f = clamp((v - e0) / (e1 - e0)) if e1 != e0 else float(v >= e1)
    return f * f * (3 - 2 * f)


# Time curves. Each effect names the one that shapes its main motion.
CURVES = {
    "linear": lambda u: u,
    "ease_out_cubic": lambda u: 1 - (1 - u) ** 3,
    "ease_in_cubic": lambda u: u**3,
    "ease_in_out_sine": lambda u: 0.5 - 0.5 * math.cos(math.pi * u),
    "ease_out_back": lambda u: 1 + 2.70158 * (u - 1) ** 3 + 1.70158 * (u - 1) ** 2,
    "ease_out_quad": lambda u: 1 - (1 - u) ** 2,
    "ease_in_quad": lambda u: u * u,
    "spring": lambda u: 1 - math.exp(-6 * u) * math.cos(14 * u),
    "bell": lambda u: math.sin(math.pi * clamp(u)),
    "breath": lambda u: 0.5 - 0.5 * math.cos(2 * math.pi * u),
    "bounce": lambda u: abs(math.sin(3 * math.pi * u)) * (1 - u) ** 1.5,
    "speed": lambda u: u,  # continual: driven by pointer speed, not time
}
ease = {name: fn for name, fn in CURVES.items()}


def fade(u, start=0.6):
    """1 until `start`, then an eased fall to 0 at u = 1."""
    if u <= start:
        return 1.0
    return (1 - clamp((u - start) / (1 - start))) ** 1.6


def appear(u, end=0.12):
    return smooth(0, end, u)


def rot(x, y, angle):
    c, s = math.cos(angle), math.sin(angle)
    return x * c - y * s, x * s + y * c


def unit(x, y):
    d = math.hypot(x, y)
    return (x / d, y / d) if d > 1e-9 else (1.0, 0.0)


@lru_cache(maxsize=256)
def sprite(radius, color, falloff=2.2):
    """A soft radial light sprite. radius in device pixels, cached."""
    r = max(2, int(radius))
    size = r * 2 + 1
    g = Image.radial_gradient("L").resize((size, size), Image.Resampling.BILINEAR)
    g = g.point(lambda v: round(255 * clamp(1 - v / 181) ** falloff))
    img = Image.new("RGBA", (size, size), rgb(color) + (0,))
    img.putalpha(g)
    return img


@lru_cache(maxsize=1024)
def faded(radius, color, level):
    """A glow sprite at alpha level/32, cached: fades are quantized to 32 steps."""
    spr = sprite(radius, color)
    if level >= 32:
        return spr
    spr = spr.copy()
    spr.putalpha(spr.getchannel("A").point([v * level // 32 for v in range(256)]))
    return spr


class Paint:
    """One frame's drawing surface over a screen region.

    `body` is ordinary alpha-blended paint. `light` is emissive: it is added to what lies beneath,
    so glows brighten dark desktops and stay subtle on light ones. Both are drawn at `ss` times the
    device resolution and reduced once, which gives anti-aliased strokes at small sizes.
    """

    def __init__(self, left, top, width, height, scale=1.0, ss=2, quality=1.0, strength=1.0, motion=1.0):
        self.left, self.top, self.w, self.h = int(left), int(top), max(1, int(width)), max(1, int(height))
        self.s, self.ss, self.q, self.k, self.motion = scale, ss, quality, strength, motion
        size = (self.w * ss, self.h * ss)
        self.body = Image.new("RGBA", size, (0, 0, 0, 0))
        self.light = Image.new("RGBA", size, (0, 0, 0, 0))
        self.db = ImageDraw.Draw(self.body, "RGBA")
        self.dl = ImageDraw.Draw(self.light, "RGBA")
        self.marks = 0  # primitives drawn, for tests and load shedding
        self.lit = False  # anything on the light layer

    def _p(self, x, y):
        return ((x - self.left) * self.ss, (y - self.top) * self.ss)

    def _pts(self, pts):
        return [self._p(x, y) for x, y in pts]

    def _a(self, alpha):
        return max(0, min(255, round(255 * alpha * self.k)))

    def _w(self, width):
        return max(1, round(width * self.s * self.ss))

    def glow(self, x, y, radius, color, alpha=1.0):
        a = alpha * self.k
        if a <= 0.01 or radius <= 0:
            return
        spr = faded(round(radius * self.s * self.ss), color, min(32, max(1, round(a * 32))))
        px, py = self._p(x, y)
        self._glow_clipped(spr, px, py)
        self.lit = True
        self.marks += 1

    def _glow_clipped(self, spr, px, py):
        x0, y0 = round(px - spr.width / 2), round(py - spr.height / 2)
        sx, sy = max(0, -x0), max(0, -y0)
        if sx >= spr.width or sy >= spr.height or x0 + spr.width <= 0 or y0 + spr.height <= 0:
            return
        if x0 >= self.light.width or y0 >= self.light.height:
            return
        self.light.alpha_composite(spr, dest=(max(0, x0), max(0, y0)), source=(sx, sy))

    def dot(self, x, y, r, color, alpha=1.0, light=False):
        r = max(0.35, r * self.s) * self.ss
        px, py = self._p(x, y)
        (self.dl if light else self.db).ellipse((px - r, py - r, px + r, py + r), fill=rgb(color) + (self._a(alpha),))
        self.lit |= light
        self.marks += 1

    def line(self, pts, color, width=1.0, alpha=1.0, light=False):
        if len(pts) < 2:
            return
        (self.dl if light else self.db).line(
            self._pts(pts), fill=rgb(color) + (self._a(alpha),), width=self._w(width), joint="curve"
        )
        self.lit |= light
        self.marks += 1

    def poly(self, pts, color, alpha=1.0, light=False, outline=None, width=1.0):
        if len(pts) < 3:
            return
        draw = self.dl if light else self.db
        draw.polygon(self._pts(pts), fill=rgb(color) + (self._a(alpha),))
        if outline:
            draw.line(
                self._pts(pts + pts[:1]), fill=rgb(outline) + (self._a(alpha),), width=self._w(width), joint="curve"
            )
        self.lit |= light
        self.marks += 1

    def ring(self, x, y, r, color, width=1.0, alpha=1.0, a0=0.0, a1=360.0, light=False):
        r = r * self.s * self.ss
        if r <= 0.5:
            return
        px, py = self._p(x, y)
        box = (px - r, py - r, px + r, py + r)
        draw = self.dl if light else self.db
        fill = rgb(color) + (self._a(alpha),)
        if a1 - a0 >= 359.9:
            draw.ellipse(box, outline=fill, width=self._w(width))
        else:
            draw.arc(box, a0, a1, fill=fill, width=self._w(width))
        self.lit |= light
        self.marks += 1

    def taper(self, pts, w0, w1, color, alpha=1.0, light=False):
        """A stroke whose width runs from w0 at the first point to w1 at the last."""
        if len(pts) < 2:
            return
        left, right = [], []
        n = len(pts)
        for i, (x, y) in enumerate(pts):
            ax, ay = pts[max(0, i - 1)]
            bx, by = pts[min(n - 1, i + 1)]
            nx, ny = unit(by - ay, -(bx - ax))
            w = lerp(w0, w1, i / (n - 1)) * 0.5
            left.append((x + nx * w, y + ny * w))
            right.append((x - nx * w, y - ny * w))
        self.poly(left + right[::-1], color, alpha, light)

    def spark(self, x, y, dx, dy, length, color, alpha=1.0, width=1.0):
        ux, uy = unit(dx, dy)
        tail = (x - ux * length, y - uy * length)
        self.line([tail, (x, y)], color, width, alpha, light=True)
        self.glow(x, y, 2.2 + width, color, alpha * 0.8)

    def stroke(self, pts, color, width, alpha=1.0, edge="#000000", edge_alpha=0.55, glow=None):
        """A readable stroke: a thin dark edge, the colour, and an optional light halo."""
        if glow:
            self.line(pts, glow, width * 2.6, alpha * 0.5, light=True)
        self.line(pts, edge, width + 1.3, alpha * edge_alpha)
        self.line(pts, color, width, alpha)

    def compose(self, additive=True, bgra=False):
        """The frame as one premultiplied image (mode RGBa). With bgra=True its channels are in the
        B, G, R, A order UpdateLayeredWindow expects, so the bytes can be copied as they are."""
        body = self.body.reduce(self.ss) if self.ss > 1 else self.body
        light = (self.light.reduce(self.ss) if self.ss > 1 else self.light) if self.lit else None
        return compose(body, light, additive, bgra)


ALPHA_LIGHT = [round(v * 0.5) for v in range(256)]  # light also tints, so it reads on white


def compose(body, light, additive=True, bgra=False):
    """Combine the layers into one premultiplied image (mode RGBa)."""
    br, bg, bb, ba = body.convert("RGBa").split()
    if light is not None:
        lr, lg, lb, la = light.convert("RGBa").split()
        alpha = ImageChops.lighter(ba, la.point(ALPHA_LIGHT) if additive else la)
        chans = [ImageChops.add(b, l) for b, l in ((br, lr), (bg, lg), (bb, lb))]
        if not additive:
            chans = [ImageChops.darker(c, alpha) for c in chans]
    else:
        alpha, chans = ba, [br, bg, bb]
    if bgra:
        chans = chans[::-1]
    return Image.merge("RGBa", (*chans, alpha))


def to_bgra(premultiplied):
    r, g, b, a = premultiplied.split()
    return Image.merge("RGBa", (b, g, r, a)).tobytes()


def over(background, premultiplied):
    """Composite a premultiplied frame over an RGB background, the way DWM blends a layered window."""
    bg = background.convert("RGB")
    r, g, b, a = premultiplied.split()
    inv = a.point(lambda v: 255 - v)
    out = [ImageChops.add(c, ImageChops.multiply(bc, inv)) for c, bc in zip((r, g, b), bg.split())]
    return Image.merge("RGB", out)


class Effect:
    """One catalog cell: a stable ID, its trigger, geometric design, time curve, duration and cleanup rule."""

    def __init__(self, theme, row, draw, *, trigger, design, curve, duration, cleanup, reach, cost):
        self.theme, self.row, self.draw = theme, row, draw
        self.id = f"{theme}.{row:02d}.{ROWS[row][0]}"
        self.name = f"{THEMES[theme]['name']} {row:02d} {ROWS[row][1]}"
        self.trigger, self.design, self.curve, self.duration = trigger, design, curve, duration
        self.cleanup, self.reach, self.cost = cleanup, reach, cost
        self.continual = row in CONTINUAL

    def manifest(self):
        return dict(
            id=self.id,
            theme=self.theme,
            row=self.row,
            name=self.name,
            trigger=self.trigger,
            design=self.design,
            curve=self.curve,
            duration_ms=round(self.duration * 1000),
            cleanup=self.cleanup,
            continual=self.continual,
        )


CATALOG = {}
TRIGGERS = {
    1: "pointer at rest for 1.2 s (repeats every 7 s while resting; never in reduced motion)",
    2: "pointer moving at 60 to 1100 px/s",
    3: "pointer moving faster than 1100 px/s",
    4: "heading changes by more than 70 degrees within 70 ms at speed",
    5: "speed falls from above 900 px/s to below 60 px/s within 110 ms",
    6: "pointer rests on an accessible push button with known bounds",
    7: "left button down (real mouse or a Jarvis click)",
    8: "left button up with no drag",
    9: "second left press inside the Windows double-click time and rectangle",
    10: "right button up",
    11: "wheel step (vertical or horizontal), coalesced per 90 ms",
    12: "left button held and moved past the Windows drag threshold",
    13: "left button released after a drag",
    14: "text inserted in a supported, non-sensitive field with a known caret",
    15: "space typed in a supported field, or a word boundary in Jarvis's typed text",
    16: "Enter in a supported search field confirmed by focus or title change, or a direct Jarvis search",
    17: "accessibility invoke event for a push button after a click",
    18: "a Jarvis task or window change that Freefall verified",
}
CLEANUP = {
    "fixed": "removed when its duration ends; display changes retire it early",
    "condition": "fades out within its duration once its condition ends, then is removed",
}


def effect(theme, row, *, design, curve, duration, reach=60, cost=12):
    def register(fn):
        spec = Effect(
            theme,
            row,
            fn,
            trigger=TRIGGERS[row],
            design=design,
            curve=curve,
            duration=duration,
            cleanup=CLEANUP["condition" if row in CONTINUAL else "fixed"],
            reach=reach,
            cost=cost,
        )
        CATALOG[spec.id] = spec
        return fn

    return register


def find(theme, row):
    for spec in CATALOG.values():
        if spec.theme == theme and spec.row == row:
            return spec
    raise KeyError(f"{theme}.{row:02d}")


class Live:
    """One running effect. Rendering is a pure function of its fields and the time, so it is replayable."""

    __slots__ = ("spec", "t0", "x", "y", "rect", "dx", "dy", "seed", "rng", "path", "data", "end", "level", "count")

    def __init__(self, spec, t0, x, y, rect=None, dx=0.0, dy=0.0, seed=0, path=None, **data):
        self.spec, self.t0, self.x, self.y, self.rect = spec, t0, x, y, rect
        self.dx, self.dy, self.seed = dx, dy, seed
        self.rng = random.Random(seed)
        self.path = path or []
        self.data = data
        self.end = None  # when a continual effect's condition ended
        self.level = 1.0
        self.count = 1

    def progress(self, t):
        """(u, finished). Fixed effects run u 0..1 over their duration. Continual ones hold u at 0
        while their condition lasts, then run u 0..1 as they fade."""
        d = self.spec.duration
        if self.spec.continual:
            if self.end is None:
                return 0.0, False
            u = (t - self.end) / d
        else:
            u = (t - self.t0) / d
        return clamp(u), u >= 1.0

    def rand(self, i, salt=0):
        """A stable pseudo-random number in [0, 1) for particle i."""
        h = (self.seed * 73856093 ^ (i + 1) * 19349663 ^ (salt + 7) * 83492791) & 0xFFFFFFFF
        h = (h ^ (h >> 13)) * 0x5BD1E995 & 0xFFFFFFFF
        return ((h ^ (h >> 15)) & 0xFFFFFF) / 0x1000000

    def bounds(self, scale):
        r = self.spec.reach * scale
        xs, ys = [self.x], [self.y]
        if self.rect:
            xs += [self.rect[0], self.rect[2]]
            ys += [self.rect[1], self.rect[3]]
        for px, py in self.path:
            xs.append(px)
            ys.append(py)
        return (min(xs) - r, min(ys) - r, max(xs) + r, max(ys) + r)

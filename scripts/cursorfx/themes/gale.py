"""Spiral Gale: corkscrews, vortices and drifting paper flecks in turquoise, sky, warm orange and deep teal."""

import math

from ..core import CURVES, appear, clamp, effect, fade, lerp, smooth, unit
from .common import along, length, newest, offset, perimeter, resample, segment

T = "gale"
TURQ, SKY, ORANGE, TEAL, PAPER = "#3BF2CE", "#6DCDFF", "#FF9738", "#073D47", "#F4F1E4"
ease_out, ease_in, sine = CURVES["ease_out_cubic"], CURVES["ease_in_cubic"], CURVES["ease_in_out_sine"]


def wisp(p, pts, width, color, alpha):
    """A wind stroke: a thin deep-teal edge under a bright tapered line, fading at both ends."""
    if len(pts) < 2:
        return
    p.taper(pts, 0.2, width + 1.2, TEAL, alpha * 0.45)
    n = len(pts)
    half = pts[: n // 2 + 1], pts[n // 2 :]
    p.taper(half[0], 0.1, width, color, alpha)
    p.taper(half[1], width, 0.1, color, alpha)


def fleck(p, x, y, size, angle, alpha, color=PAPER):
    """A small paper fleck: a skewed quad that tumbles as `angle` turns."""
    c, s = math.cos(angle), math.sin(angle)
    w, h = size * p.s, size * 0.45 * p.s * (0.4 + 0.6 * abs(math.cos(angle * 1.7)))
    pts = [
        (x + dx * c - dy * s, y + dx * s + dy * c)
        for dx, dy in ((-w, -h), (w, -h * 0.6), (w * 0.8, h), (-w * 0.9, h * 0.7))
    ]
    p.poly(pts, color, alpha, outline=TEAL, width=0.6)


def spiral(cx, cy, r0, r1, a0, turns, n=40):
    return [
        (
            cx + lerp(r0, r1, f) * math.cos(a0 + turns * math.tau * f),
            cy + lerp(r0, r1, f) * math.sin(a0 + turns * math.tau * f),
        )
        for f in (i / n for i in range(n + 1))
    ]


@effect(
    T,
    1,
    design="the three air vanes precess as faint arcs around the still tip, a quarter turn per breath",
    curve="ease_in_out_sine",
    duration=0.45,
    reach=36,
    cost=5,
)
def idle(p, e, u, age):
    a = (1 - u) * appear(age / 2.4, 0.15) * (1 - smooth(0.8, 1.0, age / 2.4))
    turn = sine(clamp(age / 2.4)) * math.pi / 2
    for i in range(3):
        ang = turn + i * math.tau / 3
        r = (15 + 2 * i) * p.s
        arc = [
            (e.x + 6 * p.s + r * math.cos(ang + k * 0.06), e.y + 8 * p.s + r * math.sin(ang + k * 0.06))
            for k in range(12)
        ]
        wisp(p, arc, 1.6, TURQ if i != 1 else SKY, 0.8 * a)


@effect(
    T,
    2,
    design="two fine ribbons braid around the path, crossing every 26 px",
    curve="speed",
    duration=0.14,
    reach=12,
    cost=8,
)
def slow_travel(p, e, u, age):
    if len(e.path) < 2:
        return
    pts = resample(newest(e.path, 170 * p.s), 3 * p.s)
    a = 1 - u
    n = len(pts)
    left = offset(pts, 1)
    for k, color in ((0, TURQ), (1, SKY)):
        ribbon = []
        for i, ((x, y), (lx, ly)) in enumerate(zip(pts, left)):
            f = i / max(1, n - 1)
            amp = 3.4 * p.s * math.sin(math.pi * f)
            phase = math.sin(i * 3 * p.s / (26 * p.s) * math.tau + k * math.pi + age * 4)
            ribbon.append((x + (lx - x) * amp * phase, y + (ly - y) * amp * phase))
        wisp(p, ribbon, 1.4, color, a * 0.95)


@effect(
    T,
    3,
    design="a hollow air tunnel of rings stretches behind the tip and sheds curled streamers from its rim",
    curve="speed",
    duration=0.16,
    reach=26,
    cost=18,
)
def fast_sweep(p, e, u, age):
    if len(e.path) < 3:
        return
    a = (1 - u) * (0.6 + 0.4 * e.level)
    pts = resample(newest(e.path, 230 * p.s), 4 * p.s)
    total = length(pts)
    n = len(pts)
    normals = offset(pts, 1)
    for side in (1, -1):
        wall = []
        for i, (x, y) in enumerate(pts):
            f = i / max(1, n - 1)
            q = normals[i]
            r = (3 + 9 * (1 - f)) * p.s * side
            wall.append((x + (q[0] - x) * r, y + (q[1] - y) * r))
        wisp(p, wall, 1.2, SKY if side > 0 else TURQ, a * 0.85)
    for k in range(6):
        f = (k + 0.5) / 6
        (x, y), (tx, ty) = along(pts, f)
        r = (3 + 9 * (1 - f)) * p.s
        nx, ny = -ty, tx
        ellipse = [
            (
                x + nx * r * math.cos(t) + tx * r * 0.35 * math.sin(t),
                y + ny * r * math.cos(t) + ty * r * 0.35 * math.sin(t),
            )
            for t in (i * math.tau / 16 for i in range(17))
        ]
        p.line(ellipse, TURQ if k % 2 else SKY, 1.0, a * (0.3 + 0.6 * f))
    for side in (1, -1):
        rim = offset(pts, side * 10 * p.s)
        (x, y), (tx, ty) = along(rim, 0.25)
        curl = spiral(x, y, 1 * p.s, 6 * p.s, math.atan2(ty, tx) + side, 0.8 * side, 14)
        wisp(p, curl, 1.2, SKY, a * 0.8)
    p.glow(*pts[-1], 6, TURQ, 0.4 * a * clamp(total / (80 * p.s)))


@effect(
    T,
    4,
    design="a small eddy curls off the outside of the corner and drifts back along the old heading",
    curve="ease_out_cubic",
    duration=0.32,
    reach=36,
    cost=6,
)
def sharp_turn(p, e, u, age):
    old, new = e.data.get("old", 0.0), e.data.get("new", 1.0)
    turn = (new - old + math.pi) % math.tau - math.pi
    side = -math.copysign(1, turn)
    g = ease_out(u)
    drift = 8 + 10 * g
    cx = e.x - math.cos(old) * drift * p.s * p.motion + math.cos(old + side * math.pi / 2) * 6 * p.s
    cy = e.y - math.sin(old) * drift * p.s * p.motion + math.sin(old + side * math.pi / 2) * 6 * p.s
    swirl = spiral(cx, cy, 7 * p.s * (1 - 0.4 * g), 1.5 * p.s, old + u * 6 * side, 1.2 * side, 30)
    wisp(p, swirl, 1.6, TURQ, fade(u, 0.5))


@effect(
    T,
    5,
    design="the trailing ribbon coils into a tiny whirlpool behind the tip that spins down to nothing",
    curve="ease_in_cubic",
    duration=0.32,
    reach=30,
    cost=6,
)
def sudden_stop(p, e, u, age):
    dx, dy = unit(e.dx, e.dy)
    cx, cy = e.x - dx * 10 * p.s, e.y - dy * 10 * p.s
    shrink = 1 - ease_in(u)
    pool = spiral(cx, cy, 8 * shrink * p.s + 0.5, 0.5, u * 9, 2.2, 44)
    wisp(p, pool, 1.4, SKY, 1 - u * 0.6)
    p.dot(cx, cy, 1.2 * shrink + 0.3, ORANGE, 1 - u)


@effect(
    T,
    6,
    design="two air curls trace opposite corners of the button, top-left and bottom-right",
    curve="ease_in_out_sine",
    duration=0.36,
    reach=14,
    cost=6,
)
def button_hover(p, e, u, age):
    l, t, r, b = e.rect
    g = sine(clamp(u / 0.7))
    a = fade(u, 0.6)
    pad = 3 * p.s
    rad = min(10 * p.s, (b - t) / 2)
    corners = [((l - pad + rad, t - pad + rad), 180), ((r + pad - rad, b + pad - rad), 0)]
    for (cx, cy), a0 in corners:
        arc = [
            (cx + rad * math.cos(math.radians(a0 + d)), cy + rad * math.sin(math.radians(a0 + d)))
            for d in range(-40, 131, 10)
        ]
        run = [(arc[-1][0] + (12 * f * (1 if a0 == 180 else -1)) * p.s, arc[-1][1]) for f in (0.5, 1.0)]
        path = arc + run
        wisp(p, segment(path, 0, g, 18), 1.6, TURQ, a)
        hx, hy = along(path, g)[0]
        p.glow(hx, hy, 3, SKY, a)


@effect(
    T,
    7,
    design="a two-turn spiral tightens around the hotspot as the button goes down",
    curve="ease_in_cubic",
    duration=0.15,
    reach=24,
    cost=5,
)
def primary_press(p, e, u, age):
    g = ease_in(u)
    r0 = (16 - 10 * g) * p.s
    pts = spiral(e.x, e.y, r0, 1.5 * p.s, -u * 5, 2.0, 46)
    wisp(p, pts, 1.3, TURQ, 0.5 + 0.5 * g)


@effect(
    T,
    8,
    design="a curved gust fans out from the tip in five strokes that lengthen and evaporate",
    curve="ease_out_cubic",
    duration=0.28,
    reach=34,
    cost=8,
)
def primary_release(p, e, u, age):
    g = ease_out(u)
    a = fade(u, 0.45)
    for i in range(5):
        ang = -math.pi / 2 - 0.9 + i * 0.45
        r0, r1 = (4 + 8 * g) * p.s, (8 + 18 * g) * p.s
        stroke = [
            (e.x + math.cos(ang + 0.25 * f) * lerp(r0, r1, f), e.y + math.sin(ang + 0.25 * f) * lerp(r0, r1, f))
            for f in (k / 8 for k in range(9))
        ]
        wisp(p, stroke, 1.3, SKY if i % 2 else TURQ, a)


@effect(
    T,
    9,
    design="two counter-rotating spirals weave together and tie into a figure-eight knot",
    curve="ease_in_out_sine",
    duration=0.38,
    reach=30,
    cost=8,
)
def double_click(p, e, u, age):
    g = sine(clamp(u / 0.7))
    a = fade(u, 0.7)
    for side in (-1, 1):
        cx = e.x + side * 7 * (1 - g) * p.s
        pts = spiral(cx, e.y - 3 * p.s, 9 * p.s, 2 * p.s, side * u * 6, 1.3 * side, 30)
        wisp(p, pts, 1.3, TURQ if side < 0 else SKY, a)
    if g > 0.6:
        k = (g - 0.6) / 0.4
        knot = [
            (e.x + 9 * p.s * math.sin(t), e.y - 3 * p.s + 5 * p.s * math.sin(2 * t))
            for t in (i * math.tau / 40 for i in range(41))
        ]
        wisp(p, knot, 1.6, ORANGE, a * k)


@effect(
    T,
    10,
    design="a narrow paper fan unfolds towards the free side in seven slats, then folds shut",
    curve="bell",
    duration=0.34,
    reach=34,
    cost=8,
)
def right_click(p, e, u, age):
    sx, sy = e.data.get("side", (-1, -1))
    base = math.atan2(sy, sx)
    open_ = CURVES["bell"](u)
    a = fade(u, 0.7)
    for i in range(7):
        ang = base + (i - 3) * 0.16 * open_
        r = 18 * p.s * (0.5 + 0.5 * open_)
        tip = (e.x + math.cos(ang) * r, e.y + math.sin(ang) * r)
        side_a = (e.x + math.cos(ang - 0.07) * r * 0.9, e.y + math.sin(ang - 0.07) * r * 0.9)
        p.poly([(e.x, e.y), side_a, tip], PAPER if i % 2 else SKY, 0.75 * a, outline=TEAL, width=0.6)


@effect(
    T,
    11,
    design="stacked wind rings beside the pointer flow in the scroll direction, one ring per wheel step",
    curve="linear",
    duration=0.3,
    reach=40,
    cost=6,
)
def scroll(p, e, u, age):
    sign = -e.data.get("sign", 1)
    horizontal = e.data.get("h", False)
    n = min(5, 2 + e.count)
    for i in range(n):
        f = (u + i / n) % 1.0
        off = (f - 0.5) * 30 * p.s * sign * p.motion
        cx, cy = (e.x + 16 * p.s, e.y + off) if not horizontal else (e.x + off, e.y + 18 * p.s)
        w, h = (6 * p.s, 2.2 * p.s) if not horizontal else (2.2 * p.s, 6 * p.s)
        ring = [(cx + w * math.cos(t), cy + h * math.sin(t)) for t in (k * math.tau / 18 for k in range(19))]
        p.line(ring, TURQ if i % 2 else SKY, 1.1, math.sin(math.pi * f) * (1 - u * 0.5))


@effect(
    T,
    12,
    design="a trailing windsock follows the drag, its cone twisting as the path changes direction",
    curve="speed",
    duration=0.22,
    reach=20,
    cost=10,
)
def drag(p, e, u, age):
    if len(e.path) < 3:
        return
    a = 1 - u
    pts = resample(newest(e.path, 90 * p.s), 3 * p.s)
    n = len(pts)
    left = offset(pts, 1)
    stripes = []
    for i, ((x, y), (lx, ly)) in enumerate(zip(pts, left)):
        f = 1 - i / max(1, n - 1)
        r = (2 + 7 * (1 - f)) * p.s
        twist = math.sin(f * 5 + age * 6)
        stripes.append(((x + (lx - x) * r, y + (ly - y) * r), (x - (lx - x) * r * twist, y - (ly - y) * r * twist)))
    cone = [s[0] for s in stripes] + [s[1] for s in reversed(stripes)]
    p.poly(cone, TURQ, 0.35 * a, outline=TEAL, width=0.8)
    for i in range(0, n, max(1, n // 4)):
        p.line([stripes[i][0], stripes[i][1]], ORANGE if (i // max(1, n // 4)) % 2 else PAPER, 1.4, 0.8 * a)


@effect(
    T,
    13,
    design="loose paper flecks land around the tip on a closing spiral and settle flat",
    curve="ease_out_cubic",
    duration=0.36,
    reach=36,
    cost=8,
)
def drop(p, e, u, age):
    g = ease_out(u)
    a = fade(u, 0.65)
    for i in range(7):
        a0 = i * math.tau / 7 + e.rand(i)
        r = (24 * (1 - g) + 5 + 3 * e.rand(i, 2)) * p.s
        ang = a0 + 2.2 * (1 - g)
        x, y = e.x + math.cos(ang) * r, e.y + 4 * p.s + math.sin(ang) * r * 0.45
        fleck(p, x, y, 2.4, a0 + (1 - g) * 6, a, ORANGE if i % 3 == 0 else PAPER)


@effect(
    T,
    14,
    design="short feather strokes sweep back and up from the insertion point, one per keystroke",
    curve="ease_out_cubic",
    duration=0.2,
    reach=22,
    cost=4,
)
def typing_burst(p, e, u, age):
    h = e.data.get("h", 16)
    g = ease_out(u)
    for i in range(min(3, e.count)):
        y = e.y + (h * 0.15) - i * 3 * p.s
        x0 = e.x - 2 * p.s
        stroke = [(x0 - (2 + 10 * g * f) * p.s, y - (4 * g * f * f + i) * p.s) for f in (k / 6 for k in range(7))]
        wisp(p, stroke, 1.0, TURQ if i % 2 else SKY, (1 - u) * 0.9)


@effect(
    T,
    15,
    design="a tiny spiral seed lifts off above the last insertion point and drifts up and away",
    curve="ease_out_quad",
    duration=0.36,
    reach=26,
    cost=4,
)
def word_boundary(p, e, u, age):
    h = e.data.get("h", 16)
    g = CURVES["ease_out_quad"](u)
    cx = e.x - 6 * p.s + 6 * g * p.s
    cy = e.y - h * 0.5 - 14 * g * p.s * p.motion
    seed = spiral(cx, cy, 4.5 * p.s, 0.6 * p.s, u * 8, 1.4, 22)
    wisp(p, seed, 1.1, TURQ, fade(u, 0.5))
    p.dot(cx, cy, 0.9, ORANGE, fade(u, 0.5))


@effect(
    T,
    16,
    design="a small vortex at the submit end pulls wisps in from both field edges",
    curve="ease_in_cubic",
    duration=0.44,
    reach=28,
    cost=10,
)
def search_submit(p, e, u, age):
    if e.rect:
        l, t, r, b = e.rect
        cx, cy = r - 10 * p.s, (t + b) / 2
        sources = [(l, t), (l, b), ((l + r) / 2, t), ((l + r) / 2, b)]
    else:
        cx, cy = e.x, e.y
        sources = [(cx + 30 * p.s * math.cos(k), cy + 30 * p.s * math.sin(k)) for k in (0.4, 2.0, 3.6, 5.2)]
    g = ease_in(clamp(u / 0.75))
    a = fade(u, 0.8)
    for i, (sx, sy) in enumerate(sources):
        hx, hy = lerp(sx, cx, g), lerp(sy, cy, g)
        tx, ty = lerp(sx, cx, max(0.0, g - 0.25)), lerp(sy, cy, max(0.0, g - 0.25))
        bend = (6 if i % 2 else -6) * p.s * (1 - g)
        wisp(p, [(tx, ty), ((tx + hx) / 2 + bend, (ty + hy) / 2 - bend), (hx, hy)], 1.3, SKY if i % 2 else TURQ, a)
    core = spiral(cx, cy, (3 + 6 * g) * p.s, 0.5 * p.s, u * 10, 1.6, 30)
    wisp(p, core, 1.4, TURQ, a)


@effect(
    T,
    17,
    design="two curved waves run round the button from the near edge and meet at its far edge",
    curve="ease_in_out_sine",
    duration=0.42,
    reach=14,
    cost=8,
)
def button_activation(p, e, u, age):
    loop = perimeter(e.rect, 3 * p.s, 9 * p.s, 64)
    w, h = e.rect[2] - e.rect[0], e.rect[3] - e.rect[1]
    near = (h + w / 2) / (2 * (w + h))  # bottom middle: the loop starts at the top-right corner
    g = sine(clamp(u / 0.8))
    a = fade(u, 0.75)
    for direction in (1, -1):
        head = near + direction * 0.5 * g
        lo, hi = sorted((head - direction * 0.12, head))
        pts = [along(loop, f % 1.0)[0] for f in (lo + (hi - lo) * k / 10 for k in range(11))]
        wisp(p, pts, 2.0, TURQ if direction > 0 else SKY, a)
    if g > 0.92:
        far = along(loop, (near + 0.5) % 1.0)[0]
        p.glow(*far, 6 * (1 - u) + 2, TURQ, a)


@effect(
    T,
    18,
    design="three wind strokes circle in and settle into one clean circular seal with an orange centre",
    curve="ease_out_back",
    duration=0.5,
    reach=34,
    cost=8,
)
def verified_completion(p, e, u, age):
    cx, cy = e.x, e.y - 18 * p.s
    g = CURVES["ease_out_back"](clamp(u / 0.7))
    a = fade(u, 0.8)
    r = 9 * p.s
    for i in range(3):
        a0 = i * math.tau / 3 - (1 - g) * 2.5
        rr = r * (1.6 - 0.6 * g)
        arc = [
            (cx + rr * math.cos(a0 + f * math.tau / 3 * g), cy + rr * math.sin(a0 + f * math.tau / 3 * g))
            for f in (k / 10 for k in range(11))
        ]
        wisp(p, arc, 1.6, TURQ if i != 1 else SKY, a)
    if g > 0.9:
        p.ring(cx, cy, 9, TURQ, 1.6, a)
        p.dot(cx, cy, 1.8, ORANGE, a)

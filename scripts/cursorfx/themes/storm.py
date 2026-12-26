"""Violet Storm: branching lightning, angular fragments and brief afterimages in lilac, violet, electric blue."""

import math

from ..core import CURVES, appear, clamp, effect, fade, lerp, smooth, unit
from .common import along, newest, perimeter, rect_center, resample, segment, tip_frame

T = "storm"
LILAC, VIOLET, BLUE, NIGHT, WHITE = "#C2A5FF", "#824BFF", "#51DEFF", "#17112D", "#F2EEFF"
ease_out, ease_in, sine = CURVES["ease_out_cubic"], CURVES["ease_in_cubic"], CURVES["ease_in_out_sine"]


def bolt(e, a, b, jag, parts=7, salt=0, flicker=0):
    """A jagged lightning path from a to b. Deterministic per effect seed, `flicker` reshuffles it."""
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    nx, ny = unit(-dy, dx)
    pts = [a]
    for i in range(1, parts):
        f = i / parts
        off = (e.rand(i, salt + flicker * 31) - 0.5) * 2 * jag * math.sin(math.pi * f)
        pts.append((ax + dx * f + nx * off, ay + dy * f + ny * off))
    pts.append(b)
    return pts


def zap(p, pts, width, alpha, core=WHITE, glow=VIOLET):
    """Draw lightning: violet glow, blue body, white-hot core, with a dark edge for light backgrounds."""
    p.line(pts, glow, width * 3.2, alpha * 0.45, light=True)
    p.line(pts, NIGHT, width + 1.4, alpha * 0.75)
    p.line(pts, BLUE, width, alpha)
    p.line(pts, core, max(0.5, width * 0.4), alpha)


def shard(p, x, y, size, angle, alpha, color=VIOLET):
    c, s = math.cos(angle), math.sin(angle)
    pts = [
        (x + dx * c - dy * s, y + dx * s + dy * c)
        for dx, dy in ((0, -size), (size * 0.45, 0), (0, size * 0.8), (-size * 0.35, 0.1 * size))
    ]
    p.poly([(px, py) for px, py in pts], color, alpha, outline=LILAC, width=0.7)


def diamond(cx, cy, r, angle=0.0):
    return [(cx + r * math.cos(angle + k * math.pi / 2), cy + r * math.sin(angle + k * math.pi / 2)) for k in range(4)]


@effect(
    T,
    1,
    design="a single seam of light travels from the crystal's tip down its facet line and fades at the shard",
    curve="ease_in_out_sine",
    duration=0.4,
    reach=34,
    cost=3,
)
def idle(p, e, u, age):
    a = (1 - u) * appear(age / 2.4, 0.1)
    f = sine(clamp(age / 1.8))
    seam = [
        tip_frame(p, e, 1.6, -0.6),
        tip_frame(p, e, 6.6, 10.8),
        tip_frame(p, e, 3.4, 13.4),
        tip_frame(p, e, 3.0, 21.0),
    ]
    head, _ = along(seam, f)
    tail = segment(seam, max(0.0, f - 0.3), f, 10)
    p.line(tail, BLUE, 2.6, 0.55 * a, light=True)
    p.line(tail, LILAC, 0.9, 0.85 * a)
    p.glow(*head, 7, LILAC, 0.8 * a)
    p.glow(*head, 3, WHITE, a)
    side = tip_frame(p, e, 9, 8)
    p.line([(side[0], side[1] - 6 * p.s), (side[0] + 4 * p.s, side[1])], LILAC, 1.0, 0.6 * a * math.sin(math.pi * f))


@effect(
    T,
    2,
    design="broken luminous dashes, 7 px long with 5 px gaps, align with the velocity behind the tip",
    curve="speed",
    duration=0.14,
    reach=12,
    cost=8,
)
def slow_travel(p, e, u, age):
    if len(e.path) < 2:
        return
    pts = resample(newest(e.path, 170 * p.s), 2 * p.s)
    a = 1 - u
    n = len(pts)
    step = 6
    for i in range(0, n - 4, step):
        dash = pts[i : i + 4]
        f = i / max(1, n - 1)
        p.line(dash, VIOLET, 3.0, 0.35 * a * f, light=True)
        p.line(dash, LILAC if (i // step) % 2 else BLUE, 1.3, a * (0.3 + 0.7 * f))


@effect(
    T,
    3,
    design="a forked bolt hops between recent path samples, re-striking every 50 ms with a side branch",
    curve="speed",
    duration=0.16,
    reach=30,
    cost=14,
)
def fast_sweep(p, e, u, age):
    if len(e.path) < 3:
        return
    a = (1 - u) * (0.6 + 0.4 * e.level)
    pts = resample(newest(e.path, 230 * p.s), 18 * p.s)
    flick = int(age / 0.05)
    hops = []
    for i, (x, y) in enumerate(pts):
        jag = 6 * p.s
        hops.append((x + (e.rand(i, flick) - 0.5) * jag, y + (e.rand(i, flick + 7) - 0.5) * jag))
    zap(p, hops, 1.5, a)
    if len(hops) > 3:
        k = 1 + int(e.rand(1, flick) * (len(hops) - 2))
        bx, by = hops[k]
        ang = math.atan2(hops[k][1] - hops[k - 1][1], hops[k][0] - hops[k - 1][0]) + (
            0.9 if e.rand(2, flick) > 0.5 else -0.9
        )
        end = (bx + math.cos(ang) * 16 * p.s, by + math.sin(ang) * 16 * p.s)
        zap(p, bolt(e, (bx, by), end, 4 * p.s, 4, flicker=flick), 0.8, a * 0.8)


@effect(
    T,
    4,
    design="a triangular fracture bridges the old and new paths at the corner and splinters away",
    curve="ease_out_cubic",
    duration=0.26,
    reach=40,
    cost=6,
)
def sharp_turn(p, e, u, age):
    old, new = e.data.get("old", 0.0), e.data.get("new", 1.0)
    r = 16 * p.s
    back_pt = (e.x - math.cos(old) * r, e.y - math.sin(old) * r)
    fwd = (e.x + math.cos(new) * r * 0.8, e.y + math.sin(new) * r * 0.8)
    g = ease_out(u)
    a = fade(u, 0.5)
    tri = [back_pt, (e.x, e.y), fwd]
    p.poly(tri, VIOLET, 0.25 * a)
    zap(p, tri + [back_pt], 1.0, a)
    for i in range(3):
        cx = (back_pt[0] + e.x + fwd[0]) / 3
        cy = (back_pt[1] + e.y + fwd[1]) / 3
        ang = i * math.tau / 3 + old
        shard(p, cx + math.cos(ang) * 14 * g * p.s, cy + math.sin(ang) * 14 * g * p.s, 3 * p.s, ang, a * g)


@effect(
    T,
    5,
    design="three offset crystal echoes of the pointer converge on the tip and vanish",
    curve="ease_in_cubic",
    duration=0.28,
    reach=40,
    cost=6,
)
def sudden_stop(p, e, u, age):
    dx, dy = unit(e.dx, e.dy)
    g = ease_in(u)
    for k in range(3):
        lag = (1 - g) * (10 + 9 * k) * p.s * p.motion
        ox, oy = -dx * lag + (k - 1) * 3 * p.s * (1 - g), -dy * lag
        outline = [tip_frame(p, e, x, y) for x, y in ((0, 0), (4.5, 10.4), (0.1, 13.6), (-4.1, 10.1))]
        outline = [(x + ox, y + oy) for x, y in outline]
        p.line(outline + outline[:1], LILAC if k != 1 else BLUE, 1.0, (1 - u) * (0.75 - 0.18 * k))


@effect(
    T,
    6,
    design="four short corner brackets slide inward from outside the button and lock into alignment",
    curve="ease_out_back",
    duration=0.32,
    reach=18,
    cost=6,
)
def button_hover(p, e, u, age):
    l, t, r, b = e.rect
    g = CURVES["ease_out_back"](clamp(u / 0.55))
    slide = (1 - g) * 10 * p.s * p.motion
    a = fade(u, 0.6)
    arm = min(10 * p.s, (r - l) / 4, (b - t) / 2)
    pad = 3 * p.s + slide
    for cx, cy, sx, sy in (
        (l - pad, t - pad, 1, 1),
        (r + pad, t - pad, -1, 1),
        (r + pad, b + pad, -1, -1),
        (l - pad, b + pad, 1, -1),
    ):
        pts = [(cx, cy + sy * arm), (cx, cy), (cx + sx * arm, cy)]
        p.line(pts, NIGHT, 3.2, 0.5 * a)
        p.line(pts, LILAC, 1.6, a)
        p.glow(cx, cy, 3, BLUE, a * 0.7)


@effect(
    T,
    7,
    design="a thin angular circuit of six segments closes around the tip, segment by segment",
    curve="linear",
    duration=0.15,
    reach=22,
    cost=4,
)
def primary_press(p, e, u, age):
    r = 9 * p.s
    pts = [(e.x + r * math.cos(k * math.tau / 6 + 0.3), e.y + r * math.sin(k * math.tau / 6 + 0.3)) for k in range(7)]
    closed = u * 6
    full = int(closed)
    drawn = pts[: full + 1]
    if full < 6:
        a_, b_ = pts[full], pts[full + 1]
        f = closed - full
        drawn = drawn + [(lerp(a_[0], b_[0], f), lerp(a_[1], b_[1], f))]
    zap(p, drawn, 0.9, 1.0)
    for x, y in pts[: full + 1]:
        p.dot(x, y, 0.9, WHITE, 1.0)


@effect(
    T,
    8,
    design="a short star-shaped discharge of five forks bursts from the tip and fragments into dots",
    curve="ease_out_cubic",
    duration=0.24,
    reach=34,
    cost=10,
)
def primary_release(p, e, u, age):
    g = ease_out(clamp(u / 0.5))
    a = fade(u, 0.4)
    for i in range(5):
        ang = i * math.tau / 5 - math.pi / 2 + e.rand(i) * 0.3
        end = (e.x + math.cos(ang) * 22 * g * p.s * p.motion, e.y + math.sin(ang) * 22 * g * p.s * p.motion)
        if u < 0.5:
            zap(p, bolt(e, (e.x, e.y), end, 4 * p.s, 4, salt=i), 1.0, a)
        else:
            for k in range(3):
                f = 0.4 + 0.3 * k
                p.dot(lerp(e.x, end[0], f), lerp(e.y, end[1], f), 0.9, BLUE if k % 2 else LILAC, a)


@effect(
    T,
    9,
    design="two offset diamonds slide through each other, intersect over the tip, then break into four shards",
    curve="ease_in_out_sine",
    duration=0.34,
    reach=30,
    cost=8,
)
def double_click(p, e, u, age):
    g = sine(clamp(u / 0.55))
    a = fade(u, 0.6)
    if u < 0.6:
        for side in (-1, 1):
            cx = e.x + side * 10 * (1 - g) * p.s
            d = diamond(cx, e.y - 4 * p.s, 7 * p.s)
            p.poly(d, VIOLET, 0.3 * a, outline=LILAC if side < 0 else BLUE, width=1.2)
    else:
        k = (u - 0.6) / 0.4
        for i in range(4):
            ang = i * math.pi / 2 + math.pi / 4
            shard(
                p, e.x + math.cos(ang) * 12 * k * p.s, e.y - 4 * p.s + math.sin(ang) * 12 * k * p.s, 3.2 * p.s, ang, a
            )
        p.glow(e.x, e.y - 4 * p.s, 6 * (1 - k) + 1, WHITE, a)


@effect(
    T,
    10,
    design="a hinged violet chevron opens towards the free side and splits into two parallel traces",
    curve="ease_out_cubic",
    duration=0.3,
    reach=34,
    cost=6,
)
def right_click(p, e, u, age):
    sx, sy = e.data.get("side", (-1, -1))
    base = math.atan2(sy, sx)
    g = ease_out(u)
    a = fade(u, 0.55)
    hinge = (e.x + math.cos(base) * 6 * p.s, e.y + math.sin(base) * 6 * p.s)
    opening = 0.35 + 0.5 * clamp(u / 0.4)
    arms = [
        (hinge[0] + math.cos(base + s * opening) * 14 * p.s, hinge[1] + math.sin(base + s * opening) * 14 * p.s)
        for s in (-1, 1)
    ]
    if u < 0.45:
        zap(p, [arms[0], hinge, arms[1]], 1.3, a)
    else:
        k = (u - 0.45) / 0.55
        nx, ny = math.cos(base), math.sin(base)
        for s in (-1, 1):
            shift = s * 4 * k * p.s
            trace = [
                (hinge[0] + nx * 18 * g * p.s + -ny * shift, hinge[1] + ny * 18 * g * p.s + nx * shift),
                (hinge[0] - ny * shift, hinge[1] + nx * shift),
            ]
            zap(p, trace, 1.0, a)


@effect(
    T,
    11,
    design="small stairs of light step up or down beside the pointer, one lit stair per wheel step",
    curve="linear",
    duration=0.28,
    reach=40,
    cost=5,
)
def scroll(p, e, u, age):
    sign = -e.data.get("sign", 1)
    horizontal = e.data.get("h", False)
    n = min(5, 2 + e.count)
    lit = int(u * (n + 1))
    for i in range(n):
        step = 5 * p.s
        off = (i - n / 2) * step * sign
        if not horizontal:
            x0, y0 = e.x + 13 * p.s + i * 2.5 * p.s * (-sign), e.y + off
            pts = [(x0, y0), (x0 + 6 * p.s, y0)]
        else:
            x0, y0 = e.x + off, e.y + 16 * p.s + i * 2.5 * p.s
            pts = [(x0, y0), (x0, y0 + 6 * p.s)]
        on = i == lit or i == lit - 1
        p.line(pts, BLUE if on else LILAC, 1.4, (1 - u * 0.6) * (1.0 if on else 0.35))
        if on:
            p.glow(*pts[1], 3, BLUE, 1 - u)


@effect(
    T,
    12,
    design="a segmented energy tether bends through recent drag points with bright joints",
    curve="speed",
    duration=0.2,
    reach=18,
    cost=10,
)
def drag(p, e, u, age):
    pts = resample(newest(e.path, 140 * p.s), 14 * p.s) if len(e.path) > 1 else []
    a = 1 - u
    ax, ay = e.data.get("anchor", (e.x, e.y))
    p.ring(ax, ay, 4, LILAC, 1.0, a * 0.8)
    if len(pts) < 2:
        return
    flick = int(age / 0.06)
    for i in range(len(pts) - 1):
        seg = bolt(e, pts[i], pts[i + 1], 3 * p.s, 3, salt=i, flicker=flick)
        zap(p, seg, 0.8, a * (0.4 + 0.6 * i / len(pts)))
        p.dot(*pts[i], 1.1, WHITE, a)


@effect(
    T,
    13,
    design="a small hexagonal crystal lattice assembles around the drop point, then dissolves outward",
    curve="ease_out_back",
    duration=0.36,
    reach=34,
    cost=10,
)
def drop(p, e, u, age):
    g = CURVES["ease_out_back"](clamp(u / 0.5))
    out = smooth(0.55, 1.0, u)
    a = fade(u, 0.6)
    r = 10 * p.s
    nodes = [(e.x, e.y)] + [
        (e.x + r * math.cos(k * math.pi / 3), e.y + r * math.sin(k * math.pi / 3)) for k in range(6)
    ]
    nodes = [(e.x + (x - e.x) * (g + out * 0.8), e.y + (y - e.y) * (g + out * 0.8)) for x, y in nodes]
    for k in range(1, 7):
        nxt = 1 + k % 6
        p.line([nodes[k], nodes[nxt]], LILAC, 1.0, a * (1 - out))
        p.line([nodes[0], nodes[k]], VIOLET, 0.8, a * (1 - out) * 0.8)
        p.dot(*nodes[k], 1.2, BLUE, a)


@effect(
    T,
    14,
    design="a short violet pulse races along a thin underline beneath the last characters typed",
    curve="ease_in_out_sine",
    duration=0.2,
    reach=14,
    cost=4,
)
def typing_burst(p, e, u, age):
    h = e.data.get("h", 16)
    y = e.y + h * 0.5 + 2.5 * p.s
    w = (10 + 4 * min(4, e.count)) * p.s
    g = sine(u)
    a = 1 - u
    p.line([(e.x - w, y), (e.x, y)], VIOLET, 1.0, 0.7 * a)
    hx = e.x - w + w * g
    p.line([(hx - 6 * p.s, y), (hx, y)], BLUE, 1.8, a)
    p.line([(hx - 6 * p.s, y), (hx, y)], VIOLET, 4, 0.5 * a, light=True)
    p.glow(hx, y, 4, LILAC, a)


@effect(
    T,
    15,
    design="a zigzag stitch under the word tightens and resolves into one bright point at the caret",
    curve="ease_in_cubic",
    duration=0.3,
    reach=14,
    cost=4,
)
def word_boundary(p, e, u, age):
    h = e.data.get("h", 16)
    y = e.y + h * 0.5 + 3 * p.s
    w = 26 * p.s * (1 - ease_in(clamp(u / 0.7)))
    a = fade(u, 0.75)
    if w > 1:
        zig = [(e.x - w + w * k / 8, y + (2.2 if k % 2 else -2.2) * p.s * (w / (26 * p.s))) for k in range(9)]
        zap(p, zig, 0.8, a)
    else:
        p.glow(e.x, y, 5 * (1 - u) + 2, WHITE, a)
        p.dot(e.x, y, 1.3, BLUE, a)


@effect(
    T,
    16,
    design="a scanning bolt traces the search field's border clockwise and exits at the submit corner",
    curve="ease_in_out_sine",
    duration=0.42,
    reach=26,
    cost=8,
)
def search_submit(p, e, u, age):
    a = fade(u, 0.85)
    g = sine(clamp(u / 0.8))
    if e.rect:
        loop = perimeter(e.rect, 2 * p.s, 5 * p.s, 64, start=0.5)
        corner = (e.rect[2], e.rect[3])
    else:
        loop = [
            (e.x + 22 * p.s * math.cos(t), e.y + 22 * p.s * math.sin(t)) for t in (k * math.tau / 40 for k in range(41))
        ]
        corner = (e.x + 22 * p.s, e.y + 22 * p.s)
    run = segment(loop, max(0.0, g - 0.18), g, 10)
    zap(p, run, 1.1, a)
    if g > 0.95:
        k = clamp((u - 0.76) / 0.24)
        exit_ = (corner[0] + 14 * k * p.s, corner[1] + 8 * k * p.s)
        zap(p, bolt(e, corner, exit_, 3 * p.s, 3), 1.0, a)


@effect(
    T,
    17,
    design="angular light paths connect opposite corners of the button through its middle",
    curve="ease_out_cubic",
    duration=0.36,
    reach=14,
    cost=8,
)
def button_activation(p, e, u, age):
    l, t, r, b = e.rect
    cx, cy = rect_center(e.rect)
    g = ease_out(clamp(u / 0.6))
    a = fade(u, 0.6)
    for (x0, y0), (x1, y1) in (((l, t), (r, b)), ((r, t), (l, b))):
        path = [
            (x0, y0),
            (lerp(x0, cx, 0.55), y0 + (cy - y0) * 0.2),
            (cx, cy),
            (lerp(cx, x1, 0.45), y1 - (y1 - cy) * 0.2),
            (x1, y1),
        ]
        zap(p, segment(path, 0, g, 16), 1.0, a)
        p.glow(x0, y0, 3, BLUE, a)
        if g > 0.95:
            p.glow(x1, y1, 4, WHITE, a)


@effect(
    T,
    18,
    design="a crystal facet spins a half turn above the tip, unfolds into a check mark and fades",
    curve="ease_out_back",
    duration=0.48,
    reach=36,
    cost=6,
)
def verified_completion(p, e, u, age):
    cx, cy = e.x, e.y - 20 * p.s
    spin = clamp(u / 0.45)
    a = fade(u, 0.8)
    if spin < 1:
        ang = sine(spin) * math.pi
        d = diamond(cx, cy, 7 * p.s, ang)
        p.poly(d, VIOLET, 0.6 * a, outline=LILAC, width=1.1)
        p.glow(cx, cy, 4, BLUE, a * spin)
        return
    g = ease_out(clamp((u - 0.45) / 0.35))
    check = [(cx - 7 * p.s, cy), (cx - 2 * p.s, cy + 5 * p.s), (cx + 8 * p.s, cy - 6 * p.s)]
    pts = resample(check, 1.5 * p.s)
    drawn = pts[: max(2, int(len(pts) * g))]
    zap(p, drawn, 1.5, a, glow=VIOLET)

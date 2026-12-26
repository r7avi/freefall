"""Rubber Tide: stretch, recoil, ripples and ink accents in coral, cream, ink and sea blue."""

import math

from ..core import CURVES, appear, clamp, effect, fade, lerp, smooth, unit
from .common import length, newest, offset, perimeter, rect_center, resample, segment, tip_frame

T = "rubber"
CORAL, CREAM, INK, SEA = "#FF4054", "#FFF0CE", "#1A2238", "#38C4CE"
spring, back, ease_out, bounce = CURVES["spring"], CURVES["ease_out_back"], CURVES["ease_out_cubic"], CURVES["bounce"]


def blob(p, x, y, rx, ry, angle, fill, alpha, edge=INK, rim=CREAM, n=28):
    """A cartoon blob: ink edge, colour, cream highlight."""
    c, s = math.cos(angle), math.sin(angle)
    pts = [
        (x + rx * math.cos(t) * c - ry * math.sin(t) * s, y + rx * math.cos(t) * s + ry * math.sin(t) * c)
        for t in (i * math.tau / n for i in range(n))
    ]
    p.poly(pts, fill, alpha, outline=edge, width=1.2)
    hx, hy = x - (rx * 0.35) * c + ry * 0.35 * s, y - rx * 0.35 * s - ry * 0.35 * c
    p.dot(hx, hy, max(0.6, min(rx, ry) * 0.28 / max(p.s, 0.01)), rim, alpha * 0.9)


def cord(p, pts, w0, w1, alpha, color=CORAL):
    p.taper(pts, w0 + 2.2, w1 + 2.2, INK, alpha * 0.8)
    p.taper(pts, w0, w1, color, alpha)
    if len(pts) > 3:
        p.taper(pts[len(pts) // 3 :], 0.2, max(0.4, w1 * 0.3), CREAM, alpha * 0.8)


@effect(
    T,
    1,
    design="the hollow heel ring inflates to 1.6x on a spring and settles back, with one cream glint",
    curve="spring",
    duration=0.4,
    reach=36,
    cost=4,
)
def idle(p, e, u, age):
    a = (1 - u) * appear(age / 2.4, 0.1)
    f = clamp(age / 1.6)
    swell = math.sin(math.pi * f) * (1 - 0.35 * spring(f))
    heel = tip_frame(p, e, 0.5, 15.0)
    r = 9 + 7 * swell
    p.ring(*heel, r, INK, 3.0, 0.45 * a * swell)
    p.ring(*heel, r, CORAL, 1.6, 0.9 * a * swell)
    p.ring(*heel, r + 5 * swell, SEA, 1.0, 0.5 * a * swell)
    ang = -math.pi / 4
    p.dot(heel[0] + math.cos(ang) * r * p.s, heel[1] + math.sin(ang) * r * p.s, 1.4, CREAM, a * swell)


@effect(
    T,
    2,
    design="a rounded elastic cord with a round tail cap; it thins as the path lengthens, like rubber under pull",
    curve="speed",
    duration=0.14,
    reach=12,
    cost=8,
)
def slow_travel(p, e, u, age):
    if len(e.path) < 2:
        return
    pts = resample(newest(e.path, 160 * p.s), 3 * p.s)
    pull = clamp(length(pts) / (120 * p.s))
    w = lerp(4.2, 1.6, pull)
    a = 1 - u
    cord(p, pts, w * 0.55, w, a)
    p.dot(*pts[0], w * 0.32 + 0.8, CORAL, a)


@effect(
    T,
    3,
    design="the body stretches into a long slingshot teardrop along the path, with sea speed lines peeling off",
    curve="speed",
    duration=0.16,
    reach=24,
    cost=16,
)
def fast_sweep(p, e, u, age):
    if len(e.path) < 3:
        return
    a = (1 - u) * (0.6 + 0.4 * e.level)
    pts = resample(newest(e.path, 220 * p.s), 4 * p.s)
    n = len(pts)
    widths = [math.sin(math.pi * clamp(i / (n - 1)) ** 0.7) * 9 * (0.6 + 0.5 * e.level) + 1 for i in range(n)]
    left = offset(pts, 1)
    edge_l, edge_r = [], []
    for (x, y), (lx, ly), wd in zip(pts, left, widths):
        nx, ny = lx - x, ly - y
        edge_l.append((x + nx * wd * p.s * 0.5, y + ny * wd * p.s * 0.5))
        edge_r.append((x - nx * wd * p.s * 0.5, y - ny * wd * p.s * 0.5))
    shape = edge_l + edge_r[::-1]
    p.poly(shape, CORAL, 0.75 * a, outline=INK, width=1.3)
    p.line(offset(pts[n // 4 :], 1.6 * p.s), CREAM, 1.2, 0.8 * a)
    for k, side in enumerate((1, -1)):
        start = 0.15 + 0.2 * k
        line = offset(segment(pts, start, start + 0.35, 8), side * (9 + 4 * k) * p.s)
        p.line(line, SEA, 1.1, 0.7 * a)


@effect(
    T,
    4,
    design="the tail overshoots past the corner along the old heading, then whips round to the new one on a spring",
    curve="spring",
    duration=0.3,
    reach=44,
    cost=8,
)
def sharp_turn(p, e, u, age):
    old, new = e.data.get("old", 0.0), e.data.get("new", 1.0)
    swing = (new - old + math.pi) % math.tau - math.pi
    ang = old + swing * spring(u) + math.pi  # the tail points back
    reach = 22 * (1 - u * 0.6) * p.s * p.motion
    bend = -swing * 0.5 * (1 - u)
    pts = []
    for i in range(12):
        f = i / 11
        a2 = ang + bend * f
        pts.append((e.x + math.cos(a2) * reach * f, e.y + math.sin(a2) * reach * f))
    cord(p, pts, 4.0, 0.8, 1 - u)
    p.dot(*pts[-1], 1.4, SEA, (1 - u))


@effect(
    T,
    5,
    design="the tail snaps forward into two diminishing bounces behind the tip, squashing at each contact",
    curve="bounce",
    duration=0.34,
    reach=30,
    cost=6,
)
def sudden_stop(p, e, u, age):
    dx, dy = unit(e.dx, e.dy)
    h = bounce(u)
    d = (6 + 14 * h) * p.s * p.motion
    x, y = e.x - dx * d, e.y - dy * d
    squash = 1 - h
    ang = math.atan2(dy, dx)
    blob(p, x, y, (3.5 + 2.5 * squash) * p.s, (3.5 - 1.3 * squash) * p.s, ang + math.pi / 2, CORAL, fade(u, 0.7))
    p.line([(e.x - dx * 3 * p.s, e.y - dy * 3 * p.s), (x, y)], INK, 1.0, 0.4 * (1 - u))


@effect(
    T,
    6,
    design="a soft rounded outline rises like a bubble from under the button into place, trailed by three small bubbles",
    curve="ease_out_back",
    duration=0.36,
    reach=16,
    cost=8,
)
def button_hover(p, e, u, age):
    g = back(clamp(u / 0.6))
    lift = (1 - g) * 10 * p.s * p.motion
    l, t, r, b = e.rect
    rect = (l, t + lift, r, b + lift)
    a = fade(u, 0.6) * appear(u, 0.2)
    loop = perimeter(rect, 3 * p.s, 10 * p.s, 60)
    p.line(loop, INK, 3.0, 0.35 * a)
    p.line(loop, SEA, 1.6, 0.9 * a)
    cx, _ = rect_center(e.rect)
    for i in range(3):
        f = clamp(u * 1.4 - i * 0.12)
        bx = cx + (i - 1) * 18 * p.s
        by = b + 6 * p.s - f * 14 * p.s
        p.ring(bx, by, 2 + i * 0.7, SEA, 1.0, a * (1 - f))


@effect(
    T,
    7,
    design="a flattened coral pad squashes outward at the contact point under the tip, with two ink impact ticks",
    curve="ease_out_back",
    duration=0.14,
    reach=24,
    cost=4,
)
def primary_press(p, e, u, age):
    g = back(u)
    rx, ry = (5 + 9 * g) * p.s, (5 - 2.2 * g) * p.s
    blob(p, e.x - 2 * p.s, e.y + 1 * p.s, rx, ry, -0.45, CORAL, 0.85)
    for side in (-1, 1):
        x0 = e.x - 2 * p.s + side * (rx + 2.5 * p.s) * 0.9
        y0 = e.y + 1 * p.s - side * rx * 0.42
        p.line([(x0, y0 - 2 * p.s), (x0 + side * 4 * g * p.s, y0 - 6 * p.s)], INK, 1.6, 0.9 * g)


@effect(
    T,
    8,
    design="an ink splash flies out in seven strokes, then each rebounds and rounds into a droplet",
    curve="ease_out_cubic",
    duration=0.32,
    reach=34,
    cost=10,
)
def primary_release(p, e, u, age):
    a = fade(u, 0.55)
    out = ease_out(clamp(u / 0.45))
    back_in = smooth(0.45, 1.0, u)
    for i in range(7):
        ang = i * math.tau / 7 + e.rand(i) * 0.5
        d = (4 + 18 * out * (0.7 + 0.3 * e.rand(i, 2)) - 6 * back_in) * p.s * p.motion
        x, y = e.x + math.cos(ang) * d, e.y + math.sin(ang) * d
        if u < 0.45:
            p.line(
                [(e.x + math.cos(ang) * d * 0.5, e.y + math.sin(ang) * d * 0.5), (x, y)], INK, 2.0 * (1 - out) + 0.8, a
            )
        p.dot(x, y, 1.0 + 1.2 * back_in, INK if i % 2 else CORAL, a)
    p.ring(e.x, e.y, (3 + 9 * spring(u)), CORAL, 1.4, 0.7 * a)


@effect(
    T,
    9,
    design="two impact bubbles appear either side of the tip, merge into one, then pop into a ring of droplets",
    curve="ease_in_out_sine",
    duration=0.38,
    reach=32,
    cost=10,
)
def double_click(p, e, u, age):
    m = CURVES["ease_in_out_sine"](clamp(u / 0.5))
    if u < 0.55:
        gap = 9 * (1 - m) * p.s
        r = (3.5 + 2.5 * m) * p.s
        for side in (-1, 1):
            blob(p, e.x + side * gap, e.y - 6 * p.s, r, r, 0.0, SEA, 0.55, rim=CREAM)
    pop = clamp((u - 0.5) / 0.5)
    if pop > 0:
        a = 1 - pop
        p.ring(e.x, e.y - 6 * p.s, 6 + 10 * ease_out(pop), SEA, 1.4, a)
        for i in range(8):
            ang = i * math.tau / 8
            d = (7 + 12 * ease_out(pop)) * p.s
            p.dot(e.x + math.cos(ang) * d, e.y - 6 * p.s + math.sin(ang) * d, 1.1, CREAM if i % 2 else SEA, a)


@effect(
    T,
    10,
    design="a folded ink curl peels from the tip towards the free side, rolling into a tight spiral",
    curve="ease_out_cubic",
    duration=0.32,
    reach=36,
    cost=6,
)
def right_click(p, e, u, age):
    sx, sy = e.data.get("side", (-1, -1))
    g = ease_out(u)
    a = fade(u, 0.6)
    base = math.atan2(sy, sx)
    cx = e.x + math.cos(base) * 15 * g * p.s * p.motion
    cy = e.y + math.sin(base) * 15 * g * p.s * p.motion
    spin = math.copysign(1, sx)
    pts = [(e.x, e.y)]
    for i in range(36):
        f = i / 35 * g
        r = (10 - 8 * f) * p.s
        ang = base + math.pi + spin * f * math.tau * 1.4
        pts.append((cx + math.cos(ang) * r, cy + math.sin(ang) * r))
    p.taper(pts, 3.6, 0.8, INK, a)
    p.taper(pts[:14], 1.8, 0.5, CORAL, a)
    p.dot(*pts[-1], 1.2, SEA, a)


@effect(
    T,
    11,
    design="a coil spring beside the pointer compresses along the wheel axis and rebounds once per step",
    curve="spring",
    duration=0.3,
    reach=40,
    cost=6,
)
def scroll(p, e, u, age):
    sign = e.data.get("sign", 1)
    horizontal = e.data.get("h", False)
    squeeze = math.sin(math.pi * clamp(u * 1.2)) * (1 - spring(u) * 0.3)
    length_px = (26 - 12 * squeeze) * p.s
    base = (e.x + 16 * p.s, e.y + (-4 if sign > 0 else 4) * p.s) if not horizontal else (e.x, e.y + 18 * p.s)
    pts = []
    coils = 6
    for i in range(coils * 4 + 1):
        f = i / (coils * 4)
        along_axis = (f - 0.5) * length_px * (-1 if sign > 0 else 1)
        across = math.sin(f * coils * math.tau) * 3.5 * p.s
        pts.append(
            (base[0] + across, base[1] + along_axis) if not horizontal else (base[0] + along_axis, base[1] + across)
        )
    a = fade(u, 0.7)
    p.line(pts, INK, 2.6, 0.5 * a)
    p.line(pts, CORAL, 1.3, a)
    cap = pts[0] if sign > 0 else pts[-1]
    p.dot(*cap, 1.6, SEA, a)


@effect(
    T,
    12,
    design="a sea-blue tension band stretches from a fading anchor to the pointer and thins as it lengthens",
    curve="speed",
    duration=0.22,
    reach=16,
    cost=8,
)
def drag(p, e, u, age):
    ax, ay = e.data.get("anchor", (e.x, e.y))
    a = 1 - u
    dist = math.hypot(e.x - ax, e.y - ay)
    w = clamp(1 - dist / (360 * p.s), 0.25, 1) * 5
    mid = ((ax + e.x) / 2, (ay + e.y) / 2 + min(14, dist * 0.06) * p.s)
    band = [
        (
            (1 - t) ** 2 * ax + 2 * (1 - t) * t * mid[0] + t * t * e.x,
            (1 - t) ** 2 * ay + 2 * (1 - t) * t * mid[1] + t * t * e.y,
        )
        for t in (i / 20 for i in range(21))
    ]
    p.taper(band, w + 2, w * 0.6 + 2, INK, 0.6 * a)
    p.taper(band, w, w * 0.6, SEA, 0.9 * a)
    anchor_a = a * clamp(1 - age / 1.5, 0.25, 1)
    p.ring(ax, ay, 4, INK, 2.2, anchor_a)
    p.dot(ax, ay, 2.4, CORAL, anchor_a)


@effect(
    T,
    13,
    design="a soft impact puddle spreads under the tip, then rebounds and draws back into the arrow",
    curve="spring",
    duration=0.34,
    reach=34,
    cost=6,
)
def drop(p, e, u, age):
    spread = math.sin(math.pi * clamp(u / 0.7)) * (1.0 if u < 0.7 else 0.0)
    rx = (4 + 18 * spread) * p.s
    ry = rx * 0.32
    a = fade(u, 0.6)
    blob(p, e.x + 2 * p.s, e.y + 5 * p.s, rx, ry, 0.0, CORAL, 0.55 * a)
    p.ring(e.x + 2 * p.s, e.y + 5 * p.s, (rx / p.s) * 1.25, SEA, 1.0, 0.6 * a * spread)
    if u > 0.6:
        g = (u - 0.6) / 0.4
        p.line(
            [(e.x + 2 * p.s, e.y + 5 * p.s), (e.x + 1 * p.s, e.y + (5 - 4 * g) * p.s)],
            CORAL,
            2.0 * (1 - g) + 0.5,
            1 - g,
        )


@effect(
    T,
    14,
    design="a row of ink dots bounces just beneath the baseline behind the caret, one hop per keystroke",
    curve="bounce",
    duration=0.22,
    reach=20,
    cost=4,
)
def typing_burst(p, e, u, age):
    h = e.data.get("h", 16)
    base = e.y + h * 0.5 + 2.5 * p.s
    n = min(4, e.count + 1)
    for i in range(n):
        f = clamp(u * 1.3 - i * 0.08)
        hop = bounce(f) * 4 * p.s * p.motion
        x = e.x - (3 + i * 5) * p.s
        p.dot(x, base - hop, 1.1, INK if i % 2 else CORAL, (1 - u) * (1 - i * 0.18))


@effect(
    T,
    15,
    design="three droplets slide together beneath the word and join into a flexible, wavy underline",
    curve="ease_out_back",
    duration=0.32,
    reach=12,
    cost=5,
)
def word_boundary(p, e, u, age):
    h = e.data.get("h", 16)
    y = e.y + h * 0.5 + 3 * p.s
    w = 28 * p.s
    join = back(clamp(u / 0.5))
    a = fade(u, 0.6)
    if join < 0.95:
        for i, f in enumerate((0.1, 0.5, 0.9)):
            x = e.x - w * lerp(f, 0.5, join * 0.6)
            p.dot(x, y, 1.6, CORAL if i != 1 else SEA, a)
    else:
        wave = [
            (e.x - w + w * f, y + math.sin(f * math.tau * 1.5 + u * 8) * 1.4 * p.s * (1 - u))
            for f in (i / 18 for i in range(19))
        ]
        p.line(wave, INK, 2.6, 0.5 * a)
        p.line(wave, CORAL, 1.4, a)


@effect(
    T,
    16,
    design="a rubber loop stretches along the search box, then snaps forward as a blob into the submit end",
    curve="ease_in_cubic",
    duration=0.42,
    reach=22,
    cost=8,
)
def search_submit(p, e, u, age):
    a = fade(u, 0.8)
    if e.rect:
        l, t, r, b = e.rect
        start, end = (l + 6 * p.s, b + 2 * p.s), (r - 4 * p.s, (t + b) / 2)
    else:
        start, end = (e.x - 40 * p.s, e.y + 10 * p.s), (e.x, e.y)
    stretch = clamp(u / 0.45)
    snap = CURVES["ease_in_cubic"](clamp((u - 0.45) / 0.4))
    head = (lerp(start[0], end[0], stretch * 0.3 + snap * 0.7), lerp(start[1], end[1], snap))
    tail = (lerp(start[0], head[0], snap), lerp(start[1], head[1], snap))
    band = [
        (lerp(tail[0], head[0], f), lerp(tail[1], head[1], f) + math.sin(math.pi * f) * 3 * p.s * (1 - snap))
        for f in (i / 12 for i in range(13))
    ]
    cord(p, band, 1.2, 3.2, a)
    if snap >= 1:
        p.ring(*end, 3 + 8 * (u - 0.85) / 0.15, SEA, 1.4, a)


@effect(
    T,
    17,
    design="the button outline flexes inward, then bounces past its resting shape and settles",
    curve="spring",
    duration=0.4,
    reach=16,
    cost=6,
)
def button_activation(p, e, u, age):
    flex = 1 - spring(u)  # 1 -> 0 with an overshoot below zero
    pad = (2 - 5 * flex) * p.s
    a = fade(u, 0.65)
    loop = perimeter(e.rect, pad, 9 * p.s, 64)
    p.line(loop, INK, 3.2, 0.45 * a)
    p.line(loop, CORAL, 1.7, a)
    p.line(perimeter(e.rect, pad + 3 * p.s, 11 * p.s, 64), SEA, 1.0, 0.6 * a * abs(flex))


@effect(
    T,
    18,
    design="a buoyant bubble rises with a wobble, opens, and its skin becomes a soft cream check stroke",
    curve="ease_out_back",
    duration=0.5,
    reach=40,
    cost=8,
)
def verified_completion(p, e, u, age):
    rise = clamp(u / 0.45)
    cx = e.x + math.sin(rise * 9) * 2 * p.s
    cy = e.y - 22 * p.s * ease_out(rise) * (0.5 + 0.5 * p.motion)
    if rise < 1:
        r = (3 + 4 * rise) * p.s
        p.ring(cx, cy, r / p.s, SEA, 1.4, 0.9)
        p.dot(cx - r * 0.35, cy - r * 0.35, 1.0, CREAM, 0.9)
        return
    g = clamp((u - 0.45) / 0.4)
    a = fade(u, 0.85)
    check = [(cx - 6 * p.s, cy), (cx - 2 * p.s, cy + 4 * p.s), (cx + 7 * p.s, cy - 5 * p.s)]
    pts = resample(check, 1.5 * p.s)
    drawn = pts[: max(2, int(len(pts) * ease_out(g)))]
    p.line(drawn, INK, 4.0, 0.6 * a)
    p.line(drawn, CREAM, 2.2, a)
    p.ring(cx, cy, 7 + 6 * g, SEA, 1.0, (1 - g) * a)

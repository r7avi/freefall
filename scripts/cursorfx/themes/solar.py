"""Solar Comet: accelerating arcs, flares and hot embers in ivory, amber, orange and cyan."""

import math

from ..core import CURVES, appear, clamp, effect, fade, lerp, mix, rgb, smooth, unit
from .common import along, arc_points, length, newest, offset, perimeter, rect_center, resample, segment, tip_frame

T = "solar"
IVORY, AMBER, ORANGE, CYAN, EMBER = "#FFF6D1", "#FFB321", "#F45117", "#5BE6FF", "#8A2A0E"
ease_out, ease_in, back = CURVES["ease_out_cubic"], CURVES["ease_in_cubic"], CURVES["ease_out_back"]


def heat(f):
    """Cooling colour ramp: 0 is white-hot ivory, 1 is a dull ember."""
    stops = [rgb(IVORY), rgb(AMBER), rgb(ORANGE), rgb(EMBER)]
    f = clamp(f) * 3
    i = min(int(f), 2)
    return "#%02x%02x%02x" % mix(stops[i], stops[i + 1], f - i)


@effect(
    T,
    1,
    design="core glow inhales on a slow breath while two fin echoes open 12 degrees and close",
    curve="breath",
    duration=0.5,
    reach=40,
    cost=6,
)
def idle(p, e, u, age):
    b = CURVES["breath"](clamp(age / 2.4))
    a = (1 - u) * appear(age / 2.4, 0.15)
    core = tip_frame(p, e, 0.0, 10.6)
    p.glow(*core, 12 + 8 * b, AMBER, 0.35 * a * (0.4 + 0.6 * b))
    p.ring(*core, 9 + 4 * b, IVORY, 0.9, 0.55 * a * b)
    p.ring(*core, 9 + 4 * b, AMBER, 3, 0.3 * a * b, light=True)
    for side in (1, -1):
        root, end = tip_frame(p, e, 4.5 * side, 12.5), tip_frame(p, e, 11.5 * side, 20.5)
        ang = math.radians(18 * b) * side
        dx, dy = end[0] - root[0], end[1] - root[1]
        c, s = math.cos(ang), math.sin(ang)
        tip = (root[0] + dx * c - dy * s, root[1] + dx * s + dy * c)
        p.taper([root, tip], 2.2, 0.3, AMBER, 0.6 * a * b)
        p.line([root, tip], ORANGE, 3, 0.35 * a * b, light=True)
        p.glow(*tip, 3.5, IVORY, 0.6 * a * b)


@effect(
    T,
    2,
    design="tapered molten filament along the recent path with cooling beads every 13 px",
    curve="speed",
    duration=0.14,
    reach=14,
    cost=14,
)
def slow_travel(p, e, u, age):
    path = e.path
    if len(path) < 2:
        return
    a = 1 - u
    pts = resample(path, 3 * p.s)
    p.line(pts, ORANGE, 3.2, 0.22 * a * e.level, light=True)
    p.taper(pts, 0.6, 3.8 * (0.6 + 0.4 * e.level), EMBER, 0.35 * a)
    p.taper(pts, 0.4, 2.6 * (0.6 + 0.4 * e.level), AMBER, 0.75 * a)
    p.taper(pts[len(pts) // 2 :], 0.3, 1.1, IVORY, 0.85 * a)
    beads = resample(path, 13 * p.s)
    n = len(beads)
    for i, (x, y) in enumerate(beads[:-1]):
        f = 1 - i / max(1, n - 1)
        p.dot(x, y, 1.3 - 0.6 * f, heat(0.25 + 0.7 * f), 0.85 * a * (1 - f * 0.6))
        p.glow(x, y, 3.2, heat(0.2 + 0.6 * f), 0.4 * a * (1 - f))


@effect(
    T,
    3,
    design="two flame jets offset from the path open into a widening comet fan with a cyan-white head",
    curve="speed",
    duration=0.16,
    reach=26,
    cost=30,
)
def fast_sweep(p, e, u, age):
    path = e.path
    if len(path) < 3:
        return
    a = (1 - u) * (0.55 + 0.45 * e.level)
    pts = newest(resample(path, 4 * p.s), 230 * p.s)
    n = len(pts)
    if n < 3:
        return
    spread = min(26.0, 0.11 * length(pts) / p.s)
    normals = offset(pts, 1)
    for side in (1, -1):
        jet = []
        for i, (x, y) in enumerate(pts):
            f = 1 - i / (n - 1)  # 1 at the tail
            jet.append((x, y, side * (2.0 + spread * f**1.3 * (0.6 + 0.4 * e.level)) * p.s))
        line = []
        for i, (x, y, d) in enumerate(jet):
            q = normals[i]
            nx, ny = q[0] - x, q[1] - y
            line.append((x + nx * d, y + ny * d))
        p.line(line, ORANGE, 4.5, 0.25 * a, light=True)
        p.taper(line, 0.5, 4.4, EMBER, 0.4 * a)
        p.taper(line, 0.3, 3.0, AMBER, 0.6 * a)
        p.taper(line[n // 2 :], 0.2, 1.2, IVORY, 0.7 * a)
    p.taper(pts, 0.6, 3.4, IVORY, 0.6 * a)
    hx, hy = pts[-1]
    p.glow(hx, hy, 10, CYAN, 0.45 * a)
    p.glow(hx, hy, 5, IVORY, 0.7 * a)
    for i in range(int(6 * p.q)):
        x, y = along(pts, e.rand(i, int(age * 20)) * 0.8)[0]
        p.dot(x + (e.rand(i, 5) - 0.5) * 10 * p.s, y + (e.rand(i, 6) - 0.5) * 10 * p.s, 0.9, AMBER, 0.6 * a)


@effect(
    T,
    4,
    design="outside fin sheds a tangential fan of nine sparks along the old heading",
    curve="ease_out_cubic",
    duration=0.26,
    reach=48,
    cost=18,
)
def sharp_turn(p, e, u, age):
    old, new = e.data.get("old", 0.0), e.data.get("new", 1.0)
    turn = (new - old + math.pi) % math.tau - math.pi
    outside = old - math.copysign(math.pi / 2, turn) * 0.35
    g = ease_out(u)
    for i in range(int(9 * p.q) or 4):
        spread = (i / 8 - 0.5) * 0.9
        ang = outside + spread
        dist = (8 + 30 * g * (0.6 + 0.4 * e.rand(i))) * p.s * p.motion
        x, y = e.x + math.cos(ang) * dist, e.y + math.sin(ang) * dist + 6 * g * g * p.s
        length = (9 * (1 - g) + 2) * p.s
        p.spark(x, y, math.cos(ang), math.sin(ang), length, heat(0.15 + 0.6 * g), (1 - u) ** 1.2, 0.9)
    p.glow(e.x, e.y, 7, AMBER, 0.5 * (1 - g))


@effect(
    T,
    5,
    design="the heat streak behind the tip collapses forward into a glowing bead that pulses once",
    curve="ease_in_cubic",
    duration=0.3,
    reach=56,
    cost=10,
)
def sudden_stop(p, e, u, age):
    dx, dy = unit(e.dx, e.dy)
    c = clamp(u / 0.45)
    reach = 44 * (1 - ease_in(c)) * p.s * p.motion
    if c < 1:
        tail = [(e.x - dx * reach * f, e.y - dy * reach * f) for f in (1, 0.66, 0.33, 0)]
        p.line(tail, ORANGE, 5, 0.25 * (1 - c), light=True)
        p.taper(tail, 0.4, 3.0, AMBER, 0.8 * (1 - c * 0.5))
    pulse = smooth(0.35, 0.55, u) * (1 - smooth(0.6, 1.0, u))
    bead = (e.x - dx * 5 * p.s, e.y - dy * 5 * p.s)
    p.glow(*bead, 6 + 9 * pulse, AMBER, 0.9 * (1 - u))
    p.glow(*bead, 3 + 3 * pulse, IVORY, 1 - u)
    p.dot(*bead, 1.6 + 1.6 * pulse, IVORY, 0.95 * (1 - u))
    p.ring(*bead, 4 + 8 * pulse, AMBER, 1.0, 0.7 * pulse)


@effect(
    T,
    6,
    design="two gold crescents slide in to cup the left and right ends of the button, then thin away",
    curve="ease_out_back",
    duration=0.34,
    reach=10,
    cost=8,
)
def button_hover(p, e, u, age):
    l, t, r, b = e.rect
    cx, cy = rect_center(e.rect)
    h = (b - t) / 2 + 3 * p.s
    slide = (1 - back(clamp(u / 0.5))) * 10 * p.s * p.motion
    a = fade(u, 0.55)
    for side, x in ((-1, l - 2 * p.s), (1, r + 2 * p.s)):
        x += side * slide
        base = 180 if side < 0 else 0
        arc = arc_points(x - side * h * 0.55, cy, h, base - 62, base + 62, 16)
        p.stroke(arc, AMBER, 1.6, a, edge="#2B1406", edge_alpha=0.35, glow=AMBER)
        p.glow(*arc[len(arc) // 2], 4, IVORY, 0.5 * a)


@effect(
    T,
    7,
    design="ten bright particles fall inward on an accelerating curve to a pinprick at the tip",
    curve="ease_in_cubic",
    duration=0.15,
    reach=26,
    cost=12,
)
def primary_press(p, e, u, age):
    g = ease_in(u)
    for i in range(10):
        ang = i * math.tau / 10 + e.rand(i) * 0.4
        r = (20 * (1 - g) + 1) * p.s
        x, y = e.x + math.cos(ang) * r, e.y + math.sin(ang) * r
        p.spark(x, y, -math.cos(ang), -math.sin(ang), (3 + 5 * g) * p.s, AMBER if i % 2 else IVORY, 0.4 + 0.6 * g, 0.8)
    p.glow(e.x, e.y, 3 + 4 * g, IVORY, g)
    p.dot(e.x, e.y, 0.7 + 0.8 * g, IVORY, g)


@effect(
    T,
    8,
    design="hollow solar ring expands with six embers thrown at 60 degree intervals under light gravity",
    curve="ease_out_cubic",
    duration=0.3,
    reach=40,
    cost=14,
)
def primary_release(p, e, u, age):
    g = ease_out(u)
    a = (1 - u) ** 1.3
    r = (4 + 20 * g) * p.s * (0.6 + 0.4 * p.motion)
    p.ring(e.x, e.y, r, AMBER, 3.0 * (1 - g) + 0.6, 0.5 * a, light=True)
    p.ring(e.x, e.y, r, EMBER, 2.8 * (1 - g) + 1.4, 0.55 * a)
    p.ring(e.x, e.y, r, IVORY, 1.6 * (1 - g) + 0.5, 0.8 * a)
    p.ring(e.x, e.y, r * 0.82, ORANGE, 0.8, 0.6 * a)
    for i in range(6):
        ang = i * math.tau / 6 + 0.3
        d = (6 + 26 * g) * p.s * p.motion
        x, y = e.x + math.cos(ang) * d, e.y + math.sin(ang) * d + 10 * g * g * p.s
        p.glow(x, y, 3.2, heat(0.2 + 0.7 * u), a)
        p.dot(x, y, 1.1 * (1 - u) + 0.4, heat(0.1 + 0.8 * u), a)


@effect(
    T,
    9,
    design="two sparks orbit from opposite sides, collide above the tip in a flash, and leave a halo",
    curve="ease_in_out_sine",
    duration=0.36,
    reach=36,
    cost=12,
)
def double_click(p, e, u, age):
    c = clamp(u / 0.45)
    s = CURVES["ease_in_out_sine"](c)
    r = 13 * p.s
    if c < 1:
        for start in (-math.pi / 2 - math.pi, -math.pi / 2 + math.pi):
            ang = lerp(start, -math.pi / 2, s)
            x, y = e.x + math.cos(ang) * r, e.y + math.sin(ang) * r
            trail = [
                (
                    e.x + math.cos(lerp(start, -math.pi / 2, s * k)) * r,
                    e.y + math.sin(lerp(start, -math.pi / 2, s * k)) * r,
                )
                for k in (0.7, 0.85, 1)
            ]
            p.line(trail, AMBER, 1.6, 0.6, light=True)
            p.glow(x, y, 4, IVORY, 0.9)
    h = clamp((u - 0.4) / 0.6)
    if h > 0:
        flash = 1 - smooth(0, 0.35, h)
        p.glow(e.x, e.y - r, 9 * flash + 2, IVORY, flash)
        hr = r * (0.9 + 0.6 * ease_out(h))
        p.ring(e.x, e.y, hr, AMBER, 1.5, (1 - h) * 0.8)
        p.ring(e.x, e.y, hr, AMBER, 4, (1 - h) * 0.3, light=True)


@effect(
    T,
    10,
    design="a half-sun disc with five rays rises diagonally away from where the context menu opens",
    curve="ease_out_cubic",
    duration=0.32,
    reach=46,
    cost=10,
)
def right_click(p, e, u, age):
    sx, sy = e.data.get("side", (-1, -1))
    g = ease_out(u)
    a = fade(u, 0.5)
    d = (6 + 16 * g) * p.s * p.motion
    cx, cy = e.x + sx * d * 0.7, e.y + sy * d
    face = math.degrees(math.atan2(sy, sx))
    r = (4 + 6 * g) * p.s
    pts = [(cx, cy)] + arc_points(cx, cy, r, face - 90, face + 90, 12)
    p.poly(pts, AMBER, 0.75 * a)
    p.glow(cx, cy, r * 1.6 / p.s, ORANGE, 0.5 * a)
    for i in range(5):
        ang = math.radians(face - 70 + i * 35)
        r0, r1 = r + 2 * p.s, r + (4 + 7 * g) * p.s
        p.line(
            [(cx + math.cos(ang) * r0, cy + math.sin(ang) * r0), (cx + math.cos(ang) * r1, cy + math.sin(ang) * r1)],
            IVORY,
            1.1,
            a,
        )


@effect(
    T,
    11,
    design="a short column of cinders climbs for wheel-up or falls for wheel-down, one cinder per step",
    curve="linear",
    duration=0.28,
    reach=44,
    cost=10,
)
def scroll(p, e, u, age):
    horizontal = e.data.get("h", False)
    sign = -e.data.get("sign", 1)  # wheel forward scrolls up: cinders climb
    n = min(7, 3 + e.count)
    for i in range(n):
        f = (u * 1.4 + i / n) % 1.0
        off = (f - 0.5) * 36 * p.s * sign * p.motion
        x, y = (e.x + 14 * p.s, e.y + off) if not horizontal else (e.x + off, e.y + 16 * p.s)
        wob = math.sin((f + i) * 7) * 1.5 * p.s
        a = math.sin(math.pi * f) * (1 - u * 0.6)
        x, y = (x + wob, y) if not horizontal else (x, y + wob)
        p.glow(x, y, 3, heat(f), a)
        p.dot(x, y, 0.9, heat(f * 0.8), a)


@effect(
    T,
    12,
    design="two heated rails run parallel to the dragged path and cool towards the anchor ember",
    curve="speed",
    duration=0.2,
    reach=18,
    cost=22,
)
def drag(p, e, u, age):
    path = e.path
    a = 1 - u
    ax, ay = e.data.get("anchor", (e.x, e.y))
    p.glow(ax, ay, 4, ORANGE, 0.7 * a)
    if len(path) < 2:
        return
    pts = resample(path, 3 * p.s)
    for side in (1, -1):
        rail = offset(pts, side * 3.6 * p.s)
        n = len(rail)
        p.line(rail, ORANGE, 3.2, 0.25 * a, light=True)
        for i in range(0, n - 1, 2):
            f = 1 - i / max(1, n - 1)
            p.line(rail[i : i + 3], heat(0.1 + 0.8 * f), 1.3, a * (1 - 0.6 * f))
    p.glow(*pts[-1], 5, IVORY, 0.6 * a)


@effect(
    T,
    13,
    design="a flattened elliptical heat wave rolls outward along the surface with a shimmering crest",
    curve="ease_out_quad",
    duration=0.32,
    reach=46,
    cost=10,
)
def drop(p, e, u, age):
    g = CURVES["ease_out_quad"](u)
    a = (1 - u) ** 1.2
    for k, lag in enumerate((0.0, 0.18)):
        h = clamp(g - lag)
        rx = (6 + 32 * h) * p.s
        ry = rx * 0.26
        pts = [
            (e.x + rx * math.cos(t), e.y + 3 * p.s + ry * math.sin(t) + math.sin(t * 6 + u * 9) * 0.8 * p.s)
            for t in (i * math.tau / 40 for i in range(41))
        ]
        p.line(pts, AMBER if k == 0 else ORANGE, 1.6 - 0.6 * k, a * (0.85 - 0.35 * k))
        p.line(pts, ORANGE, 4, 0.22 * a, light=True)
    p.glow(e.x, e.y + 3 * p.s, 6 * (1 - g) + 2, IVORY, a)


@effect(
    T,
    14,
    design="tiny sparks rise from just behind the caret on short upward arcs, one per keystroke",
    curve="ease_out_quad",
    duration=0.2,
    reach=22,
    cost=6,
)
def typing_burst(p, e, u, age):
    h = e.data.get("h", 16)
    base = e.y + h * 0.5
    g = CURVES["ease_out_quad"](u)
    for i in range(min(5, e.count + 1)):
        dx = -(2 + 5 * e.rand(i)) * p.s
        rise = (4 + 8 * e.rand(i, 2)) * g * p.s * p.motion
        x = e.x - 2 * p.s + dx - 3 * g * p.s
        y = base - rise
        a = (1 - u) * (0.6 + 0.4 * e.rand(i, 3))
        p.glow(x, y, 2.4, AMBER, a)
        p.dot(x, y, 0.55, IVORY, a)


@effect(
    T,
    15,
    design="a golden arc sweeps left to right beneath the last insertion point, then cools",
    curve="ease_out_cubic",
    duration=0.3,
    reach=12,
    cost=6,
)
def word_boundary(p, e, u, age):
    h = e.data.get("h", 16)
    y = e.y + h * 0.5 + 2.5 * p.s
    w = 30 * p.s
    g = ease_out(clamp(u / 0.6))
    a = fade(u, 0.5)
    arc = [(e.x - w + w * f, y + math.sin(math.pi * f) * 3 * p.s) for f in (i / 16 * g for i in range(17))]
    p.stroke(arc, AMBER, 1.2, a, edge="#2B1406", edge_alpha=0.3, glow=AMBER)
    p.glow(*arc[-1], 3, IVORY, a)


@effect(
    T,
    16,
    design="a compact comet runs along the search box's bottom edge to the submit end; without a box it circles the point once",
    curve="ease_in_out_sine",
    duration=0.45,
    reach=24,
    cost=14,
)
def search_submit(p, e, u, age):
    g = CURVES["ease_in_out_sine"](clamp(u / 0.8))
    a = fade(u, 0.75)
    if e.rect:
        l, t, r, b = e.rect
        path = [
            (l, b + 1.5 * p.s),
            (r - 6 * p.s, b + 1.5 * p.s),
            (r + 1.5 * p.s, b - 4 * p.s),
            (r + 1.5 * p.s, (t + b) / 2),
        ]
    else:
        path = arc_points(e.x, e.y, 26 * p.s, 120, 480, 40)
    head, _ = along(path, g)
    tail = segment(path, max(0, g - 0.22), g, 12)
    p.line(tail, ORANGE, 4, 0.3 * a, light=True)
    p.taper(tail, 0.2, 2.4, AMBER, a)
    p.glow(*head, 6, CYAN, 0.6 * a)
    p.glow(*head, 3, IVORY, a)


@effect(
    T,
    17,
    design="a lit gold segment, a third of the perimeter long, sweeps once around the button outline",
    curve="ease_in_out_sine",
    duration=0.42,
    reach=10,
    cost=12,
)
def button_activation(p, e, u, age):
    loop = perimeter(e.rect, 2.5 * p.s, 6 * p.s, 64)
    g = CURVES["ease_in_out_sine"](u)
    a = fade(u, 0.7)
    p.line(loop, AMBER, 1.0, 0.25 * a)
    seg = segment(loop, max(0.0, g - 0.33), g, 20)
    p.line(seg, AMBER, 4, 0.35 * a, light=True)
    p.taper(seg, 0.3, 2.2, AMBER, a)
    p.glow(*seg[-1], 4.5, IVORY, a)


@effect(
    T,
    18,
    design="a spark rises 26 px from the tip and blooms into a corona of twelve short rays",
    curve="ease_out_back",
    duration=0.5,
    reach=46,
    cost=14,
)
def verified_completion(p, e, u, age):
    rise = clamp(u / 0.38)
    y = e.y - 26 * p.s * ease_out(rise) * (0.5 + 0.5 * p.motion)
    if rise < 1:
        p.line([(e.x, e.y - 4 * p.s), (e.x, y)], AMBER, 1.6, 0.5 * (1 - rise), light=True)
        p.glow(e.x, y, 4, IVORY, 1.0)
    bloom = clamp((u - 0.34) / 0.66)
    if bloom > 0:
        a = (1 - bloom) ** 1.1
        r = (4 + 11 * back(bloom)) * p.s
        p.ring(e.x, y, r, AMBER, 1.4, 0.9 * a)
        p.ring(e.x, y, r, AMBER, 4, 0.35 * a, light=True)
        p.glow(e.x, y, 5 * (1 - bloom) + 2, IVORY, a)
        for i in range(12):
            ang = i * math.tau / 12
            r0, r1 = r + 1.5 * p.s, r + (3 + 3 * (i % 2)) * p.s
            p.line(
                [
                    (e.x + math.cos(ang) * r0, y + math.sin(ang) * r0),
                    (e.x + math.cos(ang) * r1, y + math.sin(ang) * r1),
                ],
                IVORY,
                0.9,
                a,
            )

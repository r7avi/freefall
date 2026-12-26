"""Geometry shared by the theme effects: paths, perimeters and the pointer's own frame."""

import math

from ..art import TILT
from ..core import clamp, unit


def length(path):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(path, path[1:]))


def resample(path, step):
    """Points every `step` pixels along a polyline, oldest first."""
    if len(path) < 2:
        return list(path)
    out = [path[0]]
    carry = 0.0
    for (x0, y0), (x1, y1) in zip(path, path[1:]):
        seg = math.hypot(x1 - x0, y1 - y0)
        d = step - carry
        while d <= seg:
            f = d / seg
            out.append((x0 + (x1 - x0) * f, y0 + (y1 - y0) * f))
            d += step
        carry = seg - (d - step)
    if out[-1] != path[-1]:
        out.append(path[-1])
    return out


def along(path, f):
    """The point at fraction f of the path's length, and the unit tangent there."""
    if not path:
        return (0.0, 0.0), (1.0, 0.0)
    if len(path) == 1:
        return path[0], (1.0, 0.0)
    total = length(path)
    target = clamp(f) * total
    walked = 0.0
    for a, b in zip(path, path[1:]):
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        if walked + seg >= target and seg > 0:
            g = (target - walked) / seg
            return (a[0] + (b[0] - a[0]) * g, a[1] + (b[1] - a[1]) * g), unit(b[0] - a[0], b[1] - a[1])
        walked += seg
    a, b = path[-2], path[-1]
    return b, unit(b[0] - a[0], b[1] - a[1])


def segment(path, f0, f1, n=24):
    return [along(path, f0 + (f1 - f0) * i / n)[0] for i in range(n + 1)]


def offset(path, d):
    """The polyline shifted sideways by d pixels (left of travel is positive)."""
    out = []
    n = len(path)
    for i, (x, y) in enumerate(path):
        a, b = path[max(0, i - 1)], path[min(n - 1, i + 1)]
        nx, ny = unit(b[1] - a[1], -(b[0] - a[0]))
        out.append((x + nx * d, y + ny * d))
    return out


def perimeter(rect, pad=0.0, radius=6.0, n=72, start=0.0):
    """Points around a rounded rectangle, clockwise from the top-left corner's end."""
    l, t, r, b = rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad
    rad = min(radius, (r - l) / 2, (b - t) / 2)
    corners = [(r - rad, t + rad, -90), (r - rad, b - rad, 0), (l + rad, b - rad, 90), (l + rad, t + rad, 180)]
    pts = []
    for cx, cy, a0 in corners:
        for i in range(7):
            a = math.radians(a0 + i * 15)
            pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    pts.append(pts[0])
    if start:
        cut = int(start * (len(pts) - 1)) % (len(pts) - 1)
        pts = pts[cut:-1] + pts[:cut] + [pts[cut]]
    return resample(pts, max(2.0, length(pts) / n))


def tip_frame(p, e, ax, ay):
    """A point in the hardware pointer's own frame (lateral ax, along-spine ay, in art units)."""
    k = getattr(p, "ps", 32 * p.s) / 32 * 1.08 * 1.24
    c, s = math.cos(TILT), math.sin(TILT)
    return e.x + (ax * c - ay * s) * k, e.y + (ax * s + ay * c) * k


def spine(e):
    """Unit vector of the pointer's spine, from the tip towards the rear."""
    return -math.sin(TILT), math.cos(TILT)


def rect_center(rect):
    return (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2


def arc_points(cx, cy, r, a0, a1, n=24, ry=None):
    ry = r if ry is None else ry
    return [
        (
            cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
            cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / n)),
        )
        for i in range(n + 1)
    ]


def fade_alpha(u, age, rise=0.06):
    return clamp(age / rise if rise else 1.0) * (1.0 - u)


def newest(path, max_len):
    """The newest part of a path (oldest first) no longer than max_len pixels."""
    if len(path) < 2:
        return list(path)
    out = [path[-1]]
    total = 0.0
    for a, b in zip(reversed(path[:-1]), reversed(path[1:])):
        total += math.hypot(b[0] - a[0], b[1] - a[1])
        if total > max_len:
            break
        out.append(a)
    return out[::-1]

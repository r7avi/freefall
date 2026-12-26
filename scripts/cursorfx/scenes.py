"""Synthetic scenes for any catalog effect: used by the preview, the contact sheets and the tests.

A scene places an effect in a small virtual screen with a fake pointer path, a sample button and a
dummy search box. Nothing here reads or moves the real pointer.
"""

import math

from PIL import Image, ImageDraw

from . import themes  # noqa: F401
from .art import pointer
from .core import CATALOG, Live, Paint, over

W, H = 260, 180
BUTTON = BUTTONS = (70, 70, 190, 104)
SEARCH = SEARCHES = (40, 120, 220, 146)
TIP = (130, 86)


def zoomed(box, z):
    return tuple(v * z for v in box)


def path_for(row, t, scale=1.0):
    """Recent pointer samples for travel rows: slower rows give shorter, gentler curves."""
    speed = {2: 420, 3: 2600, 12: 500}.get(row, 400)
    life = 0.16 if row != 12 else 0.5
    pts = []
    for i in range(24):
        age = life * (1 - i / 23)
        s = speed * age
        ang = 0.6 * math.sin(t * 3 + age * 9) if row != 3 else 0.35
        pts.append(((TIP[0] - s * math.cos(ang)) * scale, (TIP[1] - s * math.sin(ang) * 0.6) * scale))
    return pts


def instance(spec, seed=7, scale=1.0, x=None, y=None):
    """A Live effect positioned as its trigger would place it. `scale` zooms the whole scene."""
    row = spec.row
    z = scale
    BUTTON, SEARCH = zoomed(BUTTONS, z), zoomed(SEARCHES, z)
    x = TIP[0] * z if x is None else x
    y = TIP[1] * z if y is None else y
    kw = {}
    if row in {6, 17}:
        kw["rect"] = BUTTON
        x, y = (BUTTON[0] + BUTTON[2]) / 2, BUTTON[3] - 6 * z
    elif row in {14, 15}:
        caret = (150 * z, SEARCH[1] + 6 * z, 151 * z, SEARCH[3] - 6 * z)
        kw.update(rect=caret, h=caret[3] - caret[1])
        x, y = caret[0], (caret[1] + caret[3]) / 2
    elif row == 16:
        kw["rect"] = SEARCH
        x, y = SEARCH[2] - 8 * z, (SEARCH[1] + SEARCH[3]) / 2
    elif row == 4:
        kw.update(old=0.0, new=math.radians(110), dx=math.cos(math.radians(110)), dy=math.sin(math.radians(110)))
    elif row == 5:
        kw.update(dx=1.0, dy=0.3)
    elif row == 10:
        kw["side"] = (-1, -1)
    elif row == 11:
        kw.update(sign=1, h=False, dy=-1, steps=1)
    elif row == 12:
        kw["anchor"] = path_for(12, 0, z)[0]
    elif row == 13:
        kw.update(dx=40.0 * z, dy=10.0 * z)
    live = Live(spec, 0.0, x, y, seed=seed, **kw)
    if row in {2, 3, 12}:
        live.path = path_for(row, 0, z)
        live.level = 0.8 if row == 3 else 0.6
    live.data["z"] = z
    if row == 11:
        live.count = 3
    if row == 14:
        live.count = 3
    return live


def timeline(spec):
    """Times (s) for sampling an effect. Continual effects run 0.4 s of condition, then fade."""
    if spec.continual:
        hold = 0.4 if spec.row != 1 else 2.4
        return hold, hold + spec.duration
    return 0.0, spec.duration


def draw(spec, live, t, paint):
    """Advance a scene to time t and draw it. Returns False once the effect has finished."""
    hold, end = timeline(spec)
    if spec.continual:
        if t >= hold and live.end is None:
            live.end = hold
        if spec.row in {2, 3, 12}:
            live.path = path_for(spec.row, t, live.data.get("z", 1.0))
            if live.end is not None:
                cut = int(len(live.path) * min(1.0, (t - live.end) / spec.duration))
                live.path = live.path[cut:]
    u, done = live.progress(t)
    if done:
        return False
    spec.draw(paint, live, u, t - live.t0)
    return True


def backdrop(dark=True, z=1.0):
    img = Image.new("RGB", (round(W * z), round(H * z)), (20, 22, 30) if dark else (238, 240, 244))
    d = ImageDraw.Draw(img)
    face = (44, 50, 66) if dark else (214, 220, 230)
    button, search = zoomed(BUTTONS, z), zoomed(SEARCHES, z)
    d.rounded_rectangle(button, 6 * z, fill=face, outline=(90, 98, 120) if dark else (160, 168, 184))
    d.rounded_rectangle(
        search,
        5 * z,
        fill=(30, 34, 46) if dark else (255, 255, 255),
        outline=(90, 98, 120) if dark else (150, 158, 172),
    )
    d.text(
        (search[0] + 8 * z, search[1] + 7 * z),
        "search text",
        fill=(200, 206, 220) if dark else (40, 44, 56),
        font_size=11 * z,
    )
    d.line(
        (150 * z, search[1] + 6 * z, 150 * z, search[3] - 6 * z),
        fill=(230, 230, 240) if dark else (20, 20, 30),
        width=max(1, round(z)),
    )
    return img


def frame(spec, t, dark=True, live=None, seed=7, with_pointer=True, ss=2, z=1.0):
    """One composited preview frame of an effect at time t, as an RGB image."""
    live = live or instance(spec, seed, z)
    p = Paint(0, 0, round(W * z), round(H * z), scale=z, ss=ss)
    p.ps = round(32 * z)
    draw(spec, live, t, p)
    img = over(backdrop(dark, z), p.compose())
    if with_pointer and spec.row not in {14, 15}:
        art, hot = pointer(spec.theme, "arrow", round(32 * z))
        img.paste(art, (round(live.x) - hot[0], round(live.y) - hot[1]), art)
    return img


def strip(spec, count=6, dark=True):
    """`count` frames across an effect's life, side by side."""
    hold, end = timeline(spec)
    start = 0.05 if not spec.continual else 0.2
    times = [start + (end - start) * i / (count - 1) * 0.96 for i in range(count)]
    live = instance(spec)
    out = Image.new("RGB", (W * count, H))
    for i, t in enumerate(times):
        out.paste(frame(spec, t, dark, live=live), (i * W, 0))
    return out


def theme_sheet(theme, dark=True, count=5):
    specs = sorted((s for s in CATALOG.values() if s.theme == theme), key=lambda s: s.row)
    out = Image.new("RGB", (W * count, H * len(specs)))
    d = ImageDraw.Draw(out)
    for r, spec in enumerate(specs):
        out.paste(strip(spec, count, dark), (0, r * H))
        d.text((4, r * H + 3), spec.id, fill=(255, 210, 120) if dark else (120, 60, 0))
    return out

"""Original pointer artwork for the four Jarvis cursor themes, drawn with Pillow from vector outlines.

No image assets, sprites or traced shapes. Each pointer keeps its tip on the hotspot pixel and has a
dark outline plus a light rim, so it reads on light and dark backgrounds. The hardware pointer stays
rigid for precise clicks. Any stretch or squash of the rear body is drawn by the effects layer.
"""

import math
import struct
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .core import THEMES, rgb

SS = 4  # supersampling for crisp, anti-aliased edges
TILT = math.radians(-25)
AXIS = (-math.sin(TILT), math.cos(TILT))  # the arrow's spine, tip towards rear: down and to the right
ROLES = ("arrow", "ibeam", "wait", "appstarting", "hand", "sizeall", "no", "sizenwse", "sizenesw", "sizewe", "sizens")
OCR = {
    "arrow": 32512,
    "ibeam": 32513,
    "wait": 32514,
    "sizenwse": 32642,
    "sizenesw": 32643,
    "sizewe": 32644,
    "sizens": 32645,
    "sizeall": 32646,
    "no": 32648,
    "hand": 32649,
    "appstarting": 32650,
}
ANIMATED = {"wait", "appstarting"}
SPIN_FRAMES = 12


def spin(x, y):
    """Axis frame (lateral, along the spine) to screen design units."""
    c, s = math.cos(TILT), math.sin(TILT)
    return x * c - y * s, x * s + y * c


def quad(p0, c, p1, n=8):
    return [
        (
            (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * c[0] + t * t * p1[0],
            (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * c[1] + t * t * p1[1],
        )
        for t in (i / n for i in range(n + 1))
    ]


def oval(cx, cy, rx, ry, n=28, a0=0.0):
    return [(cx + rx * math.cos(a0 + i * math.tau / n), cy + ry * math.sin(a0 + i * math.tau / n)) for i in range(n)]


def chain(*parts):
    out = []
    for part in parts:
        for p in part if isinstance(part, list) else [part]:
            if not out or abs(out[-1][0] - p[0]) + abs(out[-1][1] - p[1]) > 1e-6:
                out.append(p)
    return out


# Outlines in the axis frame: x is lateral, y runs from the tip (0, 0) to the rear.
def solar_outline():
    right = chain(
        (0, 0), (3.5, 8.4), quad((3.5, 8.4), (5.6, 11.4), (7.6, 15.8)), quad((7.6, 15.8), (5.2, 14.2), (2.3, 13.7))
    )
    tail = chain((1.3, 16.6), (0.0, 20.6), (-1.3, 16.6))
    left = chain(quad((-2.3, 13.7), (-4.6, 13.4), (-6.7, 14.9)), quad((-6.7, 14.9), (-4.9, 11.2), (-3.5, 8.4)))
    return chain(right, tail, left)


def solar_fins():
    right = chain((2.0, 10.0), quad((3.0, 10.4), (5.6, 11.4), (7.6, 15.8)), quad((7.6, 15.8), (5.2, 14.2), (2.3, 13.7)))
    left = chain(
        (-2.0, 10.0), quad((-2.3, 13.7), (-4.6, 13.4), (-6.7, 14.9)), quad((-6.7, 14.9), (-4.9, 11.2), (-3.0, 10.4))
    )
    return right, left


def rubber_outline():
    right = quad((0, 0), (4.9, 5.2), (4.6, 12.0), 10)
    left = quad((-3.6, 12.6), (-4.0, 5.6), (0, 0), 10)
    heel = [(0.5 + 4.1 * math.cos(a), 15.0 + 4.1 * math.sin(a)) for a in (math.radians(d) for d in range(-25, 206, 10))]
    return chain(right, heel, left)


def gale_outline():
    right = chain(quad((0, 0), (3.9, 6.4), (2.9, 12.2), 10), quad((2.9, 12.2), (2.2, 15.5), (0.9, 18.4), 6))
    left = chain(quad((0.9, 18.4), (-0.9, 15.0), (-1.9, 11.0), 6), quad((-1.9, 11.0), (-2.6, 5.0), (0, 0), 10))
    return chain(right, left)


def gale_vanes():
    """Three offset air vanes on the right flank, swept back like barbs."""
    vanes = []
    for y, reach, lift in ((7.6, 4.4, 2.6), (10.8, 5.2, 3.2), (14.0, 4.2, 2.6)):
        root = (2.4 - (y - 7.6) * 0.16, y)
        tip = (root[0] + reach, y + lift)
        vanes.append(
            chain(
                quad(root, (root[0] + reach * 0.55, y - 0.9), tip, 6),
                quad(tip, (root[0] + reach * 0.35, y + 1.2), (root[0] - 0.2, y + 1.6), 6),
            )
        )
    return vanes


def storm_main():
    return [(0, 0), (4.5, 10.4), (1.5, 11.5), (0.1, 13.6), (-1.3, 11.6), (-4.1, 10.1)]


def storm_shard():
    return [(1.0, 12.9), (2.7, 13.0), (1.7, 19.6), (0.1, 15.3)]


def storm_facets():
    """Facet split lines inside the crystal, from the tip."""
    return [[(0, 0), (1.5, 11.5)], [(0, 0), (-1.3, 11.6)], [(0.9, 5.6), (4.5, 10.4)]]


def _px(points, tip, u):
    return [(tip[0] + spin(x, y)[0] * u, tip[1] + spin(x, y)[1] * u) for x, y in points]


def _mask(size, polygons, holes=()):
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    for poly in polygons:
        d.polygon(poly, fill=255)
    for poly in holes:
        d.polygon(poly, fill=0)
    return m


def _grow(mask, px):
    n = max(1, round(px)) * 2 + 1
    return mask.filter(ImageFilter.MaxFilter(n))


def _shrink(mask, px):
    n = max(1, round(px)) * 2 + 1
    return mask.filter(ImageFilter.MinFilter(n))


def _gradient(size, a, b, angle=0.0, bias=1.0):
    """A linear gradient from colour a to b, rotated by `angle` degrees."""
    g = Image.linear_gradient("L").rotate(angle, resample=Image.Resampling.BICUBIC, expand=False)
    if bias != 1.0:
        g = g.point(lambda v: round(255 * (v / 255) ** bias))
    g = g.resize((size, size), Image.Resampling.BILINEAR)
    return Image.composite(
        Image.new("RGBA", (size, size), rgb(b) + (255,)), Image.new("RGBA", (size, size), rgb(a) + (255,)), g
    )


def _layer(canvas, mask, fill):
    """Paint `fill` (a colour or an RGBA image) through `mask` onto canvas."""
    if isinstance(fill, str):
        fill = Image.new("RGBA", canvas.size, rgb(fill) + (255,))
    elif isinstance(fill, tuple):
        fill = Image.new("RGBA", canvas.size, fill)
    piece = fill.copy()
    alpha = ImageChops.multiply(piece.getchannel("A"), mask)
    piece.putalpha(alpha)
    canvas.alpha_composite(piece)


def _glow(canvas, center, radius, color, strength=0.8):
    size = canvas.size[0]
    g = Image.new("L", (size, size), 0)
    ImageDraw.Draw(g).ellipse(
        (center[0] - radius, center[1] - radius, center[0] + radius, center[1] + radius), fill=255
    )
    g = g.filter(ImageFilter.GaussianBlur(radius * 0.45)).point(lambda v: round(v * strength))
    _layer(canvas, g, color)


def _finish(canvas, silhouette, edge, rim, scale):
    """Dark outer edge and soft drop shadow under the art, so it reads on any background."""
    size = canvas.size[0]
    outer = _grow(silhouette, 1.3 * scale * SS)
    shadow = outer.filter(ImageFilter.GaussianBlur(1.6 * scale * SS)).point(lambda v: round(v * 0.38))
    moved = Image.new("L", shadow.size, 0)
    moved.paste(shadow, (round(0.8 * scale * SS), round(1.1 * scale * SS)))
    shadow = moved
    base = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    _layer(base, shadow, (0, 0, 0, 255))
    _layer(base, outer, edge)
    if rim:
        _layer(base, silhouette, rim)
    base.alpha_composite(canvas)
    return base


# Per theme: body gradient, dark edge, light rim and accents for the functional roles.
STYLE = {
    "solar": dict(
        a="#FFF6D1", b="#FFD98A", edge="#2B1406", rim="#FFF6D1", accent="#FFB321", hot="#F45117", cool="#5BE6FF"
    ),
    "rubber": dict(
        a="#FF5868", b="#E02F47", edge="#1A2238", rim="#FFF0CE", accent="#38C4CE", hot="#FF4054", cool="#38C4CE"
    ),
    "gale": dict(
        a="#3BF2CE", b="#6DCDFF", edge="#073D47", rim="#D9FFF6", accent="#FF9738", hot="#FF9738", cool="#6DCDFF"
    ),
    "storm": dict(
        a="#3A2470", b="#17112D", edge="#0B0818", rim="#C2A5FF", accent="#51DEFF", hot="#824BFF", cool="#51DEFF"
    ),
}


def _arrow_art(theme, n, tip, k, edge_px):
    """The themed arrow at supersampled size: (art, silhouette)."""
    st = STYLE[theme]
    art = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    if theme == "solar":
        body = _px(solar_outline(), tip, k)
        sil = _mask(n, [body])
        inner = _shrink(sil, edge_px)
        _layer(art, inner, _gradient(n, st["a"], st["b"], angle=-25, bias=1.4))
        fins = [_px(f, tip, k) for f in solar_fins()]
        fin_mask = ImageChops.multiply(_mask(n, fins), inner)
        _layer(art, fin_mask, _gradient(n, "#FFB321", "#F45117", angle=-25, bias=0.8))
        core = spin(0.0, 10.6)
        c = (tip[0] + core[0] * k, tip[1] + core[1] * k)
        _glow(art, c, 3.4 * k, "#FFB321", 0.85)
        r = 2.0 * k
        ImageDraw.Draw(art).ellipse(
            (c[0] - r, c[1] - r, c[0] + r, c[1] + r), outline=rgb("#F45117"), width=max(1, round(0.75 * k))
        )
        rr = 0.9 * k
        ImageDraw.Draw(art).ellipse((c[0] - rr, c[1] - rr, c[0] + rr, c[1] + rr), fill=rgb("#5BE6FF"))
        spine = _px([(0, 1.6), (0, 7.2)], tip, k)
        ImageDraw.Draw(art).line(spine, fill=rgb("#FFB321") + (150,), width=max(1, round(0.5 * k)))
    elif theme == "rubber":
        body = _px(rubber_outline(), tip, k)
        hole = _px(oval(0.5, 15.0, 2.0, 2.0, 20), tip, k)
        sil = _mask(n, [body], [hole])
        inner = _shrink(sil, edge_px * 1.15)
        _layer(art, inner, _gradient(n, st["a"], st["b"], angle=-25, bias=1.2))
        gloss = _px(quad((-1.6, 3.4), (-2.7, 7.2), (-2.3, 11.2), 8), tip, k)
        ImageDraw.Draw(art).line(gloss, fill=rgb("#FFF0CE") + (210,), width=max(1, round(0.8 * k)), joint="curve")
        wave = _px(quad((1.2, 8.6), (2.6, 10.2), (3.4, 12.6), 8), tip, k)
        ImageDraw.Draw(art).line(wave, fill=rgb("#38C4CE"), width=max(1, round(0.7 * k)), joint="curve")
    elif theme == "gale":
        body = _px(gale_outline(), tip, k)
        vanes = [_px(v, tip, k) for v in gale_vanes()]
        sil = _mask(n, [body, *vanes])
        inner = _shrink(sil, edge_px)
        _layer(art, inner, _gradient(n, st["a"], st["b"], angle=-25, bias=1.1))
        vane_mask = ImageChops.multiply(_mask(n, vanes), inner)
        _layer(art, vane_mask, _gradient(n, "#6DCDFF", "#3BF2CE", angle=60))
        rib = _px(quad((0.1, 1.8), (0.7, 9.0), (0.6, 16.4), 10), tip, k)
        ImageDraw.Draw(art).line(rib, fill=rgb("#073D47") + (200,), width=max(1, round(0.55 * k)), joint="curve")
        seed = spin(0.5, 17.0)
        _glow(art, (tip[0] + seed[0] * k, tip[1] + seed[1] * k), 1.6 * k, "#FF9738", 1.0)
    else:
        main = _px(storm_main(), tip, k)
        shard = _px(storm_shard(), tip, k)
        sil = _mask(n, [main, shard])
        inner = _shrink(sil, edge_px)
        _layer(art, inner, _gradient(n, st["a"], st["b"], angle=-25, bias=0.9))
        left = _px([(0, 0), (-1.3, 11.6), (-4.1, 10.1)], tip, k)
        ImageDraw.Draw(art).polygon(left, fill=rgb("#824BFF") + (150,))
        for line in storm_facets():
            ImageDraw.Draw(art).line(_px(line, tip, k), fill=rgb("#C2A5FF") + (190,), width=max(1, round(0.45 * k)))
        shard_mask = ImageChops.multiply(_mask(n, [shard]), inner)
        _layer(art, shard_mask, _gradient(n, "#824BFF", "#51DEFF", angle=-25))
    return art, sil


def _double_arrow(c, k, angle, length=8.6, shaft=1.15, head=3.5, head_len=3.9):
    pts = [
        (-length, 0),
        (-length + head_len, -head),
        (-length + head_len, -shaft),
        (length - head_len, -shaft),
        (length - head_len, -head),
        (length, 0),
        (length - head_len, head),
        (length - head_len, shaft),
        (-length + head_len, shaft),
        (-length + head_len, head),
    ]
    a = math.radians(angle)
    return [
        (c[0] + (x * math.cos(a) - y * math.sin(a)) * k, c[1] + (x * math.sin(a) + y * math.cos(a)) * k) for x, y in pts
    ]


def _role_art(theme, role, n, k, edge_px, frame):
    """Functional cursors that keep their Windows meaning: (art, silhouette, hotspot in SS px)."""
    st = STYLE[theme]
    c = (n / 2, n / 2)
    art = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    fill = _gradient(n, st["a"], st["b"], angle=-30)
    if role == "ibeam":
        h, w, bar = 8.4, 2.9, 0.75
        polys = [
            [
                (c[0] - w * k, c[1] - h * k),
                (c[0] + w * k, c[1] - h * k),
                (c[0] + w * k, c[1] - (h - 1.3) * k),
                (c[0] + bar * k, c[1] - (h - 1.3) * k),
                (c[0] + bar * k, c[1] + (h - 1.3) * k),
                (c[0] + w * k, c[1] + (h - 1.3) * k),
                (c[0] + w * k, c[1] + h * k),
                (c[0] - w * k, c[1] + h * k),
                (c[0] - w * k, c[1] + (h - 1.3) * k),
                (c[0] - bar * k, c[1] + (h - 1.3) * k),
                (c[0] - bar * k, c[1] - (h - 1.3) * k),
                (c[0] - w * k, c[1] - (h - 1.3) * k),
            ]
        ]
        sil = _mask(n, polys)
        _layer(art, _shrink(sil, edge_px * 0.6), fill if theme != "storm" else st["rim"])
        d = 1.3 * k
        gem = [
            (c[0] + 2.6 * k, c[1] - d),
            (c[0] + 2.6 * k + d, c[1]),
            (c[0] + 2.6 * k, c[1] + d),
            (c[0] + 2.6 * k - d, c[1]),
        ]
        ImageDraw.Draw(art).polygon(gem, fill=rgb(st["accent"]))
        sil = ImageChops.lighter(sil, _mask(n, [gem]))
        return art, sil, c
    if role in {"sizewe", "sizens", "sizenwse", "sizenesw", "sizeall"}:
        angles = {"sizewe": [0], "sizens": [90], "sizenwse": [45], "sizenesw": [-45], "sizeall": [0, 90]}[role]
        polys = [_double_arrow(c, k, a, length=9.4 if role == "sizeall" else 8.6) for a in angles]
        sil = _mask(n, polys)
        _layer(
            art,
            _shrink(sil, edge_px * 0.7),
            fill if theme != "storm" else _gradient(n, "#824BFF", "#3A2470", angle=-30),
        )
        _glow(art, c, 1.8 * k, st["accent"], 0.9)
        return art, sil, c
    if role == "no":
        r, w = 7.6 * k, 2.0 * k
        ring = Image.new("L", (n, n), 0)
        dr = ImageDraw.Draw(ring)
        dr.ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), fill=255)
        dr.ellipse((c[0] - r + w, c[1] - r + w, c[0] + r - w, c[1] + r - w), fill=0)
        bar = _double_arrow(c, k, 45, length=6.4, shaft=1.0, head=1.0, head_len=0.01)
        dr.polygon(bar, fill=255)
        _layer(
            art,
            _shrink(ring, edge_px * 0.6),
            _gradient(n, st["hot"], STYLE[theme]["edge"] if theme == "storm" else st["hot"], angle=0),
        )
        return art, ring, c
    if role == "wait":
        return _spinner(theme, n, c, k, frame, 7.2) + (c,)
    # Arrow-based roles: link select and working in background keep the arrow's tip and add a badge.
    tip = (1.6 * k, 1.6 * k)
    art, sil = _arrow_art(theme, n, tip, k * (1.12 if role != "arrow" else 1.24), edge_px)
    if role == "hand":
        b = (tip[0] + 18.6 * k, tip[1] + 21.8 * k)
        links = Image.new("L", (n, n), 0)
        dl = ImageDraw.Draw(links)
        for dx in (-2.0, 2.0):
            box = (b[0] + (dx - 2.8) * k, b[1] - 1.9 * k, b[0] + (dx + 2.8) * k, b[1] + 1.9 * k)
            dl.rounded_rectangle(box, radius=1.9 * k, outline=255, width=max(1, round(1.2 * k)))
        _layer(art, links, st["accent"] if theme != "solar" else "#F45117")
        sil = ImageChops.lighter(sil, _grow(links, 0.4 * k))
    elif role == "appstarting":
        badge, badge_sil = _spinner(theme, n, (tip[0] + 19.4 * k, tip[1] + 21.4 * k), k, frame, 4.4)
        art.alpha_composite(badge)
        sil = ImageChops.lighter(sil, badge_sil)
    return art, sil, tip


def _spinner(theme, n, c, k, frame, radius):
    """A themed busy ring. Frame 0..SPIN_FRAMES-1 turns it once."""
    st = STYLE[theme]
    art = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    turn = frame / SPIN_FRAMES * 360
    r, w = radius * k, max(1.0, radius * 0.34) * k
    track = Image.new("L", (n, n), 0)
    dt = ImageDraw.Draw(track)
    dt.ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), fill=255)
    dt.ellipse((c[0] - r + w, c[1] - r + w, c[0] + r - w, c[1] + r - w), fill=0)
    _layer(art, track, (*rgb(st["edge"]), 200))
    arc = Image.new("L", (n, n), 0)
    da = ImageDraw.Draw(arc)
    if theme == "gale":
        for i in range(3):
            da.pieslice((c[0] - r, c[1] - r, c[0] + r, c[1] + r), turn + i * 120, turn + i * 120 + 58, fill=255)
    elif theme == "storm":
        for i in range(3):
            a = math.radians(turn + i * 120)
            pts = [
                (c[0] + math.cos(a + o) * rr * r, c[1] + math.sin(a + o) * rr * r)
                for o, rr in ((0, 1.08), (0.5, 0.92), (0.8, 0.62), (0.25, 0.55))
            ]
            da.polygon(pts, fill=255)
    else:
        da.pieslice((c[0] - r, c[1] - r, c[0] + r, c[1] + r), turn, turn + 150, fill=255)
    hole = Image.new("L", (n, n), 0)
    ImageDraw.Draw(hole).ellipse((c[0] - r + w, c[1] - r + w, c[0] + r - w, c[1] + r - w), fill=255)
    if theme != "storm":
        arc = ImageChops.subtract(arc, hole)
    _layer(art, arc, _gradient(n, st["accent"] if theme != "solar" else "#FFB321", st["hot"], angle=-turn))
    head = math.radians(turn + (150 if theme in {"solar", "rubber"} else 58))
    dot = (c[0] + math.cos(head) * (r - w / 2), c[1] + math.sin(head) * (r - w / 2))
    _glow(art, dot, w * 0.9, st["rim"] if theme != "storm" else "#51DEFF", 1.0)
    sil = Image.new("L", (n, n), 0)
    ImageDraw.Draw(sil).ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), fill=255)
    sil = ImageChops.subtract(sil, _shrink(hole, 0.5 * k))
    return art, sil


@lru_cache(maxsize=256)
def pointer(theme, role, size=32, frame=0):
    """The themed pointer as (RGBA image of size x size, (hotspot x, hotspot y))."""
    if theme not in STYLE or role not in OCR:
        raise ValueError(f"unknown pointer {theme}/{role}")
    n = size * SS
    k = size / 32 * 1.08 * SS
    edge_px = 0.95 * size / 32 * SS
    art, sil, hot = _role_art(theme, role, n, k, edge_px, frame)
    st = STYLE[theme]
    full = _finish(art, sil, st["edge"], st["rim"], size / 32)
    image = full.resize((size, size), Image.Resampling.LANCZOS)
    hotspot = (min(size - 1, int(hot[0] / SS)), min(size - 1, int(hot[1] / SS)))
    return image, hotspot


def frames(theme, role, size=32):
    return [pointer(theme, role, size, f) for f in range(SPIN_FRAMES if role in ANIMATED else 1)]


def dib(image):
    """BITMAPINFOHEADER plus 32-bit BGRA rows bottom-up plus the AND mask, as in a .cur entry."""
    w, h = image.size
    header = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    r, g, b, a = image.convert("RGBA").split()
    bgra = Image.merge("RGBA", (b, g, r, a)).transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
    stride = ((w + 31) // 32) * 4
    mask = bytearray()
    alpha = a.transpose(Image.Transpose.FLIP_TOP_BOTTOM).load()
    for y in range(h):
        row = bytearray(stride)
        for x in range(w):
            if alpha[x, y] == 0:
                row[x // 8] |= 0x80 >> (x % 8)
        mask += row
    return header + bgra + bytes(mask)


def resource(image, hotspot):
    """Cursor resource data for CreateIconFromResourceEx: the hotspot, then the DIB."""
    return struct.pack("<HH", *hotspot) + dib(image)


def cur_file(image, hotspot):
    """A complete single-image .cur file."""
    data = dib(image)
    w, h = image.size
    entry = struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, hotspot[0], hotspot[1], len(data), 22)
    return struct.pack("<HHH", 0, 2, 1) + entry + data


def ico_file(images):
    """A multi-size .ico file from RGBA images (each square, at most 256 px)."""
    entries, blobs = b"", b""
    offset = 6 + 16 * len(images)
    for image in images:
        data = dib(image)
        size = image.size[0]
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    return struct.pack("<HHH", 0, 1, len(images)) + entries + blobs


def app_icon(theme, size):
    """The tray and shortcut icon: the theme's arrow centred on a dark rounded badge."""
    badge = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    ImageDraw.Draw(badge).rounded_rectangle(
        (0, 0, size * SS - 1, size * SS - 1),
        radius=size * SS // 4,
        fill=(16, 18, 30, 235),
        outline=rgb(STYLE[theme]["accent"]) + (255,),
        width=max(1, size * SS // 24),
    )
    badge = badge.resize((size, size), Image.Resampling.LANCZOS)
    art, _ = pointer(theme, "arrow", max(16, round(size * 0.9)))
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.alpha_composite(badge)
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    layer.paste(art, (size // 6, size // 8), art)
    canvas.alpha_composite(layer)
    return canvas


def art_hash():
    """Changes whenever this file changes, so cached icons and cursors are rebuilt."""
    import hashlib
    from pathlib import Path

    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:10]


def _chunk(tag, data):
    return tag + struct.pack("<I", len(data)) + data + (b"\0" if len(data) % 2 else b"")


def ani_file(images, jiffies=5):
    """An animated cursor (RIFF ACON). `jiffies` is the frame time in 1/60 s."""
    n = len(images)
    anih = struct.pack("<9I", 36, n, n, 0, 0, 0, 0, jiffies, 1)
    frames_list = b"fram" + b"".join(_chunk(b"icon", cur_file(img, hot)) for img, hot in images)
    body = b"ACON" + _chunk(b"anih", anih) + _chunk(b"LIST", frames_list)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def sheet(size=48, background=(236, 238, 242)):
    """Contact sheet of every role in every theme on light and dark strips, for visual review."""
    pad = size // 4
    cols, rows = len(ROLES), len(STYLE) * 2
    out = Image.new("RGB", (cols * (size + pad) + pad, rows * (size + pad) + pad), background)
    d = ImageDraw.Draw(out)
    for t, theme in enumerate(STYLE):
        for half, bg in enumerate((background, (18, 20, 28))):
            y = pad + (t * 2 + half) * (size + pad)
            d.rectangle((0, y - pad // 2, out.width, y + size + pad // 2), fill=bg)
            for c, role in enumerate(ROLES):
                img, hot = pointer(theme, role, size, 3 if role in ANIMATED else 0)
                x = pad + c * (size + pad)
                out.paste(img, (x, y), img)
                d.point((x + hot[0], y + hot[1]), fill=(255, 0, 0) if half else (220, 0, 0))
    return out


def theme_name(theme):
    return THEMES[theme]["name"]

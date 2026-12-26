"""Draw the floating voice indicator. No image assets or screen capture."""

import math
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont

KEY = "#fe00fd"
SCALE = 3
SIZE = 160
COLORS = {
    "idle": (56, 199, 255),
    "active": (61, 247, 211),
    "work": (146, 142, 255),
    "paused": (145, 157, 171),
    "alert": (255, 172, 80),
}


def tint(color, power, floor=(5, 15, 29)):
    return tuple(round(a + (b - a) * power) for a, b in zip(floor, color))


@lru_cache(maxsize=6)
def backdrop(state):
    color = COLORS[state]
    image = Image.new("RGB", (SIZE * SCALE,) * 2, KEY)
    draw = ImageDraw.Draw(image)
    center = SIZE * SCALE // 2
    for radius in range(75 * SCALE, 0, -1):
        r = radius / SCALE
        strength = 0.015 + 0.12 * math.exp(-(((r - 48) / 6) ** 2)) + 0.6 * math.exp(-((r / 21) ** 2))
        draw.ellipse((center - radius, center - radius, center + radius, center + radius), fill=tint(color, strength))
    for r, intensity, weight in [
        (74, 0.62, 0.65),
        (71, 0.22, 1),
        (61, 0.25, 0.65),
        (55, 0.35, 0.5),
        (45, 0.46, 0.7),
        (31, 0.22, 0.5),
    ]:
        bbox = [(80 - r) * 3, (80 - r) * 3, (80 + r) * 3, (80 + r) * 3]
        draw.ellipse(bbox, outline=tint(color, intensity), width=round(weight * 3))
    return image


def frame(state, tick):
    img = backdrop(state).copy()
    d = ImageDraw.Draw(img)
    color = COLORS[state]
    white = tint((232, 255, 255), 0.9, color)
    t = tick * math.tau / 96

    def pt(angle, r):
        return (240 + 3 * r * math.cos(angle), 240 + 3 * r * math.sin(angle))

    def ring(r, a, span, width, fill):
        d.arc(((80 - r) * 3, (80 - r) * 3, (80 + r) * 3, (80 + r) * 3), a, a + span, fill=fill, width=round(3 * width))

    for i in range(96):
        a = i * math.tau / 96
        light = 0.25 + 0.33 * (1 + math.cos(a * 3 - t * 3))
        d.line((pt(a, 63 if i % 4 == 0 else 66), pt(a, 69)), tint(color, light), 4 if i % 4 == 0 else 2)
    for offset in range(0, 360, 120):
        a = offset + math.degrees(t)
        ring(60, a, 82, 2.2, color)
        ring(60, a + 88, 15, 2.2, tint(color, 0.48))
        ring(57, a, 22, 0.8, white)
        ring(53, offset - math.degrees(t), 65, 3.5, tint(color, 0.72))
        ring(53, offset - math.degrees(t) + 68, 5, 3.5, white)
        ring(49, offset - math.degrees(t), 76, 0.7, tint(color, 0.8))
    for i in range(72):
        a = i * math.tau / 72
        reach = (
            (3 + 5 * (0.5 + 0.5 * math.sin(a * 7 - 4 * t)) * abs(math.cos(t * 3 + a * 3))) if state == "active" else 2
        )
        d.line((pt(a, 42 - reach), pt(a, 42)), tint(color, 0.55 if i % 3 else 0.95), 3)
    for i in range(6):
        ring(34, i * 60 + math.degrees(t) * 2, 40, 1.25, tint(color, 0.75))
    pulse = (1 + math.sin(t * 3)) * 0.5
    for i in range(28, 0, -1):
        r = (0.63 + 0.1 * pulse) * i
        fill = tint(white, (1 - i / 28) ** 1.7, tint(color, 1 - i / 40))
        d.ellipse([240 - 3 * r, 240 - 3 * r, 240 + 3 * r, 240 + 3 * r], fill)
    if state == "active":
        for i in range(-4, 5):
            y = 2 + (16 - 3 * abs(i)) * (0.65 + 0.35 * math.cos(t * 8 + i * 2))
            d.rounded_rectangle((236 + i * 13, 240 - 3 * y, 244 + i * 13, 240 + 3 * y), 4, (7, 40, 58))
    else:
        for a in range(0, 360, 60):
            ring(24 + 2 * pulse, a - math.degrees(t) * 2, 45, 1.2, white)
        r = 7 + 3 * pulse
        d.ellipse((240 - r * 3, 240 - r * 3, 240 + r * 3, 240 + r * 3), white)
    # Resample on a dark background to avoid a magenta fringe on the Windows colour key.
    mask = Image.new("1", (SIZE, SIZE))
    ImageDraw.Draw(mask).ellipse((5, 5, 154, 154), fill=1)
    img = img.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
    bg = Image.new("RGB", (SIZE, SIZE), KEY)
    bg.paste(img, mask=mask)
    return bg


def badge(label, state):
    img = Image.new("RGB", (160, 28), KEY)
    d = ImageDraw.Draw(img)
    col = COLORS[state]
    d.rounded_rectangle((5, 0, 154, 27), 13, fill="#071525", outline=tint(col, 0.6))
    font = ImageFont.truetype("segoeuib.ttf", 11)
    x = 80 - (d.textlength(label, font=font) + 14) / 2
    d.ellipse((x, 11, x + 6, 17), col)
    d.text((x + 14, 13), label, fill="#e7f4ff", font=font, anchor="lm")
    return img

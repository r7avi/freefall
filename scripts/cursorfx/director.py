"""Turn pointer samples and visual events into running effects, and draw a frame.

The Director never reads the screen, text or key codes. It sees only pointer positions, button and
wheel transitions, and sanitized events (a caret rectangle, a button rectangle, a submit point).
Time is passed in, so tests drive it with a fake clock.
"""

import math
from collections import deque
from dataclasses import dataclass, field
from time import perf_counter

from . import themes  # noqa: F401  (registers the catalog)
from .core import CATALOG, ORDER, Live, Paint, clamp, find

SLOW_MIN, FAST_MIN = 60.0, 1100.0  # px/s at 96 DPI
TRAIL_S = 0.16  # fixed trail lifetime at the default trail length
DEDUPE_S, DEDUPE_PX = 0.06, 8


@dataclass
class Settings:
    theme: str = "solar"
    strength: float = 1.0  # 0.4 .. 1.4
    trail: float = 1.0  # 0.5 .. 1.6, scales the trail lifetime
    typing: bool = True
    reduced: bool = False
    fps: int = 60
    budget: int = 260  # particle cost across live effects

    def clean(self):
        self.theme = self.theme if self.theme in ORDER else "solar"
        self.strength = clamp(float(self.strength), 0.4, 1.4)
        self.trail = clamp(float(self.trail), 0.5, 1.6)
        self.fps = 30 if int(self.fps) <= 30 else 60
        return self


@dataclass
class Metrics:
    """Windows input thresholds. The renderer reads the real values; tests use these defaults."""

    double_time: float = 0.5
    double_cx: int = 4
    double_cy: int = 4
    drag_cx: int = 4
    drag_cy: int = 4


@dataclass
class Press:
    t: float
    x: float
    y: float
    double: bool = False
    dragging: bool = False
    effect: Live | None = None
    path: list = field(default_factory=list)


class Director:
    def __init__(self, settings=None, metrics=None, seed=1):
        self.settings = (settings or Settings()).clean()
        self.metrics = metrics or Metrics()
        self.samples = deque()  # (t, x, y)
        self.effects = []
        self.seed = seed
        self.last_move = None
        self.last_idle = -1e9
        self.idle = None
        self.trail = {2: None, 3: None}
        self.press = None
        self.last_down = None  # (t, x, y) of the previous left press
        self.last_release = None  # (t, Live)
        self.recent = {}  # dedupe: kind -> (t, x, y)
        self.cooldown = {}
        self.hovered = None
        self.peak = deque()  # (t, speed) for sudden stops
        self.scale = 1.0
        self.frame_ms = 0.0
        self.quality = 1.0
        self.spawned = 0
        self.pointer_px = 32  # hardware pointer size in physical pixels
        self.clip = None

    # Input

    def _next_seed(self):
        self.seed = (self.seed * 1103515245 + 12345) & 0x7FFFFFFF
        return self.seed

    def spawn(self, row, t, x, y, theme=None, **kw):
        if self.settings.reduced and row in {1, 4}:
            return None
        spec = find(theme or self.settings.theme, row)
        live = Live(spec, t, x, y, seed=self._next_seed(), **kw)
        self.effects.append(live)
        self.spawned += 1
        self._enforce_budget()
        return live

    def _enforce_budget(self):
        total = sum(e.spec.cost for e in self.effects)
        while (total > self.settings.budget or len(self.effects) > 28) and self.effects:
            victim = next((e for e in self.effects if not e.spec.continual), self.effects[0])
            self.effects.remove(victim)
            total -= victim.spec.cost

    def _duplicate(self, kind, t, x, y):
        last = self.recent.get(kind)
        self.recent[kind] = (t, x, y)
        return last is not None and t - last[0] < DEDUPE_S and abs(x - last[1]) + abs(y - last[2]) <= DEDUPE_PX

    def _cool(self, key, t, gap):
        if t - self.cooldown.get(key, -1e9) < gap:
            return False
        self.cooldown[key] = t
        return True

    def retire(self):
        """Drop every effect and the trail, for display changes, teleports and suspension."""
        self.effects.clear()
        self.samples.clear()
        self.peak.clear()
        self.trail = {2: None, 3: None}
        self.idle = None
        if self.press:
            self.press.effect = None
            self.press.path = []

    def set_theme(self, theme):
        if theme in ORDER and theme != self.settings.theme:
            self.settings.theme = theme
            for row, live in self.trail.items():
                if live is not None and live in self.effects:
                    self.effects.remove(live)
                self.trail[row] = None
            if self.idle in self.effects:
                self.effects.remove(self.idle)
            self.idle = None

    def pointer(self, t, x, y, teleport_px=None):
        """A pointer sample. A jump wider than `teleport_px` (or across monitors) breaks the trail."""
        if self.samples:
            _, px, py = self.samples[-1]
            jump = math.hypot(x - px, y - py)
            if teleport_px is not None and jump > teleport_px:
                self.retire()
            elif jump < 0.5:
                self._still(t, x, y)
                self._age(t)
                return
        if not self.samples or (self.samples[-1][1], self.samples[-1][2]) != (x, y):
            self.samples.append((t, x, y))
            self.last_move = t
            if self.idle is not None and self.idle.end is None:
                self.idle.end = t
        self._age(t)
        self._motion(t, x, y)

    def _age(self, t):
        keep = 0.7
        while self.samples and t - self.samples[0][0] > keep and len(self.samples) > 1:
            self.samples.popleft()

    def speed(self, t, window=0.05):
        pts = [s for s in self.samples if t - s[0] <= window]
        if len(pts) < 2:
            return 0.0
        (t0, x0, y0), (t1, x1, y1) = pts[0], pts[-1]
        dt = max(t1 - t0, 1e-3)
        if t - t1 > 0.05:
            return 0.0
        return math.hypot(x1 - x0, y1 - y0) / dt / self.scale

    def heading(self, t, a, b):
        pts = [s for s in self.samples if a <= t - s[0] <= b]
        if len(pts) < 2:
            return None
        (_, x0, y0), (_, x1, y1) = pts[-1], pts[0]
        if math.hypot(x1 - x0, y1 - y0) < 4 * self.scale:
            return None
        return math.atan2(y0 - y1, x0 - x1)

    def _motion(self, t, x, y):
        v = self.speed(t)
        self.peak.append((t, v))
        while self.peak and t - self.peak[0][0] > 0.11:
            self.peak.popleft()
        # Sharp turn: the heading over the last 35 ms against the 35 ms before.
        if v * 1.0 > 500:
            new, old = self.heading(t, 0, 0.035), self.heading(t, 0.035, 0.07)
            if new is not None and old is not None:
                turn = abs((new - old + math.pi) % math.tau - math.pi)
                if turn > math.radians(70) and self._cool("turn", t, 0.15):
                    self.spawn(4, t, x, y, dx=math.cos(new), dy=math.sin(new), old=old, new=new)
        if self.press and not self.press.double:
            self._drag(t, x, y)

    def _still(self, t, x, y):
        v = self.speed(t)
        if self.peak and max(s for _, s in self.peak) > 900 and v < 60 and self._cool("stop", t, 0.3):
            h = self.heading(t, 0.0, 0.12) or 0.0
            self.spawn(5, t, x, y, dx=math.cos(h), dy=math.sin(h))
            self.peak.clear()

    def _drag(self, t, x, y):
        p = self.press
        p.path.append((x, y))
        del p.path[:-48]
        if not p.dragging and (abs(x - p.x) > self.metrics.drag_cx or abs(y - p.y) > self.metrics.drag_cy):
            p.dragging = True
            if p.effect is not None and p.effect in self.effects and t - p.effect.t0 < 0.08:
                self.effects.remove(p.effect)  # one movement: the press becomes the drag
            p.effect = self.spawn(12, t, x, y, path=list(p.path), anchor=(p.x, p.y))

    def event(self, t, kind, x=None, y=None, source="user", **data):
        """A visual event. Returns the Live effect it started, or None."""
        if x is None or y is None:
            if not self.samples:
                return None
            _, x, y = self.samples[-1]
        button = data.get("button", "left")
        if kind in {"down", "up"} and self._duplicate((kind, button), t, x, y):
            return None
        if kind == "down":
            return self._down(t, x, y, button, source)
        if kind == "up":
            return self._up(t, x, y, button)
        if kind == "wheel":
            return self._wheel(t, x, y, data.get("delta", 120), data.get("horizontal", False))
        rect = data.get("rect")
        if kind == "hover":
            if rect is None or rect == self.hovered:
                return None
            self.hovered = rect
            return self.spawn(6, t, x, y, rect=rect)
        if kind == "leave":
            self.hovered = None
            return None
        if kind == "invoke":
            if rect is None:
                return None
            if self.last_release and t - self.last_release[0] < 0.45:
                old = self.last_release[1]
                if old in self.effects and t - old.t0 < 0.14:
                    self.effects.remove(old)  # morph the release into the activation
                self.last_release = None
            if self._duplicate(("invoke",), t, (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2):
                return None
            return self.spawn(17, t, x, y, rect=rect)
        if kind in {"type", "word"}:
            if not self.settings.typing:
                return None
            return self._typing(t, kind, rect, x, y)
        if kind == "submit":
            if self.last_release and t - self.last_release[0] < 0.3 and self.last_release[1] in self.effects:
                self.effects.remove(self.last_release[1])
            if self._duplicate(("submit",), t, x, y):
                return None
            return self.spawn(16, t, x, y, rect=rect)
        if kind == "verified":
            if not self._cool("verified", t, 1.0):
                return None
            return self.spawn(18, t, x, y)
        return None

    def _down(self, t, x, y, button, source):
        if button == "right":
            return None
        if button != "left":
            return None
        m = self.metrics
        prev = self.last_down
        double = (
            prev is not None
            and t - prev[0] <= m.double_time
            and abs(x - prev[1]) <= m.double_cx
            and abs(y - prev[2]) <= m.double_cy
            and not prev[3]
        )
        self.last_down = (t, x, y, double)
        self.press = Press(t, x, y, double=double, path=[(x, y)])
        if double:
            for e in list(self.effects):
                if e.spec.row in {7, 8} and t - e.t0 < m.double_time + 0.2:
                    self.effects.remove(e)
            self.press.effect = self.spawn(9, t, x, y)
        else:
            self.press.effect = self.spawn(7, t, x, y)
        return self.press.effect

    def _up(self, t, x, y, button):
        if button == "right":
            return self.spawn(10, t, x, y, side=self.free_side(x, y))
        if button != "left" or self.press is None:
            return None
        p, self.press = self.press, None
        if p.dragging:
            if p.effect is not None and p.effect in self.effects:
                p.effect.end = t
            return self.spawn(13, t, x, y, dx=x - p.x, dy=y - p.y)
        if p.double:
            return None
        live = self.spawn(8, t, x, y)
        self.last_release = (t, live)
        return live

    def free_side(self, x, y):
        """Context menus open down and right unless the screen edge is near. Effects lean away."""
        clip = getattr(self, "clip", None)
        sx, sy = -1, -1
        if clip:
            if clip[2] - x < 260 * self.scale:
                sx = 1
            if clip[3] - y < 320 * self.scale:
                sy = 1
        return sx, sy

    def _wheel(self, t, x, y, delta, horizontal):
        steps = max(1, round(abs(delta) / 120))
        sign = 1 if delta > 0 else -1
        for e in reversed(self.effects):
            if e.spec.row == 11 and t - e.t0 < 0.09 and e.data.get("sign") == sign and e.data.get("h") == horizontal:
                e.count += steps
                return e
        return self.spawn(11, t, x, y, sign=sign, h=horizontal, dy=-sign, steps=steps)

    def _typing(self, t, kind, rect, x, y):
        if rect is not None:
            x, y = rect[0], (rect[1] + rect[3]) / 2
            h = max(8.0, rect[3] - rect[1])
        else:
            h = 16 * self.scale
        if kind == "word":
            return self.spawn(15, t, x, y, rect=rect, h=h)
        for e in reversed(self.effects):
            if e.spec.row == 14 and t - e.t0 < 0.11:
                e.count += 1
                e.x, e.y = x, y
                e.t0 = t - 0.02
                return e
        return self.spawn(14, t, x, y, rect=rect, h=h)

    # Frame

    def _continual(self, t):
        if not self.samples:
            for live in self.trail.values():
                if live is not None and live.end is None:
                    live.end = t
            return
        v = self.speed(t)
        _, x, y = self.samples[-1]
        life = TRAIL_S * self.settings.trail * clamp(v / 800, 0.4, 1.0) * (0.6 if self.settings.reduced else 1.0)
        path = [(sx, sy) for st, sx, sy in self.samples if t - st <= life * 1.6]
        want = 3 if v >= FAST_MIN else 2 if v >= SLOW_MIN else None
        for row in (2, 3):
            live = self.trail[row]
            if row == want:
                if live is None or live.end is not None or live not in self.effects:
                    live = self.trail[row] = self.spawn(row, t, x, y)
                if live is not None:
                    live.path = path
                    live.x, live.y = x, y
                    live.level = clamp(v / (FAST_MIN * 2.2), 0.0, 1.0) if row == 3 else clamp(v / FAST_MIN, 0.15, 1.0)
            elif live is not None:
                if live.end is None:
                    live.end = t
                live.path = path
                if not path:
                    self.trail[row] = None
        if self.press and self.press.effect is not None and self.press.dragging:
            self.press.effect.path = list(self.press.path)
            self.press.effect.x, self.press.effect.y = x, y
        # Idle: a slow, infrequent flourish at the resting tip.
        rest = t - (self.last_move if self.last_move is not None else t)
        if self.idle is not None and self.idle.end is None and t - self.idle.t0 > 2.4:
            self.idle.end = t
        if rest > 1.2 and t - self.last_idle > 7.0 and self.press is None and not self.settings.reduced:
            self.last_idle = t
            self.idle = self.spawn(1, t, x, y)

    def active(self):
        return bool(self.effects)

    def idle_only(self):
        return bool(self.effects) and all(e.spec.row == 1 for e in self.effects)

    def cost(self, ms):
        """Whole-frame cost (draw, compose and upload). Over budget, decorative detail drops first."""
        self.frame_ms = self.frame_ms * 0.8 + ms * 0.2
        budget = 1000 / self.settings.fps * 0.4
        if self.frame_ms > budget:
            self.quality = max(0.4, self.quality - 0.1)
        elif self.frame_ms < budget * 0.45:
            self.quality = min(1.0, self.quality + 0.02)

    def region(self, t, clip=None):
        """The screen rectangle the current effects can touch, clipped to `clip`, or None."""
        boxes = [e.bounds(self.scale) for e in self.effects]
        if not boxes:
            return None
        l, tp = min(b[0] for b in boxes), min(b[1] for b in boxes)
        r, b = max(b[2] for b in boxes), max(b[3] for b in boxes)
        if clip:
            l, tp, r, b = max(l, clip[0]), max(tp, clip[1]), min(r, clip[2]), min(b, clip[3])
        if r - l < 2 or b - tp < 2:
            return None
        return math.floor(l), math.floor(tp), math.ceil(r), math.ceil(b)

    def render(self, t, clip=None, ss=None):
        """Draw one frame. Returns (Paint, region) or None when nothing is visible."""
        self._continual(t)
        start = perf_counter()
        area = self.region(t, clip)
        if area is None:
            self._sweep(t)
            return None
        if ss is None:
            pixels = (area[2] - area[0]) * (area[3] - area[1])
            ss = 2 if self.quality > 0.75 and pixels < 160_000 else 1
        p = Paint(
            area[0],
            area[1],
            area[2] - area[0],
            area[3] - area[1],
            scale=self.scale,
            ss=ss,
            quality=self.quality,
            strength=self.settings.strength,
            motion=0.4 if self.settings.reduced else 1.0,
        )
        p.ps = self.pointer_px
        for e in list(self.effects):
            u, done = e.progress(t)
            if done:
                self.effects.remove(e)
                continue
            e.spec.draw(p, e, u if not e.spec.continual else u, t - e.t0)
        self._sweep(t)
        self.draw_ms = (perf_counter() - start) * 1000
        return p, area

    def _sweep(self, t):
        for e in list(self.effects):
            u, done = e.progress(t)
            if done or (e.spec.continual and e.end is None and e.spec.row in {2, 3} and e not in self.trail.values()):
                self.effects.remove(e)


def catalog_ids():
    return sorted(CATALOG)

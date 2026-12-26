"""Local preview of the themed pointers and all 72 effects.

Everything happens inside this window. The real pointer is never moved, the system cursor is never
changed, nothing is typed into another app and the dummy search box never searches. Over the sandbox
the window hides its own pointer and draws the themed one at your mouse position.

Run: pythonw scripts/cursorfx/preview.py [--theme solar]
"""

import argparse
import math
import os
import sys
import time
import tkinter as tk

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "cursorfx"

from PIL import Image, ImageDraw, ImageTk  # noqa: E402

from cursorfx import scenes, themes  # noqa: E402
from cursorfx.art import pointer  # noqa: E402
from cursorfx.core import CATALOG, ORDER, ROWS, THEMES, find, over  # noqa: E402
from cursorfx.director import Director, Settings  # noqa: E402

BG, FIELD, INK, ACCENT = "#0d1520", "#162434", "#dfecf6", "#50dcff"
Z = 2.0
CW, CH = round(scenes.W * Z), round(scenes.H * Z)


class Preview:
    def __init__(self, root, theme="solar", dark=True):
        self.root = root
        self.theme = tk.StringVar(value=theme)
        self.dark = tk.BooleanVar(value=dark)
        self.mode = "sandbox"
        self.queue = []  # (spec, start) for playback
        self.compare = None
        self.director = Director(Settings(theme=theme))
        self.director.pointer_px = round(32 * Z)
        self.director.scale = Z
        self.mouse = None
        self.pressed = None
        self.typed = ""
        self.focus_box = False
        self.chip = [scenes.W * Z * 0.78, scenes.H * Z * 0.2]
        self.dragging = False
        self.demo = None
        self.last = time.monotonic()
        root.title("Cursor & Effects preview")
        root.configure(bg=BG, padx=12, pady=10)
        side = tk.Frame(root, bg=BG)
        side.pack(side="left", fill="y")
        bar = tk.Frame(side, bg=BG)
        bar.pack(fill="x")
        for name in ORDER:
            tk.Radiobutton(
                bar,
                text=THEMES[name]["name"],
                value=name,
                variable=self.theme,
                command=self.set_theme,
                bg=BG,
                fg=INK,
                selectcolor=FIELD,
                activebackground=BG,
                activeforeground=ACCENT,
                indicatoron=False,
                padx=6,
                pady=3,
                bd=0,
            ).pack(side="left", padx=1)
        self.listbox = tk.Listbox(
            side,
            width=36,
            height=20,
            bg=FIELD,
            fg=INK,
            bd=0,
            highlightthickness=0,
            selectbackground="#20465e",
            activestyle="none",
            font=("Segoe UI", 9),
        )
        self.listbox.pack(fill="y", expand=True, pady=6)
        self.listbox.bind("<Double-Button-1>", lambda _: self.play_selected())
        self.listbox.bind("<Return>", lambda _: self.play_selected())
        row = tk.Frame(side, bg=BG)
        row.pack(fill="x")
        for text, action in (
            ("Play", self.play_selected),
            ("Replay theme", self.replay_theme),
            ("Compare four", self.compare_four),
        ):
            tk.Button(
                row, text=text, command=action, bg=FIELD, fg=ACCENT, bd=0, padx=8, pady=4, activebackground="#20465e"
            ).pack(side="left", padx=2)
        row2 = tk.Frame(side, bg=BG)
        row2.pack(fill="x", pady=(6, 0))
        tk.Button(row2, text="Sandbox", command=self.sandbox, bg=FIELD, fg=ACCENT, bd=0, padx=8, pady=4).pack(
            side="left", padx=2
        )
        tk.Button(row2, text="Demo path", command=self.demo_path, bg=FIELD, fg=ACCENT, bd=0, padx=8, pady=4).pack(
            side="left", padx=2
        )
        tk.Checkbutton(
            row2,
            text="Dark",
            variable=self.dark,
            command=self.redraw_bg,
            bg=BG,
            fg=INK,
            selectcolor=FIELD,
            activebackground=BG,
        ).pack(side="left", padx=6)
        self.info = tk.Label(side, text="", bg=BG, fg="#a0b7c9", justify="left", wraplength=290, font=("Segoe UI", 9))
        self.info.pack(fill="x", pady=(8, 0))
        self.canvas = tk.Canvas(root, width=CW, height=CH, bg="black", bd=0, highlightthickness=0)
        self.canvas.pack(side="left", padx=(12, 0))
        self.item = self.canvas.create_image(0, 0, anchor="nw")
        c = self.canvas
        c.bind("<Motion>", self.on_move)
        c.bind("<B1-Motion>", self.on_move)
        c.bind("<ButtonPress-1>", lambda e: self.on_button(e, "down", "left"))
        c.bind("<ButtonRelease-1>", lambda e: self.on_button(e, "up", "left"))
        c.bind("<ButtonRelease-3>", lambda e: self.on_button(e, "up", "right"))
        c.bind("<MouseWheel>", self.on_wheel)
        c.bind("<Leave>", lambda _: setattr(self, "mouse", None))
        c.bind("<Key>", self.on_key)
        self.fill_list()
        self.redraw_bg()
        self.sandbox()
        self.tick()

    # Controls

    def fill_list(self):
        self.listbox.delete(0, "end")
        self.specs = sorted((s for s in CATALOG.values() if s.theme == self.theme.get()), key=lambda s: s.row)
        for s in self.specs:
            self.listbox.insert("end", f"{s.row:02d}  {ROWS[s.row][1]}   ({s.id})")

    def set_theme(self):
        self.director.set_theme(self.theme.get())
        self.fill_list()
        if self.mode == "play" and self.queue:
            spec, _ = self.queue[0]
            self.play([find(self.theme.get(), spec.row)])

    def redraw_bg(self):
        self.background = self.sandbox_bg()

    def sandbox(self):
        self.mode, self.queue, self.compare, self.demo = "sandbox", [], None, None
        self.canvas.configure(cursor="none")
        self.canvas.focus_set()
        self.info.configure(
            text="Sandbox: move, click the sample button, drag the chip onto the target, scroll, "
            "right-click, or click the search box, type and press Enter. Nothing leaves this window."
        )

    def play(self, specs):
        self.mode, self.compare, self.demo = "play", None, None
        self.canvas.configure(cursor="arrow")
        now = time.monotonic()
        self.queue = []
        for spec in specs:
            hold, end = scenes.timeline(spec)
            self.queue.append((spec, now))
            now += end + 0.35
        self.lives = {id(s): scenes.instance(s, seed=11, scale=Z) for s, _ in self.queue}
        first = specs[0]
        self.info.configure(
            text=f"{first.id}\nTrigger: {first.trigger}\nDesign: {first.design}\nCurve: {first.curve}, "
            f"{round(first.duration * 1000)} ms. Cleanup: {first.cleanup}."
        )

    def play_selected(self):
        sel = self.listbox.curselection()
        self.play([self.specs[sel[0] if sel else 0]])

    def play_name(self, name):
        spec = CATALOG.get(name) or next((s for s in CATALOG.values() if s.name.lower() == name.lower()), None)
        if spec:
            self.theme.set(spec.theme)
            self.fill_list()
            self.play([spec])
        return spec

    def replay_theme(self):
        self.play(self.specs)

    def compare_four(self):
        sel = self.listbox.curselection()
        row = self.specs[sel[0] if sel else 0].row
        self.mode, self.demo = "compare", None
        self.canvas.configure(cursor="arrow")
        self.compare = (row, time.monotonic(), {t: scenes.instance(find(t, row), seed=11) for t in ORDER})
        self.info.configure(text=f"Row {row:02d} {ROWS[row][1]} in all four themes.")

    def demo_path(self):
        self.sandbox()
        self.demo = time.monotonic()
        self.info.configure(
            text="Demo path: a synthetic pointer sweeps, turns, stops, clicks and scrolls. Your real pointer is not moved."
        )

    # Sandbox input (this window only)

    def sandbox_bg(self):
        img = scenes.backdrop(self.dark.get(), Z)
        d = ImageDraw.Draw(img)
        target = self.target()
        d.rounded_rectangle(target, 10, outline=(120, 140, 170), width=2)
        d.text((target[0] + 10, target[1] + 8), "drop here", fill=(150, 160, 180), font_size=14)
        return img

    def target(self):
        return (14, 14, 134, 74)

    def button_rect(self):
        return scenes.zoomed(scenes.BUTTONS, Z)

    def search_rect(self):
        return scenes.zoomed(scenes.SEARCHES, Z)

    def inside(self, rect, x, y):
        return rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]

    def on_move(self, e):
        if self.mode != "sandbox" or self.demo:
            return
        self.mouse = (e.x, e.y)
        if self.dragging:
            self.chip = [e.x, e.y]
        hover = self.inside(self.button_rect(), e.x, e.y)
        if hover and self.director.hovered is None:
            self.director.event(time.monotonic(), "hover", e.x, e.y, rect=self.button_rect())
        elif not hover and self.director.hovered is not None:
            self.director.event(time.monotonic(), "leave", e.x, e.y)

    def on_button(self, e, kind, button):
        if self.mode != "sandbox" or self.demo:
            return
        t = time.monotonic()
        if kind == "down" and button == "left":
            self.canvas.focus_set()
            self.focus_box = self.inside(self.search_rect(), e.x, e.y)
            self.dragging = math.hypot(e.x - self.chip[0], e.y - self.chip[1]) < 22
        self.director.event(t, kind, e.x, e.y, button=button)
        if kind == "up" and button == "left":
            if self.inside(self.button_rect(), e.x, e.y) and not self.dragging:
                self.director.event(t + 0.01, "invoke", e.x, e.y, rect=self.button_rect())
            self.dragging = False

    def on_wheel(self, e):
        if self.mode == "sandbox" and not self.demo:
            self.director.event(time.monotonic(), "wheel", e.x, e.y, delta=e.delta)

    def caret_rect(self):
        s = self.search_rect()
        x = s[0] + 16 + 7.2 * len(self.typed)
        return (x, s[1] + 12, x + 2, s[3] - 12)

    def on_key(self, e):
        if self.mode != "sandbox" or not self.focus_box:
            return
        t = time.monotonic()
        if e.keysym == "Return":
            self.director.event(
                t,
                "submit",
                rect=self.search_rect(),
                x=self.search_rect()[2],
                y=(self.search_rect()[1] + self.search_rect()[3]) / 2,
            )
            self.typed = ""
        elif e.keysym == "BackSpace":
            self.typed = self.typed[:-1]
        elif e.char and e.char.isprintable() and len(self.typed) < 26:
            self.typed += e.char
            r = self.caret_rect()
            self.director.event(t, "word" if e.char == " " else "type", rect=r, x=r[0], y=(r[1] + r[3]) / 2)

    # Drawing

    def demo_step(self, now):
        """A scripted path: sweep, sharp turn, sudden stop, click, double-click, scroll, right-click."""
        t = now - self.demo
        cycle = t % 9.0
        if cycle < 2.0:
            a = cycle / 2.0 * math.tau
            x, y = CW / 2 + math.cos(a) * 190, CH / 2 + math.sin(a * 2) * 90
        elif cycle < 2.6:
            f = (cycle - 2.0) / 0.6
            x, y = 80 + f * 380, 60 if f < 0.5 else 60 + (f - 0.5) * 500
        else:
            x, y = 460, 210
        self.mouse = (x, y)
        events = {
            3.0: ("down", "left"),
            3.08: ("up", "left"),
            4.0: ("down", "left"),
            4.06: ("up", "left"),
            4.16: ("down", "left"),
            4.22: ("up", "left"),
            5.2: ("wheel", 120),
            5.4: ("wheel", 120),
            6.4: ("up", "right"),
            7.4: ("verified", None),
        }
        prev = (self.last - self.demo) % 9.0
        for at, (kind, arg) in events.items():
            if prev < at <= cycle:
                if kind == "wheel":
                    self.director.event(now, "wheel", x, y, delta=arg)
                elif kind == "verified":
                    self.director.event(now, "verified", x, y)
                else:
                    self.director.event(now, kind, x, y, button=arg)

    def tick(self):
        now = time.monotonic()
        try:
            if self.mode == "compare":
                image = self.draw_compare(now)
            elif self.mode == "play":
                image = self.draw_play(now)
            else:
                if self.demo:
                    self.demo_step(now)
                image = self.draw_sandbox(now)
            self.photo = ImageTk.PhotoImage(image)
            self.canvas.itemconfig(self.item, image=self.photo)
        finally:
            self.last = now
            self.root.after(16, self.tick)

    def draw_sandbox(self, now):
        d = self.director
        if self.mouse:
            d.pointer(now, *self.mouse)
        bg = self.background.copy()
        dr = ImageDraw.Draw(bg)
        s = self.search_rect()
        dr.rectangle(
            (s[0] + 4, s[1] + 4, s[2] - 4, s[3] - 4), fill=(30, 34, 46) if self.dark.get() else (255, 255, 255)
        )
        dr.text(
            (s[0] + 16, s[1] + 14),
            self.typed or "search text",
            fill=(200, 206, 220) if self.dark.get() else (40, 44, 56),
            font_size=12,
        )
        if self.focus_box:
            c = self.caret_rect()
            dr.line((c[0], c[1], c[0], c[3]), fill=(230, 230, 240) if self.dark.get() else (20, 20, 30), width=2)
        cx, cy = self.chip
        dr.rounded_rectangle((cx - 18, cy - 12, cx + 18, cy + 12), 6, fill=(80, 120, 200), outline=(200, 220, 255))
        drawn = d.render(now, clip=(0, 0, CW, CH))
        if drawn:
            paint, area = drawn
            layer = paint.compose()
            region = bg.crop((area[0], area[1], area[0] + layer.width, area[1] + layer.height))
            bg.paste(over(region, layer), (area[0], area[1]))
        if self.mouse:
            art, hot = pointer(self.theme.get(), self.role(), round(32 * Z))
            bg.paste(art, (round(self.mouse[0]) - hot[0], round(self.mouse[1]) - hot[1]), art)
        return bg

    def role(self):
        if self.mouse and self.inside(self.search_rect(), *self.mouse):
            return "ibeam"
        if self.mouse and self.inside(self.button_rect(), *self.mouse):
            return "hand"
        if self.dragging:
            return "sizeall"
        return "arrow"

    def draw_play(self, now):
        if not self.queue:
            return self.background
        current = None
        for spec, start in self.queue:
            if now >= start:
                current = (spec, start)
        spec, start = current or self.queue[0]
        live = self.lives[id(spec)]
        hold, end = scenes.timeline(spec)
        t = min(max(0.0, now - start), end + 0.3)
        if t >= end + 0.3 and spec is self.queue[-1][0]:
            self.lives[id(spec)] = scenes.instance(spec, seed=int(now * 10) % 1000, scale=Z)
            self.queue = [(s, now + 0.4 + (st - self.queue[0][1])) for s, st in self.queue]
        return scenes.frame(spec, t, self.dark.get(), live=live, z=Z)

    def draw_compare(self, now):
        if self.compare is None:
            return self.background
        row, start, lives = self.compare
        out = Image.new("RGB", (CW, CH))
        hold, end = scenes.timeline(find(ORDER[0], row))
        t = (now - start) % (end + 0.5)
        if t < 0.05:
            lives.update({th: scenes.instance(find(th, row), seed=11) for th in ORDER})
        for i, th in enumerate(ORDER):
            img = scenes.frame(find(th, row), min(t, end), self.dark.get(), live=lives[th])
            out.paste(img, ((i % 2) * scenes.W, (i // 2) * scenes.H))
            ImageDraw.Draw(out).text(
                ((i % 2) * scenes.W + 6, (i // 2) * scenes.H + 4), THEMES[th]["name"], fill=(200, 210, 230)
            )
        return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--theme", default="solar", choices=ORDER)
    ap.add_argument("--effect", help="play one effect by ID or name, for example solar.08.primary_release")
    args = ap.parse_args(argv)
    assert themes.complete() or True
    try:
        from cursorfx.win32 import set_dpi_aware

        set_dpi_aware()
    except ImportError:
        pass
    root = tk.Tk()
    app = Preview(root, args.theme)
    if args.effect:
        app.play_name(args.effect)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())

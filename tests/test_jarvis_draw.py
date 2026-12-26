"""Offline tests for drawing in Paint: the request, the stroke design, the canvas finder and the
live tasks Freefall runs. No model, screen, Paint window or input is used."""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import jarvis_draw  # noqa: E402


@pytest.mark.parametrize(
    "said, subject",
    [
        ("draw an elephant", "an elephant"),
        ("Draw me a cat in Paint", "a cat"),
        ("sketch a house using MS Paint", "a house"),
        ("draw a picture of a sunflower for me", "a sunflower"),
        ("Open Paint and draw elephant", "elephant"),
        ("in Paint, sketch a dog", "a dog"),
        ("draw attention to the button", None),
        ("draw a conclusion", None),
        ("draw on my screen", None),
        ("open Paint", None),
    ],
)
def test_draw_request(said, subject):
    assert jarvis_draw.draw_request(said) == subject


def test_svg_design_becomes_smooth_pen_strokes():
    svg = (
        "<!-- plan: body, then an ear. <svg> in a comment is ignored -->"
        '<svg viewBox="0 0 1000 1000" fill="none">'
        '<path d="M 100 500 C 100 200, 900 200, 900 500 C 900 800, 100 800, 100 500 Z"/>'
        '<circle cx="500" cy="500" r="80"/><line x1="10" y1="10" x2="20" y2="20"/>'
        '<path d="m 300 300 l 50 0 h 50 v 50 q 20 20 40 0"/></svg>'
    )
    strokes = jarvis_draw.parse_strokes(svg)
    assert len(strokes) >= 4
    assert all(2 <= len(st) <= jarvis_draw.MAX_POINTS for st in strokes)
    xs = [x for st in strokes for x, _ in st]
    assert min(xs) >= 40 and max(xs) <= 960  # scaled to fill the box, with a margin
    # A long outline is split, each piece starting where the last ended, so the pen line is unbroken.
    assert strokes[1][0] == strokes[0][-1]
    with pytest.raises(ValueError):
        jarvis_draw.parse_strokes('<svg viewBox="0 0 1000 1000"><line x1="1" y1="1" x2="2" y2="2"/></svg>')
    with pytest.raises(ValueError):
        jarvis_draw.parse_strokes("I can't draw that.")


def test_json_strokes_are_still_read():
    reply = json.dumps({"strokes": [[[0, 0], [1000, 0]], [[0, 0], [0, 500]], "bad", [[5, 5]]]})
    strokes = jarvis_draw.parse_strokes(reply)
    assert len(strokes) >= 2 and all(len(st) >= 2 for st in strokes)  # bad shapes dropped


def test_design_sends_only_the_subject(monkeypatch):
    seen = []

    class Provider:
        async def stream(self, messages, images=(), max_tokens=0):
            seen.append(([m.content for m in messages], len(images)))
            yield '<svg viewBox="0 0 1000 1000"><circle cx="500" cy="500" r="300"/>'
            yield '<line x1="100" y1="100" x2="900" y2="900"/></svg>'

    monkeypatch.setattr(jarvis_draw.jarvis, "get_provider", lambda model, config: Provider())
    strokes = asyncio.run(jarvis_draw.design("an elephant"))
    assert len(strokes) >= 2 and seen == [([jarvis_draw.DESIGN, "Subject: an elephant"], 0)]
    asyncio.run(jarvis_draw.design("an elephant", reviews=1))
    assert seen[-1][1] == 1  # the review sees only a render of its own drawing


def paint_like():
    img = Image.new("RGB", (1280, 720), (243, 246, 250))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 1280, 120), fill=(249, 249, 249))  # the toolbar is near white, not white
    d.rectangle((373, 166, 906, 646), fill=(255, 255, 255))
    return img


def test_canvas_is_the_largest_white_rectangle():
    left, top, right, bottom = jarvis_draw.find_canvas(paint_like())
    assert abs(left - 373 / 1280) < 0.01 and abs(right - 907 / 1280) < 0.01
    assert abs(top - 166 / 720) < 0.01 and abs(bottom - 647 / 720) < 0.01
    assert jarvis_draw.find_canvas(Image.new("RGB", (1280, 720), (30, 30, 30))) is None


def test_strokes_land_inside_the_canvas_as_one_line_tasks():
    canvas = jarvis_draw.find_canvas(paint_like())
    strokes = [[(0, 0), (1000, 1000)], [(1000, 0), (0, 1000)]] * 6
    placed = jarvis_draw.place(strokes, canvas, 1280 / 720)
    for stroke in placed:
        for x, y in stroke:
            assert canvas[0] * 1000 <= x <= canvas[2] * 1000 and canvas[1] * 1000 <= y <= canvas[3] * 1000
    parts = jarvis_draw.tasks("an elephant", placed)
    assert len(parts) == 3  # 12 strokes, 4 per task
    assert all("\n" not in p and p.count("hold mouse") <= jarvis_draw.PER_TASK for p in parts)
    assert parts[0].count("hold mouse") == parts[0].count("release mouse") == 4
    assert all("Pencil tool that is already selected" in p for p in parts)


def test_drawing_tasks_name_no_protected_action():
    import jarvis_tasks

    placed = jarvis_draw.place([[(10, 10), (900, 900)]] * 7, (0.3, 0.2, 0.7, 0.9), 16 / 9)
    for part in [jarvis_draw.PICK_PENCIL, *jarvis_draw.tasks("an elephant", placed)]:
        assert jarvis_tasks.categories(part) == set()


def drawing_jobs(monkeypatch, image, desktop):
    import jarvis_tasks as tasks

    monkeypatch.setattr(tasks, "sleep", lambda s: None)

    async def design(subject):
        assert subject == "an elephant"
        return [[(100, 100), (500, 500), (900, 100)]] * 6

    monkeypatch.setattr(jarvis_draw, "design", design)
    monkeypatch.setattr(tasks.jarvis, "desktop", desktop)
    jobs = tasks.Jobs(lambda *a: None, SimpleNamespace(enabled=True, image=image))
    monkeypatch.setattr(jobs, "paint_window", lambda generation, job: SimpleNamespace(exe="mspaint.exe"))
    return tasks, jobs


def test_jobs_draw_picks_the_pencil_then_draws_each_part(monkeypatch):
    runs = []
    tasks, jobs = drawing_jobs(monkeypatch, paint_like, lambda task, live, *, controls: runs.append(task) or "Done.")
    assert tasks.route("Jarvis, draw an elephant")[0] == "draw"
    assert tasks.route("Open Paint and draw an elephant")[0] == "draw"
    assert jobs.desktop_request("draw", "draw an elephant", jobs.generation) == "I've drawn an elephant in Paint."
    assert runs[0] == jarvis_draw.PICK_PENCIL
    assert len(runs) == 3 and "part 2 of 2" in runs[2] and jobs.context.app == "Paint"


def test_a_stopped_part_ends_the_drawing(monkeypatch):
    runs = []

    def desktop(task, live, *, controls):
        runs.append(task)
        return "Done." if task == jarvis_draw.PICK_PENCIL else "Freefall stopped with status stuck."

    tasks, jobs = drawing_jobs(monkeypatch, paint_like, desktop)
    assert jobs.desktop_request("draw", "draw an elephant", jobs.generation).startswith("I stopped after part 0 of 2")
    assert len(runs) == 2


def test_no_canvas_falls_back_to_guided_freehand(monkeypatch):
    runs = []
    dark = lambda: Image.new("RGB", (1280, 720), (20, 20, 20))  # noqa: E731
    tasks, jobs = drawing_jobs(monkeypatch, dark, lambda task, live, *, controls: runs.append(task) or "Done.")
    jobs.desktop_request("draw", "draw an elephant", jobs.generation)
    assert runs[0] == jarvis_draw.PICK_PENCIL
    assert len(runs) == 2 and "hold mouse" in runs[1] and "never undo" in runs[1]

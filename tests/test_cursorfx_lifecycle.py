"""System cursor replacement, rollback and restoration, with a fake Windows. No live desktop changes."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from cursorfx import art  # noqa: E402
from cursorfx.cursor import ROLES, CursorError, SystemCursor, restore  # noqa: E402
from cursorfx.fakes import FakeApi  # noqa: E402


@pytest.fixture
def api():
    return FakeApi()


def test_apply_needs_a_snapshot_first(api, tmp_path):
    with pytest.raises(CursorError):
        SystemCursor(api, tmp_path).apply("solar", 32)
    assert not api.themed()


def test_apply_and_restore_round_trip(api, tmp_path):
    sc = SystemCursor(api, tmp_path)
    sc.take_snapshot()
    arrow = sc.apply("solar", 32)
    assert api.themed()
    assert (arrow[0], arrow[1]) == art.pointer("solar", "arrow", 32)[1]
    assert sc.still_ours()
    ok, repaired = sc.restore()
    assert ok and repaired == []
    assert api.roles == api.scheme
    sc.close()
    assert api.owned == {}  # every handle created was handed to Windows or destroyed


def test_failed_role_rolls_back_everything(api, tmp_path):
    sc = SystemCursor(api, tmp_path)
    sc.take_snapshot()
    api.fail_set = {ROLES["hand"]}
    with pytest.raises(CursorError):
        sc.apply("storm", 32)
    assert api.roles == api.scheme
    assert sc.active is None
    sc.close()
    assert api.owned == {}


def test_failed_creation_changes_nothing(api, tmp_path):
    sc = SystemCursor(api, tmp_path)
    sc.take_snapshot()
    api.fail_create = True
    with pytest.raises(CursorError):
        sc.apply("gale", 32)
    assert ("set", ROLES["arrow"]) not in api.calls
    sc.close()
    assert api.owned == {}


def test_theme_swap_keeps_the_original_snapshot(api, tmp_path):
    sc = SystemCursor(api, tmp_path)
    sc.take_snapshot()
    sc.apply("solar", 32)
    sc.apply("rubber", 48)
    sc.restore()
    assert api.roles == api.scheme
    sc.close()


def test_pre_existing_override_is_repaired_from_the_copy(api, tmp_path):
    other = (3, 3, 32, 32, "other-app-arrow")
    api.roles[ROLES["arrow"]] = other  # another program had set the arrow before we started
    sc = SystemCursor(api, tmp_path)
    sc.take_snapshot()
    sc.apply("solar", 32)
    ok, repaired = sc.restore()
    assert ok and repaired == [ROLES["arrow"]]
    assert api.roles[ROLES["arrow"]] == other
    sc.close()
    assert api.owned == {}


def test_restore_is_idempotent(api, tmp_path):
    sc = SystemCursor(api, tmp_path)
    sc.take_snapshot()
    sc.apply("storm", 32)
    for _ in range(3):
        assert sc.restore()[0]
    assert api.roles == api.scheme
    sc.close()


def test_user_scheme_change_is_respected(api, tmp_path):
    sc = SystemCursor(api, tmp_path)
    sc.take_snapshot()
    sc.apply("solar", 32)
    api.user_changes_scheme()
    assert not sc.still_ours()
    sc.release()  # yield: do not fight the user's choice
    new = dict(api.roles)
    sc.close()
    assert api.roles == new


def test_restore_without_snapshot_reloads_the_scheme(api):
    api.roles[ROLES["arrow"]] = (0, 0, 32, 32, "res-stuck")
    ok, _ = restore(api)
    assert ok and api.roles == api.scheme


@pytest.mark.skipif(sys.platform != "win32", reason="real cursor handles need Windows")
@pytest.mark.parametrize("theme", ["solar", "rubber", "gale", "storm"])
@pytest.mark.parametrize("size", [32, 40, 48, 64])
def test_real_handles_keep_their_hotspot(theme, size, tmp_path):
    """Creates real cursor handles and reads them back. Nothing is set system-wide."""
    from cursorfx.cursor import build
    from cursorfx.win32 import Api

    live = Api()
    handles = build(live, theme, size, tmp_path)
    try:
        assert set(handles) == set(ROLES.values())
        for name, ocr in ROLES.items():
            fp = live.fingerprint(handles[ocr])
            assert fp is not None
            if name not in art.ANIMATED:
                assert (fp[0], fp[1]) == art.pointer(theme, name, size)[1]
                assert (fp[2], fp[3]) == (size, size)
    finally:
        for handle in handles.values():
            live.destroy_cursor(handle)

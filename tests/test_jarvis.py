"""Offline checks for the Windows Jarvis launcher, with no real key or microphone."""

import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from freefall.providers import _http

spec = importlib.util.spec_from_file_location("jarvis", Path(__file__).resolve().parents[1] / "scripts/jarvis.py")
jarvis = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jarvis)


def test_chat_uses_freefall_without_images(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "unreal-test-value")
    monkeypatch.setenv("FREEFALL_DEEPSEEK_BASE_URL", "https://api.deepseek.com")

    def receive(req):
        assert str(req.url) == "https://api.deepseek.com/chat/completions"
        assert req.headers["authorization"] == "Bearer unreal-test-value"
        body = json.loads(req.content)
        assert body["model"] == "deepseek-flash"
        assert body["messages"][-1] == {"role": "user", "content": "Are you there?"}
        assert all(isinstance(msg["content"], str) for msg in body["messages"])
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=b'data: {"choices":[{"delta":{"content":"Yes, sir."}}]}\n\ndata: [DONE]\n\n',
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as client:
            monkeypatch.setattr(_http, "client", lambda *a, **kw: client)
            history = []
            assert await jarvis.chat("Are you there?", history) == "Yes, sir."
            assert [m.role for m in history] == ["user", "assistant"]

    asyncio.run(run())


@pytest.mark.parametrize("live", [False, True])
def test_desktop_does_not_skip_confirmations(monkeypatch, live):
    def run(args):
        assert not args.no_confirm and not args.yes_live and not args.no_tap
        assert args.live is live
        assert args.provider == jarvis.MODEL
        args.on_result(SimpleNamespace(status="done", summary="Read the title."))

    monkeypatch.setattr(jarvis.cli, "cmd_run", run)
    result = jarvis.desktop("--yes-live", live)
    assert result.endswith("Read the title.")
    assert ("Preview only" in result) is not live


def test_voice_cannot_select_live_mode(monkeypatch):
    voice = Mock(local=True)
    voice.listen.return_value = "/live"
    lines = iter(["", "/quit"])
    monkeypatch.setattr("builtins.input", lambda _: next(lines))
    monkeypatch.setattr(jarvis, "desktop", Mock())

    async def chat(text, history):
        assert text == "/live"
        return "Only chat."

    monkeypatch.setattr(jarvis, "chat", chat)
    jarvis.interact(voice)
    jarvis.desktop.assert_not_called()
    voice.say.assert_called_with("Only chat.")


def test_speech_failure_uses_windows_and_redacts(monkeypatch):
    play = Mock()
    monkeypatch.setitem(sys.modules, "winsound", SimpleNamespace(PlaySound=play, SND_MEMORY=4, SND_NODEFAULT=2))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "example-credential")
    voice = jarvis.Voice()
    voice.request = Mock(side_effect=RuntimeError("offline"))
    render = Mock(return_value=b"wav")
    monkeypatch.setattr(jarvis, "windows_wav", render)
    voice.say("Hello example-credential")
    assert "example-credential" not in voice.request.call_args.kwargs["speak"]
    assert "example-credential" not in render.call_args.args[0]
    assert voice.local
    play.assert_called_once_with(b"wav", 6)


def test_stale_tasks_are_closed_so_old_requests_never_reach_the_prompt(monkeypatch, tmp_path):
    from freefall.tasks import TaskStore

    store = TaskStore(tmp_path / "tasks.sqlite")
    for title in ("open WhatsApp", "scroll down", "open a new tab here"):
        store.add(title)
    store.close()
    monkeypatch.delenv("FREEFALL_DATA_DIR", raising=False)
    assert jarvis.close_stale_tasks() == 0  # not configured: never another store
    monkeypatch.setenv("FREEFALL_DATA_DIR", str(tmp_path))
    assert jarvis.close_stale_tasks() == 3
    store = TaskStore(tmp_path / "tasks.sqlite")
    assert {t.status for t in store.list()} == {"done"} and store.summary() == "none"
    store.close()


@pytest.mark.parametrize("live", [False, True])
def test_live_tasks_get_one_line_of_guidance(monkeypatch, live):
    seen = []

    def run(args):
        seen.append(args.text)
        args.on_result(SimpleNamespace(status="done", summary="Done."))

    monkeypatch.delenv("FREEFALL_DATA_DIR", raising=False)
    monkeypatch.setattr(jarvis.cli, "cmd_run", run)
    jarvis.desktop("open a new tab\nhere", live)
    if live:
        assert "\n" not in seen[0] and seen[0] == "open a new tab here" + jarvis.GUIDE
    else:
        assert seen[0] == "open a new tab\nhere"  # a preview acts on nothing
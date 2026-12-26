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

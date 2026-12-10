"""Unit tests for LLMClient provider selection, Gemini formatting, and retry behaviour."""
import pytest

from gtm import config
from gtm.common.llm import LLMClient, LLMError


class ScriptedLLM(LLMClient):
    """Real LLMClient with `_post` replaced so no network calls are made."""

    def __init__(self, script, **kwargs):
        self.script = list(script)
        self.payloads = []
        self.waits = []
        super().__init__(sleep=self.waits.append, **kwargs)

    def _post(self, payload):
        self.payloads.append(payload)
        return self.script.pop(0)


def test_gemini_success(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "gm-test-key")
    monkeypatch.setattr(config, "GEMINI_MODEL", "gemini-2.5-flash")

    client = ScriptedLLM([
        (200, {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}),
    ])

    assert client.available is True
    result = client.complete_json("Return JSON")
    assert result == {"ok": True}
    assert client.calls == 1
    assert client.payloads == [{
        "contents": [{"parts": [{"text": "Return JSON"}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
    }]


def test_gemini_retries_429_then_succeeds(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "gm-test-key")

    client = ScriptedLLM([
        (429, {"error": {"message": "rate limit"}}),
        (200, {"candidates": [{"content": {"parts": [{"text": "hello"}]}}]}),
    ])

    text = client.complete("Say hello")
    assert text == "hello"
    assert client.calls == 2
    assert len(client.waits) == 1


def test_gemini_missing_key(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")

    client = ScriptedLLM([])
    assert client.available is False
    with pytest.raises(LLMError, match="GEMINI_API_KEY is not set"):
        client.complete("Say hello")
    assert client.calls == 0

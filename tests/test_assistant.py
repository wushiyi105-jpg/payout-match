from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from payout_match.adapters.model_api import OpenAICompatibleClient
from payout_match.app.assistant import generate_draft
from payout_match.iface.settings_store import SettingsError, SettingsStore
from payout_match.ports.model_client import ModelError


class FakeModel:
    def __init__(self, payload=None, error: Exception | None = None):
        self.payload = payload or {}
        self.error = error
        self.calls = []

    def propose_fields(self, text):
        self.calls.append(text)
        if self.error:
            raise self.error
        return self.payload

    def test_connection(self) -> None:
        return None


def test_generate_draft_only_keeps_known_mapping_fields():
    fake = FakeModel(
        {
            "fields": {"order": "订单号", "net": "结算金额", "date": "结算日期", "evil": "不要"},
            "missing": [{"field": "ref", "reason": "银行摘要列没有表头"}],
            "notes": ["日期列可能是文本"],
        }
    )
    fields = [
        {"name": "order", "label": "平台订单号列"},
        {"name": "net", "label": "平台净额列"},
        {"name": "date", "label": "平台结算日期列"},
        {"name": "ref", "label": "银行摘要列"},
    ]
    draft = generate_draft("订单号,结算金额,结算日期\nO-1,10,2026-11-27", fake, fields, "fake-model")
    assert draft["fields"] == {"order": "订单号", "net": "结算金额", "date": "结算日期"}
    assert [item["field"] for item in draft["field_proposals"]] == ["order", "net", "date"]
    assert all(item["status"] == "待确认" for item in draft["field_proposals"])
    assert any("银行摘要列" in item for item in draft["missing"])
    assert draft["needs_review"] is True
    assert "识别 3 个字段" in draft["summary"]
    assert fake.calls == ["订单号,结算金额,结算日期\nO-1,10,2026-11-27"]


def test_generate_draft_rejects_empty_input():
    with pytest.raises(ModelError, match="请先粘贴"):
        generate_draft("  ", FakeModel(), [])


def test_generate_draft_surfaces_model_error():
    with pytest.raises(ModelError, match="超时") as exc:
        generate_draft("text", FakeModel(error=ModelError("timeout", "超时")), [], "fake-model")
    assert exc.value.code == "timeout"


def _response(status: int, payload: dict) -> httpx.Response:
    return httpx.Response(status, json=payload, request=httpx.Request("POST", "https://example.com"))


def test_openai_client_parses_fenced_json(monkeypatch):
    body = {"choices": [{"message": {"content": '```json\n{"fields":{"order":"订单号"}}\n```'}}]}
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: _response(200, body))
    client = OpenAICompatibleClient("https://example.com/v1/", "m", "sk", Path("prompts/payout-match_extract.md"))
    assert client.propose_fields("x") == {"fields": {"order": "订单号"}}


def test_openai_client_http_401_is_readable(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: _response(401, {}))
    client = OpenAICompatibleClient("https://example.com/v1", "m", "sk")
    with pytest.raises(ModelError) as exc:
        client.propose_fields("x")
    assert exc.value.code == "http"
    assert "Key 无效" in exc.value.message


def test_openai_client_timeout(monkeypatch):
    def boom(*args, **kwargs):
        raise httpx.TimeoutException("slow")

    monkeypatch.setattr(httpx, "post", boom)
    client = OpenAICompatibleClient("https://example.com/v1", "m", "sk")
    with pytest.raises(ModelError) as exc:
        client.propose_fields("x")
    assert exc.value.code == "timeout"


def test_openai_client_rejects_non_json_and_bad_schema(monkeypatch):
    monkeypatch.setattr(
        httpx, "post", lambda *args, **kwargs: _response(200, {"choices": [{"message": {"content": "not json"}}]})
    )
    client = OpenAICompatibleClient("https://example.com/v1", "m", "sk")
    with pytest.raises(ModelError) as exc:
        client.propose_fields("x")
    assert exc.value.code == "json"

    monkeypatch.setattr(
        httpx, "post", lambda *args, **kwargs: _response(200, {"choices": [{"message": {"content": '{"foo": 1}'}}]})
    )
    with pytest.raises(ModelError) as exc:
        client.propose_fields("x")
    assert exc.value.code == "schema"


def test_openai_client_test_connection_uses_minimal_request(monkeypatch):
    calls = []

    def fake_post(*args, **kwargs):
        calls.append(kwargs["json"])
        return _response(200, {"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    client = OpenAICompatibleClient("https://example.com/v1", "m", "sk")
    client.test_connection()
    assert calls[0]["messages"][0]["content"] == "只回复 ok"


def test_openai_client_review_methods_use_json_mode(monkeypatch):
    calls = []

    def fake_post(*args, **kwargs):
        calls.append(kwargs["json"])
        return _response(200, {"choices": [{"message": {"content": '{"action":"finish"}'}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    client = OpenAICompatibleClient("https://example.com/v1", "m", "sk")
    assert client.plan_trace({}, [])["action"] == "finish"
    assert client.judge_trace({}, [])["action"] == "finish"
    assert client.explain_trace({}, [], {})["action"] == "finish"
    assert client.generate_memo({}, [], {}, {})["action"] == "finish"
    assert all(call["response_format"] == {"type": "json_object"} for call in calls)
    assert all("max_tokens" in call for call in calls)
    assert all("复核" in call["messages"][0]["content"] for call in calls)


def test_settings_key_is_encrypted_and_never_plaintext(tmp_path):
    store = SettingsStore(tmp_path / "settings.json", secret_path=tmp_path / ".key", default_unit="CNY")
    store.save_profile("财务 大钊", "CNY")
    assert store.save_ai("https://example.com/v1", "glm-4.6", "sk-secret-1234") is True
    raw = (tmp_path / "settings.json").read_text("utf-8")
    assert "sk-secret-1234" not in raw
    assert "api_key_ciphertext" in raw
    view = store.ai_view()
    assert view["configured"] is True
    assert view["key_mask"] == "••••1234"
    assert store.ai_config() == {"base_url": "https://example.com/v1", "model": "glm-4.6", "api_key": "sk-secret-1234"}
    store.mark_test(False, "连接失败")
    assert store.ai_view()["verified"] is False
    assert store.ai_view()["last_test_error"] == "连接失败"
    store.delete_key()
    assert store.ai_config() is None
    assert store.ai_view()["has_key"] is False


def test_settings_migrates_legacy_plaintext_key(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps({"ai": {"base_url": "https://example.com", "model": "m", "api_key": "sk-old"}}), "utf-8"
    )
    store = SettingsStore(settings, secret_path=tmp_path / ".key", default_unit="CNY")
    data = store.read()
    assert "api_key" not in data["ai"]
    assert data["schema_version"] == 2
    assert store.ai_config()["api_key"] == "sk-old"


def test_settings_rejects_broken_json_and_bad_secret(tmp_path, monkeypatch):
    bad = tmp_path / "bad.json"
    bad.write_text("{not-json", "utf-8")
    with pytest.raises(SettingsError, match="损坏"):
        SettingsStore(bad, secret_path=tmp_path / ".key").read()
    monkeypatch.setenv("PAYOUT_MATCH_SECRET", "not-a-fernet-key")
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps({"ai": {"api_key": "sk-old"}}), "utf-8")
    with pytest.raises(SettingsError, match="Fernet"):
        SettingsStore(legacy).read()

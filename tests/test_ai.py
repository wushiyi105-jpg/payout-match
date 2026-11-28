from fastapi.testclient import TestClient

from payout_match.iface import web
from payout_match.iface.config import PRODUCT
from payout_match.iface.settings_store import SettingsStore
from payout_match.ports.model_client import ModelError


class FakeModel:
    def __init__(self, fields):
        self.fields = fields

    def propose_fields(self, text: str):
        assert text.strip()
        return {"fields": {k: str(v) for k, v in self.fields.items()}}

    def test_connection(self):
        return None


class FailingModel:
    def propose_fields(self, text: str):
        raise ModelError("timeout", "模型请求超过 20 秒")

    def test_connection(self):
        raise ModelError("http", "Key 无效或没有权限")


def _store(tmp_path):
    return SettingsStore(tmp_path / "settings.json")


def test_settings_save_encrypts_key_without_calling_model(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr(web, "settings_store", store)

    def should_not_call(config):
        raise AssertionError("保存配置不应请求模型")

    monkeypatch.setattr(web, "build_model_client", should_not_call)
    client = TestClient(web.app)
    response = client.post("/app/settings/ai", follow_redirects=False, data={"base_url": "https://example.com/v1", "model": "fake-model", "api_key": "sk-test-1234"})
    assert response.status_code == 303
    raw = (tmp_path / "settings.json").read_text("utf-8")
    assert "sk-test-1234" not in raw
    assert store.ai_view()["key_mask"].endswith("1234")
    assert "••••1234" in client.get("/app/settings/ai").text


def test_model_failure_keeps_text_and_writes_no_draft(tmp_path, monkeypatch):
    store = _store(tmp_path)
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", store)
    monkeypatch.setattr(web, "build_model_client", lambda config: FailingModel())
    client = TestClient(web.app)
    text = "这是一段不能丢的原文"
    response = client.post("/app/assistant", data={"text": text})
    assert response.status_code == 200
    assert text in response.text
    assert "模型请求超过 20 秒" in response.text
    assert "回填到表单" not in response.text


def test_unconfigured_assistant_does_not_use_local_rules(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr(web, "settings_store", store)
    client = TestClient(web.app)
    text = "没有模型也不能假装成功"
    response = client.post("/app/assistant", data={"text": text})
    assert response.status_code == 200
    assert "尚未保存完整的 Base URL" in response.text
    assert text in response.text


def test_draft_applies_to_form_and_can_be_saved(tmp_path, monkeypatch):
    store = _store(tmp_path)
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", store)
    monkeypatch.setattr(web, "build_model_client", lambda config: FakeModel(PRODUCT["sample"]))
    client = TestClient(web.app)
    response = client.post("/app/assistant", data={"text": "样例原文"})
    assert response.status_code == 200
    assert "待确认" in response.text
    match = __import__("re").search(r"/app\?draft=([0-9a-f]+)", response.text)
    assert match, response.text
    filled = client.get(f"/app?draft={match.group(1)}")
    assert filled.status_code == 200
    assert str(PRODUCT["sample"][PRODUCT["fields"][0]["name"]]) in filled.text
    saved = client.post("/app/run", data=PRODUCT["sample"], follow_redirects=False)
    assert saved.status_code == 303

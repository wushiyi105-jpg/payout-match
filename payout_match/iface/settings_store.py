"""本机设置：模型 Key 服务端加密、明文迁移与状态分离。"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken


class SettingsError(ValueError):
    """设置文件不可读或密钥不可用。"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class SettingsStore:
    """单用户设置文件。Key 不落明文；页面只拿掩码和配置状态。"""

    def __init__(
        self,
        settings_path: Path,
        secret_path: Path | None = None,
        default_unit: str = "件",
        secret_env: str = "PAYOUT_MATCH_SECRET",
    ) -> None:
        self.settings_path = Path(settings_path)
        self.secret_path = Path(secret_path) if secret_path else self.settings_path.parent / ".settings.key"
        self.default_unit = default_unit
        self.secret_env = secret_env
        self._fernet: Fernet | None = None

    def _fernet_client(self) -> Fernet:
        if self._fernet is not None:
            return self._fernet
        configured = os.getenv(self.secret_env, "").strip()
        if configured:
            key = configured.encode("utf-8")
        elif self.secret_path.exists():
            key = self.secret_path.read_bytes().strip()
        else:
            key = Fernet.generate_key()
            self.secret_path.parent.mkdir(parents=True, exist_ok=True)
            self.secret_path.write_bytes(key)
            try:
                self.secret_path.chmod(0o600)
            except OSError:
                pass
        try:
            self._fernet = Fernet(key)
        except (ValueError, TypeError) as exc:
            raise SettingsError(f"{self.secret_env} 不是有效的 Fernet 密钥") from exc
        return self._fernet

    def _encrypt(self, raw: str) -> str:
        return self._fernet_client().encrypt(raw.encode("utf-8")).decode("utf-8")

    def _decrypt(self, token: str) -> str:
        try:
            return self._fernet_client().decrypt(token.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise SettingsError("已保存的模型 Key 无法解密；请重新录入") from exc

    def _read_raw(self) -> dict[str, Any]:
        if not self.settings_path.exists():
            return {}
        try:
            data = json.loads(self.settings_path.read_text("utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise SettingsError("设置文件损坏；请修复或移走 data/settings.json 后重试") from exc
        if not isinstance(data, dict):
            raise SettingsError("设置文件必须是 JSON 对象")
        return data

    def _write(self, data: dict[str, Any]) -> None:
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        target = self.settings_path.with_suffix(".tmp")
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        target.replace(self.settings_path)
        try:
            self.settings_path.chmod(0o600)
        except OSError:
            pass

    def read(self) -> dict[str, Any]:
        data = self._read_raw()
        changed = False
        ai = data.setdefault("ai", {})
        if "api_key" in ai:
            legacy = str(ai.pop("api_key") or "").strip()
            if legacy:
                ai["api_key_ciphertext"] = self._encrypt(legacy)
                ai["api_key_last4"] = legacy[-4:]
            ai["last_test_ok"] = False
            ai["last_test_error"] = "Key 已迁移，待验证"
            changed = True
        if data.get("schema_version") != 2:
            data["schema_version"] = 2
            changed = True
        data.setdefault("display_name", "本机用户")
        data.setdefault("unit", self.default_unit)
        if changed:
            self._write(data)
        return data

    def save_profile(self, display_name: str, unit: str) -> None:
        data = self.read()
        data["display_name"] = display_name.strip()[:40] or "本机用户"
        data["unit"] = unit.strip()[:20] or self.default_unit
        self._write(data)

    def save_ai(self, base_url: str, model: str, api_key: str) -> bool:
        data = self.read()
        ai = data.setdefault("ai", {})
        incoming_key = (api_key or "").strip()
        ai["base_url"] = base_url.strip()[:300]
        ai["model"] = model.strip()[:100]
        if incoming_key:
            ai["api_key_ciphertext"] = self._encrypt(incoming_key)
            ai["api_key_last4"] = incoming_key[-4:]
        ai["last_test_ok"] = False
        ai["last_test_at"] = ""
        ai["last_test_error"] = ""
        self._write(data)
        return bool(ai.get("api_key_ciphertext"))

    def delete_key(self) -> None:
        data = self.read()
        ai = data.setdefault("ai", {})
        for name in ("api_key_ciphertext", "api_key_last4"):
            ai.pop(name, None)
        ai["last_test_ok"] = False
        ai["last_test_at"] = ""
        ai["last_test_error"] = ""
        self._write(data)

    def ai_config(self) -> dict[str, str] | None:
        data = self.read()
        ai = data.get("ai", {})
        token = str(ai.get("api_key_ciphertext") or "")
        base_url = str(ai.get("base_url") or "").strip()
        model = str(ai.get("model") or "").strip()
        if not (token and base_url and model):
            return None
        return {"base_url": base_url, "model": model, "api_key": self._decrypt(token)}

    def ai_view(self) -> dict[str, Any]:
        data = self.read()
        ai = data.get("ai", {})
        has_key = bool(ai.get("api_key_ciphertext"))
        return {
            "base_url": str(ai.get("base_url") or ""),
            "model": str(ai.get("model") or ""),
            "has_key": has_key,
            "key_mask": ("••••" + str(ai.get("api_key_last4") or "")) if has_key else "未保存",
            "configured": bool(has_key and ai.get("base_url") and ai.get("model")),
            "verified": bool(ai.get("last_test_ok")),
            "last_test_at": str(ai.get("last_test_at") or ""),
            "last_test_error": str(ai.get("last_test_error") or ""),
        }

    def mark_test(self, ok: bool, error: str = "") -> None:
        data = self.read()
        ai = data.setdefault("ai", {})
        ai["last_test_ok"] = ok
        ai["last_test_at"] = _utc_now()
        ai["last_test_error"] = "" if ok else error[:80]
        self._write(data)


__all__ = ["SettingsError", "SettingsStore"]

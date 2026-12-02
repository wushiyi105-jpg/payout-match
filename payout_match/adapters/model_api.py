"""OpenAI 兼容模型适配器。Key 只在内存中使用，不写日志、不进页面。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx

from payout_match.ports.model_client import ModelError

ROOT = Path(__file__).resolve().parents[2]
TIMEOUT = float(os.getenv("PAYOUT_MATCH_AI_TIMEOUT", "20"))


class OpenAICompatibleClient:
    def __init__(self, base_url: str, model: str, api_key: str, prompt_path: Path | None = None) -> None:
        if not base_url.startswith(("https://", "http://")):
            raise ModelError("bad_base_url", "API 地址必须以 http:// 或 https:// 开头")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.prompt_path = prompt_path or (ROOT / "prompts" / "payout-match_extract.md")
        self._prompts = {
            "plan": (ROOT / "prompts" / "payout-match_plan.md").read_text(encoding="utf-8"),
            "judge": (ROOT / "prompts" / "payout-match_judge.md").read_text(encoding="utf-8"),
            "explain": (ROOT / "prompts" / "payout-match_explain.md").read_text(encoding="utf-8"),
            "generate": (ROOT / "prompts" / "payout-match_generate.md").read_text(encoding="utf-8"),
        }

    def _prompt(self) -> str:
        try:
            return self.prompt_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ModelError("prompt_missing", "字段提示词文件缺失：prompts/payout-match_extract.md") from exc

    def _endpoint(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    def _request(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": 0}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        try:
            response = httpx.post(
                self._endpoint(),
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json=body,
                timeout=TIMEOUT,
            )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise ModelError("timeout", f"模型请求超过 {TIMEOUT:g} 秒") from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in (401, 403):
                message = "Key 无效或没有权限"
            elif status == 429:
                message = "模型限流；请稍后重试"
            else:
                message = f"模型接口返回 HTTP {status}"
            raise ModelError("http", message) from exc
        except httpx.HTTPError as exc:
            raise ModelError("network", "无法连接模型接口；请检查 Base URL 和网络") from exc
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ModelError("protocol", "模型返回不是 OpenAI 兼容格式") from exc
        return {"content": content}

    def propose_fields(self, text: str) -> dict[str, Any]:
        result = self._request(
            [
                {"role": "system", "content": self._prompt()},
                {"role": "user", "content": text},
            ]
        )
        content = result["content"]
        if not isinstance(content, str) or not content.strip():
            raise ModelError("empty", "模型没有返回字段内容")
        cleaned = content.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.startswith("json"):
                cleaned = cleaned[4:]
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise ModelError("json", "模型返回不是合法 JSON；请重试或手动填写") from exc
        if not isinstance(parsed, dict) or not isinstance(parsed.get("fields"), dict):
            raise ModelError("schema", "模型返回缺少 fields 对象")
        return parsed

    def _chat_json(self, kind: str, payload: dict[str, Any], max_tokens: int = 1600) -> dict[str, Any]:
        messages = [
            {"role": "system", "content": self._prompts[kind]},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        result = self._request(messages, json_mode=True, max_tokens=max_tokens)
        content = result["content"]
        if not isinstance(content, str) or not content.strip():
            raise ModelError("empty", "模型没有返回复核内容")
        cleaned = content.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.startswith("json"):
                cleaned = cleaned[4:]
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise ModelError("json", "模型返回不是合法 JSON；可重新生成") from exc
        if not isinstance(parsed, dict):
            raise ModelError("schema", "模型返回必须是 JSON 对象")
        return parsed

    def plan_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        return self._chat_json("plan", {"context": context, "history": history}, max_tokens=500)

    def judge_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        return self._chat_json("judge", {"context": context, "history": history}, max_tokens=1200)

    def explain_trace(
        self,
        context: dict[str, Any],
        history: list[dict[str, Any]],
        judgment: dict[str, Any],
    ) -> dict[str, Any]:
        return self._chat_json(
            "explain",
            {"context": context, "history": history, "judgment": judgment},
            max_tokens=1200,
        )

    def generate_memo(
        self,
        context: dict[str, Any],
        history: list[dict[str, Any]],
        judgment: dict[str, Any],
        explanation: dict[str, Any],
    ) -> dict[str, Any]:
        return self._chat_json(
            "generate",
            {"context": context, "history": history, "judgment": judgment, "explanation": explanation},
            max_tokens=1800,
        )

    def test_connection(self) -> None:
        self._request([{"role": "user", "content": "只回复 ok"}])


__all__ = ["OpenAICompatibleClient"]

"""模型端口：应用层只依赖这个协议，不直接碰 HTTP。"""

from __future__ import annotations

from typing import Any, Protocol


class ModelError(Exception):
    """模型不可用、超时或输出不符合约定。code 供页面稳定展示。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ModelClient(Protocol):
    def propose_fields(self, text: str) -> dict[str, Any]:
        """从自由文本提取字段，返回 {"fields": {...}, "missing": [...], "notes": [...]}。"""

    def test_connection(self) -> None:
        """发一次最小请求；失败抛 ModelError。"""


__all__ = ["ModelClient", "ModelError"]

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

    def plan_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        """只读工具规划：返回下一步 action 和 args。"""

    def judge_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        """根据本批对账结果和工具轨迹给出关批风险判断。"""

    def explain_trace(
        self,
        context: dict[str, Any],
        history: list[dict[str, Any]],
        judgment: dict[str, Any],
    ) -> dict[str, Any]:
        """解释判断依据、待平项和差额。"""

    def generate_memo(
        self,
        context: dict[str, Any],
        history: list[dict[str, Any]],
        judgment: dict[str, Any],
        explanation: dict[str, Any],
    ) -> dict[str, Any]:
        """生成可编辑的回款复核单。"""

    def test_connection(self) -> None:
        """发一次最小请求；失败抛 ModelError。"""


__all__ = ["ModelClient", "ModelError"]

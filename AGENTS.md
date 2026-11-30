# AGENTS

本仓遵守 `docs/PRODUCT_STANDARD.md`（《新项目立项与商用交付标准 v1.3》）。

- 业务规则只在 `domain/` 的纯函数；Web、CLI、导出共用 `app/service.py` 的用例函数，不各自算一套。
- `app/` 不直接导入 SQLAlchemy；通过 `ports/store.py` 的 `Store` 契约和 `configure_store()` 注入 `adapters/db.py`。
- 金额一律整数分；日期在领域层用 ISO 字符串；跨层不要传浮点金额。
- 助手只给列映射草稿，用户确认后才建批次；不把模型输出直接写数据库。
- 第三方参考只记思路，不复制代码、历史或整套界面。
- 提交前：`uv run ruff check .`、`uv run mypy payout_match`、`uv run pytest -q --cov=payout_match --cov-report=term-missing`。
- 改动迁移后：`uv run python scripts/check_migrations.py`，必须同时验证空库和旧 v0.1.1 `records` 库。
- 改动 UI 后：`uv run python scripts/capture_ui.py`；截图/GIF 必须来自最新 CSS 和模板。

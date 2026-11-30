# 变更记录

## 0.1.3 · 2026-11-30

- 重构为“平台结算 × 银行到账”双边对账工作台：新领域模型 `PayoutBatch / PayoutLine / BankEntry / MatchDecision`，金额整数分，日期 ISO。
- 新表 `payout_batches / payout_lines / bank_entries / match_decisions / assistant_drafts`；Alembic `0001` 兼容旧 `records` 库，`0002` 建新表。
- CSV 导入：平台/银行双文件、表头别名、列映射预览、前 3 行、金额单位元/分、重复订单报错；`import_key` 唯一约束做重复导入幂等。
- 匹配：单号+金额 exact；同金额不同单号且日期差 ≤5 天 near；同日同额多笔 ambiguous，强制人工接受；退款负净额自动 refund。
- 批次详情：左右双栏、顶部差额、未平明细、逐笔接受/标差异、银行标多出、revision 乐观锁 409、关批。
- 导出：未平 CSV / Markdown 保留原始 CSV 行号；页面、CLI、导出共用同一服务。
- 新增 `demo` / `doctor` CLI；`doctor` 检查数据库、样例和模型配置，输出 JSON。
- AI 助手只建议列映射，不建批次；模型返回做 schema 校验；Key 本机 Fernet 加密，只显示末四位。
- UI 重写：暖纸铜色主题、三行 headline、移动端平台/银行表格压缩、未平表改卡片、360/390 不横移；新增 `scripts/capture_ui.py` 真实 Playwright 截图和 GIF。
- 工程：`ruff` + `mypy` + 覆盖率门槛 75%（实际 84.9%，60 tests）；空库/旧库迁移检查；`scripts/export_examples.py` 生成真实样例。
- CI：Python 3.10/3.12 矩阵、JUnit 写入 job summary、覆盖率 XML、空库/旧库迁移、样例导出、Playwright UI 证据 artifact、Docker build。
- Docker：新增 `Dockerfile`（python:3.12-slim + uv lock + healthcheck）、`.dockerignore`。
- 文档：README/PAGES/UI-EVIDENCE/REFERENCES/AGENTS 改为 v0.1.3 双边对账口径，写清真实数据、边界和未验证项。

## 0.1.1 · 2026-11-29

- 新增独立模型设置页 `/app/settings/ai`：OpenAI 兼容 Base URL、模型名、Key；Key 以 Fernet 密文本机保存，页面只显示末四位。
- 保存配置不请求模型；测试连接才发一次最小请求，失败码进页面。
- AI 助手改为真实模型适配器：只提出字段候选，每条标“待确认”；无模型/超时/JSON 错误保留原文，不再用本地规则假装 AI。
- 工作台顶部显示最近处理摘要，并加入“让 AI 帮我填”入口。
- CI 使用 `set -o pipefail`，pytest 失败码不被 `tee` 吞掉；同提交 JUnit 写入 job summary 和公开日志。
- 边界：真实模型连接与真实用户试用仍需你用自己的 Key/真实任务验证；不以开发者 Key 代验。

## 0.1.0 · 2026-11-28

- 首个可运行版本：回款对账主流程、Web 工作台、CLI、SQLite 持久化与导出。
- 样例：5 项待核对。

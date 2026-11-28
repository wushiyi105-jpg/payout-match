# Payout Match

**回款对账。平台净额与银行入账按单号和金额对齐；同日同额不自动合并，未确认的匹配留在待核对区。**

Payout Match 只解决一个明确时刻：平台说打了，银行说少了，差在哪一笔。 输入是用户手里的真实清单，输出是一份能带走、能复核的单。

## 真实样例

点开应用可一键填入内置样例，得到：`5 项待核对`。

内置样例由本地规则计算，不是效果图；落地页、工作台结果和导出文件使用同一份 `run()` 返回值。

## 跑起来

```powershell
uv sync --locked
uv run python -m payout_match demo
uv run python -m payout_match web --port 8000
```

打开 `http://127.0.0.1:8000`。数据库默认 `data/payout-match.db`，可用 `PAYOUT_MATCH_DB` 覆盖。

## 主流程

1. 导入结算与银行流水
2. 按单号和金额匹配
3. 导出未平差异

字段要求见工作台内占位提示；提交后会检查缺列、重复、负数、非法日期或关系断点，错误回到表单并指出具体项。

## 页面

| 页面 | 路径 | 用途 |
| --- | --- | --- |
| 落地页 | `/` | 用途、真实结果、开始入口 |
| 工作台 | `/app` | 输入、样例、最近处理 |
| 记录列表 | `/app/records` | 历史结果 |
| 结果详情 | `/app/records/{id}` | 指标、逐项表、异常、原始输入 |
| CSV / Markdown | `/app/records/{id}.csv`、`.md` | 可复核导出 |
| AI 助手 | `/app/assistant` | 文本 → 字段草稿，用户确认 |
| 个人主页 | `/app/me` | 本机身份与偏好 |
| 设置 | `/app/settings` | 显示名、默认单位、模型配置 |
| 帮助 | `/help` | 数据位置、失败恢复 |

## AI 边界

助手通过 OpenAI 兼容的 `/chat/completions` 提取字段候选，每条标“待确认”；保存仍走原表单校验。未配置、鉴权失败、限流、超时或 JSON 不合法时保留原文，用户可手填继续；不再用本地规则假装 AI。模型设置页 `/app/settings/ai` 支持保存、替换、删除 Key 和主动测试连接；Key 以 Fernet 密文本机保存，页面只显示末四位。真实模型连接待用户用自己的 Key 验证，CI 不调用第三方模型。

## 工程

FastAPI + Jinja + SQLite + SQLAlchemy + Alembic + Pydantic + Typer，Python ≥3.10。分层为 `domain/`、`app/`、`ports/`、`adapters/`、`iface/`；Web 与 CLI 共用 `app/service.execute`。

```powershell
uv run ruff check .
uv run pytest
uv run alembic upgrade head
```

## 已知边界

- 本地单机版，无多用户登录；身份与偏好存 `data/settings.json`。
- 样例只覆盖一条主流程；真实用户试用与收费假设尚未验证。
- 上传附件入口只保留字段，当前不保存原始文件。

## 许可

MIT。作者署名 shiyi。

## 界面证据

以下为本机实跑、Playwright + Chrome 无头截图的真实页面，不是效果图：

![工作台 1280](assets/shots/payout-match-workbench-1280.png)

![结果 390](assets/shots/payout-match-result-390.png)

![工作台 360](assets/shots/payout-match-workbench-360.png)

- 桌面工作台 1280、平板 768、手机 390 / 360 均已跑主流程。
- 结果页、设置页各有一张手机截图，导出与设置保存由测试覆盖。
- 全部截图见 `assets/shots/`。

# Payout Match

[![test](https://github.com/wushiyi105-jpg/payout-match/actions/workflows/test.yml/badge.svg?branch=master)](https://github.com/wushiyi105-jpg/payout-match/actions/workflows/test.yml)
![version](https://img.shields.io/badge/version-0.1.4-8a4d24)
![license](https://img.shields.io/badge/license-MIT-216a5b)

**平台结算 × 银行到账的双边对账工作台。平台说打了，银行说少了，差在哪一笔。**

Payout Match 面向一个小商家财务或自由职业者：手上有一份平台结算 CSV、一份银行到账 CSV，需要在当天确认哪几笔已经到账、哪几笔少到/多到/同额重复。它不做“差不多”的汇总，而是把每条平台净额与银行流水放在左右两栏，逐笔接受或标差异，并把未平项按 CSV 原行号交还。

当前版本 **v0.1.4**。内置两批真实可复算样例；页面、CLI 和导出共用同一条对账服务。

## 一条完整主流程

1. 上传或粘贴平台结算 CSV 与银行流水 CSV。
2. 预览表头、前 3 行和列映射；确认订单号、净额、日期、金额单位。
3. 在左右双栏台逐笔接受匹配；同日同额多笔必须人工选择，不自动合并。
4. 平台净额为负的退款抵扣行不需要银行到账。
5. 没有候选的行标为差异，银行多出的流水单独标出。
6. 导出未平 CSV / Markdown；CSV 行号能回到原始上传文件。

## 真实样例结果

两批样例的数据库和导出文件不是效果图，均由本地 SQLite + 纯规则计算：

| 批次 | 平台应到 | 银行到账 | 差额 | 待核对 |
| --- | ---: | ---: | ---: | ---: |
| `b-261125-a` | ¥192.50 | ¥320.50 | +¥128.00 | 3 项 |
| `b-261126-b` | ¥303.00 | ¥493.00 | +¥190.00 | 5 项 |
| 合计 | ¥495.50 | ¥813.50 | +¥318.00 | 8 项 |

重点样例：

- 部分退款：`O-1002` 商品 80.00 - 手续费 6.50 - 退款 9.00 = 净额 64.50。
- 同日同额两笔：`O-1001` 银行有两笔 128.00；`O-2001` 银行有两笔 220.00，均进入人工选择。
- 近似单号：`TXN-61126-35` 到账 35.00，对应平台 `O-2002` 净额 35.00，金额相同、单号不同，标为近似候选。
- 退款：`O-1003 -12.00`、`O-2004 -20.00` 自动识别为退款抵扣，不要求到账。

可直接打开 `examples/demo-b-261125-a.json`、`examples/unresolved-b-261126-b.csv`、`examples/unresolved-b-261126-b.md` 复核。

## 跑起来

```powershell
uv sync --locked
uv run python -m payout_match demo
uv run python -m payout_match web --port 8000
```

打开 `http://127.0.0.1:8000`。数据库默认 `data/payout-match.db`，可用 `PAYOUT_MATCH_DB` 覆盖；设置文件、Fernet 密钥和模型超时见 `.env.example`。

Docker：

```powershell
docker build -t payout-match .
docker run --rm -p 8000:8000 payout-match
```

master 分支 CI 构建并推送 `ghcr.io/wushiyi105-jpg/payout-match:0.1.4`；PR 只构建不推送。容器健康检查访问 `/health`。

## 页面

| 页面 | 路径 | 用途 |
| --- | --- | --- |
| 落地页 | `/` | 产品用途、真实样例结果、开始入口 |
| 待平差异 | `/app` | 差额合计、批次进度、未平明细 |
| 批次列表 | `/app/batches` | 两批及后续导入的摘要 |
| 双边对账台 | `/app/batches/{id}` | 平台左栏、银行右栏、接受/标差异、关批 |
| 导入 | `/app/imports/new` | 两份 CSV、批次元数据、内置样例 |
| 列映射确认 | `/app/imports/preview` | 表头识别、前 3 行、金额单位、重复导入说明 |
| 未平导出 | `/app/batches/{id}/export/unresolved.csv`、`.md` | 保留 CSV 原行号 |
| AI 回款复核 | `/app/batches/{id}/review`、`/app/reviews/{id}` | 判断能不能关批、解释差额、生成可编辑复核单、409 保留输入 |
| 复核单导出 | `/app/reviews/{id}/export.md` | 判断、解释、工具轨迹和四段复核单 |
| AI 认表头 | `/app/assistant` | 只建议列映射，不建批次 |
| 设置 | `/app/settings`、`/app/settings/ai` | 本机身份、金额单位、模型 Base URL/模型/Key |
| 个人主页 | `/app/me` | 本机身份与生效设置 |
| 帮助 | `/help` | 数据位置、失败恢复、重复导入 |
| 健康检查 | `/health` | 批次与未平数量 |

旧入口 `/app/records`、`/app/records/{id}`、`/app/run` 以 307 跳到新工作台，已有书签不会断。

## AI 边界 · 列映射

AI 助手只做一件事：从用户粘贴的表头文字里建议列映射。字段白名单来自 `PRODUCT["ai_fields"]`，每条建议都标“待确认”；用户仍需在预览页核对并提交。未配置模型、鉴权失败、超时、非 JSON 或 schema 不符时，页面保留原文并让人手填，不会调用本地规则假装模型。

模型 Key 用 Fernet 密文保存在本机，页面只显示末四位；“已保存”和“已验证”分开。真实模型连接尚未由开发者 Key 代验，需用户配置自己的 Key 后主动测试。

## AI 回款复核

批次页右上角“AI 复核本批”进入确认页，勾选后才会发送本批对账摘要：平台/店铺、银行账户掩码、币种、平台净额行、银行到账行、原 CSV 行号和未平计数。CSV 原文、源文件名、模型 Key、设置文件和本机路径不发送。

四项能力都走同一条只读链路：

1. **判断**：本机规则先算风险下限；有平台未到账、同额多笔、银行多出等阻断项时强制 `high`，模型不能把“不能关批”写成“可以直接关批”。
2. **解释**：点名受影响的平台订单号或银行流水，说明差额方向和待平原因；引用只能是 `summary`、`metric:*`、`line:*`、`bank:*`、`tool:*`。
3. **生成**：输出四段复核单“当前批次 / 关批前必须处理 / 交给复核人 / 边界”；有阻断项时强制替换“关批前必须处理”，不能出现“可以直接关批”。
4. **只读规划**：最多 5 步，只允许 `batch_context`、`unresolved_items`、`item_context`、`close_basis`、`finish`；越界编号、额外参数、重复动作和未知工具都会停下并记录。

复核单可编辑保存；保存只改复核单，不改源批次、匹配决定或 CSV。旧页面提交返回 409，服务器把本次标题和正文回填到页面，不覆盖别人的 revision。v0.1.4 的 UI 证据使用本地 OpenAI 兼容测试桩，不是真实语言模型；真实模型质量、费用和用户试用仍需单独验证。

## 工程与验证

```powershell
uv run ruff check .
uv run mypy payout_match
uv run pytest -q --cov=payout_match --cov-report=term-missing
uv run python scripts/check_migrations.py
uv run python scripts/export_examples.py
uv run python scripts/capture_ui.py
```

- 本地：67 个测试通过，覆盖率 84.28%；ruff 和 mypy 通过。
- 迁移：空库建到 `head`；旧 v0.1.1 `records` 库升级后旧数据保留，新六表齐全（含 `payout_reviews`）。
- 结构：`domain/` 纯规则、`app/` 用例、`ports/` 契约、`adapters/` SQLite/模型、`iface/` FastAPI/Jinja/CLI；`app` 不直接导入 SQLAlchemy。
- 数据：金额一律整数分；SQLite 写事务用 `BEGIN IMMEDIATE`，决定带 revision 乐观锁；复核单单独 revision；重复导入由 `import_key` 唯一约束兜底。
- CI：Python 3.10/3.12 矩阵，ruff、mypy、覆盖率门槛、JUnit、空库/旧库迁移、样例导出、Playwright 截图三件套、Docker build。

## UI 证据

全部由 Playwright 驱动 Chromium、按真实视口截图，脚本见 `scripts/capture_ui.py` 和 `scripts/capture_review_v014.py`：

- `assets/shots/payout-match-landing-1280.png`
- `assets/shots/payout-match-workbench-1280.png`
- `assets/shots/payout-match-batch-a-1280.png`
- `assets/shots/payout-match-settings-1280.png`
- `assets/shots/payout-match-assistant-1280.png`
- `assets/shots/payout-match-import-preview-1280.png`
- `assets/shots/payout-match-error-import-1280.png`
- `assets/shots/payout-match-conflict-1280.png`
- `assets/shots/payout-match-batch-b-390.png`
- `assets/shots/payout-match-settings-390.png`
- `assets/shots/payout-match-workbench-768.png`
- `assets/shots/payout-match-workbench-360.png`
- `assets/shots/payout-match-v0.1.4-batch-1280.png`：批次页 AI 复核入口
- `assets/shots/payout-match-v0.1.4-consent-1280.png`：发送范围与确认框
- `assets/shots/payout-match-v0.1.4-review-1280.png`：high 判断、5 步轨迹、四段复核单
- `assets/shots/payout-match-v0.1.4-review-saved-1280.png`：首次保存 revision 2
- `assets/shots/payout-match-v0.1.4-review-conflict-409-1280.png`：旧页面 409，保留输入
- `assets/shots/payout-match-v0.1.4-review-recovered-1280.png`：冲突恢复后 revision 4
- `assets/shots/payout-match-v0.1.4-review-390.png`：手机 390 单列可读
- `assets/evidence/payout-match-v0.1.4-review-ui.json`：47 项 DOM/截图检查，全 true
- `assets/evidence/payout-match-v0.1.4-review-branches.json`：阻断 5 步与干净 2 步分支
- `assets/evidence/payout-match-v0.1.4-review.md`：真实导出的 Markdown
- `assets/demo.gif`：真实浏览器操作录屏（工作台 → 导入 → 预览 → 双边台 → 未平区）

## 已知边界

- 本地单机版，没有多用户登录和服务器权限隔离；身份与偏好存本机设置文件。
- 真实用户试用、真实银行/平台接口、真实模型连接均未验证；样例是可复算的真实 CSV 流程，不等同于生产数据接入。v0.1.4 的 AI 复核 UI 证据使用本地 OpenAI 兼容测试桩，不是真实语言模型。
- 未做多币种换算；币种随批次保存，界面只显示批次币种。
- 表格在窄屏允许面板内横滑；整页不横移，主要动作在手机上仍可完成。

## 许可与作者

MIT。作者：Loreta Klohs · 邮箱 LoretaKlohs@outlook.com。

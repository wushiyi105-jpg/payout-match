# 变更记录

## 0.1.12 · 2026-12-04

- D2：`claim_attempt` 增加显式执行者 owner，执行者身份只来自本次执行令牌，不再从数据库快照的 `lease_owner` 继承；活跃租约下第二执行者直接冲突，过期才可接管。
- 执行者令牌不写入持久化 payload；paused/cancelled 清租约；`save_task` 用同一令牌做运行态回写门禁；`drive` 不再用进程内锁串行化租约判定。
- 新增 `tests/test_lease_owner.py`：A 持租约时 B 重载后零推进、到期接管与旧 owner 回写拒绝、失败/取消释放、attempts 预算。远端 CI 结果见本 tag JUnit。

## 0.1.6 · 2026-12-03

- R3 并发补证：两条独立 SQLite 连接以同一 revision 同时保存复核备忘录，只一条成功，另一条返回可恢复冲突；数据库保留成功内容。仅测试与证据变更，业务代码不变。
- 版本 0.1.6。

# 变更记录

## 0.1.11 · 2026-12-03

- D1 任务页暂停/失败表单改为提交 `/resume`，advance 在暂停态先做恢复状态转换，按钮不再静默无效。
- D2 模型调用前抢占改为带 owner 的租约 CAS：未到期租约拒绝第二个执行者，过期租约才可接管；只有持有者能续租或写运行态结果。
- D3 `/reconfirm` 绑定页面配置指纹并展示旧/新目的地与模型；页面打开后配置再变返回 409，不再自动采用最新配置。
- D4 复核结果 ID 改为由 task_id 决定的稳定值，column-map 完成态补写引用且保存幂等。
- D5 任务页截图改为同提交 uvicorn 真实路由 + SQLite 持久化任务 + Playwright 实际访问，记录 URL、任务 ID 与动作状态。
- 版本 0.1.11。## 0.1.10 · 2026-12-03

- C1 重放检查点新增工具名、规范化参数和源版本绑定；复用前逐项比对，参数不一致直接拒绝，避免跨任务或改参后误用旧结果。
- C10 完成态与固定结果 ID 按同一顺序落库；config-map 增加“结果已写、引用未写”恢复路径，任务页可补引用且不重跑模型；取消任务不再被复核入口自动改回运行。
- 回归覆盖重放元数据、暂停后真实 `/resume` 端点和完成态补引用；版本 0.1.10。

## 0.1.9 · 2026-12-03

- C1 重放检查点新增工具名、规范化参数和源版本绑定；复用前逐项比对，参数不一致直接拒绝，避免跨任务或改参后误用旧结果。
- C10 完成态与固定结果 ID 按同一顺序落库；config-map 增加“结果已写、引用未写”恢复路径，任务页可补引用且不重跑模型；取消任务不再被复核入口自动改回运行。
- 回归覆盖重放元数据、暂停后真实 `/resume` 端点和完成态补引用；版本 0.1.9。

## 0.1.8 · 2026-12-03

- 修复 Docker CI：tag 构建不再拉取尚未推送的 GHCR 镜像，改为本地 `load` 后用 `payout-smoke:ci` 做健康检查；版本号同步到工作流。
- 版本 0.1.8。

## 0.1.7 · 2026-12-03

- 按 Codex C1–C10 复验整改：工具执行改为显式注入，避免并发任务串线；模型调用前在数据库抢占执行权并预留 attempt，失败调用也计入 8 次预算；恢复、取消、配置指纹和确认页过期校验补齐。
- 复核完成时先落结果再写完成态，任务 ID 派生固定结果 ID，重复恢复不会重复生成复核单；任务页恢复真实产品用语和返回路由，补 1280/768/390/360 截图。
- 版本 0.1.7。

## 0.1.5 · 2026-12-03

- 按 R2 增加可恢复的 AI 复核任务：每次模型/工具调用成功即写 `records`（kind=`payout-task`）检查点；进程退出或请求中断后从第一个未完成调用继续，已完成的工具步骤不重复执行。
- 任务支持暂停恢复、取消、幂等键（批次 id + revision）、并发 `version` 条件写、8 次成功模型调用/15 分钟预算；批次 revision 变化停在 `stale`，目的地/模型/Key 指纹变化停在 `config_changed`。
- 按 R3 把 `update_review` 改为带 `revision` 条件的原子 UPDATE，并发保存只允许一个写入者成功，冲突方拿到最新 revision。
- 按 R5 新增「同一决策器因 observation 改变下一步」的行为测试；按 R8 在确认页和任务页显示本次请求目的地主机与模型名。
- 按 R9 统一作者署名为大钊（页脚、帮助页、包元数据与 README）。
- 版本 `0.1.4 → 0.1.5`。

## 0.1.4 · 2026-12-02

- 新增 AI 回款复核四项能力：判断批次能不能关批、解释差额与待平项、生成四段式可编辑复核单、五项只读工具规划。
- 新增 `payout_reviews` 表（Alembic `0003`），复核单独立 revision；保存只改复核单，不碰批次、匹配决定或 CSV。
- 新增确认页 `/app/batches/{id}/review`、复核页 `/app/reviews/{id}` 和 Markdown 导出 `/app/reviews/{id}/export.md`；批次页右上角加入「AI 复核本批」。
- 风险下限：有平台未到账、同额多笔、银行多出等阻断项时强制 `high`；模型若返回 `low` 会被覆盖，复核单不能出现“可以直接关批”或“已经对平”。
- 只读规划最多 5 步，只允许 `batch_context / unresolved_items / item_context / close_basis / finish`；越界编号、额外参数、未知工具和重复动作都会停下并记录。
- 数据范围：只发送批次名称、平台/店铺、银行账户掩码、币种、对账计数、净额行、到账行、原 CSV 行号；不发送 CSV 原文、源文件名、模型 Key、设置文件和本机路径。
- 复核单保存支持 409：旧页面提交时保留本次标题和正文，回填当前 revision，不覆盖别人的更新。
- 新增 7 个测试：风险下限覆盖、工具白名单、四段复核单、干净/阻断两分支、复核单 revision 隔离、409 页面保留输入和模型 JSON 契约；总计 67 tests，覆盖率 84.28%。
- 新增 `scripts/local_openai_stub.py`、`scripts/capture_review_v014.py`、`scripts/capture_review_branches_v014.py`；真实 Edge 截图 7 张、47 项 DOM 检查全 true，分支 JSON 记录阻断 5 步/`high` 与干净 2 步/`none`。
- CI 镜像标签更新为 `0.1.4`；README、PAGES、UI-EVIDENCE 和迁移检查更新到新表与新页面。真实模型连接、模型质量、费用和用户试用未验证。详见 `docs/V0.1.4-VERIFICATION.md`、`docs/AI_CAPABILITIES.md`、`RELEASE_NOTES_v0.1.4.md`。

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

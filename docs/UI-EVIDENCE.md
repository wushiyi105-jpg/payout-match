# UI 证据

v0.1.4 的全部截图由 `scripts/capture_ui.py` 和 `scripts/capture_review_v014.py` 生成：临时 SQLite、真实 Uvicorn、Playwright Chromium，按 CSS 视口尺寸截取；不拼接静态稿。回款复核页使用本机 OpenAI 兼容测试桩，不是真实语言模型。

## v0.1.4 回款复核

| 文件 | 视口 | 页面 / 状态 | 断言 |
| --- | --- | --- | --- |
| `assets/shots/payout-match-v0.1.4-batch-1280.png` | 1280×900 | 批次 A 双边台 | 「AI 复核本批」入口存在，差额 ¥128.00 |
| `assets/shots/payout-match-v0.1.4-consent-1280.png` | 1280×900 | AI 复核确认页 | 会发送/不会发送可见，源文件名和 Key 不出现在页面 |
| `assets/shots/payout-match-v0.1.4-review-1280.png` | 1280×900 | 复核结果 | `high` 判断、不能关批、5 步轨迹、四段复核单 |
| `assets/shots/payout-match-v0.1.4-review-saved-1280.png` | 1280×900 | 首次保存 | 提示已保存，标题保留，revision 2 |
| `assets/shots/payout-match-v0.1.4-review-conflict-409-1280.png` | 1280×900 | 旧页面提交 | 409，标题和正文保留，当前 revision 3 |
| `assets/shots/payout-match-v0.1.4-review-recovered-1280.png` | 1280×900 | 冲突恢复 | 保存成功，revision 4 |
| `assets/shots/payout-match-v0.1.4-review-390.png` | 390×844 | 复核页手机 | 无整页横移，正文和 5 步轨迹可见 |

`assets/evidence/payout-match-v0.1.4-review-ui.json` 记录 47 项检查，全部为 true；截图总字节、每张尺寸、DOM 溢出和 Markdown SHA-256 都在其中。`assets/evidence/payout-match-v0.1.4-review-branches.json` 记录阻断分支 5 步/`high` 和干净分支 2 步/`none`；`assets/evidence/payout-match-v0.1.4-review.md` 是实际导出的复核单。

## v0.1.3 基线截图

| 文件 | 视口 | 页面 / 状态 | 断言 |
| --- | --- | --- | --- |
| `assets/shots/payout-match-landing-1280.png` | 1280×900 | 落地页，三行 headline、四步图、真实样例 | 首屏能读出双边对账 |
| `assets/shots/payout-match-workbench-1280.png` | 1280×900 | 待平差异总览，差额 ¥318、8 项 | 数字与导出 JSON 一致 |
| `assets/shots/payout-match-batch-a-1280.png` | 1280×900 | 批次 A 双边台，3 项待核对 | 左/右栏、候选、退款行可见 |
| `assets/shots/payout-match-settings-1280.png` | 1280×900 | 设置页，身份与默认配置 | 设置可编辑、作者入口可见 |
| `assets/shots/payout-match-assistant-1280.png` | 1280×900 | AI 认表头未配置态 | 不伪装模型，手填退路可见 |
| `assets/shots/payout-match-import-preview-1280.png` | 1280×900 | 两份 CSV 已识别，表头/前 3 行/映射 | 预览映射可提交 |
| `assets/shots/payout-match-error-import-1280.png` | 1280×900 | 平台 CSV 只有 `foo,bar` | 页面显示“缺 3 列”，错误可定位 |
| `assets/shots/payout-match-import-1280.png` | 1280×900 | 导入表单，平台/银行样例已填 | 表单可回填 |
| `assets/shots/payout-match-conflict-1280.png` | 1280×900 | 旧 revision 提交接受 | 409 页面出现，不静默覆盖 |
| `assets/shots/payout-match-404-1280.png` | 1280×900 | 不存在的路径 | 404 有回退入口 |
| `assets/shots/payout-match-landing-390.png` | 390×844 | 落地页单列 | 无整页横向溢出 |
| `assets/shots/payout-match-workbench-390.png` | 390×844 | 总览单列 | 指标卡两列不挤字 |
| `assets/shots/payout-match-batch-b-390.png` | 390×844 | 批次 B 双边台 + 未平卡片 | 银行/平台动作可点；无横移 |
| `assets/shots/payout-match-settings-390.png` | 390×844 | 设置页单列 | 表单不挤字；无横移 |
| `assets/shots/payout-match-workbench-768.png` | 768×900 | 平板总览 | 无横移 |
| `assets/shots/payout-match-batch-b-768.png` | 768×900 | 平板双边台 | 无横移 |
| `assets/shots/payout-match-workbench-360.png` | 360×780 | 最窄总览 | 无横移 |
| `assets/shots/payout-match-batch-b-360.png` | 360×780 | 最窄双边台 + 未平卡片 | 不把 7 列压成竖排单字 |

`_assert_no_overflow()` 在每个 390/768/360 页面检查 `document.body.scrollWidth <= innerWidth + 1`，并实际把窗口滚到最右，确认 `scrollX == 0`；面板内部表格仍允许局部横滑。

## 真实操作 GIF

`assets/demo.gif` 是 Playwright 录屏后由 ffmpeg 转码，流程：总览 → 导入 → 填入两份样例 → 预览 → 批次 B 双边台 → 滚到未平区。不是合成动画。

## 已核对的交互

- 导入：填元数据 → 平台/银行样例回填 → 预览显示表头、前 3 行、映射、行数。
- 错误：平台列缺订单号/净额/日期时，预览页列出“缺 3 列”，不建批次。
- 接受：正常提交写 `match_decisions` 并把 revision +1；旧 revision 提交落到 409，不覆盖他人决定。
- 未平导出：页面「未平 CSV」「未平 Markdown」下载同一份 service 结果，CSV 行号对应原始上传。
- 手机：平台表隐藏商品/手续费/退款列，银行表压缩为五列，未平表改成卡片；按钮全宽。
- 状态：matched/candidate/near/ambiguous/missing/refund/ignored 均带中文文字，不只靠颜色。

## 未覆盖 / 边界

- 真实用户试用、真实弱网、手机软键盘展开、真实平台/银行接口未实测。
- 真实模型连接未用开发者 Key 代验；AI 页只验证未配置/错误态，模型建议由用户自己 Key 触发。v0.1.4 的回款复核截图使用本地 OpenAI 兼容测试桩，真实模型质量、费用和用户试用未验证。
- 未做多币种换算；截图中的币种为 CNY。

## 真实路由截图（D5）

- 截图不是离线模板渲染：同提交启动 uvicorn，SQLite 中创建真实暂停任务，Playwright 访问 `/app/review-tasks/{task_id}`。
- 宽度：1280 / 768 / 390 / 360；证据 JSON 同时记录取消 POST、恢复 POST 与完成态页面检查。

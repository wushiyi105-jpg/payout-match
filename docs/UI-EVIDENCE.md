# UI 证据

本仓 8 张真实浏览器截图，均由 Playwright 驱动 Chrome、按 CSS 视口尺寸截取。

| 文件 | 视口 | 页面 |
| --- | --- | --- |
| `assets/shots/payout-match-landing-1280.png` | 1280×900 | 落地页 |
| `assets/shots/payout-match-workbench-1280.png` | 1280×900 | 工作台 |
| `assets/shots/payout-match-workbench-768.png` | 768×900 | 工作台 |
| `assets/shots/payout-match-workbench-390.png` | 390×900 | 工作台 |
| `assets/shots/payout-match-workbench-360.png` | 360×900 | 工作台 |
| `assets/shots/payout-match-result-1280.png` | 1280×900 | 结果详情 |
| `assets/shots/payout-match-result-390.png` | 390×900 | 结果详情 |
| `assets/shots/payout-match-settings-390.png` | 390×900 | 设置 |

## 已核对的交互

- 工作台点「填入样例」后提交，落结果页；同一份结果供页面与 CSV / Markdown 导出。
- 结果页保留输入回看、异常清单和导出按钮。
- 设置页显示身份、默认单位与模型 Key 掩码；保存路径为 `data/settings.json`。
- 360 / 390 下主按钮 48px 高，表格可横滑，正文不横向溢出。

## 未覆盖

- 真实用户试用、真实模型连接、弱网和手机键盘展开仍需实测。
> **v0.1.1 证据边界**：本文件中的截图来自 v0.1.0 主布局，仅用于产品结构参考；v0.1.1 新增的模型设置页与 AI 助手页尚未重截。不要把旧截图当作 v0.1.1 的 UI 验收证据。真实模型连接和真实用户试用均未进行。


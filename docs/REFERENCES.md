# 参考记录

本仓从 `wushiyi105-jpg/payout-match` 的空仓起步，没有 fork、没有导入上游 Git 历史，也没有复制第三方整套代码或界面。参考只用于确认产品结构和工程组织，规则、模板、CSS 与导出均为本仓独立实现。

## 1. Actual Budget · 对账任务与账户模型

- 仓库：https://github.com/actualbudget/actual
- 许可：MIT。
- 查阅时间：2026-11-30；查看默认分支的公开 README、功能说明和界面截图，只读“账户 / 交易 / 对账”结构，不复制源码。
- 借鉴：对账不是一张汇总表，而是一组可逐条确认的账户记录；每条处理要能追溯。
- 本仓实现：`PayoutBatch / PayoutLine / BankEntry / MatchDecision` 四个自有模型，左右双边、逐笔接受、revision 审计。

## 2. Firefly III · 交易关联与导入

- 仓库：https://github.com/firefly-iii/firefly-iii
- 许可：AGPL-3.0（仅用于阅读与概念参考；本仓未复制其代码，不适用其许可证）。
- 查阅时间：2026-11-30；查看公开 README、数据导入说明和交易关联概念。
- 借鉴：银行流水与业务单据分开保存，先导入再建立关联；重复导入要有幂等边界。
- 本仓实现：平台 CSV 与银行 CSV 各自保留 `source_row`，`import_key` 唯一约束做幂等，接受决定单独落表。

## 3. FastAPI 官方全栈模板 · 工程结构

- 仓库：https://github.com/fastapi/full-stack-fastapi-template
- 许可：MIT。
- 查阅位置：`backend/app/api/`、`backend/app/tests/`、`.github/workflows/`（默认分支公开快照）。
- 借鉴：路由只装配输入、用例承接业务、CI 锁依赖后跑检查。
- 本仓实现：`domain/app/ports/adapters/iface` 分层，临时 SQLite 测试，`uv sync --locked`，同提交 JUnit 与覆盖率门槛。

## 依赖许可

FastAPI（MIT）、Uvicorn（BSD-3-Clause）、Jinja2（BSD-3-Clause）、SQLAlchemy（MIT）、Alembic（MIT）、Pydantic（MIT）、Typer（MIT）、python-multipart（Apache-2.0）、cryptography（Apache-2.0 / BSD-3-Clause）。开发依赖 pytest、pytest-cov、ruff、mypy、Playwright、Pillow 均为 MIT / Apache-2.0 系许可证。无第三方图片、字体或数据集，界面使用系统字体。

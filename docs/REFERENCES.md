# 参考记录

本仓从 `wushiyi105-jpg` 的空仓起步，没有 fork、没有导入上游历史、没有复制第三方整套代码或界面。

## 1. Actual Budget · 任务结构

- 项目：Actual Budget
- 查阅时间：2026-11-28；只阅读功能说明、目录结构和与「回款对账」相关的公开文档，不复制源码。
- 借鉴：任务对象分开、状态可追溯、结果能回到原始记录。
- 本仓实现：用自有 `domain/` 规则重写，字段、页面、配色和导出均独立。

## 2. FastAPI 官方全栈项目 · 工程结构

- 仓库：https://github.com/fastapi/full-stack-fastapi-template
- 许可：MIT。
- 查阅位置：`backend/app/api/`、`backend/app/tests/`、`.github/workflows/`（默认分支快照）。
- 借鉴：路由只装配输入、用例承接业务、CI 锁依赖后跑检查。
- 本仓实现：`domain/app/ports/adapters/iface` 分层，临时 SQLite 测试，`uv sync --locked`。

## 依赖许可

FastAPI（MIT）、Uvicorn（BSD-3-Clause）、Jinja2（BSD-3-Clause）、SQLAlchemy（MIT）、Alembic（MIT）、Pydantic（MIT）、Typer（MIT）。无第三方图片、字体或数据集，界面使用系统字体。

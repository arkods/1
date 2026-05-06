# 2026 世界杯比分预测系统

一个面向 2026 世界杯的中文精确比分预测系统。系统重点只保留三件事：未来比赛的预测比分、每场预测理由、历史回测命中率。

当前系统的历史世界杯精确比分 Top1 回测命中率约为 **12.36%**。这是最严格的口径：每场只取一个首选比分，必须和真实比分完全一致才算命中。

## 功能

- 未来世界杯比赛列表
- 单场首选比分预测
- 每场预测理由查看
- 一键刷新后台数据和预测结果
- 历史世界杯比分回测
- 精确比分 Top1、Top3、胜平负命中率统计
- 定时任务自动同步赛程、球队强度、历史数据和预测结果
- 支持接入 API-FOOTBALL 等数据源补充伤病、阵容和球员状态

## 技术栈

- FastAPI
- SQLAlchemy
- SQLite，本地默认数据库
- APScheduler
- 原生 HTML / CSS / JavaScript 中文看板
- Pytest

## 项目结构

```text
.
├── backend/                 # FastAPI 后端和中文页面
│   ├── app/
│   │   ├── api/             # API 路由
│   │   ├── clients/         # 外部数据源客户端
│   │   ├── db/              # 数据库模型和会话
│   │   ├── services/        # 预测、回测、同步、审计服务
│   │   ├── tasks/           # 后台任务和调度器
│   │   └── web/             # 中文前端页面
│   ├── scripts/             # 一次性任务脚本
│   └── tests/               # 测试
├── docs/                    # 接口和实现文档
└── README.md
```

## 快速启动

进入后端目录：

```bash
cd backend
```

创建虚拟环境并安装依赖：

```bash
python -m venv .venv
.venv\Scripts\activate
python -m pip install -e .[dev]
```

复制环境变量样例：

```bash
copy .env.example .env
```

启动服务：

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8042
```

打开页面：

[http://127.0.0.1:8042](http://127.0.0.1:8042)

## 常用任务

刷新比分预测流水线：

```bash
python scripts/run_job.py refresh_pipeline
```

运行精确比分回测：

```bash
python scripts/run_job.py run_score_evaluation
```

运行 A/B 对比：

```bash
python scripts/run_job.py run_score_ab_test
```

运行精确比分参数调优：

```bash
python scripts/run_job.py run_score_exact_tuning
```

运行数据源审计：

```bash
python scripts/run_job.py run_data_source_audit
```

启动定时调度器：

```bash
python scripts/run_scheduler.py
```

## 数据源

系统默认可使用公开数据源运行基础预测和历史回测，包括：

- ESPN public soccer endpoints
- World Football Elo Ratings
- OpenFootball World Cup
- Fjelstul World Cup Dataset
- Open-Meteo
- StatsBomb Open Data
- RSSSF 历史资料

可选增强数据源：

- API-FOOTBALL：伤病、阵容、球员状态、球员比赛事件
- SportMonks：球队、赛程、球员相关数据
- Footio：足球数据补充源
- football-data.org：赛程和比赛信息

没有 API Key 时，系统仍可运行基础预测；配置 API Key 后，球员状态和伤病信息会逐步补齐。

## API Key

在 `backend/.env` 中配置：

```env
API_FOOTBALL_API_KEY=你的_key
SPORTMONKS_API_TOKEN=你的_token
FOOTIO_API_KEY=你的_key
```

`API_FOOTBALL_API_KEY` 可以先使用免费额度评估效果。免费额度有限，建议开发阶段增加缓存和请求预算，避免超过每日请求限制。

## 回测口径

- `Top1 exact hit rate`：首选比分完全命中率
- `Top3 exact hit rate`：前三候选比分任一命中率
- `Outcome hit rate`：胜平负方向命中率
- `Log loss`：概率分布质量指标

当前重点指标是 `Top1 exact hit rate`，因为这个系统只关心预测比分是否正确。

## 测试

```bash
cd backend
pytest
```

当前本地测试通过情况：`31 passed`。

## 说明

足球精确比分预测是高难度任务，历史回测命中率不能保证未来比赛结果。本项目用于数据分析、模型研究和预测系统开发，不构成任何投注建议。

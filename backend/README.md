# 后端说明

这是 2026 世界杯比分预测系统的 FastAPI 后端，负责数据同步、特征生成、比分预测、历史回测、A/B 对比和中文看板接口。

## 启动

```bash
python -m pip install -e .[dev]
python -m uvicorn app.main:app --host 127.0.0.1 --port 8042
```

默认页面：

```text
http://127.0.0.1:8042
```

## 核心接口

- `GET /api/v1/simple/stats`：预测成功率统计
- `GET /api/v1/simple/matches`：未来比赛和预测比分
- `POST /api/v1/simple/refresh`：启动后台刷新
- `GET /api/v1/simple/refresh/{refresh_job_id}`：查看刷新进度
- `GET /api/v1/simple/matches/{match_id}/reason`：查看单场预测理由
- `POST /api/v1/jobs/data-source-audit`：数据源审计
- `GET /api/v1/jobs/schedule`：调度状态
- `GET /api/v1/jobs/monitoring`：后台监控状态

## 常用任务

```bash
python scripts/run_job.py refresh_pipeline
python scripts/run_job.py run_score_evaluation
python scripts/run_job.py run_score_ab_test
python scripts/run_job.py run_score_exact_tuning
python scripts/run_job.py run_data_source_audit
python scripts/run_job.py run_score_data_pipeline
```

## 定时任务

```bash
python scripts/run_scheduler.py
```

也可以在 `.env` 中设置：

```env
RUN_SCHEDULER_IN_API=true
```

这样 API 进程启动时会同时启动内置调度器。

## 数据库

本地默认使用 SQLite：

```env
DATABASE_URL=sqlite:///./worldcup_betting.db
```

生产环境建议改为 PostgreSQL，并使用 Alembic 管理迁移。

## 可选数据源

基础预测不强制依赖付费 Key。配置 `API_FOOTBALL_API_KEY` 后，系统可以同步伤病、阵容、球员状态和球员比赛事件，用于增强比分预测。

## 测试

```bash
pytest
```

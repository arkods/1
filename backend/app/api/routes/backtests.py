from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_db
from app.db.models import BacktestRun
from app.schemas.backtests import BacktestDailyResultResponse, BacktestRunDetailResponse, BacktestRunListResponse, BacktestRunResponse
from app.services.backtest_service import BacktestService

router = APIRouter()


@router.get("/runs", response_model=BacktestRunListResponse)
def list_backtest_runs(db: Session = Depends(get_db)) -> BacktestRunListResponse:
    rows = db.scalars(select(BacktestRun).order_by(BacktestRun.started_at.desc()).limit(50)).all()
    return BacktestRunListResponse(
        items=[
            BacktestRunResponse(
                id=row.id,
                runLabel=row.run_label,
                startedAt=row.started_at,
                endedAt=row.ended_at,
                metrics=row.metrics_json,
                config=row.config_json,
            )
            for row in rows
        ]
    )


@router.get("/runs/{run_id}", response_model=BacktestRunDetailResponse)
def get_backtest_run(run_id: int, db: Session = Depends(get_db)) -> BacktestRunDetailResponse:
    row = db.scalars(
        select(BacktestRun).options(selectinload(BacktestRun.daily_results)).where(BacktestRun.id == run_id)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Backtest run not found")
    return BacktestRunDetailResponse(
        id=row.id,
        runLabel=row.run_label,
        startedAt=row.started_at,
        endedAt=row.ended_at,
        metrics=row.metrics_json,
        config=row.config_json,
        dailyResults=[
            BacktestDailyResultResponse(
                resultDate=item.result_date,
                stakeAmount=float(item.stake_amount),
                pnlAmount=float(item.pnl_amount),
                balanceAfter=float(item.balance_after),
                betCount=item.bet_count,
            )
            for item in sorted(row.daily_results, key=lambda value: value.result_date)
        ],
    )


@router.post("/run", response_model=BacktestRunResponse)
def run_backtest(db: Session = Depends(get_db)) -> BacktestRunResponse:
    BacktestService(db).run_simple_backtest()
    latest = db.scalars(select(BacktestRun).order_by(BacktestRun.id.desc())).first()
    assert latest is not None
    return BacktestRunResponse(
        id=latest.id,
        runLabel=latest.run_label,
        startedAt=latest.started_at,
        endedAt=latest.ended_at,
        metrics=latest.metrics_json,
        config=latest.config_json,
    )

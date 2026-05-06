from datetime import date, datetime

from app.schemas.common import BaseSchema


class BacktestRunResponse(BaseSchema):
    id: int
    runLabel: str
    startedAt: datetime
    endedAt: datetime | None = None
    metrics: dict
    config: dict


class BacktestDailyResultResponse(BaseSchema):
    resultDate: date
    stakeAmount: float
    pnlAmount: float
    balanceAfter: float
    betCount: int


class BacktestRunDetailResponse(BacktestRunResponse):
    dailyResults: list[BacktestDailyResultResponse]


class BacktestRunListResponse(BaseSchema):
    items: list[BacktestRunResponse]

from datetime import datetime

from pydantic import BaseModel

from app.schemas.common import BaseSchema


class Result90m(BaseSchema):
    homeWin: float
    draw: float
    awayWin: float


class QualifyProbabilities(BaseSchema):
    home: float | None = None
    away: float | None = None


class ScorelineProbability(BaseSchema):
    score: str
    probability: float


class ExplanationFactor(BaseSchema):
    label: str
    direction: str
    impactScore: float
    detail: str | None = None


class MatchMarket(BaseSchema):
    playType: str
    selection: str
    modelProbability: float
    fairOdds: float | None = None
    marketOdds: float | None = None
    payoutValue: float | None = None
    impliedProbability: float | None = None
    edge: float | None = None
    expectedValue: float | None = None
    stakeRatio: float | None = None
    riskLevel: str | None = None


class PredictionDetail(BaseSchema):
    matchId: int
    predictionId: int
    predictedAt: datetime
    modelVersion: str
    expectedGoals: dict[str, float]
    result90m: Result90m
    qualifyProbabilities: QualifyProbabilities | None = None
    topScorelines: list[ScorelineProbability]
    markets: list[MatchMarket]
    explanations: list[ExplanationFactor]


class ScoreMatrixCell(BaseSchema):
    homeGoals: int
    awayGoals: int
    probability: float


class ScoreMatrixResponse(BaseSchema):
    matchId: int
    maxGoals: int
    cells: list[ScoreMatrixCell]

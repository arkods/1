from __future__ import annotations

from datetime import datetime

from app.schemas.common import BaseSchema


class ScoreEvalRunResponse(BaseSchema):
    id: int
    runLabel: str
    modelName: str
    variantName: str | None = None
    datasetScope: str
    targetMode: str
    startedAt: datetime
    endedAt: datetime | None = None
    metrics: dict
    config: dict


class ScoreEvalMatchResultResponse(BaseSchema):
    matchId: int
    competitionCode: str | None = None
    seasonLabel: str | None = None
    stage: str | None = None
    actualScore: str
    predictedScore: str | None = None
    predictedTop1Probability: float | None = None
    predictedTop3Scores: list[dict]
    exactHit: bool
    top3Hit: bool
    outcomeHit: bool
    totalGoalsAbsError: float | None = None
    homeGoalsAbsError: float | None = None
    awayGoalsAbsError: float | None = None
    rankIndex: int
    metadata: dict


class ScoreEvalRunDetailResponse(ScoreEvalRunResponse):
    matchResults: list[ScoreEvalMatchResultResponse]


class ScoreEvalRunListResponse(BaseSchema):
    items: list[ScoreEvalRunResponse]


class ScoreEvalRequest(BaseSchema):
    modelName: str = "internal-score-v1"
    variantName: str | None = None
    datasetScope: str = "fifa-world-cup"
    targetMode: str = "full_time"
    limitMatches: int | None = None
    seasonLabels: list[str] | None = None
    includeStages: list[str] | None = None
    lookbackMatches: int | None = None
    useExistingPredictions: bool = True


class ScoreEvalComparisonItem(BaseSchema):
    runId: int
    runLabel: str
    modelName: str
    variantName: str | None = None
    metrics: dict


class ScoreEvalComparisonResponse(BaseSchema):
    items: list[ScoreEvalComparisonItem]
    leaderByExactHit: int | None = None
    leaderByTop3Hit: int | None = None
    leaderByOutcomeHit: int | None = None
    leaderByLogLoss: int | None = None


class ScoreEvalABRequest(BaseSchema):
    datasetScope: str = "fifa-world-cup-men-clean"
    targetMode: str = "full_time"
    limitMatches: int | None = None
    seasonLabels: list[str] | None = None
    includeStages: list[str] | None = None
    lookbackMatches: int | None = None
    useExistingPredictions: bool = True
    challengerModelName: str = "elo-baseline-v1"
    championModelName: str = "internal-score-v1"


class ScoreEvalABResponse(BaseSchema):
    datasetScope: str
    championRunId: int
    challengerRunId: int
    comparison: ScoreEvalComparisonResponse

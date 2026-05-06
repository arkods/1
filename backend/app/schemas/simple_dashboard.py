from __future__ import annotations

from datetime import datetime

from app.schemas.common import BaseSchema


class SimpleTeamResponse(BaseSchema):
    name: str
    fifaCode: str | None = None


class SimpleStatsResponse(BaseSchema):
    exactHitRate: float | None = None
    top3HitRate: float | None = None
    outcomeHitRate: float | None = None
    matchesEvaluated: int = 0
    lastEvaluatedAt: datetime | None = None
    lastRefreshAt: datetime | None = None


class SimpleMatchResponse(BaseSchema):
    matchId: int
    kickoffAt: datetime
    stage: str
    groupName: str | None = None
    homeTeam: SimpleTeamResponse
    awayTeam: SimpleTeamResponse
    predictedScore: str | None = None
    predictedAt: datetime | None = None
    predictionStatus: str
    hasReason: bool = False


class SimpleMatchListResponse(BaseSchema):
    generatedAt: datetime
    items: list[SimpleMatchResponse]


class SimpleRefreshStepResponse(BaseSchema):
    key: str
    label: str
    status: str
    result: dict | None = None


class SimpleRefreshResponse(BaseSchema):
    refreshJobId: int
    status: str
    message: str
    startedAt: datetime
    alreadyRunning: bool = False


class SimpleRefreshStatusResponse(BaseSchema):
    refreshJobId: int
    status: str
    message: str
    progress: float
    currentStep: str | None = None
    startedAt: datetime
    finishedAt: datetime | None = None
    updatedMatches: int = 0
    totalMatches: int = 0
    steps: list[SimpleRefreshStepResponse] = []


class SimpleProbabilityItemResponse(BaseSchema):
    score: str
    probability: float


class SimpleOutcomeProbabilityResponse(BaseSchema):
    homeWin: float
    draw: float
    awayWin: float


class SimpleReasonItemResponse(BaseSchema):
    title: str
    direction: str
    impactScore: float
    detail: str


class SimpleMatchReasonResponse(BaseSchema):
    matchId: int
    kickoffAt: datetime
    stage: str
    groupName: str | None = None
    homeTeam: SimpleTeamResponse
    awayTeam: SimpleTeamResponse
    predictedScore: str | None = None
    predictedProbability: float | None = None
    predictedAt: datetime | None = None
    homeExpectedGoals: float | None = None
    awayExpectedGoals: float | None = None
    outcomeProbabilities: SimpleOutcomeProbabilityResponse
    topScorelines: list[SimpleProbabilityItemResponse] = []
    reasons: list[SimpleReasonItemResponse] = []
    summary: str
    confidenceLabel: str

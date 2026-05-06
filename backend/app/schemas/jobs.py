from datetime import datetime
from typing import Any

from app.schemas.common import BaseSchema


class JobRunResponse(BaseSchema):
    id: int
    jobName: str
    jobLabel: str | None = None
    status: str
    statusLabel: str | None = None
    startedAt: datetime
    finishedAt: datetime | None = None
    details: dict[str, Any]
    errorText: str | None = None


class SyncStateResponse(BaseSchema):
    id: int
    sourceName: str
    sourceLabel: str | None = None
    resourceKey: str
    resourceLabel: str | None = None
    status: str
    statusLabel: str | None = None
    lastRunAt: datetime | None = None
    lastSuccessAt: datetime | None = None
    cursor: dict[str, Any]
    metadata: dict[str, Any]


class JobRunListResponse(BaseSchema):
    items: list[JobRunResponse]


class SyncStateListResponse(BaseSchema):
    items: list[SyncStateResponse]


class ManualJobRunResponse(BaseSchema):
    jobName: str
    result: dict[str, Any]


class SchedulerJobResponse(BaseSchema):
    jobName: str
    jobLabel: str | None = None
    triggerType: str
    triggerTypeLabel: str | None = None
    cadence: str
    cadenceLabel: str | None = None
    nextRunAt: datetime | None = None


class SchedulerStatusResponse(BaseSchema):
    timezone: str
    embeddedSchedulerEnabled: bool
    jobs: list[SchedulerJobResponse]


class MonitoringUnmatchedSourceResponse(BaseSchema):
    sourceName: str
    sourceLabel: str | None = None
    openCount: int
    ignoredCount: int = 0
    totalCount: int = 0


class MonitoringFreshnessResponse(BaseSchema):
    sourceName: str
    sourceLabel: str | None = None
    resourceKey: str
    resourceLabel: str | None = None
    status: str
    statusLabel: str | None = None
    lastSuccessAt: datetime | None = None
    ageMinutes: int | None = None
    isStale: bool
    metadata: dict[str, Any]


class MonitoringCountResponse(BaseSchema):
    key: str
    label: str | None = None
    count: int


class MonitoringRecommendationResponse(BaseSchema):
    activeCount: int
    blockedCount: int
    staleCount: int = 0
    supersededCount: int = 0
    filteredCount: int = 0
    expiredCount: int = 0
    payoutBackedCount: int
    oddsBackedCount: int
    blockReasons: list[MonitoringCountResponse]
    decisionTiers: list[MonitoringCountResponse]
    states: list[MonitoringCountResponse] = []


class MonitoringCoverageResponse(BaseSchema):
    finishedMatches: int
    upcomingMatches: int
    currentPredictions: int
    matchesMissingPrediction: int
    predictionCoverageRate: float
    upcomingMatchesWithAnyPrice: int
    upcomingMatchesWithH2HPrice: int
    priceCoverageRate: float
    priceCoverageWindowMatches: int = 0
    matchesWithStalePrice: int = 0
    stalePriceRate: float = 0.0
    ignoredNoiseCount: int = 0
    scopedUnmatchedCount: int = 0


class MonitoringAlertResponse(BaseSchema):
    key: str
    severity: str
    severityLabel: str | None = None
    title: str
    detail: str


class MonitoringCoverageGapResponse(BaseSchema):
    matchId: int
    kickoffAt: datetime
    homeTeam: str
    awayTeam: str
    stage: str
    groupName: str | None = None
    hasPrediction: bool
    hasAnyPrice: bool
    hasH2HPrice: bool
    hasFreshPrice: bool
    issue: str
    sourcesTried: list[str]


class MonitoringSourceCoverageResponse(BaseSchema):
    sourceName: str
    sourceLabel: str | None = None
    category: str
    upcomingMatches: int
    matchesWithAnyPrice: int
    matchesWithH2HPrice: int
    matchesWithFreshPrice: int
    staleMatches: int
    activeProviders: list[str]


class MonitoringUnmatchedPreviewResponse(BaseSchema):
    id: int
    sourceName: str
    sourceLabel: str | None = None
    entityType: str
    entityTypeLabel: str | None = None
    externalKey: str
    seenCount: int
    lastSeenAt: datetime
    noteText: str | None = None


class MonitoringBacktestResponse(BaseSchema):
    runId: int | None = None
    runLabel: str | None = None
    startedAt: datetime | None = None
    endedAt: datetime | None = None
    evaluationMode: str | None = None
    matchesEvaluated: int = 0
    pricedMatches: int = 0
    bettableMatches: int = 0
    betsPlaced: int = 0
    priceCoverageRate: float | None = None
    hitRate: float | None = None
    averageEdge: float | None = None
    logLoss: float | None = None
    brierScore: float | None = None
    roi: float | None = None
    maxDrawdown: float | None = None


class MonitoringScoreEvalResponse(BaseSchema):
    runId: int | None = None
    runLabel: str | None = None
    startedAt: datetime | None = None
    endedAt: datetime | None = None
    matchesEvaluated: int = 0
    exactHitRate: float | None = None
    top3HitRate: float | None = None
    outcomeHitRate: float | None = None
    logLoss: float | None = None
    brierScore: float | None = None
    meanTotalGoalsAbsError: float | None = None


class TeamSuggestionResponse(BaseSchema):
    teamId: int
    teamName: str
    shortName: str | None = None
    fifaCode: str | None = None
    matchScore: float
    matchedKeys: list[str]


class UnmatchedRecordResponse(BaseSchema):
    id: int
    sourceName: str
    sourceLabel: str | None = None
    entityType: str
    entityTypeLabel: str | None = None
    externalKey: str
    resolutionStatus: str
    resolutionStatusLabel: str | None = None
    noteText: str | None = None
    eventTime: datetime | None = None
    normalizedHomeKey: str | None = None
    normalizedAwayKey: str | None = None
    payload: dict[str, Any]
    seenCount: int
    firstSeenAt: datetime
    lastSeenAt: datetime
    teamSuggestions: list[TeamSuggestionResponse]
    homeSuggestions: list[TeamSuggestionResponse]
    awaySuggestions: list[TeamSuggestionResponse]


class UnmatchedRecordListResponse(BaseSchema):
    items: list[UnmatchedRecordResponse]


class UnmatchedGroupResponse(BaseSchema):
    sourceName: str
    sourceLabel: str | None = None
    entityType: str
    entityTypeLabel: str | None = None
    normalizedHomeKey: str | None = None
    normalizedAwayKey: str | None = None
    resolutionStatus: str
    resolutionStatusLabel: str | None = None
    totalRecords: int
    totalSeenCount: int
    firstSeenAt: datetime
    lastSeenAt: datetime
    sampleRecordId: int
    sampleExternalKey: str
    payload: dict[str, Any]
    teamSuggestions: list[TeamSuggestionResponse]
    homeSuggestions: list[TeamSuggestionResponse]
    awaySuggestions: list[TeamSuggestionResponse]


class UnmatchedGroupListResponse(BaseSchema):
    items: list[UnmatchedGroupResponse]


class ReadinessCheckResponse(BaseSchema):
    key: str
    label: str | None = None
    status: str
    statusLabel: str | None = None
    value: str
    detail: str


class ReadinessResponse(BaseSchema):
    generatedAt: datetime
    overallStatus: str
    overallStatusLabel: str | None = None
    headline: str
    checks: list[ReadinessCheckResponse]
    metrics: dict[str, Any]
    latestBacktest: MonitoringBacktestResponse
    latestScoreEval: MonitoringScoreEvalResponse
    reportPath: str | None = None


class DataSourceAuditResponse(BaseSchema):
    generatedAt: str
    reportPath: str
    jsonPath: str
    sourceCount: int
    configuredSourceCount: int
    enabledSourceCount: int
    stageCount: int
    blockingGapCount: int
    warningGapCount: int


class SourceCatalogResponse(BaseSchema):
    key: str
    name: str
    category: str
    mode: str
    modeLabel: str
    enabled: bool
    configured: bool
    status: str
    statusLabel: str
    detail: str


class MonitoringResponse(BaseSchema):
    generatedAt: datetime
    unmatched: list[MonitoringUnmatchedSourceResponse]
    unmatchedPreview: list[MonitoringUnmatchedPreviewResponse]
    freshness: list[MonitoringFreshnessResponse]
    recommendation: MonitoringRecommendationResponse
    coverage: MonitoringCoverageResponse
    latestBacktest: MonitoringBacktestResponse
    latestScoreEval: MonitoringScoreEvalResponse
    sources: list[SourceCatalogResponse] = []
    alerts: list[MonitoringAlertResponse] = []
    coverageGaps: list[MonitoringCoverageGapResponse] = []
    sourceCoverage: list[MonitoringSourceCoverageResponse] = []

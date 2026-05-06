from datetime import datetime

from pydantic import Field

from app.schemas.common import BaseSchema


class BetRecommendationResponse(BaseSchema):
    id: int
    matchId: int
    playType: str
    playTypeLabel: str | None = None
    selection: str
    selectionLabel: str | None = None
    modelProbability: float
    impliedProbability: float | None = None
    edge: float
    expectedValue: float
    stakeRatio: float
    suggestedStake: float | None = None
    confidenceBand: str
    confidenceBandLabel: str | None = None
    riskLevel: str
    riskLevelLabel: str | None = None
    decisionTier: str
    decisionTierLabel: str | None = None
    priceSource: str | None = None
    priceCapturedAt: datetime | None = None
    predictionModelName: str | None = None
    recommendationState: str | None = None
    recommendationStateLabel: str | None = None
    recommendationDetail: str | None = None
    isCurrent: bool = False
    isActionable: bool = False
    priceAgeMinutes: int | None = None
    priceMaxAgeMinutes: int | None = None
    blockReason: str | None = None
    blockReasonLabel: str | None = None
    rationale: list[str]


class BetRecommendationListResponse(BaseSchema):
    items: list[BetRecommendationResponse]


class CreateBetTicketItem(BaseSchema):
    recommendationId: int
    stakeAmount: float = Field(..., gt=0)


class CreateBetTicketRequest(BaseSchema):
    status: str = "draft"
    ticketType: str = "single"
    items: list[CreateBetTicketItem]


class BetTicketItemResponse(BaseSchema):
    id: int
    recommendationId: int
    matchId: int
    playType: str
    selection: str
    stakeAmount: float
    resultStatus: str


class BetTicketResponse(BaseSchema):
    id: int
    status: str
    ticketType: str
    totalStake: float
    expectedValue: float | None = None
    expectedRoi: float | None = None
    resultPnl: float | None = None
    items: list[BetTicketItemResponse]


class BetTicketListResponse(BaseSchema):
    items: list[BetTicketResponse]

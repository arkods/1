from datetime import datetime

from pydantic import BaseModel

from app.schemas.common import BaseSchema


class TeamRef(BaseSchema):
    id: int
    name: str
    fifaCode: str | None = None


class MatchCurrentPrediction(BaseSchema):
    homeWin: float
    draw: float
    awayWin: float
    bestPlay: str | None = None


class MatchListItem(BaseSchema):
    id: int
    kickoffAt: datetime
    stage: str
    groupName: str | None = None
    homeTeam: TeamRef
    awayTeam: TeamRef
    currentPrediction: MatchCurrentPrediction | None = None


class MatchListResponse(BaseSchema):
    items: list[MatchListItem]


class MatchResult(BaseSchema):
    homeScoreFt: int | None = None
    awayScoreFt: int | None = None


class OddsSnapshotResponse(BaseSchema):
    provider: str
    capturedAt: datetime
    marketType: str
    selection: str
    lineValue: float | None = None
    oddsDecimal: float


class PayoutSnapshotResponse(BaseSchema):
    playType: str
    selection: str
    payoutValue: float
    isFloating: bool
    capturedAt: datetime


class MatchDetail(MatchListItem):
    venueName: str | None = None
    venueCity: str | None = None
    status: str
    result: MatchResult | None = None
    latestOdds: list[OddsSnapshotResponse] = []
    latestPayouts: list[PayoutSnapshotResponse] = []

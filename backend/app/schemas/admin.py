from datetime import date, datetime
from typing import Any

from app.schemas.common import BaseSchema


class CreateOverrideRequest(BaseSchema):
    targetType: str
    targetId: int
    fieldName: str
    oldValue: Any | None = None
    newValue: Any
    reason: str
    operatorName: str


class ManualOverrideResponse(BaseSchema):
    id: int
    targetType: str
    targetId: int
    fieldName: str
    reason: str
    operatorName: str
    createdAt: datetime


class UpsertInjuryRequest(BaseSchema):
    teamId: int
    playerName: str
    status: str
    expectedReturnAt: date | None = None
    severity: str | None = None
    source: str
    noteText: str | None = None


class InjuryNoteResponse(BaseSchema):
    id: int
    teamId: int
    playerName: str
    status: str
    updatedAt: datetime


class UpsertLineupRequest(BaseSchema):
    matchId: int
    teamId: int
    source: str
    capturedAt: datetime
    formation: str | None = None
    expectedLineup: list[dict[str, Any]]
    bench: list[dict[str, Any]]


class LineupSnapshotResponse(BaseSchema):
    id: int
    matchId: int
    teamId: int
    capturedAt: datetime
    source: str
    formation: str | None = None


class QueueRecomputeResponse(BaseSchema):
    matchId: int
    status: str

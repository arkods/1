from datetime import datetime

from app.schemas.common import BaseSchema


class LedgerEntryResponse(BaseSchema):
    id: int
    txnTime: datetime
    txnType: str
    txnTypeLabel: str | None = None
    amount: float
    balanceAfter: float
    noteText: str | None = None


class BankrollResponse(BaseSchema):
    currentBalance: float
    currencyCode: str
    recentEntries: list[LedgerEntryResponse]

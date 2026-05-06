from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import BankrollLedger
from app.repos.common import decimal_to_float
from app.schemas.bankroll import BankrollResponse, LedgerEntryResponse
from app.services.display import label_txn_type


def get_bankroll(db: Session) -> BankrollResponse:
    entries = db.scalars(select(BankrollLedger).order_by(BankrollLedger.txn_time.desc()).limit(20)).all()
    current_balance = decimal_to_float(entries[0].balance_after) if entries else 0.0
    currency_code = entries[0].currency_code if entries else "CNY"
    return BankrollResponse(
        currentBalance=current_balance or 0.0,
        currencyCode=currency_code,
        recentEntries=[
            LedgerEntryResponse(
                id=item.id,
                txnTime=item.txn_time,
                txnType=item.txn_type,
                txnTypeLabel=label_txn_type(item.txn_type),
                amount=float(item.amount),
                balanceAfter=float(item.balance_after),
                noteText=item.note_text,
            )
            for item in entries
        ],
    )

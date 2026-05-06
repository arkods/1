from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.repos.bankroll_repo import get_bankroll
from app.schemas.bankroll import BankrollResponse

router = APIRouter()


@router.get("", response_model=BankrollResponse)
def get_bankroll_endpoint(db: Session = Depends(get_db)) -> BankrollResponse:
    return get_bankroll(db=db)

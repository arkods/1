from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.repos.prediction_repo import get_prediction_detail, get_score_matrix
from app.schemas.predictions import PredictionDetail, ScoreMatrixResponse

router = APIRouter()


@router.get("/{match_id}", response_model=PredictionDetail)
def get_prediction_endpoint(
    match_id: int,
    includeRecommendations: bool = True,
    db: Session = Depends(get_db),
) -> PredictionDetail:
    return get_prediction_detail(db=db, match_id=match_id, include_recommendations=includeRecommendations)


@router.get("/{match_id}/score-matrix", response_model=ScoreMatrixResponse)
def get_score_matrix_endpoint(match_id: int, db: Session = Depends(get_db)) -> ScoreMatrixResponse:
    return get_score_matrix(db=db, match_id=match_id)

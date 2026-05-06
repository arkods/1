from sqlalchemy import select
from sqlalchemy.orm import Session
from fastapi import APIRouter, Depends

from app.api.deps import get_db
from app.db.models import Team, TeamRankingFifa, TeamRatingInternal
from app.schemas.rankings import RankingRowResponse, RankingsResponse, RatingRowResponse

router = APIRouter()


@router.get("/latest", response_model=RankingsResponse)
def get_latest_rankings(db: Session = Depends(get_db)) -> RankingsResponse:
    fifa_rows = db.scalars(
        select(TeamRankingFifa)
        .join(Team, TeamRankingFifa.team_id == Team.id)
        .order_by(TeamRankingFifa.ranking_date.desc(), TeamRankingFifa.rank_position.asc())
    ).all()
    latest_fifa: list[RankingRowResponse] = []
    seen_teams: set[int] = set()
    for row in fifa_rows:
        if row.team_id in seen_teams:
            continue
        seen_teams.add(row.team_id)
        latest_fifa.append(
            RankingRowResponse(
                teamId=row.team_id,
                teamName=row.team.name,
                fifaCode=row.team.fifa_code,
                rankingDate=row.ranking_date,
                rank=row.rank_position,
                points=float(row.ranking_points),
                movement=row.movement,
            )
        )

    internal_rows = db.scalars(
        select(TeamRatingInternal)
        .join(Team, TeamRatingInternal.team_id == Team.id)
        .order_by(TeamRatingInternal.rating_date.desc(), TeamRatingInternal.overall_rating.desc())
    ).all()
    latest_internal: list[RatingRowResponse] = []
    seen_internal: set[int] = set()
    for row in internal_rows:
        if row.team_id in seen_internal:
            continue
        seen_internal.add(row.team_id)
        latest_internal.append(
            RatingRowResponse(
                teamId=row.team_id,
                teamName=row.team.name,
                fifaCode=row.team.fifa_code,
                ratingDate=row.rating_date,
                modelName=row.model_name,
                overallRating=float(row.overall_rating),
                attackRating=float(row.attack_rating) if row.attack_rating is not None else None,
                defenseRating=float(row.defense_rating) if row.defense_rating is not None else None,
                formRating=float(row.form_rating) if row.form_rating is not None else None,
            )
        )

    latest_fifa.sort(key=lambda item: item.rank)
    latest_internal.sort(key=lambda item: item.overallRating, reverse=True)
    return RankingsResponse(fifa=latest_fifa[:50], internal=latest_internal[:50])

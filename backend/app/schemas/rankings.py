from datetime import date

from app.schemas.common import BaseSchema


class RankingRowResponse(BaseSchema):
    teamId: int
    teamName: str
    fifaCode: str | None = None
    rankingDate: date
    rank: int
    points: float
    movement: int | None = None


class RatingRowResponse(BaseSchema):
    teamId: int
    teamName: str
    fifaCode: str | None = None
    ratingDate: date
    modelName: str
    overallRating: float
    attackRating: float | None = None
    defenseRating: float | None = None
    formRating: float | None = None


class RankingsResponse(BaseSchema):
    fifa: list[RankingRowResponse]
    internal: list[RatingRowResponse]

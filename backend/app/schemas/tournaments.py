from datetime import datetime

from app.schemas.common import BaseSchema
from app.schemas.matches import TeamRef


class TournamentTeamSummary(BaseSchema):
    team: TeamRef
    groupFinishProbabilities: dict[str, float]
    advanceGroup: float | None = None
    roundOf32: float | None = None
    roundOf16: float | None = None
    quarterfinal: float | None = None
    semifinal: float | None = None
    final: float | None = None
    champion: float | None = None


class TournamentSummary(BaseSchema):
    tournamentSlug: str
    simulationRunId: int
    iterations: int
    generatedAt: datetime
    topChampionProbabilities: list[TournamentTeamSummary]


class SimulationRequest(BaseSchema):
    modelVersionId: int
    iterations: int = 100000
    includeThirdPlaceLogic: bool = True


class SimulationAcceptedResponse(BaseSchema):
    simulationRunId: int
    status: str

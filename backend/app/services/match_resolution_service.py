from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from app.services.competition_scope_service import CompetitionScopeDecision, CompetitionScopeService
from app.services.team_identity_service import TeamIdentityService


@dataclass(frozen=True)
class MatchResolution:
    match: object
    score: float
    is_swapped: bool
    kickoff_delta_minutes: int
    scope_key: str | None


class MatchResolutionService:
    def __init__(
        self,
        *,
        team_identity: TeamIdentityService,
        scope_service: CompetitionScopeService,
    ) -> None:
        self.team_identity = team_identity
        self.scope_service = scope_service

    def resolve(
        self,
        *,
        matches: list[object],
        kickoff_at: datetime | None,
        home_keys: set[str],
        away_keys: set[str],
        scope_decision: CompetitionScopeDecision,
        max_delta_hours: int,
        min_score: float = 3.4,
        allow_swapped: bool = True,
    ) -> MatchResolution | None:
        if kickoff_at is None or not home_keys or not away_keys:
            return None

        best: MatchResolution | None = None
        for match in matches:
            local_scope = self.scope_service.local_match_scope(match)
            competition_score = self._competition_score(local_scope, scope_decision.scope_key)
            if competition_score <= 0:
                continue

            delta_seconds = abs((self._aware(match.kickoff_at) - self._aware(kickoff_at)).total_seconds())
            if delta_seconds > max_delta_hours * 3600:
                continue

            local_home_keys = self.team_identity.team_keys(match.home_team)
            local_away_keys = self.team_identity.team_keys(match.away_team)

            direct_home_overlap = len(home_keys & local_home_keys)
            direct_away_overlap = len(away_keys & local_away_keys)
            swapped_home_overlap = len(home_keys & local_away_keys)
            swapped_away_overlap = len(away_keys & local_home_keys)

            direct_team_score = self._team_score(direct_home_overlap, direct_away_overlap, swapped=False)
            swapped_team_score = (
                self._team_score(swapped_home_overlap, swapped_away_overlap, swapped=True) if allow_swapped else 0.0
            )
            if direct_team_score <= 0 and swapped_team_score <= 0:
                continue

            is_swapped = swapped_team_score > direct_team_score
            team_score = swapped_team_score if is_swapped else direct_team_score
            total_score = competition_score + team_score + self._time_score(delta_seconds, max_delta_hours=max_delta_hours)
            if total_score < min_score:
                continue

            resolution = MatchResolution(
                match=match,
                score=round(total_score, 4),
                is_swapped=is_swapped,
                kickoff_delta_minutes=int(delta_seconds // 60),
                scope_key=scope_decision.scope_key,
            )
            if best is None or self._resolution_sort_key(resolution) > self._resolution_sort_key(best):
                best = resolution
        return best

    def _competition_score(self, local_scope: str | None, external_scope: str | None) -> float:
        if local_scope and external_scope:
            return 1.0 if local_scope == external_scope else 0.0
        if external_scope is None:
            return 0.45
        return 0.0

    def _team_score(self, home_overlap: int, away_overlap: int, *, swapped: bool) -> float:
        if home_overlap <= 0 or away_overlap <= 0:
            return 0.0
        score = 2.0 + (min(home_overlap, 3) * 0.25) + (min(away_overlap, 3) * 0.25)
        if swapped:
            score -= 0.35
        return score

    def _time_score(self, delta_seconds: float, *, max_delta_hours: int) -> float:
        if delta_seconds <= 2 * 3600:
            return 1.25
        if delta_seconds <= 6 * 3600:
            return 1.0
        if delta_seconds <= 12 * 3600:
            return 0.8
        if delta_seconds <= min(max_delta_hours, 24) * 3600:
            return 0.45
        return 0.2

    def _resolution_sort_key(self, resolution: MatchResolution) -> tuple[float, int, int]:
        return (
            resolution.score,
            -resolution.kickoff_delta_minutes,
            0 if resolution.is_swapped else 1,
        )

    def _aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

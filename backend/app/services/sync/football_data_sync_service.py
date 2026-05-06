from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.espn_public import EspnPublicClient
from app.clients.football_data import FootballDataClient
from app.core.config import Settings
from app.db.models import Competition, CompetitionEdition, Match, Team
from app.services.team_identity_service import TeamIdentityService
from app.services.utils import parse_iso_datetime


logger = logging.getLogger(__name__)


@dataclass
class MatchSyncSummary:
    competition_created: bool = False
    edition_created: bool = False
    teams_created: int = 0
    teams_updated: int = 0
    matches_created: int = 0
    matches_updated: int = 0
    leagues_seen: int = 0
    leagues_failed: int = 0
    events_seen: int = 0
    event_failures: int = 0
    summary_failures: int = 0
    warnings: list[str] = field(default_factory=list)


class FootballDataSyncService:
    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.team_identity = TeamIdentityService(db)

    def sync_world_cup_matches(self, date_from: date, date_to: date) -> MatchSyncSummary:
        if self.settings.football_data_api_key:
            return self._sync_from_football_data(date_from, date_to)
        return self._sync_from_espn_public(date_from, date_to)

    def sync_world_cup_matches_only(self, date_from: date, date_to: date) -> MatchSyncSummary:
        if self.settings.football_data_api_key:
            return self._sync_from_football_data(date_from, date_to)
        return self.sync_espn_leagues(
            date_from=date_from,
            date_to=date_to,
            league_slugs=[self.settings.espn_world_cup_league_slug],
            restrict_world_cup_window=True,
        )

    def _sync_from_football_data(self, date_from: date, date_to: date) -> MatchSyncSummary:
        summary = MatchSyncSummary()
        with FootballDataClient(
            api_key=self.settings.football_data_api_key or "",
            base_url=self.settings.football_data_api_base_url,
            timeout_seconds=self.settings.request_timeout_seconds,
        ) as client:
            competition_payload = client.get_competition(self.settings.football_data_competition_code)
            matches_payload = client.list_competition_matches(
                competition_code=self.settings.football_data_competition_code,
                date_from=date_from,
                date_to=date_to,
            )

        competition, competition_created = self._upsert_competition_football_data(competition_payload)
        edition, edition_created = self._upsert_edition_football_data(competition, competition_payload)
        summary.competition_created = competition_created
        summary.edition_created = edition_created

        for match_payload in matches_payload:
            team_results = self._upsert_match_teams_football_data(match_payload)
            summary.teams_created += team_results["created"]
            summary.teams_updated += team_results["updated"]

            _, created = self._upsert_match_football_data(edition=edition, payload=match_payload)
            if created:
                summary.matches_created += 1
            else:
                summary.matches_updated += 1

        self.db.commit()
        return summary

    def _sync_from_espn_public(self, date_from: date, date_to: date) -> MatchSyncSummary:
        league_slugs = [self.settings.espn_world_cup_league_slug]
        league_slugs.extend(
            slug.strip()
            for slug in self.settings.espn_additional_league_slugs.split(",")
            if slug.strip()
        )
        return self.sync_espn_leagues(
            date_from=date_from,
            date_to=date_to,
            league_slugs=league_slugs,
            restrict_world_cup_window=True,
        )

    def sync_espn_leagues(
        self,
        *,
        date_from: date,
        date_to: date,
        league_slugs: list[str],
        restrict_world_cup_window: bool,
    ) -> MatchSyncSummary:
        summary = MatchSyncSummary()
        with EspnPublicClient(
            base_url=self.settings.espn_api_base_url,
            timeout_seconds=self.settings.request_timeout_seconds,
            max_retries=self.settings.request_retry_attempts,
            retry_backoff_seconds=self.settings.request_retry_backoff_seconds,
        ) as client:
            group_cache: dict[str, str | None] = {}
            for league_slug in league_slugs:
                summary.leagues_seen += 1
                league_date_from = date_from
                if restrict_world_cup_window and league_slug == self.settings.espn_world_cup_league_slug:
                    league_date_from = max(
                        date_from,
                        date.today() - timedelta(days=self.settings.sync_matches_lookback_days),
                    )
                try:
                    payload = client.list_scoreboard_events(league_slug, league_date_from, date_to)
                except Exception as exc:
                    summary.leagues_failed += 1
                    summary.warnings.append(f"{league_slug}: scoreboard fetch failed: {exc}")
                    logger.warning("ESPN league fetch failed slug=%s error=%s", league_slug, exc)
                    continue

                league = (payload.get("leagues") or [None])[0]
                if league is None:
                    summary.leagues_failed += 1
                    summary.warnings.append(f"{league_slug}: missing league metadata")
                    continue

                try:
                    with self.db.begin_nested():
                        competition, competition_created = self._upsert_competition_espn(league)
                        edition, edition_created = self._upsert_edition_espn(competition, league)
                except Exception as exc:
                    summary.leagues_failed += 1
                    summary.warnings.append(f"{league_slug}: metadata upsert failed: {exc}")
                    logger.warning("ESPN league metadata upsert failed slug=%s error=%s", league_slug, exc)
                    continue

                summary.competition_created = summary.competition_created or competition_created
                summary.edition_created = summary.edition_created or edition_created

                for event in payload.get("events") or []:
                    summary.events_seen += 1
                    try:
                        with self.db.begin_nested():
                            team_results = self._upsert_match_teams_espn(event)
                            summary.teams_created += team_results["created"]
                            summary.teams_updated += team_results["updated"]

                            group_name, summary_failed = self._resolve_espn_group_name(client, league_slug, event, group_cache)
                            if summary_failed:
                                summary.summary_failures += 1
                                summary.warnings.append(
                                    f"{league_slug}:{event.get('id')}: summary unavailable, group fallback to null"
                                )

                            _, created = self._upsert_match_espn(edition=edition, event=event, group_name=group_name)
                            if created:
                                summary.matches_created += 1
                            else:
                                summary.matches_updated += 1
                    except Exception as exc:
                        summary.event_failures += 1
                        summary.warnings.append(f"{league_slug}:{event.get('id')}: event upsert failed: {exc}")
                        logger.warning(
                            "ESPN event upsert failed slug=%s event_id=%s error=%s",
                            league_slug,
                            event.get("id"),
                            exc,
                        )
                        continue

        self.db.commit()
        return summary

    def _upsert_competition_football_data(self, payload: dict[str, Any]) -> tuple[Competition, bool]:
        external_id = str(payload["id"])
        stmt = select(Competition).where(
            Competition.external_source == "football-data",
            Competition.external_id == external_id,
        )
        competition = self.db.scalars(stmt).first()
        created = competition is None
        if competition is None:
            competition = Competition(
                external_source="football-data",
                external_id=external_id,
                code=(payload.get("code") or "").lower().replace("_", "-"),
                name=payload["name"],
                competition_type=(payload.get("type") or "CUP").lower(),
                gender="men",
                country=(payload.get("area") or {}).get("name"),
            )
            self.db.add(competition)
            self.db.flush()
        else:
            competition.code = (payload.get("code") or competition.code or "").lower().replace("_", "-")
            competition.name = payload.get("name", competition.name)
            competition.country = (payload.get("area") or {}).get("name") or competition.country
            self.db.add(competition)
            self.db.flush()
        return competition, created

    def _upsert_edition_football_data(self, competition: Competition, payload: dict[str, Any]) -> tuple[CompetitionEdition, bool]:
        current_season = payload.get("currentSeason") or {}
        season_label = (current_season.get("startDate") or str(date.today()))[:4]
        stmt = select(CompetitionEdition).where(
            CompetitionEdition.competition_id == competition.id,
            CompetitionEdition.season_label == season_label,
        )
        edition = self.db.scalars(stmt).first()
        created = edition is None
        if edition is None:
            edition = CompetitionEdition(
                competition_id=competition.id,
                season_label=season_label,
                start_date=date.fromisoformat(current_season["startDate"]) if current_season.get("startDate") else None,
                end_date=date.fromisoformat(current_season["endDate"]) if current_season.get("endDate") else None,
                host_country=(payload.get("area") or {}).get("name"),
                format_name=(payload.get("type") or "cup").lower(),
                metadata_json={"source_payload": current_season},
            )
            self.db.add(edition)
            self.db.flush()
        else:
            if current_season.get("startDate"):
                edition.start_date = date.fromisoformat(current_season["startDate"])
            if current_season.get("endDate"):
                edition.end_date = date.fromisoformat(current_season["endDate"])
            edition.host_country = (payload.get("area") or {}).get("name") or edition.host_country
            self.db.add(edition)
            self.db.flush()
        return edition, created

    def _upsert_match_teams_football_data(self, payload: dict[str, Any]) -> dict[str, int]:
        counters = {"created": 0, "updated": 0}
        for key in ("homeTeam", "awayTeam"):
            _, created = self._upsert_team_football_data(payload[key])
            if created:
                counters["created"] += 1
            else:
                counters["updated"] += 1
        return counters

    def _upsert_team_football_data(self, payload: dict[str, Any]) -> tuple[Team, bool]:
        return self.team_identity.resolve_team(
            source_name="football-data",
            external_id=str(payload["id"]),
            display_name=payload.get("name"),
            short_name=payload.get("shortName"),
            fifa_code=payload.get("tla"),
            confederation=(payload.get("area") or {}).get("name"),
        )

    def _upsert_match_football_data(self, edition: CompetitionEdition, payload: dict[str, Any]) -> tuple[Match, bool]:
        external_id = str(payload["id"])
        stmt = select(Match).where(Match.external_source == "football-data", Match.external_id == external_id)
        match = self.db.scalars(stmt).first()
        created = match is None
        home_team = self.db.scalars(
            select(Team).where(Team.external_source == "football-data", Team.external_id == str(payload["homeTeam"]["id"]))
        ).one()
        away_team = self.db.scalars(
            select(Team).where(Team.external_source == "football-data", Team.external_id == str(payload["awayTeam"]["id"]))
        ).one()
        score = payload.get("score") or {}
        full_time = score.get("fullTime") or {}
        extra_time = score.get("extraTime") or {}
        penalties = score.get("penalties") or {}

        if match is None:
            match = Match(
                edition_id=edition.id,
                external_source="football-data",
                external_id=external_id,
                stage=(payload.get("stage") or "unknown").lower(),
                group_name=payload.get("group"),
                matchday=payload.get("matchday"),
                kickoff_at=parse_iso_datetime(payload.get("utcDate")),
                venue_name=payload.get("venue"),
                home_team_id=home_team.id,
                away_team_id=away_team.id,
                status=(payload.get("status") or "scheduled").lower(),
                is_neutral_site=True,
            )
        else:
            match.stage = (payload.get("stage") or match.stage).lower()
            match.group_name = payload.get("group")
            match.matchday = payload.get("matchday")
            match.kickoff_at = parse_iso_datetime(payload.get("utcDate")) or match.kickoff_at
            match.venue_name = payload.get("venue") or match.venue_name
            match.home_team_id = home_team.id
            match.away_team_id = away_team.id
            match.status = (payload.get("status") or match.status).lower()

        match.home_score_ft = full_time.get("home")
        match.away_score_ft = full_time.get("away")
        match.home_score_et = extra_time.get("home")
        match.away_score_et = extra_time.get("away")
        match.home_penalties = penalties.get("home")
        match.away_penalties = penalties.get("away")
        match.result_notes = score.get("winner")

        self.db.add(match)
        self.db.flush()
        return match, created

    def _upsert_competition_espn(self, payload: dict[str, Any]) -> tuple[Competition, bool]:
        external_id = str(payload["id"])
        stmt = select(Competition).where(Competition.external_source == "espn", Competition.external_id == external_id)
        competition = self.db.scalars(stmt).first()
        created = competition is None
        code = (payload.get("slug") or "fifa-world-cup").replace(".", "-")
        competition_type = self._espn_competition_type(payload.get("slug") or "")
        host_country = "United States, Canada, Mexico" if payload.get("slug") == self.settings.espn_world_cup_league_slug else None
        if competition is None:
            competition = Competition(
                external_source="espn",
                external_id=external_id,
                code=code,
                name=payload.get("name") or "FIFA World Cup",
                competition_type=competition_type,
                gender="men",
                country=host_country,
            )
        else:
            competition.code = code
            competition.name = payload.get("name") or competition.name
            competition.competition_type = competition_type
            competition.country = host_country or competition.country
        self.db.add(competition)
        self.db.flush()
        return competition, created

    def _upsert_edition_espn(self, competition: Competition, payload: dict[str, Any]) -> tuple[CompetitionEdition, bool]:
        season = payload.get("season") or {}
        season_label = str(season.get("year") or date.today().year)
        stmt = select(CompetitionEdition).where(
            CompetitionEdition.competition_id == competition.id,
            CompetitionEdition.season_label == season_label,
        )
        edition = self.db.scalars(stmt).first()
        created = edition is None
        host_country = "United States, Canada, Mexico" if payload.get("slug") == self.settings.espn_world_cup_league_slug else None
        if edition is None:
            edition = CompetitionEdition(
                competition_id=competition.id,
                season_label=season_label,
                start_date=date.fromisoformat((season.get("startDate") or date.today().isoformat())[:10]),
                end_date=date.fromisoformat((season.get("endDate") or date.today().isoformat())[:10]),
                host_country=host_country,
                format_name=payload.get("abbreviation") or "world-cup",
                metadata_json={"source_payload": season},
            )
        else:
            if season.get("startDate"):
                edition.start_date = date.fromisoformat(season["startDate"][:10])
            if season.get("endDate"):
                edition.end_date = date.fromisoformat(season["endDate"][:10])
            edition.host_country = host_country or edition.host_country
            edition.metadata_json = {"source_payload": season}
        self.db.add(edition)
        self.db.flush()
        return edition, created

    def _upsert_match_teams_espn(self, event: dict[str, Any]) -> dict[str, int]:
        counters = {"created": 0, "updated": 0}
        competitors = (event.get("competitions") or [{}])[0].get("competitors") or []
        for competitor in competitors:
            _, created = self._upsert_team_espn(competitor.get("team") or {})
            if created:
                counters["created"] += 1
            else:
                counters["updated"] += 1
        return counters

    def _upsert_team_espn(self, payload: dict[str, Any]) -> tuple[Team, bool]:
        fifa_code = (payload.get("abbreviation") or "").upper() or None
        return self.team_identity.resolve_team(
            source_name="espn",
            external_id=str(payload["id"]),
            display_name=payload.get("displayName") or payload.get("name"),
            short_name=payload.get("shortDisplayName") or payload.get("abbreviation"),
            fifa_code=fifa_code,
            is_host=fifa_code in {"USA", "CAN", "MEX"},
        )

    def _resolve_espn_group_name(
        self,
        client: EspnPublicClient,
        league_slug: str,
        event: dict[str, Any],
        cache: dict[str, str | None],
    ) -> tuple[str | None, bool]:
        event_id = str(event.get("id"))
        if event_id in cache:
            return cache[event_id], False
        stage = self._map_espn_stage(event.get("season") or {})
        if stage != "group":
            cache[event_id] = None
            return None, False
        try:
            summary = client.get_event_summary(league_slug, event_id)
        except Exception as exc:
            logger.warning("ESPN summary fetch failed slug=%s event_id=%s error=%s", league_slug, event_id, exc)
            cache[event_id] = None
            return None, True
        competitors = ((summary.get("header") or {}).get("competitions") or [{}])[0].get("competitors") or []
        for competitor in competitors:
            groups = competitor.get("groups") or {}
            abbreviation = groups.get("abbreviation")
            if abbreviation:
                cache[event_id] = abbreviation.replace("Group ", "").strip()
                return cache[event_id], False
        cache[event_id] = None
        return None, False

    def _upsert_match_espn(self, edition: CompetitionEdition, event: dict[str, Any], group_name: str | None) -> tuple[Match, bool]:
        external_id = str(event["id"])
        stmt = select(Match).where(Match.external_source == "espn", Match.external_id == external_id)
        match = self.db.scalars(stmt).first()
        created = match is None

        competition = (event.get("competitions") or [{}])[0]
        competitors = competition.get("competitors") or []
        home_payload = next((item for item in competitors if item.get("homeAway") == "home"), competitors[0])
        away_payload = next((item for item in competitors if item.get("homeAway") == "away"), competitors[-1])
        home_team = self._resolve_espn_team(home_payload["team"])
        away_team = self._resolve_espn_team(away_payload["team"])

        if match is None:
            match = Match(
                edition_id=edition.id,
                external_source="espn",
                external_id=external_id,
                stage=self._map_espn_stage(event.get("season") or {}),
                group_name=group_name,
                matchday=None,
                kickoff_at=parse_iso_datetime(event.get("date")),
                venue_name=((competition.get("venue") or {}).get("fullName") or (event.get("venue") or {}).get("displayName")),
                venue_city=((competition.get("venue") or {}).get("address") or {}).get("city"),
                venue_country=((competition.get("venue") or {}).get("address") or {}).get("country"),
                home_team_id=home_team.id,
                away_team_id=away_team.id,
                status=self._map_espn_status(competition),
                is_neutral_site=True,
            )
        else:
            match.stage = self._map_espn_stage(event.get("season") or {})
            match.group_name = group_name
            match.kickoff_at = parse_iso_datetime(event.get("date")) or match.kickoff_at
            match.venue_name = ((competition.get("venue") or {}).get("fullName") or (event.get("venue") or {}).get("displayName") or match.venue_name)
            match.venue_city = ((competition.get("venue") or {}).get("address") or {}).get("city") or match.venue_city
            match.venue_country = ((competition.get("venue") or {}).get("address") or {}).get("country") or match.venue_country
            match.home_team_id = home_team.id
            match.away_team_id = away_team.id
            match.status = self._map_espn_status(competition)

        if match.status == "finished":
            match.home_score_ft = self._safe_int(home_payload.get("score"))
            match.away_score_ft = self._safe_int(away_payload.get("score"))
        else:
            match.home_score_ft = None
            match.away_score_ft = None
        match.home_score_et = None
        match.away_score_et = None
        match.home_penalties = None
        match.away_penalties = None
        match.result_notes = ((competition.get("status") or {}).get("type") or {}).get("detail")

        self.db.add(match)
        self.db.flush()
        return match, created

    def _resolve_espn_team(self, payload: dict[str, Any]) -> Team:
        external_id = str(payload["id"])
        team = self.team_identity.find_team(
            source_name="espn",
            external_id=external_id,
            fifa_code=(payload.get("abbreviation") or "").upper() or None,
            aliases=[
                payload.get("displayName"),
                payload.get("name"),
                payload.get("shortDisplayName"),
            ],
        )
        if team is not None:
            return team
        raise ValueError(f"ESPN team not found after upsert: {external_id}")

    def _map_espn_stage(self, payload: dict[str, Any]) -> str:
        slug = payload.get("slug") or "scheduled"
        if slug == "group-stage":
            return "group"
        return slug.replace("-", "_")

    def _map_espn_status(self, payload: dict[str, Any]) -> str:
        state = ((payload.get("status") or {}).get("type") or {}).get("state")
        if state == "post":
            return "finished"
        if state == "in":
            return "in_progress"
        return "scheduled"

    def _safe_int(self, value: Any) -> int | None:
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def _espn_competition_type(self, slug: str) -> str:
        if slug == self.settings.espn_world_cup_league_slug:
            return "world_cup"
        if "worldq" in slug:
            return "qualifier"
        if "nations" in slug:
            return "nations_league"
        return "international"

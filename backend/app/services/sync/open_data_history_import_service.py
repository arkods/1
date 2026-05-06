from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.worldcup_open_data import WorldCupOpenDataClient
from app.core.config import Settings
from app.db.models import Competition, CompetitionEdition, Match, Team
from app.services.team_identity_service import TeamIdentityService
from app.services.utils import clean_text


@dataclass
class HistoryImportSummary:
    seasons_processed: int = 0
    matches_processed: int = 0
    matches_created: int = 0
    matches_updated: int = 0
    teams_created: int = 0
    teams_updated: int = 0
    rows_skipped: int = 0


class OpenDataHistoryImportService:
    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.team_identity = TeamIdentityService(db)

    def import_openfootball_history(self) -> HistoryImportSummary:
        summary = HistoryImportSummary()
        competition = self._get_or_create_world_cup_competition()
        with WorldCupOpenDataClient(
            openfootball_repo_api_url=self.settings.openfootball_repo_api_url,
            openfootball_repo_raw_base_url=self.settings.openfootball_repo_raw_base_url,
            fjelstul_repo_raw_base_url=self.settings.fjelstul_repo_raw_base_url,
            timeout_seconds=self.settings.request_timeout_seconds,
        ) as client:
            seasons = [item for item in client.list_openfootball_seasons() if item[:4].isdigit()]
            for season_dir in seasons:
                year = season_dir[:4]
                edition = self._get_or_create_edition(competition.id, year, host_country=self._host_country_from_dir(season_dir))
                cup_text = client.fetch_openfootball_cup_text(season_dir)
                parsed_matches = self._parse_openfootball_cup(cup_text, int(year))
                summary.seasons_processed += 1
                for item in parsed_matches:
                    summary.matches_processed += 1
                    home_team, home_created = self.team_identity.resolve_team(
                        source_name="openfootball",
                        display_name=item["home_team_name"],
                        fifa_code=item.get("home_team_code"),
                    )
                    away_team, away_created = self.team_identity.resolve_team(
                        source_name="openfootball",
                        display_name=item["away_team_name"],
                        fifa_code=item.get("away_team_code"),
                    )
                    summary.teams_created += int(home_created) + int(away_created)
                    summary.teams_updated += int(not home_created) + int(not away_created)
                    _, created = self._upsert_match(
                        source_name="openfootball",
                        external_id=f"{season_dir}:{item['kickoff_at'].date()}:{home_team.id}:{away_team.id}",
                        edition=edition,
                        home_team=home_team,
                        away_team=away_team,
                        stage=item["stage"],
                        group_name=item.get("group_name"),
                        kickoff_at=item["kickoff_at"],
                        venue_name=item.get("venue_name"),
                        venue_city=item.get("venue_city"),
                        venue_country=item.get("venue_country"),
                        home_score=item["home_score_ft"],
                        away_score=item["away_score_ft"],
                    )
                    if created:
                        summary.matches_created += 1
                    else:
                        summary.matches_updated += 1
        self.db.commit()
        return summary

    def import_fjelstul_history(self) -> HistoryImportSummary:
        summary = HistoryImportSummary()
        competition = self._get_or_create_world_cup_competition()
        with WorldCupOpenDataClient(
            openfootball_repo_api_url=self.settings.openfootball_repo_api_url,
            openfootball_repo_raw_base_url=self.settings.openfootball_repo_raw_base_url,
            fjelstul_repo_raw_base_url=self.settings.fjelstul_repo_raw_base_url,
            timeout_seconds=self.settings.request_timeout_seconds,
        ) as client:
            csv_text = client.fetch_fjelstul_matches_csv()
        reader = csv.DictReader(io.StringIO(csv_text))
        for row in reader:
            year = str(row.get("tournament_name") or "")[:4]
            if not year.isdigit():
                summary.rows_skipped += 1
                continue
            edition = self._get_or_create_edition(competition.id, year, host_country=clean_text(row.get("country_name")) or None)
            kickoff_at = self._parse_fjelstul_kickoff(row.get("match_date"), row.get("match_time"))
            if kickoff_at is None:
                summary.rows_skipped += 1
                continue
            summary.matches_processed += 1
            home_team, home_created = self.team_identity.resolve_team(
                source_name="fjelstul",
                external_id=row.get("home_team_id"),
                display_name=row.get("home_team_name"),
                fifa_code=row.get("home_team_code"),
            )
            away_team, away_created = self.team_identity.resolve_team(
                source_name="fjelstul",
                external_id=row.get("away_team_id"),
                display_name=row.get("away_team_name"),
                fifa_code=row.get("away_team_code"),
            )
            summary.teams_created += int(home_created) + int(away_created)
            summary.teams_updated += int(not home_created) + int(not away_created)
            _, created = self._upsert_match(
                source_name="fjelstul",
                external_id=str(row.get("match_id") or row.get("key_id")),
                edition=edition,
                home_team=home_team,
                away_team=away_team,
                stage=self._map_stage(row.get("stage_name")),
                group_name=clean_text(row.get("group_name")) or None,
                kickoff_at=kickoff_at,
                venue_name=clean_text(row.get("stadium_name")) or None,
                venue_city=clean_text(row.get("city_name")) or None,
                venue_country=clean_text(row.get("country_name")) or None,
                home_score=self._safe_int(row.get("home_team_score")),
                away_score=self._safe_int(row.get("away_team_score")),
            )
            if created:
                summary.matches_created += 1
            else:
                summary.matches_updated += 1
        self.db.commit()
        return summary

    def _parse_openfootball_cup(self, content: str, year: int) -> list[dict[str, object]]:
        items: list[dict[str, object]] = []
        current_section: str | None = None
        current_group: str | None = None
        current_date: datetime | None = None
        last_time = "00:00"
        for raw_line in content.splitlines():
            line = raw_line.rstrip()
            stripped = clean_text(line)
            if not stripped or stripped.startswith("=") or stripped.startswith("("):
                continue
            if stripped.startswith("Group ") and "|" in stripped:
                continue
            if stripped.startswith("▪"):
                current_section = stripped.lstrip("▪").strip()
                current_group = current_section if current_section.lower().startswith("group ") else None
                continue
            if re.match(r"^[A-Z][a-z]{2} [A-Z][a-z]{2} \d{1,2}$", stripped):
                current_date = datetime.strptime(f"{stripped} {year}", "%a %b %d %Y").replace(tzinfo=timezone.utc)
                last_time = "00:00"
                continue
            if current_date is None:
                continue
            normalized = re.sub(r"\s+", " ", stripped)
            match = re.match(r"^(?:(\d{1,2}:\d{2}) )?(.+?) (\d+)-(\d+)(?: \([^)]*\))? (.+?)(?: @ (.+))?$", normalized)
            if not match:
                continue
            kickoff_time = match.group(1) or last_time
            last_time = kickoff_time
            kickoff_at = datetime.strptime(f"{current_date:%Y-%m-%d} {kickoff_time}", "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
            venue_name, venue_city = self._split_venue(match.group(6))
            items.append(
                {
                    "stage": self._map_stage(current_section),
                    "group_name": current_group,
                    "kickoff_at": kickoff_at,
                    "home_team_name": clean_text(match.group(2)),
                    "away_team_name": clean_text(match.group(5)),
                    "home_team_code": None,
                    "away_team_code": None,
                    "home_score_ft": int(match.group(3)),
                    "away_score_ft": int(match.group(4)),
                    "venue_name": venue_name,
                    "venue_city": venue_city,
                    "venue_country": None,
                }
            )
        return items

    def _get_or_create_world_cup_competition(self) -> Competition:
        competition = self.db.scalars(select(Competition).where(Competition.code == "fifa-world-cup")).first()
        if competition is None:
            competition = Competition(
                external_source="internal",
                external_id="fifa-world-cup",
                code="fifa-world-cup",
                name="FIFA World Cup",
                competition_type="world_cup",
                gender="men",
            )
            self.db.add(competition)
            self.db.flush()
        return competition

    def _get_or_create_edition(self, competition_id: int, season_label: str, host_country: str | None) -> CompetitionEdition:
        edition = self.db.scalars(
            select(CompetitionEdition).where(
                CompetitionEdition.competition_id == competition_id,
                CompetitionEdition.season_label == season_label,
            )
        ).first()
        if edition is None:
            edition = CompetitionEdition(
                competition_id=competition_id,
                season_label=season_label,
                host_country=host_country,
                format_name="world-cup",
                metadata_json={"source": "open-data"},
            )
            self.db.add(edition)
            self.db.flush()
        elif host_country and not edition.host_country:
            edition.host_country = host_country
            self.db.add(edition)
            self.db.flush()
        return edition

    def _upsert_match(
        self,
        *,
        source_name: str,
        external_id: str,
        edition: CompetitionEdition,
        home_team: Team,
        away_team: Team,
        stage: str,
        group_name: str | None,
        kickoff_at: datetime,
        venue_name: str | None,
        venue_city: str | None,
        venue_country: str | None,
        home_score: int | None,
        away_score: int | None,
    ) -> tuple[Match, bool]:
        match = self.db.scalars(
            select(Match).where(Match.external_source == source_name, Match.external_id == external_id)
        ).first()
        if match is None:
            candidates = self.db.scalars(
                select(Match).where(
                    Match.edition_id == edition.id,
                    Match.home_team_id == home_team.id,
                    Match.away_team_id == away_team.id,
                )
            ).all()
            for candidate in candidates:
                if abs((self._aware(candidate.kickoff_at) - self._aware(kickoff_at)).total_seconds()) <= 36 * 3600:
                    match = candidate
                    break
        created = match is None
        if match is None:
            match = Match(
                edition_id=edition.id,
                external_source=source_name,
                external_id=external_id,
                stage=stage,
                group_name=group_name,
                matchday=None,
                kickoff_at=kickoff_at,
                venue_name=venue_name,
                venue_city=venue_city,
                venue_country=venue_country,
                home_team_id=home_team.id,
                away_team_id=away_team.id,
                status="finished",
                is_neutral_site=True,
            )
        else:
            match.stage = stage or match.stage
            match.group_name = group_name or match.group_name
            match.kickoff_at = kickoff_at or match.kickoff_at
            match.venue_name = venue_name or match.venue_name
            match.venue_city = venue_city or match.venue_city
            match.venue_country = venue_country or match.venue_country
            match.home_team_id = home_team.id
            match.away_team_id = away_team.id
            match.status = "finished"
        match.home_score_ft = home_score
        match.away_score_ft = away_score
        self.db.add(match)
        self.db.flush()
        return match, created

    def _map_stage(self, stage_name: str | None) -> str:
        text = clean_text(stage_name).lower()
        if text.startswith("group"):
            return "group"
        if "round of 16" in text:
            return "round_of_16"
        if "quarter" in text:
            return "quarterfinal"
        if "semi" in text:
            return "semifinal"
        if "third" in text:
            return "third_place"
        if "final" in text:
            return "final"
        return text.replace(" ", "_") if text else "unknown"

    def _split_venue(self, value: str | None) -> tuple[str | None, str | None]:
        text = clean_text(value)
        if not text:
            return None, None
        parts = [item.strip() for item in text.split(",") if item.strip()]
        if len(parts) >= 2:
            return ", ".join(parts[:-1]), parts[-1]
        return text, None

    def _host_country_from_dir(self, season_dir: str) -> str | None:
        if "--" not in season_dir:
            return None
        suffix = season_dir.split("--", 1)[1]
        return suffix.replace("-", " ").title()

    def _parse_fjelstul_kickoff(self, match_date: str | None, match_time: str | None) -> datetime | None:
        if not match_date:
            return None
        time_value = clean_text(match_time) or "00:00"
        try:
            return datetime.strptime(f"{match_date} {time_value}", "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        except ValueError:
            return None

    def _safe_int(self, value: str | None) -> int | None:
        if value in (None, ""):
            return None
        try:
            return int(str(value))
        except ValueError:
            return None

    def _aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

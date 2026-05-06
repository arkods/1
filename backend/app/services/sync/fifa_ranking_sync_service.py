from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.elo_ratings import EloRatingsClient
from app.core.config import get_settings
from app.db.models import Team, TeamRankingFifa
from app.services.sync_issue_service import SyncIssueService
from app.services.team_identity_service import TeamIdentityService
from app.services.utils import normalize_team_name


@dataclass
class RankingSyncSummary:
    rows_processed: int = 0
    rows_written: int = 0
    rows_skipped: int = 0


TEAM_NAME_ALIASES = {
    "unitedstates": "usa",
    "southkorea": "korearepublic",
    "iran": "iranir",
    "ireland": "republicofireland",
    "drcongo": "congodr",
    "saintlucia": "stlucia",
    "saintkittsandnevis": "stkittsandnevis",
    "saintvincentandthegrenadines": "stvincentandthegrenadines",
    "kyrgyzstan": "kyrgyzrepublic",
}


class FifaRankingSyncService:
    def __init__(self, db: Session, source_file: str | None) -> None:
        self.db = db
        self.source_file = source_file
        self.settings = get_settings()
        self.team_identity = TeamIdentityService(db)
        self.sync_issues = SyncIssueService(db)

    def sync(self) -> RankingSyncSummary:
        if self.source_file:
            rows = self._load_rows_from_file(Path(self.source_file))
        else:
            with EloRatingsClient(
                base_url=self.settings.elo_ratings_base_url,
                timeout_seconds=self.settings.request_timeout_seconds,
            ) as client:
                rows = client.list_current_rankings()
        return self._persist_rows(rows)

    def _load_rows_from_file(self, path: Path) -> list[dict]:
        if not path.exists():
            raise ValueError(f"Ranking source file not found: {path}")

        if path.suffix.lower() == ".json":
            return json.loads(path.read_text(encoding="utf-8"))
        if path.suffix.lower() == ".csv":
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                return list(csv.DictReader(handle))
        raise ValueError("Ranking source file must be .json or .csv")

    def _persist_rows(self, rows: list[dict]) -> RankingSyncSummary:
        summary = RankingSyncSummary()
        for row in rows:
            summary.rows_processed += 1
            ranking_date = row.get("ranking_date") or date.today().isoformat()
            team_name = row.get("team_name") or row.get("name")
            normalized_team_name = self._normalize_team_key(str(team_name or "")) or None
            team = self.team_identity.find_team(
                source_name="elo-ratings",
                external_id=row.get("source_code"),
                fifa_code=row.get("fifa_code"),
                aliases=[team_name, normalized_team_name],
            )
            if team is None or not row.get("rank") or not row.get("points"):
                summary.rows_skipped += 1
                self.sync_issues.record_unmatched(
                    source_name="elo-ratings-public",
                    entity_type="ranking_team",
                    external_key=str(row.get("source_code") or team_name or summary.rows_processed),
                    payload=row,
                    normalized_home_key=self._normalize_team_key(str(team_name or "")) or None,
                    note_text="Unable to map ranking row to a canonical team",
                    resolution_status="ignored",
                )
                continue
            self.sync_issues.resolve_for_source_key(
                source_name="elo-ratings-public",
                entity_type="ranking_team",
                external_key=str(row.get("source_code") or team_name or summary.rows_processed),
            )
            self.team_identity.register_aliases(
                team=team,
                source_name="elo-ratings",
                external_id=str(row.get("source_code")) if row.get("source_code") else None,
                display_name=str(team_name) if team_name else None,
                short_name=None,
                fifa_code=row.get("fifa_code"),
            )

            ranking_date_value = date.fromisoformat(str(ranking_date))
            stmt = select(TeamRankingFifa).where(
                TeamRankingFifa.team_id == team.id,
                TeamRankingFifa.ranking_date == ranking_date_value,
            )
            existing = self.db.scalars(stmt).first()
            if existing is None:
                existing = TeamRankingFifa(
                    team_id=team.id,
                    ranking_date=ranking_date_value,
                    rank_position=int(row["rank"]),
                    ranking_points=float(row["points"]),
                    movement=int(row["movement"]) if row.get("movement") not in (None, "") else None,
                )
            else:
                existing.rank_position = int(row["rank"])
                existing.ranking_points = float(row["points"])
                existing.movement = int(row["movement"]) if row.get("movement") not in (None, "") else None
            self.db.add(existing)
            summary.rows_written += 1

        self.db.commit()
        return summary

    def _normalize_team_key(self, value: str) -> str:
        normalized = normalize_team_name(value)
        return TEAM_NAME_ALIASES.get(normalized, normalized)

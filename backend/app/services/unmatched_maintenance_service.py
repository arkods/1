from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.db.models import CompetitionEdition, Match, UnmatchedSyncRecord
from app.services.competition_scope_service import CompetitionScopeDecision, CompetitionScopeService
from app.services.match_resolution_service import MatchResolutionService
from app.services.sporttery_market_utils import CHINA_TZ
from app.services.team_identity_service import TeamIdentityService
from app.services.utils import normalize_team_name


@dataclass
class UnmatchedMaintenanceSummary:
    rows_scanned: int = 0
    rows_resolved: int = 0
    rows_ignored: int = 0
    rows_kept_open: int = 0


class UnmatchedMaintenanceService:
    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.team_identity = TeamIdentityService(db)
        self.scope = CompetitionScopeService(self.settings)
        self.resolver = MatchResolutionService(team_identity=self.team_identity, scope_service=self.scope)

    def maintain(self, limit: int | None = None) -> UnmatchedMaintenanceSummary:
        stmt = (
            select(UnmatchedSyncRecord)
            .where(UnmatchedSyncRecord.resolution_status == "open")
            .order_by(UnmatchedSyncRecord.last_seen_at.desc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)

        rows = self.db.scalars(stmt).all()
        sporttery_rows = [
            row
            for row in rows
            if row.source_name == "sporttery-public" and row.entity_type in {"odds_event", "payout_event"}
        ]
        match_pool = self._load_match_pool(sporttery_rows)

        summary = UnmatchedMaintenanceSummary()
        for row in rows:
            summary.rows_scanned += 1
            status = self._reclassify_row(row, match_pool)
            if status == "resolved":
                summary.rows_resolved += 1
            elif status == "ignored":
                summary.rows_ignored += 1
            else:
                summary.rows_kept_open += 1

        self.db.commit()
        return summary

    def _reclassify_row(self, row: UnmatchedSyncRecord, match_pool: list[Match]) -> str:
        if row.source_name == "sporttery-public" and row.entity_type in {"odds_event", "payout_event"}:
            return self._reclassify_sporttery_row(row, match_pool)
        if row.source_name == "elo-ratings-public" and row.entity_type == "ranking_team":
            return self._reclassify_ranking_row(row)
        return "open"

    def _reclassify_sporttery_row(self, row: UnmatchedSyncRecord, match_pool: list[Match]) -> str:
        payload = row.payload_json or {}
        scope_decision = self.scope.classify_sporttery_row(payload)
        if not scope_decision.is_in_scope:
            row.resolution_status = "ignored"
            row.note_text = scope_decision.reason
            self.db.add(row)
            self.db.flush()
            return "ignored"

        resolution = self._match_sporttery_row(match_pool, payload, scope_decision, fallback_event_time=row.event_time)
        if resolution is None:
            return "open"

        row.resolution_status = "resolved"
        row.note_text = f"Auto-resolved to local match #{resolution.match.id}"
        self.db.add(row)
        self.db.flush()
        return "resolved"

    def _reclassify_ranking_row(self, row: UnmatchedSyncRecord) -> str:
        payload = row.payload_json or {}
        team_name = str(payload.get("team_name") or payload.get("name") or "")
        source_code = payload.get("source_code")
        fifa_code = payload.get("fifa_code")

        team = self.team_identity.find_team(
            source_name="elo-ratings",
            external_id=str(source_code) if source_code not in (None, "") else None,
            fifa_code=str(fifa_code) if fifa_code not in (None, "") else None,
            aliases=[team_name],
        )
        if team is not None:
            row.resolution_status = "resolved"
            row.note_text = f"Auto-resolved to team #{team.id}"
            self.db.add(row)
            self.db.flush()
            return "resolved"

        suggestions = self.team_identity.suggest_teams(team_name, str(fifa_code or ""), str(source_code or ""), limit=2)
        if suggestions:
            return "open"

        row.resolution_status = "ignored"
        row.note_text = "Ranking row is outside the current tracked match universe"
        self.db.add(row)
        self.db.flush()
        return "ignored"

    def _load_match_pool(self, rows: list[UnmatchedSyncRecord]) -> list[Match]:
        event_times = [
            event_time
            for event_time in (
                self._parse_sporttery_kickoff(row.payload_json or {}) or row.event_time
                for row in rows
            )
            if event_time is not None
        ]
        if event_times:
            start_at = min(self._aware(item) for item in event_times) - timedelta(days=2)
            end_at = max(self._aware(item) for item in event_times) + timedelta(days=2)
        else:
            now = datetime.now(timezone.utc)
            start_at = now - timedelta(days=7)
            end_at = now + timedelta(days=self.settings.sync_matches_lookahead_days + 7)

        stmt = (
            select(Match)
            .options(
                selectinload(Match.home_team),
                selectinload(Match.away_team),
                selectinload(Match.edition).selectinload(CompetitionEdition.competition),
            )
            .where(Match.kickoff_at >= start_at, Match.kickoff_at <= end_at)
            .order_by(Match.kickoff_at.asc())
        )
        return self.db.scalars(stmt).all()

    def _match_sporttery_row(
        self,
        matches: list[Match],
        row: dict,
        scope_decision: CompetitionScopeDecision,
        *,
        fallback_event_time: datetime | None = None,
    ):
        kickoff_at = self._parse_sporttery_kickoff(row) or fallback_event_time
        home_keys = self._sporttery_team_keys(row, side="home")
        away_keys = self._sporttery_team_keys(row, side="away")
        return self.resolver.resolve(
            matches=matches,
            kickoff_at=kickoff_at,
            home_keys=home_keys,
            away_keys=away_keys,
            scope_decision=scope_decision,
            max_delta_hours=18,
        )

    def _sporttery_team_keys(self, row: dict, *, side: str) -> set[str]:
        prefix = "home" if side == "home" else "away"
        values = [
            row.get(f"{prefix}TeamAllName"),
            row.get(f"{prefix}TeamAbbName"),
            row.get(f"{prefix}TeamAbbEnName"),
            row.get(f"{prefix}TeamCode"),
        ]
        return {normalize_team_name(str(value)) for value in values if value}

    def _parse_sporttery_kickoff(self, row: dict) -> datetime | None:
        match_date = row.get("matchDate")
        match_time = row.get("matchTime")
        if not match_date or not match_time:
            return None
        try:
            local_dt = datetime.fromisoformat(f"{match_date}T{match_time}").replace(tzinfo=CHINA_TZ)
        except ValueError:
            return None
        return local_dt.astimezone(timezone.utc)

    def _aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

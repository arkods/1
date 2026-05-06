from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.clients.api_football import ApiFootballClient
from app.core.config import Settings
from app.db.models import CompetitionEdition, InjuryNote, Match, Player, PlayerMatchEventStat, PlayerStatusSnapshot, SquadSnapshot
from app.services.competition_scope_service import CompetitionScopeService
from app.services.match_resolution_service import MatchResolution, MatchResolutionService
from app.services.sync_issue_service import SyncIssueService
from app.services.team_identity_service import TeamIdentityService
from app.services.utils import clean_text, normalize_team_name, parse_iso_datetime


@dataclass
class TeamContextSyncSummary:
    fixtures_processed: int = 0
    fixtures_filtered: int = 0
    fixtures_matched: int = 0
    lineups_written: int = 0
    injuries_written: int = 0
    player_status_snapshots_written: int = 0
    player_event_stats_written: int = 0
    skipped_records: int = 0
    unmatched_fixtures: int = 0


class TeamContextSyncService:
    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.team_identity = TeamIdentityService(db)
        self.scope = CompetitionScopeService(settings)
        self.resolver = MatchResolutionService(team_identity=self.team_identity, scope_service=self.scope)
        self.sync_issues = SyncIssueService(db)

    def sync_upcoming_context(self) -> TeamContextSyncSummary:
        if not self.settings.api_football_api_key:
            raise ValueError("API_FOOTBALL_API_KEY is not configured")
        summary = TeamContextSyncSummary()
        today = date.today()
        end_date = today + timedelta(days=self.settings.api_football_context_lookahead_days)
        match_pool = self.db.scalars(
            select(Match)
            .options(
                selectinload(Match.home_team),
                selectinload(Match.away_team),
                selectinload(Match.edition).selectinload(CompetitionEdition.competition),
            )
            .where(
                Match.kickoff_at >= datetime.now(timezone.utc) - timedelta(hours=6),
                Match.kickoff_at <= datetime.now(timezone.utc) + timedelta(days=self.settings.api_football_context_lookahead_days),
            )
            .order_by(Match.kickoff_at.asc())
        ).all()
        with ApiFootballClient(
            api_key=self.settings.api_football_api_key or "",
            base_url=self.settings.api_football_api_base_url,
            timeout_seconds=self.settings.request_timeout_seconds,
        ) as client:
            fixtures = client.list_fixtures(
                date_from=today - timedelta(days=1),
                date_to=end_date,
                timezone=self.settings.api_football_timezone,
            )
            for fixture in fixtures:
                summary.fixtures_processed += 1
                scope_decision = self.scope.classify_api_football_fixture(fixture)
                fixture_id = int(((fixture.get("fixture") or {}).get("id")) or 0)
                external_key = str(fixture_id or f"{fixture.get('teams')}")
                if not scope_decision.is_in_scope:
                    summary.fixtures_filtered += 1
                    self.sync_issues.record_unmatched(
                        source_name="api-football",
                        entity_type="team_context_fixture",
                        external_key=external_key,
                        payload=fixture,
                        event_time=parse_iso_datetime(((fixture.get("fixture") or {}).get("date"))),
                        normalized_home_key=normalize_team_name((((fixture.get("teams") or {}).get("home") or {}).get("name") or "")),
                        normalized_away_key=normalize_team_name((((fixture.get("teams") or {}).get("away") or {}).get("name") or "")),
                        note_text=scope_decision.reason,
                        resolution_status="ignored",
                    )
                    continue

                resolution = self._match_local_fixture(match_pool, fixture, scope_decision)
                if resolution is None:
                    summary.unmatched_fixtures += 1
                    self.sync_issues.record_unmatched(
                        source_name="api-football",
                        entity_type="team_context_fixture",
                        external_key=external_key,
                        payload=fixture,
                        event_time=parse_iso_datetime(((fixture.get("fixture") or {}).get("date"))),
                        normalized_home_key=normalize_team_name((((fixture.get("teams") or {}).get("home") or {}).get("name") or "")),
                        normalized_away_key=normalize_team_name((((fixture.get("teams") or {}).get("away") or {}).get("name") or "")),
                    )
                    continue
                summary.fixtures_matched += 1
                match = resolution.match
                self.sync_issues.resolve_for_source_key(
                    source_name="api-football",
                    entity_type="team_context_fixture",
                    external_key=external_key,
                )
                lineups = client.get_fixture_lineups(fixture_id)
                injuries = client.get_fixture_injuries(fixture_id)
                player_stats = client.get_fixture_player_statistics(fixture_id)
                summary.lineups_written += self._persist_lineups(match, fixture, lineups)
                summary.injuries_written += self._persist_injuries(match, injuries)
                summary.player_status_snapshots_written += self._persist_player_status_snapshots(
                    match,
                    source_name="api-football",
                    items=injuries,
                )
                summary.player_event_stats_written += self._persist_fixture_player_statistics(
                    match,
                    source_name="api-football",
                    items=player_stats,
                )
        self.db.commit()
        return summary

    def _match_local_fixture(
        self,
        matches: list[Match],
        fixture: dict[str, Any],
        scope_decision,
    ) -> MatchResolution | None:
        kickoff_at = parse_iso_datetime(((fixture.get("fixture") or {}).get("date")))
        home_payload = ((fixture.get("teams") or {}).get("home") or {})
        away_payload = ((fixture.get("teams") or {}).get("away") or {})
        row_home_keys = {normalize_team_name(home_payload.get("name") or "")}
        row_away_keys = {normalize_team_name(away_payload.get("name") or "")}
        return self.resolver.resolve(
            matches=matches,
            kickoff_at=kickoff_at,
            home_keys=row_home_keys,
            away_keys=row_away_keys,
            scope_decision=scope_decision,
            max_delta_hours=24,
        )

    def _persist_lineups(self, match: Match, fixture: dict[str, Any], lineups: list[dict[str, Any]]) -> int:
        written = 0
        fixture_teams = fixture.get("teams") or {}
        home_team = fixture_teams.get("home") or {}
        away_team = fixture_teams.get("away") or {}
        self.team_identity.resolve_team(source_name="api-football", external_id=str(home_team.get("id") or ""), display_name=home_team.get("name"))
        self.team_identity.resolve_team(source_name="api-football", external_id=str(away_team.get("id") or ""), display_name=away_team.get("name"))
        for lineup in lineups:
            team_payload = lineup.get("team") or {}
            team_name = clean_text(team_payload.get("name"))
            team_id = self._match_team_id(match, team_name)
            if team_id is None:
                continue
            start_xi = [item.get("player") or {} for item in lineup.get("startXI") or []]
            bench = [item.get("player") or {} for item in lineup.get("substitutes") or []]
            formation = clean_text(lineup.get("formation")) or None
            latest = self.db.scalars(
                select(SquadSnapshot)
                .where(SquadSnapshot.match_id == match.id, SquadSnapshot.team_id == team_id, SquadSnapshot.source == "api-football")
                .order_by(SquadSnapshot.captured_at.desc())
            ).first()
            if latest is not None and latest.formation == formation and latest.expected_lineup_json == start_xi and latest.bench_json == bench:
                continue
            snapshot = SquadSnapshot(
                match_id=match.id,
                team_id=team_id,
                captured_at=datetime.now(timezone.utc),
                source="api-football",
                expected_lineup_json=start_xi,
                bench_json=bench,
                formation=formation,
                confidence_score=0.82 if start_xi else 0.50,
            )
            self.db.add(snapshot)
            written += 1
        return written

    def _persist_injuries(self, match: Match, injuries: list[dict[str, Any]]) -> int:
        written = 0
        for item in injuries:
            team_payload = item.get("team") or {}
            player_payload = item.get("player") or {}
            team_id = self._match_team_id(match, clean_text(team_payload.get("name")))
            if team_id is None:
                continue
            player_name = clean_text(player_payload.get("name"))
            if not player_name:
                continue
            status = clean_text(item.get("type")) or clean_text(item.get("reason")) or "injured"
            note_text = " / ".join(filter(None, [clean_text(item.get("type")), clean_text(item.get("reason"))])) or None
            latest = self.db.scalars(
                select(InjuryNote)
                .where(InjuryNote.team_id == team_id, InjuryNote.player_name == player_name, InjuryNote.source == "api-football")
                .order_by(InjuryNote.updated_at.desc())
            ).first()
            if latest is not None and latest.status == status and latest.note_text == note_text:
                continue
            note = InjuryNote(
                team_id=team_id,
                player_name=player_name,
                status=status,
                severity=clean_text(item.get("reason")) or None,
                source="api-football",
                note_text=note_text,
                updated_at=datetime.now(timezone.utc),
            )
            self.db.add(note)
            written += 1
        return written

    def _persist_player_status_snapshots(self, match: Match, *, source_name: str, items: list[dict[str, Any]]) -> int:
        written = 0
        captured_at = datetime.now(timezone.utc)
        for item in items:
            team_payload = item.get("team") or {}
            player_payload = item.get("player") or {}
            team_id = self._match_team_id(match, clean_text(team_payload.get("name")))
            player_name = clean_text(player_payload.get("name"))
            if team_id is None or not player_name:
                continue
            player_external_id = str(player_payload.get("id") or "") or None
            player = self._upsert_player(
                source_name=source_name,
                external_id=player_external_id,
                name=player_name,
                team_id=team_id,
                metadata=player_payload,
            )
            status = clean_text(item.get("type")) or clean_text(item.get("reason")) or "injured"
            existing = self.db.scalars(
                select(PlayerStatusSnapshot)
                .where(
                    PlayerStatusSnapshot.source_name == source_name,
                    PlayerStatusSnapshot.player_external_id == player_external_id,
                    PlayerStatusSnapshot.match_id == match.id,
                    PlayerStatusSnapshot.status == status,
                )
                .order_by(PlayerStatusSnapshot.captured_at.desc())
            ).first()
            if existing is not None:
                continue
            self.db.add(
                PlayerStatusSnapshot(
                    player_id=player.id if player else None,
                    team_id=team_id,
                    match_id=match.id,
                    source_name=source_name,
                    player_external_id=player_external_id,
                    player_name=player_name,
                    status=status,
                    reason=clean_text(item.get("reason")) or None,
                    is_available=False,
                    captured_at=captured_at,
                    payload_json=item,
                )
            )
            written += 1
        return written

    def _persist_fixture_player_statistics(self, match: Match, *, source_name: str, items: list[dict[str, Any]]) -> int:
        written = 0
        captured_at = datetime.now(timezone.utc)
        for team_block in items:
            team_payload = team_block.get("team") or {}
            team_id = self._match_team_id(match, clean_text(team_payload.get("name")))
            if team_id is None:
                continue
            for player_block in team_block.get("players") or []:
                player_payload = player_block.get("player") or {}
                stats_rows = player_block.get("statistics") or []
                player_name = clean_text(player_payload.get("name"))
                if not player_name:
                    continue
                player_external_id = str(player_payload.get("id") or "") or None
                player = self._upsert_player(
                    source_name=source_name,
                    external_id=player_external_id,
                    name=player_name,
                    team_id=team_id,
                    metadata=player_payload,
                )
                for stat_payload in stats_rows:
                    for metric_name, metric_value, metric_json in self._flatten_player_statistics(stat_payload):
                        existing = self.db.scalars(
                            select(PlayerMatchEventStat).where(
                                PlayerMatchEventStat.source_name == source_name,
                                PlayerMatchEventStat.match_id == match.id,
                                PlayerMatchEventStat.player_external_id == player_external_id,
                                PlayerMatchEventStat.metric_name == metric_name,
                            )
                        ).first()
                        numeric_value = self._numeric_metric(metric_value)
                        if existing is not None:
                            existing.metric_value = numeric_value
                            existing.metric_json = metric_json
                            existing.captured_at = captured_at
                            self.db.add(existing)
                            continue
                        self.db.add(
                            PlayerMatchEventStat(
                                player_id=player.id if player else None,
                                team_id=team_id,
                                match_id=match.id,
                                source_name=source_name,
                                player_external_id=player_external_id,
                                player_name=player_name,
                                metric_name=metric_name,
                                metric_value=numeric_value,
                                metric_json=metric_json,
                                captured_at=captured_at,
                            )
                        )
                        written += 1
        return written

    def _upsert_player(
        self,
        *,
        source_name: str,
        external_id: str | None,
        name: str,
        team_id: int | None,
        metadata: dict[str, Any],
    ) -> Player:
        player = None
        if external_id:
            player = self.db.scalars(
                select(Player).where(Player.external_source == source_name, Player.external_id == external_id)
            ).first()
        if player is None:
            player = self.db.scalars(
                select(Player).where(Player.external_source == source_name, Player.name == name, Player.team_id == team_id)
            ).first()
        if player is None:
            player = Player(
                team_id=team_id,
                external_source=source_name,
                external_id=external_id,
                name=name,
                position=clean_text(metadata.get("pos") or metadata.get("position")) or None,
                metadata_json=metadata,
            )
        else:
            player.team_id = team_id or player.team_id
            player.external_id = external_id or player.external_id
            player.position = clean_text(metadata.get("pos") or metadata.get("position")) or player.position
            player.metadata_json = {**(player.metadata_json or {}), **metadata}
        self.db.add(player)
        self.db.flush()
        return player

    def _flatten_player_statistics(self, payload: dict[str, Any]) -> list[tuple[str, Any, dict[str, Any]]]:
        items: list[tuple[str, Any, dict[str, Any]]] = []
        for group_name, group_value in payload.items():
            if isinstance(group_value, dict):
                for key, value in group_value.items():
                    items.append((f"{group_name}.{key}", value, {"group": group_name, "key": key, "value": value}))
            else:
                items.append((group_name, group_value, {"key": group_name, "value": group_value}))
        return items

    def _numeric_metric(self, value: Any):
        if isinstance(value, bool) or value is None:
            return None
        if isinstance(value, (int, float)):
            return value
        text = str(value).strip().replace("%", "")
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None

    def _match_team_id(self, match: Match, team_name: str | None) -> int | None:
        key = normalize_team_name(team_name or "")
        if key and key in self.team_identity.team_keys(match.home_team):
            return match.home_team_id
        if key and key in self.team_identity.team_keys(match.away_team):
            return match.away_team_id
        return None

    def _aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

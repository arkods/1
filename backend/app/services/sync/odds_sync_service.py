from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.clients.odds_api import OddsApiClient
from app.clients.sporttery_public import SportteryPublicClient
from app.core.config import Settings
from app.db.models import CompetitionEdition, Match, OddsSnapshot
from app.services.competition_scope_service import CompetitionScopeService
from app.services.match_resolution_service import MatchResolution, MatchResolutionService
from app.services.sync_issue_service import SyncIssueService
from app.services.sporttery_market_utils import CHINA_TZ, SportteryMarketEntry, sporttery_market_entries, sporttery_line_slug
from app.services.team_identity_service import TeamIdentityService
from app.services.utils import normalize_team_name, outcome_name_to_slug, parse_iso_datetime


@dataclass
class OddsSyncSummary:
    events_processed: int = 0
    events_filtered: int = 0
    snapshots_created: int = 0
    snapshots_skipped: int = 0
    unmatched_events: int = 0


class OddsSyncService:
    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.team_identity = TeamIdentityService(db)
        self.scope = CompetitionScopeService(settings)
        self.resolver = MatchResolutionService(team_identity=self.team_identity, scope_service=self.scope)
        self.sync_issues = SyncIssueService(db)

    def sync_world_cup_odds(self, commence_time_from: datetime, commence_time_to: datetime) -> OddsSyncSummary:
        if self.settings.odds_api_key:
            return self._sync_from_odds_api(commence_time_from, commence_time_to)
        return self._sync_from_sporttery_public(commence_time_from, commence_time_to)

    def _sync_from_odds_api(self, commence_time_from: datetime, commence_time_to: datetime) -> OddsSyncSummary:
        summary = OddsSyncSummary()
        with OddsApiClient(
            api_key=self.settings.odds_api_key or "",
            base_url=self.settings.odds_api_base_url,
            timeout_seconds=self.settings.request_timeout_seconds,
        ) as client:
            merged_events: dict[str, dict[str, Any]] = {}
            for sport_key in self._odds_api_sport_keys():
                events = client.list_odds(
                    sport_key=sport_key,
                    regions=self.settings.odds_api_regions,
                    markets=self.settings.odds_api_markets,
                    commence_time_from=commence_time_from,
                    commence_time_to=commence_time_to,
                    bookmakers=self.settings.odds_api_bookmakers,
                )
                for event in events:
                    event_key = str(event.get("id") or f"{event.get('home_team')}:{event.get('away_team')}:{event.get('commence_time')}")
                    if event_key not in merged_events:
                        merged_events[event_key] = {**event, "sport_key": sport_key}
                        continue
                    existing = merged_events[event_key]
                    existing_bookmakers = existing.get("bookmakers") or []
                    new_bookmakers = event.get("bookmakers") or []
                    existing["bookmakers"] = existing_bookmakers + new_bookmakers

        match_pool = self._load_match_pool(commence_time_from, commence_time_to)

        for event in merged_events.values():
            summary.events_processed += 1
            scope_decision = self.scope.classify_odds_event(event)
            external_key = str(event.get("id") or f"{event.get('home_team')}:{event.get('away_team')}:{event.get('commence_time')}")
            if not scope_decision.is_in_scope:
                summary.events_filtered += 1
                self.sync_issues.record_unmatched(
                    source_name="odds-api",
                    entity_type="odds_event",
                    external_key=external_key,
                    payload=event,
                    event_time=parse_iso_datetime(event.get("commence_time")),
                    normalized_home_key=normalize_team_name(event.get("home_team") or ""),
                    normalized_away_key=normalize_team_name(event.get("away_team") or ""),
                    note_text=scope_decision.reason,
                    resolution_status="ignored",
                )
                continue

            matched = self._match_local_event(match_pool, event, scope_decision)
            if matched is None:
                summary.unmatched_events += 1
                self.sync_issues.record_unmatched(
                    source_name="odds-api",
                    entity_type="odds_event",
                    external_key=external_key,
                    payload=event,
                    event_time=parse_iso_datetime(event.get("commence_time")),
                    normalized_home_key=normalize_team_name(event.get("home_team") or ""),
                    normalized_away_key=normalize_team_name(event.get("away_team") or ""),
                )
                continue
            self.sync_issues.resolve_for_source_key(
                source_name="odds-api",
                entity_type="odds_event",
                external_key=external_key,
            )
            summary_created, summary_skipped = self._persist_event_odds(matched, event)
            summary.snapshots_created += summary_created
            summary.snapshots_skipped += summary_skipped

        self.db.commit()
        return summary

    def _sync_from_sporttery_public(self, commence_time_from: datetime, commence_time_to: datetime) -> OddsSyncSummary:
        summary = OddsSyncSummary()
        with SportteryPublicClient(
            base_url=self.settings.sporttery_api_base_url,
            client_code=self.settings.sporttery_client_code,
            timeout_seconds=self.settings.request_timeout_seconds,
        ) as client:
            rows = client.get_match_calculator()

        match_pool = self._load_match_pool(commence_time_from, commence_time_to)
        for row in rows:
            summary.events_processed += 1
            scope_decision = self.scope.classify_sporttery_row(row)
            external_key = str(row.get("matchNumStr") or f"{row.get('matchDate')}:{row.get('homeTeamAllName')}:{row.get('awayTeamAllName')}")
            if not scope_decision.is_in_scope:
                summary.events_filtered += 1
                self.sync_issues.record_unmatched(
                    source_name="sporttery-public",
                    entity_type="odds_event",
                    external_key=external_key,
                    payload=row,
                    event_time=self._parse_sporttery_kickoff(row),
                    normalized_home_key=normalize_team_name(str(row.get("homeTeamAllName") or row.get("homeTeamAbbEnName") or "")),
                    normalized_away_key=normalize_team_name(str(row.get("awayTeamAllName") or row.get("awayTeamAbbEnName") or "")),
                    note_text=scope_decision.reason,
                    resolution_status="ignored",
                )
                continue

            matched = self._match_local_sporttery_row(match_pool, row, scope_decision)
            if matched is None:
                summary.unmatched_events += 1
                self.sync_issues.record_unmatched(
                    source_name="sporttery-public",
                    entity_type="odds_event",
                    external_key=external_key,
                    payload=row,
                    event_time=self._parse_sporttery_kickoff(row),
                    normalized_home_key=normalize_team_name(str(row.get("homeTeamAllName") or row.get("homeTeamAbbEnName") or "")),
                    normalized_away_key=normalize_team_name(str(row.get("awayTeamAllName") or row.get("awayTeamAbbEnName") or "")),
                )
                continue
            self.sync_issues.resolve_for_source_key(
                source_name="sporttery-public",
                entity_type="odds_event",
                external_key=external_key,
            )
            created, skipped = self._persist_sporttery_odds(matched, row)
            summary.snapshots_created += created
            summary.snapshots_skipped += skipped

        self.db.commit()
        return summary

    def _load_match_pool(self, start_at: datetime, end_at: datetime) -> list[Match]:
        window_start = start_at - timedelta(hours=24)
        window_end = end_at + timedelta(hours=24)
        stmt = (
            select(Match)
            .options(
                selectinload(Match.home_team),
                selectinload(Match.away_team),
                selectinload(Match.edition).selectinload(CompetitionEdition.competition),
            )
            .where(Match.kickoff_at >= window_start, Match.kickoff_at <= window_end)
            .order_by(Match.kickoff_at.asc())
        )
        return self.db.scalars(stmt).all()

    def _match_local_event(
        self,
        matches: list[Match],
        event: dict[str, Any],
        scope_decision,
    ) -> MatchResolution | None:
        row_home_keys = {normalize_team_name(event["home_team"])}
        row_away_keys = {normalize_team_name(event["away_team"])}
        commence_time = parse_iso_datetime(event.get("commence_time"))
        return self.resolver.resolve(
            matches=matches,
            kickoff_at=commence_time,
            home_keys=row_home_keys,
            away_keys=row_away_keys,
            scope_decision=scope_decision,
            max_delta_hours=24,
        )

    def _match_local_sporttery_row(
        self,
        matches: list[Match],
        row: dict[str, Any],
        scope_decision,
    ) -> MatchResolution | None:
        kickoff_at = self._parse_sporttery_kickoff(row)
        row_home_keys = self._sporttery_team_keys(row, side="home")
        row_away_keys = self._sporttery_team_keys(row, side="away")
        return self.resolver.resolve(
            matches=matches,
            kickoff_at=kickoff_at,
            home_keys=row_home_keys,
            away_keys=row_away_keys,
            scope_decision=scope_decision,
            max_delta_hours=18,
        )

    def _persist_event_odds(self, resolution: MatchResolution, event: dict[str, Any]) -> tuple[int, int]:
        created = 0
        skipped = 0
        match = resolution.match
        bookmakers = event.get("bookmakers") or []
        for bookmaker in bookmakers:
            provider = bookmaker.get("key") or bookmaker.get("title") or "unknown"
            for market in bookmaker.get("markets") or []:
                market_key = market.get("key") or "unknown"
                for outcome in market.get("outcomes") or []:
                    selection, line_value = self._map_selection(match, market_key, outcome)
                    captured_at = parse_iso_datetime(bookmaker.get("last_update")) or datetime.now(timezone.utc)
                    existing = self.db.scalars(
                        select(OddsSnapshot).where(
                            OddsSnapshot.match_id == match.id,
                            OddsSnapshot.provider == provider,
                            OddsSnapshot.market_type == market_key,
                            OddsSnapshot.selection == selection,
                            OddsSnapshot.captured_at == captured_at,
                        )
                    ).first()
                    if existing is not None:
                        skipped += 1
                        continue

                    snapshot = OddsSnapshot(
                        match_id=match.id,
                        captured_at=captured_at,
                        provider=provider,
                        market_type=market_key,
                        selection=selection,
                        line_value=line_value,
                        odds_decimal=Decimal(str(outcome["price"])),
                        payload_json={
                            "event_id": event.get("id"),
                            "bookmaker_title": bookmaker.get("title"),
                            "sport_key": event.get("sport_key"),
                        },
                    )
                    self.db.add(snapshot)
                    created += 1
        return created, skipped

    def _persist_sporttery_odds(self, resolution: MatchResolution, row: dict[str, Any]) -> tuple[int, int]:
        created = 0
        skipped = 0
        match = resolution.match
        for raw_entry in sporttery_market_entries(row):
            entry = self._translate_sporttery_entry(raw_entry, swapped=resolution.is_swapped)
            captured_at = entry.updated_at or datetime.now(timezone.utc)
            market_type = "h2h" if entry.play_type == "win_draw_loss" else entry.play_type
            existing = self.db.scalars(
                select(OddsSnapshot).where(
                    OddsSnapshot.match_id == match.id,
                    OddsSnapshot.provider == "sporttery",
                    OddsSnapshot.market_type == market_type,
                    OddsSnapshot.selection == entry.selection,
                    OddsSnapshot.captured_at == captured_at,
                )
            ).first()
            if existing is not None:
                skipped += 1
                continue
            self.db.add(
                OddsSnapshot(
                    match_id=match.id,
                    captured_at=captured_at,
                    provider="sporttery",
                    market_type=market_type,
                    selection=entry.selection,
                    line_value=entry.line_value,
                    odds_decimal=entry.price,
                    payload_json={
                        "match_num": row.get("matchNumStr"),
                        "league": row.get("leagueAllName"),
                        "source": "sporttery_public",
                        "pool_code": entry.pool_code,
                    },
                )
            )
            created += 1
        return created, skipped

    def _translate_sporttery_entry(self, entry: SportteryMarketEntry, *, swapped: bool) -> SportteryMarketEntry:
        if not swapped:
            return entry

        selection = entry.selection
        if entry.play_type in {"win_draw_loss", "handicap_1x2"}:
            if selection.startswith("home_win"):
                selection = selection.replace("home_win", "away_win", 1)
            elif selection.startswith("away_win"):
                selection = selection.replace("away_win", "home_win", 1)
        elif entry.play_type == "scoreline":
            if selection == "home_other":
                selection = "away_other"
            elif selection == "away_other":
                selection = "home_other"
            elif ":" in selection:
                left, right = selection.split(":", 1)
                selection = f"{right}:{left}"
        elif entry.play_type == "half_full_time":
            mapping = {"home": "away", "away": "home", "draw": "draw"}
            first_half, second_half = selection.split("_", 1)
            selection = f"{mapping.get(first_half, first_half)}_{mapping.get(second_half, second_half)}"

        return SportteryMarketEntry(
            play_type=entry.play_type,
            selection=selection,
            price=entry.price,
            line_value=entry.line_value,
            updated_at=entry.updated_at,
            pool_code=entry.pool_code,
            payload=entry.payload,
        )

    def _map_selection(self, match: Match, market_key: str, outcome: dict[str, Any]) -> tuple[str, Decimal | None]:
        name = outcome.get("name") or "unknown"
        point = outcome.get("point")
        normalized = normalize_team_name(name)
        if market_key == "h2h":
            if normalized == normalize_team_name(match.home_team.name):
                return "home_win", None
            if normalized == normalize_team_name(match.away_team.name):
                return "away_win", None
            if normalized == "draw":
                return "draw", None
        if market_key == "totals":
            point_slug = str(point).replace(".", "_") if point is not None else "na"
            return f"{outcome_name_to_slug(name)}_{point_slug}", Decimal(str(point)) if point is not None else None
        if market_key == "spreads":
            if normalized == normalize_team_name(match.home_team.name):
                return f"home_spread_{str(point).replace('.', '_')}", Decimal(str(point))
            if normalized == normalize_team_name(match.away_team.name):
                return f"away_spread_{str(point).replace('.', '_')}", Decimal(str(point))
        return outcome_name_to_slug(name), Decimal(str(point)) if point is not None else None

    def _team_keys(self, team) -> set[str]:
        return self.team_identity.team_keys(team)

    def _sporttery_team_keys(self, row: dict[str, Any], side: str) -> set[str]:
        prefix = "home" if side == "home" else "away"
        values = [
            row.get(f"{prefix}TeamAllName"),
            row.get(f"{prefix}TeamAbbName"),
            row.get(f"{prefix}TeamAbbEnName"),
            row.get(f"{prefix}TeamCode"),
        ]
        return {normalize_team_name(str(value)) for value in values if value}

    def _parse_sporttery_kickoff(self, row: dict[str, Any]) -> datetime | None:
        match_date = row.get("matchDate")
        match_time = row.get("matchTime")
        if not match_date or not match_time:
            return None
        try:
            local_dt = datetime.fromisoformat(f"{match_date}T{match_time}").replace(tzinfo=CHINA_TZ)
        except ValueError:
            return None
        return local_dt.astimezone(timezone.utc)

    def _parse_sporttery_updated_at(self, payload: dict[str, Any]) -> datetime | None:
        update_date = payload.get("updateDate")
        update_time = payload.get("updateTime")
        if not update_date or not update_time:
            return None
        try:
            local_dt = datetime.fromisoformat(f"{update_date}T{update_time}").replace(tzinfo=CHINA_TZ)
        except ValueError:
            return None
        return local_dt.astimezone(timezone.utc)

    def _aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _odds_api_sport_keys(self) -> list[str]:
        raw = self.settings.odds_api_sport_keys or self.settings.odds_api_sport_key
        return [item.strip() for item in raw.split(",") if item.strip()]

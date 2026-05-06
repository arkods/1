from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.clients.sporttery_public import SportteryPublicClient
from app.core.config import get_settings
from app.db.models import CompetitionEdition, Match, OddsSnapshot, PayoutSnapshot
from app.services.competition_scope_service import CompetitionScopeService
from app.services.match_resolution_service import MatchResolution, MatchResolutionService
from app.services.sync_issue_service import SyncIssueService
from app.services.sporttery_market_utils import CHINA_TZ, SportteryMarketEntry, sporttery_market_entries
from app.services.team_identity_service import TeamIdentityService
from app.services.utils import normalize_team_name


@dataclass
class PayoutSyncSummary:
    rows_processed: int = 0
    rows_written: int = 0
    rows_skipped: int = 0
    rows_synthesized: int = 0
    rows_filtered: int = 0
    unmatched_rows: int = 0


class PayoutSyncService:
    def __init__(
        self,
        db: Session,
        source_file: str | None,
        provider_name: str = "synthetic",
        fallback_to_odds: bool = True,
    ) -> None:
        self.db = db
        self.source_file = source_file
        self.provider_name = provider_name
        self.fallback_to_odds = fallback_to_odds
        self.settings = get_settings()
        self.team_identity = TeamIdentityService(db)
        self.scope = CompetitionScopeService(self.settings)
        self.resolver = MatchResolutionService(team_identity=self.team_identity, scope_service=self.scope)
        self.sync_issues = SyncIssueService(db)

    def sync(self) -> PayoutSyncSummary:
        if self.source_file:
            return self._sync_from_file(Path(self.source_file))

        sporttery_summary = self._sync_from_sporttery_public()
        if sporttery_summary.rows_written > 0 or not self.fallback_to_odds:
            return sporttery_summary

        fallback_summary = self._sync_from_odds()
        sporttery_summary.rows_written += fallback_summary.rows_written
        sporttery_summary.rows_skipped += fallback_summary.rows_skipped
        sporttery_summary.rows_synthesized += fallback_summary.rows_synthesized
        return sporttery_summary

    def _sync_from_file(self, path: Path) -> PayoutSyncSummary:
        if not path.exists():
            raise ValueError(f"Payout source file not found: {path}")
        if path.suffix.lower() == ".json":
            rows = json.loads(path.read_text(encoding="utf-8"))
        elif path.suffix.lower() == ".csv":
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
        else:
            raise ValueError("Payout source file must be .json or .csv")

        summary = PayoutSyncSummary()
        for row in rows:
            summary.rows_processed += 1
            match = self._resolve_match(row)
            if match is None:
                summary.rows_skipped += 1
                continue
            if not row.get("play_type") or not row.get("selection") or not row.get("payout_value"):
                summary.rows_skipped += 1
                continue
            snapshot = PayoutSnapshot(
                match_id=match.id,
                captured_at=self._parse_datetime(row.get("captured_at")) or datetime.now(timezone.utc),
                operator_name=row.get("operator_name") or self.provider_name,
                play_type=row["play_type"],
                selection=row["selection"],
                payout_value=Decimal(str(row["payout_value"])),
                is_floating=str(row.get("is_floating", "false")).lower() == "true",
                sale_cutoff_at=self._parse_datetime(row.get("sale_cutoff_at")),
                payload_json=row,
            )
            self.db.add(snapshot)
            summary.rows_written += 1

        self.db.commit()
        return summary

    def _sync_from_sporttery_public(self) -> PayoutSyncSummary:
        summary = PayoutSyncSummary()
        match_pool = self.db.scalars(
            select(Match)
            .options(
                selectinload(Match.home_team),
                selectinload(Match.away_team),
                selectinload(Match.edition).selectinload(CompetitionEdition.competition),
            )
            .order_by(Match.kickoff_at.asc())
        ).all()
        with SportteryPublicClient(
            base_url=self.settings.sporttery_api_base_url,
            client_code=self.settings.sporttery_client_code,
            timeout_seconds=self.settings.request_timeout_seconds,
        ) as client:
            rows = client.get_match_calculator()

        for row in rows:
            summary.rows_processed += 1
            scope_decision = self.scope.classify_sporttery_row(row)
            external_key = str(row.get("matchNumStr") or f"{row.get('matchDate')}:{row.get('homeTeamAllName')}:{row.get('awayTeamAllName')}")
            if not scope_decision.is_in_scope:
                summary.rows_filtered += 1
                self.sync_issues.record_unmatched(
                    source_name="sporttery-public",
                    entity_type="payout_event",
                    external_key=external_key,
                    payload=row,
                    event_time=self._parse_sporttery_kickoff(row),
                    normalized_home_key=normalize_team_name(str(row.get("homeTeamAllName") or row.get("homeTeamAbbEnName") or "")),
                    normalized_away_key=normalize_team_name(str(row.get("awayTeamAllName") or row.get("awayTeamAbbEnName") or "")),
                    note_text=scope_decision.reason,
                    resolution_status="ignored",
                )
                continue

            resolution = self._resolve_sporttery_match(match_pool, row, scope_decision)
            if resolution is None:
                summary.rows_skipped += 1
                summary.unmatched_rows += 1
                self.sync_issues.record_unmatched(
                    source_name="sporttery-public",
                    entity_type="payout_event",
                    external_key=external_key,
                    payload=row,
                    event_time=self._parse_sporttery_kickoff(row),
                    normalized_home_key=normalize_team_name(str(row.get("homeTeamAllName") or row.get("homeTeamAbbEnName") or "")),
                    normalized_away_key=normalize_team_name(str(row.get("awayTeamAllName") or row.get("awayTeamAbbEnName") or "")),
                )
                continue
            self.sync_issues.resolve_for_source_key(
                source_name="sporttery-public",
                entity_type="payout_event",
                external_key=external_key,
            )
            match = resolution.match
            for raw_entry in sporttery_market_entries(row):
                entry = self._translate_sporttery_entry(raw_entry, swapped=resolution.is_swapped)
                captured_at = entry.updated_at or datetime.now(timezone.utc)
                existing = self.db.scalars(
                    select(PayoutSnapshot).where(
                        PayoutSnapshot.match_id == match.id,
                        PayoutSnapshot.operator_name == "sporttery",
                        PayoutSnapshot.play_type == entry.play_type,
                        PayoutSnapshot.selection == entry.selection,
                        PayoutSnapshot.captured_at == captured_at,
                    )
                ).first()
                if existing is not None:
                    summary.rows_skipped += 1
                    continue
                self.db.add(
                    PayoutSnapshot(
                        match_id=match.id,
                        captured_at=captured_at,
                        operator_name="sporttery",
                        play_type=entry.play_type,
                        selection=entry.selection,
                        payout_value=entry.price,
                        is_floating=False,
                        payload_json={
                            "match_num": row.get("matchNumStr"),
                            "league": row.get("leagueAllName"),
                            "source": "sporttery_public",
                            "pool_code": entry.pool_code,
                        },
                    )
                )
                summary.rows_written += 1

        self.db.commit()
        return summary

    def _sync_from_odds(self) -> PayoutSyncSummary:
        summary = PayoutSyncSummary()
        odds = self.db.scalars(select(OddsSnapshot).order_by(OddsSnapshot.captured_at.desc())).all()
        seen: set[tuple[int, str, str, datetime]] = set()
        for odd in odds:
            play_type = "win_draw_loss" if odd.market_type == "h2h" else "total_goals" if odd.market_type == "totals" else odd.market_type
            key = (odd.match_id, play_type, odd.selection, odd.captured_at)
            if key in seen:
                continue
            seen.add(key)
            existing = self.db.scalars(
                select(PayoutSnapshot).where(
                    PayoutSnapshot.match_id == odd.match_id,
                    PayoutSnapshot.play_type == play_type,
                    PayoutSnapshot.selection == odd.selection,
                    PayoutSnapshot.captured_at == odd.captured_at,
                )
            ).first()
            if existing is not None:
                summary.rows_skipped += 1
                continue
            payout_value = (odd.odds_decimal * Decimal("0.97")).quantize(Decimal("0.0001"))
            snapshot = PayoutSnapshot(
                match_id=odd.match_id,
                captured_at=odd.captured_at,
                operator_name=self.provider_name,
                play_type=play_type,
                selection=odd.selection,
                payout_value=payout_value,
                is_floating=False,
                payload_json={"source": "odds_fallback", "provider": odd.provider},
            )
            self.db.add(snapshot)
            summary.rows_written += 1
            summary.rows_synthesized += 1
        self.db.commit()
        return summary

    def _resolve_match(self, row: dict[str, Any]) -> Match | None:
        if row.get("match_id"):
            return self.db.get(Match, int(row["match_id"]))
        if row.get("match_external_id"):
            return self.db.scalars(
                select(Match).where(Match.external_id == str(row["match_external_id"]))
            ).first()
        return None

    def _resolve_sporttery_match(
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

    def _parse_datetime(self, value: str | None) -> datetime | None:
        if not value:
            return None
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    def _aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

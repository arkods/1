from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.services.sync.football_data_sync_service import FootballDataSyncService


@dataclass
class HistoryBootstrapSummary:
    windows_processed: int = 0
    leagues_processed: int = 0
    teams_created: int = 0
    teams_updated: int = 0
    matches_created: int = 0
    matches_updated: int = 0


class HistoryBootstrapService:
    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.match_sync = FootballDataSyncService(db, settings)

    def bootstrap(self, *, date_from: date | None = None, date_to: date | None = None) -> HistoryBootstrapSummary:
        end_date = date_to or date.today()
        start_date = date_from or (end_date - timedelta(days=self.settings.espn_history_lookback_days))
        window_days = max(self.settings.history_bootstrap_window_days, 30)
        league_slugs = [
            slug.strip()
            for slug in self.settings.espn_additional_league_slugs.split(",")
            if slug.strip()
        ]
        if self.settings.espn_world_cup_league_slug not in league_slugs:
            league_slugs.insert(0, self.settings.espn_world_cup_league_slug)

        summary = HistoryBootstrapSummary()
        cursor = start_date
        while cursor <= end_date:
            chunk_end = min(cursor + timedelta(days=window_days - 1), end_date)
            chunk_summary = self.match_sync.sync_espn_leagues(
                date_from=cursor,
                date_to=chunk_end,
                league_slugs=league_slugs,
                restrict_world_cup_window=False,
            )
            summary.windows_processed += 1
            summary.leagues_processed += len(league_slugs)
            summary.teams_created += chunk_summary.teams_created
            summary.teams_updated += chunk_summary.teams_updated
            summary.matches_created += chunk_summary.matches_created
            summary.matches_updated += chunk_summary.matches_updated
            cursor = chunk_end + timedelta(days=1)
        return summary

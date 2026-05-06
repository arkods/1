from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.open_meteo import OpenMeteoClient
from app.core.config import Settings
from app.db.models import Match, WeatherSnapshot
from app.services.sync_issue_service import SyncIssueService
from app.services.utils import clean_text, parse_iso_datetime


@dataclass
class WeatherSyncSummary:
    matches_considered: int = 0
    venues_geocoded: int = 0
    snapshots_written: int = 0
    snapshots_skipped: int = 0
    unmatched_venues: int = 0


class WeatherSyncService:
    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.sync_issues = SyncIssueService(db)

    def sync_upcoming_weather(self) -> WeatherSyncSummary:
        summary = WeatherSyncSummary()
        now = datetime.now(timezone.utc)
        end_at = now + timedelta(days=self.settings.weather_sync_lookahead_days)
        matches = self.db.scalars(
            select(Match)
            .where(Match.kickoff_at >= now - timedelta(hours=6), Match.kickoff_at <= end_at)
            .order_by(Match.kickoff_at.asc())
        ).all()
        geocode_cache: dict[str, dict[str, Any] | None] = {}
        forecast_cache: dict[tuple[float, float, date, date], dict[str, Any]] = {}

        with OpenMeteoClient(
            api_base_url=self.settings.open_meteo_api_base_url,
            geocoding_base_url=self.settings.open_meteo_geocoding_base_url,
            timeout_seconds=self.settings.request_timeout_seconds,
        ) as client:
            for match in matches:
                summary.matches_considered += 1
                venue_query = self._venue_query(match)
                if not venue_query:
                    summary.unmatched_venues += 1
                    self.sync_issues.record_unmatched(
                        source_name="open-meteo",
                        entity_type="weather_venue",
                        external_key=str(match.id),
                        payload={"match_id": match.id, "venue_name": match.venue_name, "venue_city": match.venue_city, "venue_country": match.venue_country},
                        event_time=self._aware(match.kickoff_at),
                    )
                    continue
                geocode = geocode_cache.get(venue_query)
                if venue_query not in geocode_cache:
                    geocode = self._resolve_geocode(client, venue_query, match.venue_country)
                    geocode_cache[venue_query] = geocode
                    if geocode is not None:
                        summary.venues_geocoded += 1
                if geocode is None:
                    summary.unmatched_venues += 1
                    self.sync_issues.record_unmatched(
                        source_name="open-meteo",
                        entity_type="weather_venue",
                        external_key=str(match.id),
                        payload={"match_id": match.id, "query": venue_query},
                        event_time=self._aware(match.kickoff_at),
                    )
                    continue
                self.sync_issues.resolve_for_source_key(
                    source_name="open-meteo",
                    entity_type="weather_venue",
                    external_key=str(match.id),
                )
                latitude = float(geocode["latitude"])
                longitude = float(geocode["longitude"])
                start_date = max(now.date(), self._aware(match.kickoff_at).date())
                end_date = min(start_date + timedelta(days=1), end_at.date())
                cache_key = (latitude, longitude, start_date, end_date)
                forecast = forecast_cache.get(cache_key)
                if forecast is None:
                    forecast = client.get_hourly_forecast(
                        latitude=latitude,
                        longitude=longitude,
                        start_date=start_date,
                        end_date=end_date,
                        forecast_days=self.settings.open_meteo_forecast_days,
                    )
                    forecast_cache[cache_key] = forecast
                selected = self._pick_hourly_observation(forecast, self._aware(match.kickoff_at))
                if selected is None:
                    summary.snapshots_skipped += 1
                    continue
                if self._is_duplicate(match.id, selected):
                    summary.snapshots_skipped += 1
                    continue
                snapshot = WeatherSnapshot(
                    match_id=match.id,
                    provider="open-meteo",
                    captured_at=now,
                    forecast_time=selected["forecast_time"],
                    venue_query=venue_query,
                    latitude=Decimal(str(round(latitude, 6))),
                    longitude=Decimal(str(round(longitude, 6))),
                    temperature_c=self._decimal_or_none(selected.get("temperature_c")),
                    apparent_temperature_c=self._decimal_or_none(selected.get("apparent_temperature_c")),
                    precipitation_mm=self._decimal_or_none(selected.get("precipitation_mm")),
                    wind_speed_kph=self._decimal_or_none(selected.get("wind_speed_kph")),
                    weather_code=selected.get("weather_code"),
                    payload_json={
                        "location": geocode,
                        "selection_delta_minutes": selected["delta_minutes"],
                    },
                )
                self.db.add(snapshot)
                summary.snapshots_written += 1
        self.db.commit()
        return summary

    def _resolve_geocode(self, client: OpenMeteoClient, venue_query: str, venue_country: str | None) -> dict[str, Any] | None:
        rows = client.search_location(venue_query, count=5)
        if not rows:
            return None
        country = clean_text(venue_country).lower()
        if country:
            for row in rows:
                row_country = clean_text(row.get("country")).lower()
                if row_country and country in row_country:
                    return row
        return rows[0]

    def _pick_hourly_observation(self, payload: dict[str, Any], kickoff_at: datetime) -> dict[str, Any] | None:
        hourly = payload.get("hourly") or {}
        times = hourly.get("time") or []
        if not times:
            return None
        best: dict[str, Any] | None = None
        best_delta = float("inf")
        for index, raw_time in enumerate(times):
            observed_at = parse_iso_datetime(f"{raw_time}:00Z")
            if observed_at is None:
                continue
            delta_minutes = abs((observed_at - kickoff_at).total_seconds()) / 60
            if delta_minutes < best_delta:
                best_delta = delta_minutes
                best = {
                    "forecast_time": observed_at,
                    "temperature_c": self._safe_list_value(hourly.get("temperature_2m"), index),
                    "apparent_temperature_c": self._safe_list_value(hourly.get("apparent_temperature"), index),
                    "precipitation_mm": self._safe_list_value(hourly.get("precipitation"), index),
                    "wind_speed_kph": self._safe_list_value(hourly.get("wind_speed_10m"), index),
                    "weather_code": self._safe_list_value(hourly.get("weather_code"), index),
                    "delta_minutes": int(delta_minutes),
                }
        return best

    def _is_duplicate(self, match_id: int, selected: dict[str, Any]) -> bool:
        latest = self.db.scalars(
            select(WeatherSnapshot)
            .where(WeatherSnapshot.match_id == match_id, WeatherSnapshot.provider == "open-meteo")
            .order_by(WeatherSnapshot.captured_at.desc())
        ).first()
        if latest is None:
            return False
        return (
            self._aware(latest.forecast_time) == self._aware(selected["forecast_time"])
            and self._decimal_or_none(selected.get("temperature_c")) == latest.temperature_c
            and self._decimal_or_none(selected.get("precipitation_mm")) == latest.precipitation_mm
            and self._decimal_or_none(selected.get("wind_speed_kph")) == latest.wind_speed_kph
            and selected.get("weather_code") == latest.weather_code
        )

    def _venue_query(self, match: Match) -> str | None:
        city = clean_text(match.venue_city)
        country = clean_text(match.venue_country)
        venue = clean_text(match.venue_name)
        if city and country:
            return f"{city}, {country}"
        if venue and country:
            return f"{venue}, {country}"
        if city:
            return city
        if venue:
            return venue
        return None

    def _decimal_or_none(self, value: Any) -> Decimal | None:
        if value in (None, ""):
            return None
        return Decimal(str(value)).quantize(Decimal("0.01"))

    def _safe_list_value(self, values: list[Any] | None, index: int) -> Any:
        if not values or index >= len(values):
            return None
        return values[index]

    def _aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

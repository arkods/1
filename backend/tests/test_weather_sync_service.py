from __future__ import annotations

from datetime import datetime, timezone

from app.core.config import Settings
from app.services.sync.weather_sync_service import WeatherSyncService


def test_pick_hourly_observation_selects_nearest_hour(db_session) -> None:
    service = WeatherSyncService(db_session, Settings())
    payload = {
        "hourly": {
            "time": ["2026-06-11T17:00", "2026-06-11T18:00", "2026-06-11T19:00"],
            "temperature_2m": [20.1, 21.4, 22.0],
            "apparent_temperature": [19.2, 20.0, 20.8],
            "precipitation": [0.0, 0.4, 0.8],
            "wind_speed_10m": [11.0, 14.0, 16.0],
            "weather_code": [1, 3, 61],
        }
    }

    selected = service._pick_hourly_observation(payload, datetime(2026, 6, 11, 18, 20, tzinfo=timezone.utc))

    assert selected is not None
    assert selected["forecast_time"] == datetime(2026, 6, 11, 18, 0, tzinfo=timezone.utc)
    assert selected["temperature_c"] == 21.4
    assert selected["weather_code"] == 3

from __future__ import annotations

from datetime import date
from typing import Any

import httpx


class OpenMeteoClient:
    def __init__(
        self,
        api_base_url: str,
        geocoding_base_url: str,
        timeout_seconds: int = 20,
    ) -> None:
        self._forecast_client = httpx.Client(base_url=api_base_url.rstrip("/"), timeout=timeout_seconds, headers={"User-Agent": "Mozilla/5.0"})
        self._geocode_client = httpx.Client(base_url=geocoding_base_url.rstrip("/"), timeout=timeout_seconds, headers={"User-Agent": "Mozilla/5.0"})

    def search_location(self, name: str, count: int = 3) -> list[dict[str, Any]]:
        response = self._geocode_client.get(
            "/search",
            params={
                "name": name,
                "count": count,
                "language": "en",
                "format": "json",
            },
        )
        response.raise_for_status()
        payload = response.json()
        return payload.get("results") or []

    def get_hourly_forecast(
        self,
        *,
        latitude: float,
        longitude: float,
        start_date: date,
        end_date: date,
        forecast_days: int,
    ) -> dict[str, Any]:
        response = self._forecast_client.get(
            "/forecast",
            params={
                "latitude": latitude,
                "longitude": longitude,
                "timezone": "GMT",
                "forecast_days": forecast_days,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "hourly": "temperature_2m,apparent_temperature,precipitation,wind_speed_10m,weather_code",
            },
        )
        response.raise_for_status()
        return response.json()

    def close(self) -> None:
        self._forecast_client.close()
        self._geocode_client.close()

    def __enter__(self) -> "OpenMeteoClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

from __future__ import annotations

import logging
import time
from datetime import date, timedelta
from typing import Any

import httpx


logger = logging.getLogger(__name__)


class EspnPublicClient:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: int = 20,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.75,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout_seconds,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        self._max_retries = max(0, max_retries)
        self._retry_backoff_seconds = max(0.0, retry_backoff_seconds)

    def list_scoreboard_events(self, league_slug: str, date_from: date, date_to: date) -> dict[str, Any]:
        if (date_to - date_from).days > 90:
            return self._list_scoreboard_events_chunked(league_slug, date_from, date_to)
        return self._fetch_scoreboard(league_slug, date_from, date_to)

    def _fetch_scoreboard(self, league_slug: str, date_from: date, date_to: date) -> dict[str, Any]:
        return self._get_json(
            f"/sports/soccer/{league_slug}/scoreboard",
            params={"dates": f"{date_from:%Y%m%d}-{date_to:%Y%m%d}"},
        )

    def _list_scoreboard_events_chunked(self, league_slug: str, date_from: date, date_to: date) -> dict[str, Any]:
        cursor = date_from
        merged: dict[str, Any] | None = None
        events_by_id: dict[str, dict[str, Any]] = {}
        while cursor <= date_to:
            chunk_end = min(cursor + timedelta(days=90), date_to)
            payload = self._fetch_scoreboard(league_slug, cursor, chunk_end)
            if merged is None:
                merged = {key: value for key, value in payload.items() if key != "events"}
            elif payload.get("leagues") and not merged.get("leagues"):
                merged["leagues"] = payload.get("leagues")
                merged["season"] = payload.get("season")
            for event in payload.get("events") or []:
                events_by_id[str(event.get("id"))] = event
            cursor = chunk_end + timedelta(days=1)
        if merged is None:
            merged = {}
        merged["events"] = sorted(events_by_id.values(), key=lambda item: item.get("date") or "")
        return merged

    def get_event_summary(self, league_slug: str, event_id: str | int) -> dict[str, Any]:
        return self._get_json(
            f"/sports/soccer/{league_slug}/summary",
            params={"event": str(event_id)},
        )

    def _get_json(self, path: str, *, params: dict[str, Any]) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.get(path, params=params)
                response.raise_for_status()
                return response.json()
            except httpx.HTTPStatusError as exc:
                last_error = exc
                status_code = exc.response.status_code
                if status_code < 500 or attempt >= self._max_retries:
                    raise
                self._sleep_before_retry(path=path, attempt=attempt, reason=f"http {status_code}")
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                if attempt >= self._max_retries:
                    raise
                self._sleep_before_retry(path=path, attempt=attempt, reason=exc.__class__.__name__)
        if last_error is not None:
            raise last_error
        raise RuntimeError(f"Failed to fetch ESPN payload: {path}")

    def _sleep_before_retry(self, *, path: str, attempt: int, reason: str) -> None:
        delay = self._retry_backoff_seconds * (attempt + 1)
        logger.warning("ESPN request failed, retrying path=%s attempt=%s reason=%s", path, attempt + 1, reason)
        if delay > 0:
            time.sleep(delay)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "EspnPublicClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

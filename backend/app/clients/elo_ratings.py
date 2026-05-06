from __future__ import annotations

import csv
import io
from datetime import date
from typing import Any

import httpx


class EloRatingsClient:
    def __init__(self, base_url: str, timeout_seconds: int = 20) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.headers = {"User-Agent": "Mozilla/5.0"}
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout_seconds,
            headers=self.headers,
        )

    def list_current_rankings(self) -> list[dict[str, Any]]:
        world_rows = self._fetch_tsv("/World.tsv")
        team_names = self._fetch_name_map("/en.teams.tsv")
        ranking_date = date.today().isoformat()
        rows: list[dict[str, Any]] = []
        for entry in world_rows:
            if len(entry) < 4:
                continue
            code = entry[2].strip()
            if not code or code.endswith("_loc"):
                continue
            name = team_names.get(code)
            if not name:
                continue
            try:
                rank = int(entry[0])
                points = float(entry[3])
            except ValueError:
                continue
            rows.append(
                {
                    "team_name": name,
                    "rank": rank,
                    "points": points,
                    "ranking_date": ranking_date,
                    "movement": None,
                    "source_code": code,
                }
            )
        return rows

    def _fetch_tsv(self, path: str) -> list[list[str]]:
        candidates = [f"{self.base_url}{path}"]
        if self.base_url.startswith("https://www."):
            candidates.append(f"https://{self.base_url.removeprefix('https://www.')}{path}")
            candidates.append(f"http://www.{self.base_url.removeprefix('https://www.')}{path}")
        elif self.base_url.startswith("https://"):
            host = self.base_url.removeprefix("https://")
            candidates.append(f"https://www.{host}{path}")
            candidates.append(f"http://{host}{path}")

        last_error: Exception | None = None
        for url in candidates:
            try:
                response = httpx.get(url, headers=self.headers, timeout=self.timeout_seconds, follow_redirects=True)
                response.raise_for_status()
                return list(csv.reader(io.StringIO(response.text), delimiter="\t"))
            except httpx.HTTPError as exc:
                last_error = exc
                continue
        assert last_error is not None
        raise last_error

    def _fetch_name_map(self, path: str) -> dict[str, str]:
        rows = self._fetch_tsv(path)
        mapping: dict[str, str] = {}
        for row in rows:
            if len(row) >= 2 and row[0] and row[1]:
                mapping[row[0].strip()] = row[1].strip()
        return mapping

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "EloRatingsClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

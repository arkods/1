from __future__ import annotations

import re

import httpx


class WorldCupOpenDataClient:
    def __init__(
        self,
        *,
        openfootball_repo_api_url: str,
        openfootball_repo_raw_base_url: str,
        fjelstul_repo_raw_base_url: str,
        timeout_seconds: int = 20,
    ) -> None:
        self._client = httpx.Client(timeout=timeout_seconds, headers={"User-Agent": "Mozilla/5.0"})
        self._openfootball_repo_api_url = openfootball_repo_api_url.rstrip("/")
        self._openfootball_repo_raw_base_url = openfootball_repo_raw_base_url.rstrip("/")
        self._fjelstul_repo_raw_base_url = fjelstul_repo_raw_base_url.rstrip("/")

    def list_openfootball_seasons(self) -> list[str]:
        response = self._client.get(self._openfootball_repo_api_url)
        response.raise_for_status()
        items = response.json() or []
        names = [str(item.get("name") or "") for item in items if item.get("type") == "dir"]
        return sorted(name for name in names if re.match(r"^\d{4}--", name))

    def fetch_openfootball_cup_text(self, season_dir: str) -> str:
        response = self._client.get(f"{self._openfootball_repo_raw_base_url}/{season_dir}/cup.txt")
        response.raise_for_status()
        return response.text

    def fetch_fjelstul_matches_csv(self) -> str:
        response = self._client.get(f"{self._fjelstul_repo_raw_base_url}/data-csv/matches.csv")
        response.raise_for_status()
        return response.text

    def fetch_fjelstul_csv(self, name: str) -> str:
        safe_name = name.removesuffix(".csv")
        response = self._client.get(f"{self._fjelstul_repo_raw_base_url}/data-csv/{safe_name}.csv")
        response.raise_for_status()
        return response.text

    def fetch_statsbomb_json(self, base_url: str, path: str) -> object:
        response = self._client.get(f"{base_url.rstrip('/')}/{path.lstrip('/')}")
        response.raise_for_status()
        return response.json()

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "WorldCupOpenDataClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

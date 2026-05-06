from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core.config import Settings, get_settings
from app.services.utils import ascii_fold, clean_text


SPORTTERY_CODE_SCOPE_MAP: dict[str, str] = {
    "WC": "world_cup",
    "WCP": "world_cup",
    "FIFAWORLDCUP": "world_cup",
    "WCQ": "qualifier",
    "WCQAFC": "qualifier",
    "WCQCAF": "qualifier",
    "WCQCONCACAF": "qualifier",
    "WCQCONMEBOL": "qualifier",
    "WCQOFC": "qualifier",
    "WQ": "qualifier",
    "UNL": "nations_league",
    "NATIONSLEAGUE": "nations_league",
    "CNL": "nations_league",
    "FRI": "friendly",
    "INT": "friendly",
    "FRIENDLY": "friendly",
    "AAM": "friendly",
}

SCOPE_TEXT_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "qualifier",
        (
            "world cup qualification",
            "world cup qualifications",
            "world cup qualifier",
            "world cup qualifiers",
            "world cup qualifying",
            "世界杯预选赛",
            "世界杯資格賽",
            "世预赛",
        ),
    ),
    (
        "nations_league",
        (
            "nations league",
            "国家联赛",
            "國家聯賽",
            "国联",
            "歐國聯",
            "欧国联",
        ),
    ),
    (
        "friendly",
        (
            "international friendly",
            "international friendlies",
            "friendly match",
            "friendlies",
            "friendly",
            "国际友谊赛",
            "國際友誼賽",
            "友谊赛",
            "友誼賽",
        ),
    ),
    (
        "world_cup",
        (
            "fifa world cup",
            "world cup",
            "世界杯",
        ),
    ),
)

OUT_OF_SCOPE_HINTS: tuple[str, ...] = (
    "champions league",
    "premier league",
    "serie a",
    "la liga",
    "bundesliga",
    "ligue 1",
    "j league",
    "j1 league",
    "afc champions league",
    "uefa champions league",
    "欧洲冠军联赛",
    "英超",
    "西甲",
    "德甲",
    "意甲",
    "法甲",
    "日职",
    "亚冠",
)


@dataclass(frozen=True)
class CompetitionScopeDecision:
    scope_key: str | None
    is_in_scope: bool
    reason: str
    source_value: str | None = None


class CompetitionScopeService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def allowed_types(self) -> set[str]:
        raw = getattr(self.settings, "competition_scope_allowed_types", "world_cup,qualifier,nations_league,friendly")
        return {item.strip() for item in raw.split(",") if item.strip()}

    def local_match_scope(self, match) -> str | None:
        competition = getattr(getattr(match, "edition", None), "competition", None)
        if competition is None:
            return None
        scope_key = clean_text(getattr(competition, "competition_type", "")).lower() or None
        if scope_key and scope_key in self.allowed_types():
            return scope_key
        return scope_key

    def classify_odds_event(self, event: dict[str, Any]) -> CompetitionScopeDecision:
        sport_key = clean_text(event.get("sport_key"))
        sport_title = clean_text(event.get("sport_title"))
        source_value = " / ".join(item for item in (sport_key, sport_title) if item) or None
        scope_key = self._scope_from_code(sport_key) or self._scope_from_text(sport_key, sport_title)
        return self._build_decision(scope_key, source_value)

    def classify_sporttery_row(self, row: dict[str, Any]) -> CompetitionScopeDecision:
        league_code = clean_text(row.get("leagueCode"))
        league_name = clean_text(row.get("leagueAllName"))
        source_value = " / ".join(item for item in (league_code, league_name) if item) or None
        scope_key = self._scope_from_code(league_code) or self._scope_from_text(league_code, league_name)
        return self._build_decision(scope_key, source_value)

    def classify_api_football_fixture(self, fixture: dict[str, Any]) -> CompetitionScopeDecision:
        league_payload = fixture.get("league") or {}
        league_name = clean_text(league_payload.get("name"))
        league_type = clean_text(league_payload.get("type"))
        country = clean_text(league_payload.get("country"))
        source_value = " / ".join(item for item in (country, league_name, league_type) if item) or None
        scope_key = self._scope_from_text(league_name, league_type, country)
        return self._build_decision(scope_key, source_value)

    def _build_decision(self, scope_key: str | None, source_value: str | None) -> CompetitionScopeDecision:
        allowed = self.allowed_types()
        if scope_key and scope_key in allowed:
            return CompetitionScopeDecision(
                scope_key=scope_key,
                is_in_scope=True,
                reason=f"赛事范围命中：{scope_key}",
                source_value=source_value,
            )

        if source_value and self._contains_out_of_scope_hint(source_value):
            return CompetitionScopeDecision(
                scope_key=None,
                is_in_scope=False,
                reason=f"赛事不在范围内：{source_value}",
                source_value=source_value,
            )

        return CompetitionScopeDecision(
            scope_key=scope_key,
            is_in_scope=bool(scope_key and scope_key in allowed),
            reason=f"赛事范围未识别：{source_value or 'unknown'}",
            source_value=source_value,
        )

    def _scope_from_code(self, value: str | None) -> str | None:
        if not value:
            return None
        normalized = "".join(char for char in ascii_fold(value).upper() if char.isalnum())
        if not normalized:
            return None
        if normalized in SPORTTERY_CODE_SCOPE_MAP:
            return SPORTTERY_CODE_SCOPE_MAP[normalized]
        if normalized.startswith("WCQ") or normalized.startswith("WQ"):
            return "qualifier"
        if "NATIONSLEAGUE" in normalized or normalized.endswith("UNL") or normalized.endswith("CNL"):
            return "nations_league"
        if normalized.endswith("FRI") or normalized.endswith("INT"):
            return "friendly"
        if "WORLDCUP" in normalized and "QUAL" not in normalized:
            return "world_cup"
        return None

    def _scope_from_text(self, *values: str | None) -> str | None:
        text = " ".join(clean_text(value) for value in values if clean_text(value))
        if not text:
            return None
        lowered = ascii_fold(text).lower()

        if "world cup" in lowered and ("qualif" in lowered or "qualification" in lowered):
            return "qualifier"

        for scope_key, patterns in SCOPE_TEXT_PATTERNS:
            if any(pattern in lowered or pattern in text for pattern in patterns):
                return scope_key
        return None

    def _contains_out_of_scope_hint(self, value: str) -> bool:
        lowered = ascii_fold(value).lower()
        return any(pattern in lowered or pattern in value for pattern in OUT_OF_SCOPE_HINTS)

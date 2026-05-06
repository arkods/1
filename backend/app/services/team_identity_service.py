from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.db.models import Team, TeamAlias
from app.services.utils import MOJIBAKE_TOKENS, build_team_alias_keys, clean_text, normalize_team_name


@dataclass(frozen=True)
class TeamSuggestion:
    team_id: int
    team_name: str
    short_name: str | None
    fifa_code: str | None
    match_score: float
    matched_keys: list[str]


TEAM_ALIAS_FAMILIES_RAW: tuple[tuple[str, ...], ...] = (
    ("United States", "United States of America", "USA", "US", "America", "美国"),
    ("Mexico", "MEX", "墨西哥"),
    ("Türkiye", "Turkiye", "Turkey", "土耳其"),
    ("IR Iran", "Iran", "Islamic Republic of Iran", "伊朗"),
    ("South Korea", "Korea Republic", "Republic of Korea", "ROK", "韩国"),
    ("North Korea", "Korea DPR", "DPR Korea", "PRK", "朝鲜"),
    ("Ivory Coast", "Cote d'Ivoire", "Côte d'Ivoire", "科特迪瓦"),
    ("Netherlands", "Holland", "荷兰"),
    ("Czechia", "Czech Republic", "捷克"),
    ("North Macedonia", "Macedonia", "北马其顿"),
    ("Bosnia and Herzegovina", "Bosnia-Herzegovina", "Bosnia", "波黑"),
    ("Saudi Arabia", "KSA", "沙特", "沙特阿拉伯"),
    ("United Arab Emirates", "UAE", "阿联酋"),
    ("Cape Verde", "Cabo Verde", "佛得角"),
    ("Curacao", "Curaçao", "库拉索"),
    ("Guinea-Bissau", "Guinea Bissau", "几内亚比绍"),
    ("Trinidad and Tobago", "Trinidad & Tobago", "特立尼达和多巴哥"),
)

TEAM_ALIAS_LOOKUP: dict[str, set[str]] = {}
for family in TEAM_ALIAS_FAMILIES_RAW:
    normalized_family = {normalize_team_name(value) for value in family if normalize_team_name(value)}
    for member in normalized_family:
        TEAM_ALIAS_LOOKUP[member] = normalized_family


class TeamIdentityService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self._team_key_cache: dict[int, set[str]] = {}

    def resolve_team(
        self,
        *,
        source_name: str,
        external_id: str | None = None,
        display_name: str | None = None,
        short_name: str | None = None,
        fifa_code: str | None = None,
        confederation: str | None = None,
        is_host: bool = False,
    ) -> tuple[Team, bool]:
        team = self.find_team(
            source_name=source_name,
            external_id=external_id,
            fifa_code=fifa_code,
            aliases=[display_name, short_name],
        )
        created = team is None
        display_value = clean_text(display_name) or clean_text(short_name) or str(external_id or "unknown")
        short_value = clean_text(short_name) or (fifa_code or None)
        fifa_value = clean_text(fifa_code).upper() or None
        if team is None:
            team = Team(
                external_source=source_name,
                external_id=str(external_id) if external_id is not None else None,
                name=display_value,
                short_name=short_value,
                fifa_code=fifa_value,
                confederation=clean_text(confederation) or None,
                is_host=is_host,
                is_active=True,
            )
            self.db.add(team)
            self.db.flush()
        else:
            if created or not team.name or normalize_team_name(team.name) == normalize_team_name(str(team.external_id or "")):
                team.name = display_value or team.name
            elif display_value and self._is_better_display_name(display_value, team.name):
                team.name = display_value
            if short_value:
                team.short_name = short_value
            if fifa_value:
                team.fifa_code = fifa_value
            if confederation:
                team.confederation = clean_text(confederation)
            team.is_host = team.is_host or is_host
            if team.external_source == source_name and team.external_id in (None, "", str(external_id)):
                team.external_id = str(external_id) if external_id is not None else team.external_id
            self.db.add(team)
            self.db.flush()

        self.register_aliases(
            team=team,
            source_name=source_name,
            external_id=external_id,
            display_name=display_name,
            short_name=short_name,
            fifa_code=fifa_code,
        )
        return team, created

    def find_team(
        self,
        *,
        source_name: str,
        external_id: str | None = None,
        fifa_code: str | None = None,
        aliases: Iterable[str | None] = (),
    ) -> Team | None:
        if external_id is not None:
            alias = self.db.scalars(
                select(TeamAlias)
                .options(selectinload(TeamAlias.team))
                .where(
                    TeamAlias.alias_source == f"{source_name}:external_id",
                    TeamAlias.alias_key == str(external_id),
                )
            ).first()
            if alias is not None:
                return alias.team
            legacy = self.db.scalars(
                select(Team).where(Team.external_source == source_name, Team.external_id == str(external_id))
            ).first()
            if legacy is not None:
                return legacy

        fifa_value = clean_text(fifa_code).upper()
        if fifa_value:
            team = self.db.scalars(select(Team).where(Team.fifa_code == fifa_value)).first()
            if team is not None:
                return team
            alias = self.db.scalars(
                select(TeamAlias)
                .options(selectinload(TeamAlias.team))
                .where(TeamAlias.alias_source == "fifa_code", TeamAlias.alias_key == normalize_team_name(fifa_value))
            ).first()
            if alias is not None:
                return alias.team

        alias_keys = self._expand_alias_keys(*aliases, fifa_value)
        if alias_keys:
            alias = self.db.scalars(
                select(TeamAlias)
                .options(selectinload(TeamAlias.team))
                .where(
                    TeamAlias.alias_source.in_(("display_name", "short_name", "fifa_code")),
                    TeamAlias.alias_key.in_(alias_keys),
                )
            ).first()
            if alias is not None:
                return alias.team

            cleaned_values = [clean_text(value) for value in aliases if clean_text(value)]
            teams = self.db.scalars(
                select(Team).where(
                    or_(
                        Team.name.in_(cleaned_values),
                        Team.short_name.in_(cleaned_values),
                    )
                )
            ).all()
            if teams:
                return teams[0]

            candidate = self._find_team_by_overlap(alias_keys)
            if candidate is not None:
                return candidate
        return None

    def register_aliases(
        self,
        *,
        team: Team,
        source_name: str,
        external_id: str | None,
        display_name: str | None,
        short_name: str | None,
        fifa_code: str | None,
        extra_aliases: Iterable[str | None] = (),
    ) -> None:
        self._upsert_alias(team, alias_source="display_name", alias_value=display_name)
        self._upsert_alias(team, alias_source="short_name", alias_value=short_name)
        self._upsert_alias(team, alias_source="fifa_code", alias_value=fifa_code)
        for value in extra_aliases:
            self._upsert_alias(team, alias_source="display_name", alias_value=value)
        if external_id is not None:
            self._upsert_alias(
                team,
                alias_source=f"{source_name}:external_id",
                alias_value=str(external_id),
                normalize=False,
            )
        self._team_key_cache.pop(team.id, None)

    def team_keys(self, team: Team) -> set[str]:
        cached = self._team_key_cache.get(team.id)
        if cached is not None:
            return cached
        rows = self.db.scalars(select(TeamAlias).where(TeamAlias.team_id == team.id)).all()
        keys = {
            item.alias_key
            for item in rows
            if item.alias_source in {"display_name", "short_name", "fifa_code"}
        }
        keys.update(build_team_alias_keys(team.name, team.short_name, team.fifa_code))
        resolved = self._expand_alias_keys(*keys)
        self._team_key_cache[team.id] = resolved
        return resolved

    def suggest_teams(self, *values: str | None, limit: int = 5) -> list[TeamSuggestion]:
        query_keys = sorted(self._expand_alias_keys(*values), key=len, reverse=True)
        if not query_keys:
            return []

        teams = self.db.scalars(select(Team).where(Team.is_active.is_(True)).order_by(Team.name.asc())).all()
        suggestions: list[TeamSuggestion] = []
        for team in teams:
            team_keys = self.team_keys(team)
            if not team_keys:
                continue
            score, matched_keys = self._best_suggestion_score(query_keys, team_keys)
            if score < 0.8:
                continue
            suggestions.append(
                TeamSuggestion(
                    team_id=team.id,
                    team_name=team.name,
                    short_name=team.short_name,
                    fifa_code=team.fifa_code,
                    match_score=score,
                    matched_keys=matched_keys,
                )
            )
        suggestions.sort(key=lambda item: (-item.match_score, item.team_name))
        return suggestions[:limit]

    def _upsert_alias(
        self,
        team: Team,
        *,
        alias_source: str,
        alias_value: str | None,
        normalize: bool = True,
    ) -> None:
        label = clean_text(alias_value)
        if not label:
            return
        alias_key = normalize_team_name(label) if normalize else label
        if not alias_key:
            return
        row = self.db.scalars(
            select(TeamAlias).where(TeamAlias.alias_source == alias_source, TeamAlias.alias_key == alias_key)
        ).first()
        if row is None:
            row = TeamAlias(team_id=team.id, alias_source=alias_source, alias_key=alias_key, alias_label=label)
        else:
            row.team_id = team.id
            row.alias_label = label
        self.db.add(row)
        self.db.flush()

    def _best_suggestion_score(self, query_keys: list[str], team_keys: set[str]) -> tuple[float, list[str]]:
        best_score = 0.0
        matched_keys: list[str] = []
        for query_key in query_keys:
            query_len = len(query_key)
            for team_key in team_keys:
                if query_len < 3 and query_key != team_key:
                    continue
                score = self._string_similarity(query_key, team_key)
                if score > best_score:
                    best_score = score
                    matched_keys = [team_key]
                elif score == best_score and score > 0 and team_key not in matched_keys:
                    matched_keys.append(team_key)
        return best_score, matched_keys[:3]

    def _string_similarity(self, left: str, right: str) -> float:
        if left == right:
            return 1.0
        if left and right and (left in right or right in left):
            overlap = min(len(left), len(right)) / max(len(left), len(right))
            return 0.75 + (0.2 * overlap)
        return SequenceMatcher(a=left, b=right).ratio()

    def _is_better_display_name(self, candidate: str, current: str) -> bool:
        candidate_clean = clean_text(candidate)
        current_clean = clean_text(current)
        if any(token in current for token in MOJIBAKE_TOKENS) and not any(token in candidate for token in MOJIBAKE_TOKENS):
            return True
        if candidate_clean and candidate_clean == current_clean and candidate != current:
            return True
        if not current_clean:
            return True
        if len(candidate_clean) > len(current_clean):
            return True
        return any(char for char in candidate_clean if ord(char) > 127) and all(ord(char) < 128 for char in current_clean)

    def _expand_alias_keys(self, *values: str | None) -> set[str]:
        normalized = {normalize_team_name(value) for value in values if value and normalize_team_name(value)}
        resolved = set(normalized)
        for item in list(normalized):
            resolved.update(TEAM_ALIAS_LOOKUP.get(item, {item}))
        return resolved

    def _find_team_by_overlap(self, query_keys: set[str]) -> Team | None:
        if not query_keys:
            return None
        teams = self.db.scalars(
            select(Team).options(selectinload(Team.aliases)).where(Team.is_active.is_(True)).order_by(Team.name.asc())
        ).all()
        best_team: Team | None = None
        best_score = 0.0
        for team in teams:
            team_keys = self.team_keys(team)
            overlap = len(query_keys & team_keys)
            if overlap <= 0:
                continue
            score = overlap / max(len(query_keys), 1)
            if score > best_score:
                best_team = team
                best_score = score
        return best_team

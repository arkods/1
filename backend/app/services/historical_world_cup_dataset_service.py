from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.db.models import CompetitionEdition, Match, Prediction


MEN_WORLD_CUP_SEASONS = [
    "1930",
    "1934",
    "1938",
    "1950",
    "1954",
    "1958",
    "1962",
    "1966",
    "1970",
    "1974",
    "1978",
    "1982",
    "1986",
    "1990",
    "1994",
    "1998",
    "2002",
    "2006",
    "2010",
    "2014",
    "2018",
    "2022",
]


EXPECTED_MATCH_COUNT_BY_SEASON: dict[str, int] = {
    "1930": 18,
    "1934": 16,
    "1938": 18,
    "1950": 22,
    "1954": 26,
    "1958": 35,
    "1962": 32,
    "1966": 32,
    "1970": 32,
    "1974": 38,
    "1978": 38,
    "1982": 52,
    "1986": 52,
    "1990": 52,
    "1994": 52,
    "1998": 64,
    "2002": 64,
    "2006": 64,
    "2010": 64,
    "2014": 64,
    "2018": 64,
    "2022": 64,
}


PREFERRED_SOURCE_BY_SEASON: dict[str, str] = {
    season: "fjelstul" for season in MEN_WORLD_CUP_SEASONS
}
PREFERRED_SOURCE_BY_SEASON["2022"] = ""

PREFERRED_SOURCE_BY_SEASON_STAGE: dict[tuple[str, str], str] = {
    ("2022", "group"): "openfootball",
    ("2022", "round_of_16"): "fjelstul",
    ("2022", "quarterfinal"): "fjelstul",
    ("2022", "semifinal"): "fjelstul",
    ("2022", "third_place"): "fjelstul",
    ("2022", "final"): "fjelstul",
}


@dataclass(frozen=True)
class HistoricalWorldCupDatasetSummary:
    matches_selected: int
    seasons_selected: list[str]
    counts_by_season: dict[str, int]
    source_by_season: dict[str, str]


class HistoricalWorldCupDatasetService:
    DATASET_SCOPE = "fifa-world-cup-men-clean"

    def __init__(self, db: Session) -> None:
        self.db = db

    def load_clean_matches(self) -> list[Match]:
        matches = self.db.scalars(
            select(Match)
            .options(
                selectinload(Match.home_team),
                selectinload(Match.away_team),
                selectinload(Match.predictions).joinedload(Prediction.model_version),
                selectinload(Match.edition).joinedload(CompetitionEdition.competition),
            )
            .where(Match.status == "finished", Match.home_score_ft.is_not(None), Match.away_score_ft.is_not(None))
            .order_by(Match.kickoff_at.asc(), Match.id.asc())
        ).all()

        selected: list[Match] = []
        for match in matches:
            edition = match.edition
            competition = edition.competition if edition else None
            season_label = edition.season_label if edition else None
            if competition is None or competition.code != "fifa-world-cup":
                continue
            if season_label not in MEN_WORLD_CUP_SEASONS:
                continue
            preferred_source = PREFERRED_SOURCE_BY_SEASON_STAGE.get((season_label, match.stage))
            if preferred_source is None:
                preferred_source = PREFERRED_SOURCE_BY_SEASON.get(season_label)
            if preferred_source and match.external_source != preferred_source:
                continue
            selected.append(match)

        return selected

    def summarize(self) -> HistoricalWorldCupDatasetSummary:
        matches = self.load_clean_matches()
        counts_by_season: dict[str, int] = {}
        source_by_season: dict[str, str] = {}
        for season in MEN_WORLD_CUP_SEASONS:
            season_rows = [item for item in matches if item.edition and item.edition.season_label == season]
            counts_by_season[season] = len(season_rows)
            if season_rows:
                source_by_season[season] = season_rows[0].external_source
        return HistoricalWorldCupDatasetSummary(
            matches_selected=len(matches),
            seasons_selected=[season for season in MEN_WORLD_CUP_SEASONS if counts_by_season.get(season, 0) > 0],
            counts_by_season=counts_by_season,
            source_by_season=source_by_season,
        )

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app.db.models import CompetitionEdition, FeatureSnapshot, InjuryNote, Match, SquadSnapshot, Team, TeamRatingInternal, TeamRankingFifa, WeatherSnapshot


@dataclass
class RatingRebuildSummary:
    teams_written: int = 0


@dataclass
class FeatureGenerationSummary:
    snapshots_written: int = 0


class RatingFeatureService:
    RATING_MODEL = "elo-v1"
    FEATURE_SET = "pre_match_v1"

    def __init__(self, db: Session) -> None:
        self.db = db

    def rebuild_ratings(self) -> RatingRebuildSummary:
        matches = self.db.scalars(
            select(Match)
            .options(
                selectinload(Match.home_team),
                selectinload(Match.away_team),
                selectinload(Match.edition).selectinload(CompetitionEdition.competition),
            )
            .where(Match.status == "finished", Match.home_score_ft.is_not(None), Match.away_score_ft.is_not(None))
            .order_by(Match.kickoff_at.asc())
        ).all()
        ratings: dict[int, Decimal] = defaultdict(lambda: Decimal("1500"))
        goal_history_for: dict[int, list[tuple[int, Decimal]]] = defaultdict(list)
        goal_history_against: dict[int, list[tuple[int, Decimal]]] = defaultdict(list)
        last_date: dict[int, date] = {}

        for match in matches:
            home_id = match.home_team_id
            away_id = match.away_team_id
            home_goals = int(match.home_score_ft or 0)
            away_goals = int(match.away_score_ft or 0)
            home_expected = self._expected_score(ratings[home_id], ratings[away_id])
            away_expected = Decimal("1") - home_expected
            home_actual = Decimal("1") if home_goals > away_goals else Decimal("0.5") if home_goals == away_goals else Decimal("0")
            away_actual = Decimal("1") - home_actual if home_actual in (Decimal("0"), Decimal("1")) else Decimal("0.5")
            sample_weight = self._competition_weight(match)
            goal_factor = Decimal("1") + (Decimal(str(min(abs(home_goals - away_goals), 3))) * Decimal("0.08"))
            k_value = self._k_factor(match) * goal_factor
            ratings[home_id] = ratings[home_id] + k_value * (home_actual - home_expected)
            ratings[away_id] = ratings[away_id] + k_value * (away_actual - away_expected)
            goal_history_for[home_id].append((home_goals, sample_weight))
            goal_history_against[home_id].append((away_goals, sample_weight))
            goal_history_for[away_id].append((away_goals, sample_weight))
            goal_history_against[away_id].append((home_goals, sample_weight))
            last_date[home_id] = match.kickoff_at.date()
            last_date[away_id] = match.kickoff_at.date()

        self.db.execute(delete(TeamRatingInternal).where(TeamRatingInternal.model_name == self.RATING_MODEL))
        teams = self.db.scalars(select(Team)).all()
        written = 0
        for team in teams:
            gf = goal_history_for.get(team.id, [])
            ga = goal_history_against.get(team.id, [])
            recent_goal_diffs = [
                (goals_for - goals_against, weight)
                for (goals_for, weight), (goals_against, _) in zip(gf[-6:], ga[-6:], strict=False)
            ]
            rating = TeamRatingInternal(
                team_id=team.id,
                rating_date=last_date.get(team.id, date.today()),
                model_name=self.RATING_MODEL,
                overall_rating=ratings[team.id],
                attack_rating=self._weighted_average(gf[-12:], default=Decimal("1.0")),
                defense_rating=self._weighted_average(ga[-12:], default=Decimal("1.0")),
                form_rating=self._weighted_average(recent_goal_diffs, default=Decimal("0.0")),
                metadata_json={
                    "finished_matches": len(gf),
                    "weighted_samples": float(sum(weight for _, weight in gf)),
                },
            )
            self.db.add(rating)
            written += 1
        self.db.commit()
        return RatingRebuildSummary(teams_written=written)

    def generate_feature_snapshots(self, lookahead_days: int = 60) -> FeatureGenerationSummary:
        now = datetime.now(timezone.utc)
        matches = self.db.scalars(
            select(Match)
            .options(
                selectinload(Match.home_team),
                selectinload(Match.away_team),
                selectinload(Match.edition).selectinload(CompetitionEdition.competition),
                selectinload(Match.weather_snapshots),
                selectinload(Match.squad_snapshots),
            )
            .where(Match.kickoff_at >= now - timedelta(days=1), Match.kickoff_at <= now + timedelta(days=lookahead_days))
            .order_by(Match.kickoff_at.asc())
        ).all()
        ratings = self._load_latest_ratings()
        latest_rankings = self._load_latest_rankings()
        written = 0
        for match in matches:
            home = ratings.get(match.home_team_id)
            away = ratings.get(match.away_team_id)
            if home is None or away is None:
                continue
            home_recent = self._recent_form(match.home_team_id)
            away_recent = self._recent_form(match.away_team_id)
            home_rest = self._rest_days(match.home_team_id, match.kickoff_at)
            away_rest = self._rest_days(match.away_team_id, match.kickoff_at)
            home_rank = latest_rankings.get(match.home_team_id)
            away_rank = latest_rankings.get(match.away_team_id)
            home_context = self._team_context(match.id, match.home_team_id, match.kickoff_at)
            away_context = self._team_context(match.id, match.away_team_id, match.kickoff_at)
            weather = self._latest_weather(match.id)
            weather_risk_score = self._weather_risk_score(weather)
            competition_weight = float(self._competition_weight(match))
            data_quality_score = self._data_quality_score(
                home=home,
                away=away,
                home_rank=home_rank,
                away_rank=away_rank,
                home_context=home_context,
                away_context=away_context,
                weather=weather,
            )
            home_features = {
                "elo": float(home.overall_rating),
                "attack_rating": float(home.attack_rating or 1),
                "defense_rating": float(home.defense_rating or 1),
                "form_rating": float(home.form_rating or 0),
                "recent_points_per_match": home_recent["ppm"],
                "recent_goal_diff_per_match": home_recent["gdpm"],
                "recent_sample_weight": home_recent["sample_weight"],
                "rest_days": home_rest,
                "is_host": match.home_team.is_host,
                "fifa_rank": home_rank["rank"] if home_rank else None,
                "fifa_points": home_rank["points"] if home_rank else None,
                "history_match_count": int((home.metadata_json or {}).get("finished_matches", 0)),
                "projected_lineup_confidence": home_context["lineup_confidence"],
                "active_injury_count": home_context["active_injuries"],
            }
            away_features = {
                "elo": float(away.overall_rating),
                "attack_rating": float(away.attack_rating or 1),
                "defense_rating": float(away.defense_rating or 1),
                "form_rating": float(away.form_rating or 0),
                "recent_points_per_match": away_recent["ppm"],
                "recent_goal_diff_per_match": away_recent["gdpm"],
                "recent_sample_weight": away_recent["sample_weight"],
                "rest_days": away_rest,
                "is_host": match.away_team.is_host,
                "fifa_rank": away_rank["rank"] if away_rank else None,
                "fifa_points": away_rank["points"] if away_rank else None,
                "history_match_count": int((away.metadata_json or {}).get("finished_matches", 0)),
                "projected_lineup_confidence": away_context["lineup_confidence"],
                "active_injury_count": away_context["active_injuries"],
            }
            diff_features = {
                "elo_diff": home_features["elo"] - away_features["elo"],
                "attack_diff": home_features["attack_rating"] - away_features["attack_rating"],
                "defense_diff": away_features["defense_rating"] - home_features["defense_rating"],
                "form_diff": home_features["form_rating"] - away_features["form_rating"],
                "recent_ppm_diff": home_features["recent_points_per_match"] - away_features["recent_points_per_match"],
                "recent_weight_diff": home_features["recent_sample_weight"] - away_features["recent_sample_weight"],
                "rest_day_diff": home_features["rest_days"] - away_features["rest_days"],
                "fifa_rank_diff": (away_features["fifa_rank"] or 0) - (home_features["fifa_rank"] or 0),
                "lineup_confidence_diff": home_features["projected_lineup_confidence"] - away_features["projected_lineup_confidence"],
                "injury_diff": away_features["active_injury_count"] - home_features["active_injury_count"],
                "competition_weight": competition_weight,
                "stage_is_knockout": 0 if match.stage == "group" else 1,
                "data_quality_score": data_quality_score,
                "temperature_c": float(weather.temperature_c) if weather and weather.temperature_c is not None else None,
                "apparent_temperature_c": float(weather.apparent_temperature_c) if weather and weather.apparent_temperature_c is not None else None,
                "precipitation_mm": float(weather.precipitation_mm) if weather and weather.precipitation_mm is not None else None,
                "wind_speed_kph": float(weather.wind_speed_kph) if weather and weather.wind_speed_kph is not None else None,
                "weather_code": weather.weather_code if weather else None,
                "weather_risk_score": weather_risk_score,
            }
            snapshot = FeatureSnapshot(
                match_id=match.id,
                feature_set_name=self.FEATURE_SET,
                feature_version="0.1.0",
                generated_at=datetime.now(timezone.utc),
                home_features_json=home_features,
                away_features_json=away_features,
                diff_features_json=diff_features,
                metadata_json={
                    "source": self.RATING_MODEL,
                    "competition_type": match.edition.competition.competition_type if match.edition and match.edition.competition else None,
                    "data_quality_score": data_quality_score,
                    "weather_source": weather.provider if weather else None,
                    "lineup_context": {
                        "home": home_context,
                        "away": away_context,
                    },
                },
            )
            self.db.add(snapshot)
            written += 1
        self.db.commit()
        return FeatureGenerationSummary(snapshots_written=written)

    def _expected_score(self, rating_a: Decimal, rating_b: Decimal) -> Decimal:
        exponent = (rating_b - rating_a) / Decimal("400")
        return Decimal("1") / (Decimal("1") + (Decimal("10") ** exponent))

    def _k_factor(self, match: Match) -> Decimal:
        competition_type = ""
        if match.edition and match.edition.competition:
            competition_type = (match.edition.competition.competition_type or "").lower()
        stage = (match.stage or "").lower()
        if competition_type == "world_cup":
            return Decimal("40") if stage != "group" else Decimal("36")
        if competition_type == "qualifier":
            return Decimal("30")
        if competition_type == "nations_league":
            return Decimal("26")
        if "final" in stage or "semi" in stage or "quarter" in stage:
            return Decimal("28")
        return Decimal("20")

    def _competition_weight(self, match: Match) -> Decimal:
        competition_type = ""
        if match.edition and match.edition.competition:
            competition_type = (match.edition.competition.competition_type or "").lower()
        if competition_type == "world_cup":
            return Decimal("1.35")
        if competition_type == "qualifier":
            return Decimal("1.15")
        if competition_type == "nations_league":
            return Decimal("1.05")
        if competition_type == "friendly":
            return Decimal("0.85")
        return Decimal("1.0")

    def _load_latest_ratings(self) -> dict[int, TeamRatingInternal]:
        rows = self.db.scalars(
            select(TeamRatingInternal)
            .where(TeamRatingInternal.model_name == self.RATING_MODEL)
            .order_by(TeamRatingInternal.team_id.asc(), TeamRatingInternal.rating_date.desc())
        ).all()
        latest: dict[int, TeamRatingInternal] = {}
        for row in rows:
            latest.setdefault(row.team_id, row)
        return latest

    def _load_latest_rankings(self) -> dict[int, dict[str, float]]:
        rows = self.db.scalars(
            select(TeamRankingFifa)
            .order_by(TeamRankingFifa.team_id.asc(), TeamRankingFifa.ranking_date.desc())
        ).all()
        latest: dict[int, dict[str, float]] = {}
        for row in rows:
            if row.team_id not in latest:
                latest[row.team_id] = {"rank": row.rank_position, "points": float(row.ranking_points)}
        return latest

    def _recent_form(self, team_id: int) -> dict[str, float]:
        matches = self.db.scalars(
            select(Match)
            .options(selectinload(Match.edition).selectinload(CompetitionEdition.competition))
            .where(
                Match.status == "finished",
                ((Match.home_team_id == team_id) | (Match.away_team_id == team_id)),
                Match.home_score_ft.is_not(None),
                Match.away_score_ft.is_not(None),
            )
            .order_by(Match.kickoff_at.desc())
            .limit(5)
        ).all()
        if not matches:
            return {"ppm": 0.0, "gdpm": 0.0, "sample_weight": 0.0}
        weighted_points = Decimal("0")
        weighted_gd = Decimal("0")
        total_weight = Decimal("0")
        for match in matches:
            weight = self._competition_weight(match)
            if match.home_team_id == team_id:
                gf = int(match.home_score_ft or 0)
                ga = int(match.away_score_ft or 0)
            else:
                gf = int(match.away_score_ft or 0)
                ga = int(match.home_score_ft or 0)
            weighted_gd += Decimal(gf - ga) * weight
            weighted_points += Decimal(3 if gf > ga else 1 if gf == ga else 0) * weight
            total_weight += weight
        if total_weight <= 0:
            return {"ppm": 0.0, "gdpm": 0.0, "sample_weight": 0.0}
        return {
            "ppm": float(weighted_points / total_weight),
            "gdpm": float(weighted_gd / total_weight),
            "sample_weight": float(total_weight),
        }

    def _rest_days(self, team_id: int, kickoff_at: datetime) -> int:
        match = self.db.scalars(
            select(Match)
            .where(
                Match.kickoff_at < kickoff_at,
                ((Match.home_team_id == team_id) | (Match.away_team_id == team_id)),
            )
            .order_by(Match.kickoff_at.desc())
            .limit(1)
        ).first()
        if match is None:
            return 14
        return max((kickoff_at.date() - match.kickoff_at.date()).days, 0)

    def _weighted_average(self, values: list[tuple[int | float, Decimal]], default: Decimal) -> Decimal:
        if not values:
            return default
        total_weight = sum(weight for _, weight in values)
        if total_weight <= 0:
            return default
        weighted_total = sum(Decimal(str(value)) * weight for value, weight in values)
        return (weighted_total / total_weight).quantize(Decimal("0.001"))

    def _data_quality_score(
        self,
        *,
        home: TeamRatingInternal,
        away: TeamRatingInternal,
        home_rank: dict[str, float] | None,
        away_rank: dict[str, float] | None,
        home_context: dict[str, float],
        away_context: dict[str, float],
        weather: WeatherSnapshot | None,
    ) -> float:
        score = Decimal("0.35")
        home_matches = Decimal(str((home.metadata_json or {}).get("finished_matches", 0)))
        away_matches = Decimal(str((away.metadata_json or {}).get("finished_matches", 0)))
        score += min(home_matches, Decimal("20")) / Decimal("40")
        score += min(away_matches, Decimal("20")) / Decimal("40")
        if home_rank is not None:
            score += Decimal("0.10")
        if away_rank is not None:
            score += Decimal("0.10")
        if home_context["lineup_confidence"] > 0:
            score += Decimal("0.05")
        if away_context["lineup_confidence"] > 0:
            score += Decimal("0.05")
        if home_context["injury_rows"] > 0:
            score += Decimal("0.025")
        if away_context["injury_rows"] > 0:
            score += Decimal("0.025")
        if weather is not None:
            score += Decimal("0.05")
        return float(min(score, Decimal("1.0")))

    def _team_context(self, match_id: int, team_id: int, kickoff_at: datetime) -> dict[str, float]:
        squad = self.db.scalars(
            select(SquadSnapshot)
            .where(SquadSnapshot.match_id == match_id, SquadSnapshot.team_id == team_id)
            .order_by(SquadSnapshot.captured_at.desc())
        ).first()
        injuries = self.db.scalars(
            select(InjuryNote)
            .where(
                InjuryNote.team_id == team_id,
                InjuryNote.updated_at <= kickoff_at + timedelta(days=1),
                InjuryNote.updated_at >= kickoff_at - timedelta(days=30),
            )
            .order_by(InjuryNote.updated_at.desc())
        ).all()
        active_players: set[str] = set()
        for note in injuries:
            if not self._is_injury_active(note.status):
                continue
            player_key = note.player_name.strip().lower()
            if player_key:
                active_players.add(player_key)
        return {
            "lineup_confidence": float(squad.confidence_score or 0) if squad else 0.0,
            "active_injuries": float(len(active_players)),
            "injury_rows": float(len(injuries)),
        }

    def _latest_weather(self, match_id: int) -> WeatherSnapshot | None:
        return self.db.scalars(
            select(WeatherSnapshot)
            .where(WeatherSnapshot.match_id == match_id)
            .order_by(WeatherSnapshot.captured_at.desc())
        ).first()

    def _weather_risk_score(self, weather: WeatherSnapshot | None) -> float:
        if weather is None:
            return 0.0
        score = 0.0
        precipitation = float(weather.precipitation_mm or 0)
        wind_speed = float(weather.wind_speed_kph or 0)
        temperature = float(weather.temperature_c or 18)
        if precipitation >= 2:
            score += 0.25
        if wind_speed >= 25:
            score += 0.25
        if temperature <= 2 or temperature >= 32:
            score += 0.20
        return min(score, 1.0)

    def _is_injury_active(self, status: str | None) -> bool:
        text = (status or "").strip().lower()
        if not text:
            return False
        return text not in {"fit", "available", "recovered", "okay", "ready"}

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import JSON


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), onupdate=func.now())


class Team(Base, TimestampMixin):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(primary_key=True)
    external_source: Mapped[str] = mapped_column(String(100), default="internal", nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    short_name: Mapped[str | None] = mapped_column(String(100))
    fifa_code: Mapped[str | None] = mapped_column(String(3), unique=True)
    confederation: Mapped[str | None] = mapped_column(String(50))
    is_host: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    aliases: Mapped[list[TeamAlias]] = relationship(back_populates="team", cascade="all, delete-orphan")
    players: Mapped[list[Player]] = relationship(back_populates="team")


class TeamAlias(Base, TimestampMixin):
    __tablename__ = "team_aliases"
    __table_args__ = (UniqueConstraint("alias_source", "alias_key", name="uq_team_alias_source_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False, index=True)
    alias_source: Mapped[str] = mapped_column(String(100), nullable=False)
    alias_key: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    alias_label: Mapped[str | None] = mapped_column(String(255))

    team: Mapped[Team] = relationship(back_populates="aliases")


class Competition(Base, TimestampMixin):
    __tablename__ = "competitions"

    id: Mapped[int] = mapped_column(primary_key=True)
    external_source: Mapped[str] = mapped_column(String(100), default="internal", nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255))
    code: Mapped[str | None] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    competition_type: Mapped[str] = mapped_column(String(50), nullable=False)
    gender: Mapped[str] = mapped_column(String(20), default="men", nullable=False)
    country: Mapped[str | None] = mapped_column(String(100))

    editions: Mapped[list[CompetitionEdition]] = relationship(back_populates="competition")


class CompetitionEdition(Base, TimestampMixin):
    __tablename__ = "competition_editions"
    __table_args__ = (UniqueConstraint("competition_id", "season_label", name="uq_competition_edition"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id"), nullable=False)
    season_label: Mapped[str] = mapped_column(String(50), nullable=False)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    host_country: Mapped[str | None] = mapped_column(String(255))
    format_name: Mapped[str | None] = mapped_column(String(255))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    competition: Mapped[Competition] = relationship(back_populates="editions")
    matches: Mapped[list[Match]] = relationship(back_populates="edition")
    simulation_runs: Mapped[list[SimulationRun]] = relationship(back_populates="edition")


class Match(Base, TimestampMixin):
    __tablename__ = "matches"

    id: Mapped[int] = mapped_column(primary_key=True)
    edition_id: Mapped[int] = mapped_column(ForeignKey("competition_editions.id"), nullable=False, index=True)
    external_source: Mapped[str] = mapped_column(String(100), default="internal", nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255))
    stage: Mapped[str] = mapped_column(String(100), nullable=False)
    group_name: Mapped[str | None] = mapped_column(String(50))
    matchday: Mapped[int | None] = mapped_column(Integer)
    kickoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    venue_name: Mapped[str | None] = mapped_column(String(255))
    venue_city: Mapped[str | None] = mapped_column(String(255))
    venue_country: Mapped[str | None] = mapped_column(String(255))
    home_team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    away_team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="scheduled", nullable=False)
    is_neutral_site: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    home_score_ft: Mapped[int | None] = mapped_column(Integer)
    away_score_ft: Mapped[int | None] = mapped_column(Integer)
    home_score_et: Mapped[int | None] = mapped_column(Integer)
    away_score_et: Mapped[int | None] = mapped_column(Integer)
    home_penalties: Mapped[int | None] = mapped_column(Integer)
    away_penalties: Mapped[int | None] = mapped_column(Integer)
    result_notes: Mapped[str | None] = mapped_column(Text)

    edition: Mapped[CompetitionEdition] = relationship(back_populates="matches")
    home_team: Mapped[Team] = relationship(foreign_keys=[home_team_id])
    away_team: Mapped[Team] = relationship(foreign_keys=[away_team_id])
    predictions: Mapped[list[Prediction]] = relationship(back_populates="match")
    odds_snapshots: Mapped[list[OddsSnapshot]] = relationship(back_populates="match")
    payout_snapshots: Mapped[list[PayoutSnapshot]] = relationship(back_populates="match")
    squad_snapshots: Mapped[list[SquadSnapshot]] = relationship(back_populates="match")
    feature_snapshots: Mapped[list[FeatureSnapshot]] = relationship(back_populates="match")
    weather_snapshots: Mapped[list[WeatherSnapshot]] = relationship(back_populates="match")


class TeamRankingFifa(Base):
    __tablename__ = "team_rankings_fifa"
    __table_args__ = (UniqueConstraint("team_id", "ranking_date", name="uq_team_rankings_fifa"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    ranking_date: Mapped[date] = mapped_column(Date, nullable=False)
    rank_position: Mapped[int] = mapped_column(Integer, nullable=False)
    ranking_points: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    movement: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    team: Mapped[Team] = relationship()


class TeamRatingInternal(Base):
    __tablename__ = "team_ratings_internal"
    __table_args__ = (UniqueConstraint("team_id", "rating_date", "model_name", name="uq_team_ratings_internal"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    rating_date: Mapped[date] = mapped_column(Date, nullable=False)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    overall_rating: Mapped[Decimal] = mapped_column(Numeric(8, 3), nullable=False)
    attack_rating: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    defense_rating: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    form_rating: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    rating_deviation: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    team: Mapped[Team] = relationship()


class InjuryNote(Base):
    __tablename__ = "injury_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False, index=True)
    player_name: Mapped[str] = mapped_column(String(255), nullable=False)
    player_external_id: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    expected_return_at: Mapped[date | None] = mapped_column(Date)
    severity: Mapped[str | None] = mapped_column(String(50))
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    note_text: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    team: Mapped[Team] = relationship()


class Player(Base, TimestampMixin):
    __tablename__ = "players"
    __table_args__ = (UniqueConstraint("external_source", "external_id", name="uq_player_source_external_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), index=True)
    external_source: Mapped[str] = mapped_column(String(100), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    position: Mapped[str | None] = mapped_column(String(50))
    birth_date: Mapped[date | None] = mapped_column(Date)
    nationality: Mapped[str | None] = mapped_column(String(100))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    team: Mapped[Team | None] = relationship(back_populates="players")
    status_snapshots: Mapped[list[PlayerStatusSnapshot]] = relationship(back_populates="player")
    event_stats: Mapped[list[PlayerMatchEventStat]] = relationship(back_populates="player")


class PlayerStatusSnapshot(Base):
    __tablename__ = "player_status_snapshots"
    __table_args__ = (
        UniqueConstraint("source_name", "player_external_id", "match_id", "captured_at", name="uq_player_status_snapshot"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"), index=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), index=True)
    match_id: Mapped[int | None] = mapped_column(ForeignKey("matches.id"), index=True)
    source_name: Mapped[str] = mapped_column(String(100), nullable=False)
    player_external_id: Mapped[str | None] = mapped_column(String(255))
    player_name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(255))
    expected_return_at: Mapped[date | None] = mapped_column(Date)
    is_available: Mapped[bool | None] = mapped_column(Boolean)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    player: Mapped[Player | None] = relationship(back_populates="status_snapshots")
    team: Mapped[Team | None] = relationship()
    match: Mapped[Match | None] = relationship()


class PlayerMatchEventStat(Base):
    __tablename__ = "player_match_event_stats"
    __table_args__ = (
        UniqueConstraint("source_name", "match_id", "player_external_id", "metric_name", name="uq_player_match_event_stat"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"), index=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), index=True)
    match_id: Mapped[int | None] = mapped_column(ForeignKey("matches.id"), index=True)
    source_name: Mapped[str] = mapped_column(String(100), nullable=False)
    player_external_id: Mapped[str | None] = mapped_column(String(255))
    player_name: Mapped[str | None] = mapped_column(String(255))
    metric_name: Mapped[str] = mapped_column(String(100), nullable=False)
    metric_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    metric_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    player: Mapped[Player | None] = relationship(back_populates="event_stats")
    team: Mapped[Team | None] = relationship()
    match: Mapped[Match | None] = relationship()


class SquadSnapshot(Base):
    __tablename__ = "squad_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), nullable=False)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    expected_lineup_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    bench_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    formation: Mapped[str | None] = mapped_column(String(50))
    confidence_score: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    match: Mapped[Match] = relationship(back_populates="squad_snapshots")
    team: Mapped[Team] = relationship()


class FeatureSnapshot(Base):
    __tablename__ = "feature_snapshots"
    __table_args__ = (
        UniqueConstraint("match_id", "feature_set_name", "feature_version", "generated_at", name="uq_feature_snapshots"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), nullable=False)
    feature_set_name: Mapped[str] = mapped_column(String(100), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(50), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    home_features_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    away_features_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    diff_features_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    match: Mapped[Match] = relationship(back_populates="feature_snapshots")


class WeatherSnapshot(Base):
    __tablename__ = "weather_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(100), default="open-meteo", nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    forecast_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    venue_query: Mapped[str | None] = mapped_column(String(255))
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    temperature_c: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    apparent_temperature_c: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    precipitation_mm: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    wind_speed_kph: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    weather_code: Mapped[int | None] = mapped_column(Integer)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    match: Mapped[Match] = relationship(back_populates="weather_snapshots")


class ModelVersion(Base):
    __tablename__ = "model_versions"
    __table_args__ = (UniqueConstraint("model_name", "version", name="uq_model_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[str] = mapped_column(String(100), nullable=False)
    task_type: Mapped[str] = mapped_column(String(50), nullable=False)
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    training_window_start: Mapped[date | None] = mapped_column(Date)
    training_window_end: Mapped[date | None] = mapped_column(Date)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    artifact_uri: Mapped[str | None] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    predictions: Mapped[list[Prediction]] = relationship(back_populates="model_version")
    simulation_runs: Mapped[list[SimulationRun]] = relationship(back_populates="model_version")


class Prediction(Base):
    __tablename__ = "predictions"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), nullable=False, index=True)
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"), nullable=False)
    prediction_scope: Mapped[str] = mapped_column(String(50), default="pre_match", nullable=False)
    predicted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    home_expected_goals: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    away_expected_goals: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    home_win_prob: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)
    draw_prob: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)
    away_win_prob: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)
    home_qualify_prob: Mapped[Decimal | None] = mapped_column(Numeric(6, 5))
    away_qualify_prob: Mapped[Decimal | None] = mapped_column(Numeric(6, 5))
    score_matrix_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    top_scorelines_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    explanations_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    calibration_version: Mapped[str | None] = mapped_column(String(100))
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    match: Mapped[Match] = relationship(back_populates="predictions")
    model_version: Mapped[ModelVersion] = relationship(back_populates="predictions")
    markets: Mapped[list[PredictionMarket]] = relationship(back_populates="prediction")
    recommendation_runs: Mapped[list[RecommendationRun]] = relationship(back_populates="prediction")


class PredictionMarket(Base):
    __tablename__ = "prediction_markets"
    __table_args__ = (UniqueConstraint("prediction_id", "play_type", "selection", name="uq_prediction_market"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_id: Mapped[int] = mapped_column(ForeignKey("predictions.id"), nullable=False)
    play_type: Mapped[str] = mapped_column(String(100), nullable=False)
    selection: Mapped[str] = mapped_column(String(100), nullable=False)
    model_probability: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    fair_odds: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    probability_source: Mapped[str] = mapped_column(String(50), default="derived", nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    prediction: Mapped[Prediction] = relationship(back_populates="markets")
    recommendations: Mapped[list[BetRecommendation]] = relationship(back_populates="prediction_market")


class OddsSnapshot(Base):
    __tablename__ = "odds_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), nullable=False, index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    provider: Mapped[str] = mapped_column(String(100), nullable=False)
    market_type: Mapped[str] = mapped_column(String(100), nullable=False)
    selection: Mapped[str] = mapped_column(String(100), nullable=False)
    line_value: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    odds_decimal: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    is_closing_line: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    match: Mapped[Match] = relationship(back_populates="odds_snapshots")


class PayoutSnapshot(Base):
    __tablename__ = "payout_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), nullable=False, index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    operator_name: Mapped[str] = mapped_column(String(100), default="sporttery", nullable=False)
    play_type: Mapped[str] = mapped_column(String(100), nullable=False)
    selection: Mapped[str] = mapped_column(String(100), nullable=False)
    payout_value: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    is_floating: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sale_cutoff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    match: Mapped[Match] = relationship(back_populates="payout_snapshots")


class RecommendationRun(Base):
    __tablename__ = "recommendation_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_label: Mapped[str] = mapped_column(String(255), nullable=False)
    prediction_id: Mapped[int] = mapped_column(ForeignKey("predictions.id"), nullable=False)
    bankroll_snapshot: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    prediction: Mapped[Prediction] = relationship(back_populates="recommendation_runs")
    recommendations: Mapped[list[BetRecommendation]] = relationship(back_populates="run")


class BetRecommendation(Base):
    __tablename__ = "bet_recommendations"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("recommendation_runs.id"), nullable=False)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), nullable=False)
    prediction_market_id: Mapped[int] = mapped_column(ForeignKey("prediction_markets.id"), nullable=False)
    payout_snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("payout_snapshots.id"))
    odds_snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("odds_snapshots.id"))
    model_probability: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    implied_probability: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    edge: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    expected_value: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False)
    stake_ratio: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    suggested_stake: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    confidence_band: Mapped[str] = mapped_column(String(20), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(20), nullable=False)
    rationale_json: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    block_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    run: Mapped[RecommendationRun] = relationship(back_populates="recommendations")
    prediction_market: Mapped[PredictionMarket] = relationship(back_populates="recommendations")
    match: Mapped[Match] = relationship()
    payout_snapshot: Mapped[PayoutSnapshot | None] = relationship()
    odds_snapshot: Mapped[OddsSnapshot | None] = relationship()


class BankrollLedger(Base):
    __tablename__ = "bankroll_ledger"

    id: Mapped[int] = mapped_column(primary_key=True)
    txn_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    txn_type: Mapped[str] = mapped_column(String(50), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), default="CNY", nullable=False)
    reference_type: Mapped[str | None] = mapped_column(String(50))
    reference_id: Mapped[int | None] = mapped_column(Integer)
    note_text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BetTicket(Base, TimestampMixin):
    __tablename__ = "bet_tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    placed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(50), default="manual", nullable=False)
    ticket_type: Mapped[str] = mapped_column(String(20), default="single", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    total_stake: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0"))
    expected_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    expected_roi: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    result_pnl: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    notes_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    items: Mapped[list[BetTicketItem]] = relationship(back_populates="ticket", cascade="all, delete-orphan")


class BetTicketItem(Base):
    __tablename__ = "bet_ticket_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("bet_tickets.id"), nullable=False)
    recommendation_id: Mapped[int] = mapped_column(ForeignKey("bet_recommendations.id"), nullable=False)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), nullable=False)
    play_type: Mapped[str] = mapped_column(String(100), nullable=False)
    selection: Mapped[str] = mapped_column(String(100), nullable=False)
    line_value: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    odds_taken: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    payout_taken: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    stake_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    result_status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    result_pnl: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    ticket: Mapped[BetTicket] = relationship(back_populates="items")
    recommendation: Mapped[BetRecommendation] = relationship()


class SimulationRun(Base):
    __tablename__ = "simulation_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    edition_id: Mapped[int] = mapped_column(ForeignKey("competition_editions.id"), nullable=False)
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"), nullable=False)
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    iterations: Mapped[int] = mapped_column(Integer, nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    edition: Mapped[CompetitionEdition] = relationship(back_populates="simulation_runs")
    model_version: Mapped[ModelVersion] = relationship(back_populates="simulation_runs")
    team_results: Mapped[list[SimulationTeamResult]] = relationship(back_populates="simulation_run")


class SimulationTeamResult(Base):
    __tablename__ = "simulation_team_results"
    __table_args__ = (UniqueConstraint("simulation_run_id", "team_id", name="uq_simulation_team_result"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    simulation_run_id: Mapped[int] = mapped_column(ForeignKey("simulation_runs.id"), nullable=False)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    group_finish_probs_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    advance_group_prob: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    round_of_32_prob: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    round_of_16_prob: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    quarterfinal_prob: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    semifinal_prob: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    final_prob: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    champion_prob: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    simulation_run: Mapped[SimulationRun] = relationship(back_populates="team_results")
    team: Mapped[Team] = relationship()


class ScoreEvaluationRun(Base):
    __tablename__ = "score_evaluation_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_label: Mapped[str] = mapped_column(String(255), nullable=False)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    variant_name: Mapped[str | None] = mapped_column(String(100))
    dataset_scope: Mapped[str] = mapped_column(String(100), nullable=False, default="fifa-world-cup")
    target_mode: Mapped[str] = mapped_column(String(50), nullable=False, default="full_time")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    match_results: Mapped[list[ScoreEvaluationMatchResult]] = relationship(
        back_populates="evaluation_run",
        cascade="all, delete-orphan",
    )


class ScoreEvaluationMatchResult(Base):
    __tablename__ = "score_evaluation_match_results"
    __table_args__ = (UniqueConstraint("run_id", "match_id", name="uq_score_evaluation_match_result"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("score_evaluation_runs.id"), nullable=False)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), nullable=False, index=True)
    competition_code: Mapped[str | None] = mapped_column(String(100))
    season_label: Mapped[str | None] = mapped_column(String(50))
    stage: Mapped[str | None] = mapped_column(String(100))
    actual_home_goals: Mapped[int] = mapped_column(Integer, nullable=False)
    actual_away_goals: Mapped[int] = mapped_column(Integer, nullable=False)
    predicted_home_goals: Mapped[int | None] = mapped_column(Integer)
    predicted_away_goals: Mapped[int | None] = mapped_column(Integer)
    predicted_home_win_prob: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    predicted_draw_prob: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    predicted_away_win_prob: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    predicted_top1_score: Mapped[str | None] = mapped_column(String(20))
    predicted_top1_probability: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    predicted_top3_scores_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    exact_hit: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    top3_hit: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    outcome_hit: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    total_goals_abs_error: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    home_goals_abs_error: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    away_goals_abs_error: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    rank_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    evaluation_run: Mapped[ScoreEvaluationRun] = relationship(back_populates="match_results")
    match: Mapped[Match] = relationship()


class ManualOverride(Base):
    __tablename__ = "manual_overrides"

    id: Mapped[int] = mapped_column(primary_key=True)
    target_type: Mapped[str] = mapped_column(String(50), nullable=False)
    target_id: Mapped[int] = mapped_column(Integer, nullable=False)
    field_name: Mapped[str] = mapped_column(String(100), nullable=False)
    old_value_json: Mapped[Any | None] = mapped_column(JSON)
    new_value_json: Mapped[Any] = mapped_column(JSON, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    operator_name: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SyncState(Base):
    __tablename__ = "sync_states"
    __table_args__ = (UniqueConstraint("source_name", "resource_key", name="uq_sync_state_source_resource"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_name: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_key: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="idle", nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cursor_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), onupdate=func.now())


class JobRun(Base):
    __tablename__ = "job_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error_text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class UnmatchedSyncRecord(Base):
    __tablename__ = "unmatched_sync_records"
    __table_args__ = (UniqueConstraint("source_name", "entity_type", "external_key", name="uq_unmatched_sync_record"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(100), nullable=False)
    external_key: Mapped[str] = mapped_column(String(255), nullable=False)
    resolution_status: Mapped[str] = mapped_column(String(50), default="open", nullable=False)
    note_text: Mapped[str | None] = mapped_column(Text)
    event_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    normalized_home_key: Mapped[str | None] = mapped_column(String(255))
    normalized_away_key: Mapped[str | None] = mapped_column(String(255))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    seen_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), onupdate=func.now())


class BacktestRun(Base):
    __tablename__ = "backtest_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_label: Mapped[str] = mapped_column(String(255), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    daily_results: Mapped[list[BacktestDailyResult]] = relationship(back_populates="backtest_run")


class BacktestDailyResult(Base):
    __tablename__ = "backtest_daily_results"
    __table_args__ = (UniqueConstraint("backtest_run_id", "result_date", name="uq_backtest_daily_results"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    backtest_run_id: Mapped[int] = mapped_column(ForeignKey("backtest_runs.id"), nullable=False)
    result_date: Mapped[date] = mapped_column(Date, nullable=False)
    stake_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    pnl_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    bet_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    backtest_run: Mapped[BacktestRun] = relationship(back_populates="daily_results")

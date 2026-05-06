from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_URL = f"sqlite:///{(BASE_DIR / 'worldcup_betting.db').as_posix()}"
DEFAULT_REPORTS_DIR = str((BASE_DIR / 'reports').resolve())


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "World Cup Betting Decision API"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    database_url: str = DEFAULT_DATABASE_URL
    database_pool_recycle_seconds: int = 1800
    create_tables_on_startup: bool = True
    app_seed_demo_data: bool = False
    run_scheduler_in_api: bool = False
    request_timeout_seconds: int = 20
    request_retry_attempts: int = 2
    request_retry_backoff_seconds: float = 0.75
    reports_dir: str = DEFAULT_REPORTS_DIR

    sync_matches_lookback_days: int = 14
    sync_matches_lookahead_days: int = 60
    espn_history_lookback_days: int = 540
    history_bootstrap_window_days: int = 60

    scheduler_timezone: str = "Asia/Shanghai"
    scheduler_matches_interval_minutes: int = 360
    scheduler_odds_interval_minutes: int = 30
    scheduler_payouts_interval_minutes: int = 30
    scheduler_weather_interval_minutes: int = 180
    scheduler_team_context_interval_minutes: int = 60
    scheduler_unmatched_maintenance_interval_minutes: int = 60
    scheduler_pipeline_interval_minutes: int = 30
    scheduler_rankings_hour: int = 5
    scheduler_rankings_minute: int = 0
    scheduler_backtest_hour: int = 7
    scheduler_backtest_minute: int = 0
    scheduler_backtest_search_hour: int = 6
    scheduler_backtest_search_minute: int = 30
    scheduler_score_evaluation_hour: int = 6
    scheduler_score_evaluation_minute: int = 45
    scheduler_data_source_audit_hour: int = 7
    scheduler_data_source_audit_minute: int = 5
    scheduler_readiness_hour: int = 7
    scheduler_readiness_minute: int = 30

    football_data_api_base_url: str = "https://api.football-data.org/v4"
    football_data_api_key: str | None = None
    football_data_competition_code: str = "WC"
    espn_api_base_url: str = "https://site.api.espn.com/apis/site/v2"
    espn_world_cup_league_slug: str = "fifa.world"
    espn_additional_league_slugs: str = "fifa.worldq.uefa,fifa.worldq.concacaf,fifa.worldq.conmebol,fifa.worldq.caf,fifa.worldq.afc,fifa.worldq.ofc,uefa.nations,concacaf.nations.league"

    odds_api_base_url: str = "https://api.the-odds-api.com/v4"
    odds_api_key: str | None = None
    odds_api_sport_key: str = "soccer_fifa_world_cup"
    odds_api_sport_keys: str | None = None
    odds_api_regions: str = "eu,uk"
    odds_api_markets: str = "h2h,totals,spreads"
    odds_api_bookmakers: str | None = None
    sporttery_api_base_url: str = "https://webapi.sporttery.cn/gateway/jc/football"
    sporttery_client_code: str = "3001"
    open_meteo_api_base_url: str = "https://api.open-meteo.com/v1"
    open_meteo_geocoding_base_url: str = "https://geocoding-api.open-meteo.com/v1"
    weather_sync_lookahead_days: int = 7
    open_meteo_forecast_days: int = 7
    api_football_api_base_url: str = "https://v3.football.api-sports.io"
    api_football_api_key: str | None = None
    api_football_timezone: str = "Asia/Shanghai"
    api_football_context_lookahead_days: int = 10
    sportmonks_api_base_url: str = "https://api.sportmonks.com/v3/football"
    sportmonks_api_token: str | None = None
    sportmonks_context_lookahead_days: int = 10
    footio_api_base_url: str = "https://api.foot.io"
    footio_api_key: str | None = None
    footio_context_lookahead_days: int = 10
    statsbomb_open_data_base_url: str = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
    statsbomb_open_data_enabled: bool = True
    openfootball_repo_api_url: str = "https://api.github.com/repos/openfootball/worldcup/contents"
    openfootball_repo_raw_base_url: str = "https://raw.githubusercontent.com/openfootball/worldcup/master"
    fjelstul_repo_raw_base_url: str = "https://raw.githubusercontent.com/jfjelstul/worldcup/master"
    rsssf_world_cup_url: str = "https://www.rsssf.org/tablesw/worldcup.html"

    fifa_rankings_url: str = "https://inside.fifa.com/en/fifa-world-ranking/men?dateId=id31"
    fifa_rankings_source_file: str | None = None
    elo_ratings_base_url: str = "https://www.eloratings.net"
    payout_source_file: str | None = None
    payout_fallback_to_odds: bool = True
    payout_provider_name: str = "synthetic"
    competition_scope_allowed_types: str = "world_cup,qualifier,nations_league,friendly"
    recommendation_min_edge: float = 0.02
    recommendation_min_expected_value: float = 0.03
    recommendation_kelly_fraction: float = 0.25
    recommendation_use_backtest_best_config: bool = True
    recommendation_backtest_min_bets: int = 5
    recommendation_max_price_age_minutes: int = 720
    recommendation_min_data_quality_score: float = 0.55
    recommendation_max_same_match_exposure: float = 0.03
    recommendation_max_scoreline_stake_ratio: float = 0.005
    recommendation_allowed_play_types: str = "win_draw_loss,total_goals,handicap_1x2"
    recommendation_preferred_model_names: str = "internal-score-v1,market-bootstrap"
    recommendation_price_age_critical_window_hours: int = 6
    recommendation_price_age_near_window_hours: int = 48
    recommendation_price_age_mid_window_hours: int = 168
    recommendation_price_age_critical_horizon_minutes: int = 120
    recommendation_price_age_near_horizon_minutes: int = 240
    recommendation_price_age_mid_horizon_minutes: int = 720
    recommendation_price_age_long_horizon_minutes: int = 2880
    monitoring_alert_price_coverage_warn: float = 0.35
    monitoring_alert_price_coverage_fail: float = 0.20
    monitoring_price_coverage_window_hours: int = 72
    monitoring_alert_prediction_coverage_warn: float = 0.80
    monitoring_alert_prediction_coverage_fail: float = 0.60
    monitoring_alert_unmatched_warn: int = 25
    monitoring_alert_unmatched_fail: int = 100
    backtest_min_edge: float = 0.02
    backtest_kelly_fraction: float = 0.25
    backtest_max_stake_ratio: float = 0.02
    backtest_search_min_edges: str = "0.01,0.02,0.03,0.04"
    backtest_search_kelly_fractions: str = "0.10,0.25,0.50"
    backtest_search_max_stake_caps: str = "0.01,0.02,0.03"
    score_eval_default_model_name: str = "internal-score-v1"
    score_eval_default_dataset_scope: str = "fifa-world-cup-men-clean"
    score_eval_default_target_mode: str = "full_time"
    score_eval_default_limit_matches: int | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()

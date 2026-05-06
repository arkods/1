from __future__ import annotations

from dataclasses import asdict, dataclass

from sqlalchemy.orm import Session

from sqlalchemy import select

from app.db.models import Competition, CompetitionEdition
from app.services.match_model_service import MatchModelService, MatchModelSummary
from app.services.prediction_bootstrap_service import PredictionBootstrapService, PredictionBootstrapSummary
from app.services.rating_feature_service import FeatureGenerationSummary, RatingFeatureService, RatingRebuildSummary
from app.services.recommendation_service import RecommendationService, RecommendationSummary
from app.services.simulation_service import SimulationService, SimulationSummary


@dataclass
class PipelineSummary:
    rating: RatingRebuildSummary
    features: FeatureGenerationSummary
    model: MatchModelSummary
    prediction: PredictionBootstrapSummary
    recommendation: RecommendationSummary
    simulation: dict | None

    def to_dict(self) -> dict:
        return {
            "rating": asdict(self.rating),
            "features": asdict(self.features),
            "model": asdict(self.model),
            "prediction": asdict(self.prediction),
            "recommendation": asdict(self.recommendation),
            "simulation": self.simulation,
        }


class PipelineService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def refresh_market_pipeline(self) -> PipelineSummary:
        rating_service = RatingFeatureService(self.db)
        rating_summary = rating_service.rebuild_ratings()
        feature_summary = rating_service.generate_feature_snapshots()
        model_summary = MatchModelService(self.db).refresh_predictions()
        prediction_summary = PredictionBootstrapService(self.db).refresh_from_market_odds()
        recommendation_summary = RecommendationService(self.db).refresh()

        simulation_payload = None
        edition = self.db.scalars(
            select(CompetitionEdition)
            .join(Competition, CompetitionEdition.competition_id == Competition.id)
            .where(Competition.code == "fifa-world-cup")
            .order_by(CompetitionEdition.start_date.desc())
        ).first()
        if edition is not None:
            try:
                simulation_summary = SimulationService(self.db).run_for_edition(edition.id, iterations=500)
                simulation_payload = {
                    "simulation_run_id": simulation_summary.simulation_run_id,
                    "iterations": simulation_summary.iterations,
                    "teams_written": simulation_summary.teams_written,
                }
            except ValueError:
                simulation_payload = None

        return PipelineSummary(
            rating=rating_summary,
            features=feature_summary,
            model=model_summary,
            prediction=prediction_summary,
            recommendation=recommendation_summary,
            simulation=simulation_payload,
        )

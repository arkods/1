from fastapi import APIRouter

from app.api.routes import admin, backtests, bankroll, bets, health, jobs, matches, predictions, rankings, score_evals, simple_dashboard, tournaments

api_router = APIRouter()
api_router.include_router(health.router, tags=["Health"])
api_router.include_router(simple_dashboard.router, prefix="/simple", tags=["SimpleDashboard"])
api_router.include_router(score_evals.router, prefix="/score-evals", tags=["ScoreEvals"])
api_router.include_router(jobs.router, prefix="/jobs", tags=["Jobs"])
api_router.include_router(admin.router, prefix="/admin", tags=["Admin"])
api_router.include_router(matches.router, prefix="/matches", tags=["Matches"])
api_router.include_router(predictions.router, prefix="/predictions", tags=["Predictions"])
api_router.include_router(rankings.router, prefix="/rankings", tags=["Rankings"])
api_router.include_router(tournaments.router, prefix="/tournaments", tags=["Tournaments"])
api_router.include_router(backtests.router, prefix="/backtests", tags=["Backtests"])
api_router.include_router(bankroll.router, prefix="/bankroll", tags=["Bankroll"])
api_router.include_router(bets.router, prefix="/bets", tags=["Bets"])

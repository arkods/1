from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from threading import Thread
from typing import Any, Callable

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.core.config import Settings, get_settings
from app.db.models import (
    Competition,
    CompetitionEdition,
    FeatureSnapshot,
    JobRun,
    Match,
    ModelVersion,
    Prediction,
    ScoreEvaluationRun,
    Team,
)
from app.db.session import SessionLocal


class SimpleDashboardService:
    SIMPLE_REFRESH_JOB = "simple_refresh"
    REFRESH_STEPS: list[tuple[str, str]] = [
        ("sync_matches", "同步世界杯赛程"),
        ("sync_rankings", "同步球队强度"),
        ("rebuild_ratings", "重建球队评分"),
        ("generate_features", "生成赛前特征"),
        ("generate_predictions", "生成比分预测"),
        ("score_evaluation", "更新历史成功率"),
    ]
    TEAM_NAME_ZH: dict[str, str] = {
        "Algeria": "阿尔及利亚",
        "Argentina": "阿根廷",
        "Australia": "澳大利亚",
        "Austria": "奥地利",
        "Belgium": "比利时",
        "Bosnia and Herzegovina": "波黑",
        "Brazil": "巴西",
        "Canada": "加拿大",
        "Cape Verde": "佛得角",
        "Colombia": "哥伦比亚",
        "Congo DR": "刚果（金）",
        "Croatia": "克罗地亚",
        "Curacao": "库拉索",
        "Czech Republic": "捷克",
        "Ecuador": "厄瓜多尔",
        "Egypt": "埃及",
        "England": "英格兰",
        "France": "法国",
        "Ghana": "加纳",
        "Haiti": "海地",
        "Iran": "伊朗",
        "Iraq": "伊拉克",
        "Ivory Coast": "科特迪瓦",
        "Japan": "日本",
        "Jordan": "约旦",
        "Mexico": "墨西哥",
        "Morocco": "摩洛哥",
        "Netherlands": "荷兰",
        "New Zealand": "新西兰",
        "Norway": "挪威",
        "Panama": "巴拿马",
        "Paraguay": "巴拉圭",
        "Portugal": "葡萄牙",
        "Qatar": "卡塔尔",
        "Round of 32 1 Winner": "三十二强第1场胜者",
        "Saudi Arabia": "沙特阿拉伯",
        "Scotland": "苏格兰",
        "Senegal": "塞内加尔",
        "South Africa": "南非",
        "South Korea": "韩国",
        "Spain": "西班牙",
        "Sweden": "瑞典",
        "Switzerland": "瑞士",
        "Third Place Group A/B/C/D/F": "A/B/C/D/F组第三名",
        "Tunisia": "突尼斯",
        "Türkiye": "土耳其",
        "United States": "美国",
        "Uruguay": "乌拉圭",
        "Uzbekistan": "乌兹别克斯坦",
        "West Germany": "西德",
    }
    TEAM_CODE_ZH: dict[str, str] = {
        "3RD": "小组第三名",
        "GAW": "A组第一",
        "GA2": "A组第二",
        "GBW": "B组第一",
        "GB2": "B组第二",
        "GCW": "C组第一",
        "GC2": "C组第二",
        "GDW": "D组第一",
        "GD2": "D组第二",
        "GEW": "E组第一",
        "GE2": "E组第二",
        "GFW": "F组第一",
        "GF2": "F组第二",
        "GGW": "G组第一",
        "GG2": "G组第二",
        "GHW": "H组第一",
        "GH2": "H组第二",
        "GIW": "I组第一",
        "GI2": "I组第二",
        "GJW": "J组第一",
        "GJ2": "J组第二",
        "GKW": "K组第一",
        "GK2": "K组第二",
        "GLW": "L组第一",
        "GL2": "L组第二",
        "RD32": "三十二强待定",
    }

    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()

    def get_stats(self) -> dict[str, Any]:
        latest_eval = self.db.scalars(
            select(ScoreEvaluationRun)
            .where(
                ScoreEvaluationRun.model_name == self.settings.score_eval_default_model_name,
                ScoreEvaluationRun.dataset_scope == self.settings.score_eval_default_dataset_scope,
            )
            .order_by(ScoreEvaluationRun.started_at.desc())
        ).first()
        if latest_eval is None:
            latest_eval = self.db.scalars(
                select(ScoreEvaluationRun).order_by(ScoreEvaluationRun.started_at.desc())
            ).first()

        latest_refresh = self.db.scalars(
            select(JobRun)
            .where(JobRun.job_name == self.SIMPLE_REFRESH_JOB, JobRun.status == "success")
            .order_by(JobRun.finished_at.desc())
        ).first()

        metrics = latest_eval.metrics_json if latest_eval is not None else {}
        return {
            "exactHitRate": self._number(metrics.get("exact_hit_rate")),
            "top3HitRate": self._number(metrics.get("top3_hit_rate")),
            "outcomeHitRate": self._number(metrics.get("outcome_hit_rate")),
            "matchesEvaluated": int(metrics.get("matches_evaluated", 0) or 0),
            "lastEvaluatedAt": latest_eval.ended_at if latest_eval is not None else None,
            "lastRefreshAt": latest_refresh.finished_at if latest_refresh is not None else None,
        }

    def list_future_matches(self, limit: int = 128) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        home_team = aliased(Team)
        away_team = aliased(Team)
        match_rows = self.db.execute(
            select(
                Match.id,
                Match.kickoff_at,
                Match.stage,
                Match.group_name,
                home_team.name.label("home_name"),
                home_team.fifa_code.label("home_code"),
                away_team.name.label("away_name"),
                away_team.fifa_code.label("away_code"),
            )
            .join(CompetitionEdition, Match.edition_id == CompetitionEdition.id)
            .join(Competition, CompetitionEdition.competition_id == Competition.id)
            .join(home_team, Match.home_team_id == home_team.id)
            .join(away_team, Match.away_team_id == away_team.id)
            .where(Competition.competition_type == "world_cup", Match.kickoff_at >= now)
            .order_by(Match.kickoff_at.asc(), Match.id.asc())
            .limit(limit)
        ).all()

        if not match_rows:
            return []

        match_ids = [row.id for row in match_rows]
        prediction_map = self._load_prediction_map(match_ids)

        items: list[dict[str, Any]] = []
        for row in match_rows:
            prediction = prediction_map.get(row.id)
            top_scores = prediction.top_scorelines_json if prediction is not None else []
            items.append(
                {
                    "matchId": row.id,
                    "kickoffAt": row.kickoff_at,
                    "stage": row.stage,
                    "groupName": row.group_name,
                    "homeTeam": {
                        "name": self._team_name_zh(row.home_name, row.home_code),
                        "fifaCode": row.home_code,
                    },
                    "awayTeam": {
                        "name": self._team_name_zh(row.away_name, row.away_code),
                        "fifaCode": row.away_code,
                    },
                    "predictedScore": top_scores[0].get("score") if top_scores else None,
                    "predictedAt": prediction.predicted_at if prediction is not None else None,
                    "predictionStatus": "ready" if top_scores else "missing",
                    "hasReason": prediction is not None,
                }
            )

        return items

    def get_match_reason(self, match_id: int) -> dict[str, Any]:
        home_team = aliased(Team)
        away_team = aliased(Team)
        row = self.db.execute(
            select(
                Match.id,
                Match.kickoff_at,
                Match.stage,
                Match.group_name,
                home_team.name.label("home_name"),
                home_team.fifa_code.label("home_code"),
                away_team.name.label("away_name"),
                away_team.fifa_code.label("away_code"),
            )
            .join(CompetitionEdition, Match.edition_id == CompetitionEdition.id)
            .join(Competition, CompetitionEdition.competition_id == Competition.id)
            .join(home_team, Match.home_team_id == home_team.id)
            .join(away_team, Match.away_team_id == away_team.id)
            .where(Match.id == match_id, Competition.competition_type == "world_cup")
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Match not found")

        prediction = self._load_prediction_map([match_id]).get(match_id)
        if prediction is None:
            raise HTTPException(status_code=404, detail="Prediction not found")

        snapshot = self._latest_feature_snapshot(match_id)
        top_scores = prediction.top_scorelines_json or []
        predicted_score = top_scores[0].get("score") if top_scores else None
        predicted_probability = self._number(top_scores[0].get("probability")) if top_scores else None
        outcome = {
            "homeWin": self._number(prediction.home_win_prob) or 0.0,
            "draw": self._number(prediction.draw_prob) or 0.0,
            "awayWin": self._number(prediction.away_win_prob) or 0.0,
        }
        top_scorelines = [
            {
                "score": item.get("score") or "--",
                "probability": self._number(item.get("probability")) or 0.0,
            }
            for item in top_scores[:5]
        ]
        reasons = self._build_reason_items(snapshot, prediction)
        confidence_label = self._confidence_label(top_scorelines)
        summary = self._build_reason_summary(
            home_name=self._team_name_zh(row.home_name, row.home_code),
            away_name=self._team_name_zh(row.away_name, row.away_code),
            predicted_score=predicted_score,
            predicted_probability=predicted_probability,
            top_scorelines=top_scorelines,
            outcome=outcome,
        )

        return {
            "matchId": row.id,
            "kickoffAt": row.kickoff_at,
            "stage": row.stage,
            "groupName": row.group_name,
            "homeTeam": {
                "name": self._team_name_zh(row.home_name, row.home_code),
                "fifaCode": row.home_code,
            },
            "awayTeam": {
                "name": self._team_name_zh(row.away_name, row.away_code),
                "fifaCode": row.away_code,
            },
            "predictedScore": predicted_score,
            "predictedProbability": predicted_probability,
            "predictedAt": prediction.predicted_at,
            "homeExpectedGoals": self._number(prediction.home_expected_goals),
            "awayExpectedGoals": self._number(prediction.away_expected_goals),
            "outcomeProbabilities": outcome,
            "topScorelines": top_scorelines,
            "reasons": reasons,
            "summary": summary,
            "confidenceLabel": confidence_label,
        }

    def start_refresh(self) -> dict[str, Any]:
        existing = self.db.scalars(
            select(JobRun)
            .where(JobRun.job_name == self.SIMPLE_REFRESH_JOB, JobRun.status == "running")
            .order_by(JobRun.started_at.desc())
        ).first()
        if existing is not None:
            details = existing.details_json or {}
            return {
                "refreshJobId": existing.id,
                "status": existing.status,
                "message": details.get("message") or "后台正在刷新比分预测",
                "startedAt": existing.started_at,
                "alreadyRunning": True,
            }

        job = JobRun(
            job_name=self.SIMPLE_REFRESH_JOB,
            status="running",
            started_at=datetime.now(timezone.utc),
            details_json=self._initial_refresh_details(),
        )
        self.db.add(job)
        self.db.commit()
        self.db.refresh(job)

        thread = Thread(
            target=self._run_refresh_job,
            args=(job.id, self.settings),
            daemon=True,
            name=f"simple-refresh-{job.id}",
        )
        thread.start()

        details = job.details_json or {}
        return {
            "refreshJobId": job.id,
            "status": job.status,
            "message": details.get("message") or "已开始刷新比分预测",
            "startedAt": job.started_at,
            "alreadyRunning": False,
        }

    def get_refresh_status(self, refresh_job_id: int) -> dict[str, Any]:
        job = self.db.get(JobRun, refresh_job_id)
        if job is None or job.job_name != self.SIMPLE_REFRESH_JOB:
            raise HTTPException(status_code=404, detail="Refresh job not found")
        details = job.details_json or {}
        return {
            "refreshJobId": job.id,
            "status": job.status,
            "message": details.get("message") or "",
            "progress": float(details.get("progress", 0.0) or 0.0),
            "currentStep": details.get("currentStep"),
            "startedAt": job.started_at,
            "finishedAt": job.finished_at,
            "updatedMatches": int(details.get("updatedMatches", 0) or 0),
            "totalMatches": int(details.get("totalMatches", 0) or 0),
            "steps": details.get("steps") or [],
        }

    def _load_prediction_map(self, match_ids: list[int]) -> dict[int, Prediction]:
        prediction_rows = self.db.execute(
            select(Prediction, ModelVersion.model_name)
            .join(ModelVersion, Prediction.model_version_id == ModelVersion.id)
            .where(Prediction.match_id.in_(match_ids), Prediction.is_current.is_(True))
            .order_by(Prediction.match_id.asc(), Prediction.predicted_at.desc(), Prediction.id.desc())
        ).all()

        preferred_model_name = self.settings.score_eval_default_model_name
        best_by_match: dict[int, tuple[int, datetime, Prediction]] = {}
        for prediction, model_name in prediction_rows:
            if not prediction.top_scorelines_json:
                continue
            rank = 0 if model_name == preferred_model_name else 1
            current = best_by_match.get(prediction.match_id)
            candidate = (rank, prediction.predicted_at, prediction)
            if current is None or candidate[0] < current[0] or (
                candidate[0] == current[0] and candidate[1] > current[1]
            ):
                best_by_match[prediction.match_id] = candidate

        return {match_id: item[2] for match_id, item in best_by_match.items()}

    def _latest_feature_snapshot(self, match_id: int) -> FeatureSnapshot | None:
        return self.db.scalars(
            select(FeatureSnapshot)
            .where(FeatureSnapshot.match_id == match_id)
            .order_by(FeatureSnapshot.generated_at.desc())
        ).first()

    def _initial_refresh_details(self) -> dict[str, Any]:
        return {
            "progress": 0.0,
            "message": "等待开始刷新",
            "currentStep": None,
            "updatedMatches": 0,
            "totalMatches": 0,
            "steps": [
                {"key": key, "label": label, "status": "pending", "result": None}
                for key, label in self.REFRESH_STEPS
            ],
        }

    @classmethod
    def _run_refresh_job(cls, refresh_job_id: int, settings: Settings) -> None:
        from app.services.match_model_service import MatchModelService
        from app.services.rating_feature_service import RatingFeatureService
        from app.services.score_evaluation_service import ScoreEvaluationConfig, ScoreEvaluationService
        from app.services.sync.fifa_ranking_sync_service import FifaRankingSyncService
        from app.services.sync.football_data_sync_service import FootballDataSyncService

        with SessionLocal() as db:
            service = cls(db, settings)
            job = db.get(JobRun, refresh_job_id)
            if job is None:
                return

            details = job.details_json or service._initial_refresh_details()
            try:
                date_from = date.today() - timedelta(days=settings.sync_matches_lookback_days)
                date_to = date.today() + timedelta(days=settings.sync_matches_lookahead_days)
                rating_service = RatingFeatureService(db)
                callbacks: list[tuple[str, Callable[[], dict[str, Any]]]] = [
                    (
                        "sync_matches",
                        lambda: asdict(
                            FootballDataSyncService(db, settings).sync_world_cup_matches_only(date_from, date_to)
                        ),
                    ),
                    (
                        "sync_rankings",
                        lambda: asdict(FifaRankingSyncService(db, settings.fifa_rankings_source_file).sync()),
                    ),
                    ("rebuild_ratings", lambda: asdict(rating_service.rebuild_ratings())),
                    ("generate_features", lambda: asdict(rating_service.generate_feature_snapshots())),
                    ("generate_predictions", lambda: asdict(MatchModelService(db).refresh_predictions())),
                    (
                        "score_evaluation",
                        lambda: asdict(
                            ScoreEvaluationService(db, settings).run_and_write_report(
                                ScoreEvaluationConfig(
                                    model_name=settings.score_eval_default_model_name,
                                    dataset_scope=settings.score_eval_default_dataset_scope,
                                    target_mode=settings.score_eval_default_target_mode,
                                    limit_matches=settings.score_eval_default_limit_matches,
                                )
                            )
                        ),
                    ),
                ]

                total_steps = len(callbacks)
                for index, (step_key, callback) in enumerate(callbacks, start=1):
                    details["currentStep"] = step_key
                    service._mark_step(details, step_key, "running", None)
                    service._persist_job(job, details, f"正在执行：{service._step_label(step_key)}")
                    result = callback()
                    service._mark_step(details, step_key, "success", result)
                    details["progress"] = index / total_steps
                    updated_matches, total_matches = service._future_match_prediction_counts()
                    details["updatedMatches"] = updated_matches
                    details["totalMatches"] = total_matches
                    service._persist_job(job, details, f"已完成：{service._step_label(step_key)}")

                job.status = "success"
                job.finished_at = datetime.now(timezone.utc)
                details["progress"] = 1.0
                details["currentStep"] = callbacks[-1][0] if callbacks else None
                details["message"] = "刷新完成"
                job.details_json = details
                db.add(job)
                db.commit()
            except Exception as exc:
                failing_step = details.get("currentStep")
                if failing_step:
                    service._mark_step(details, failing_step, "failed", {"error": str(exc)})
                job.status = "failed"
                job.finished_at = datetime.now(timezone.utc)
                details["message"] = f"刷新失败：{exc}"
                job.details_json = details
                job.error_text = str(exc)
                db.add(job)
                db.commit()

    def _persist_job(self, job: JobRun, details: dict[str, Any], message: str) -> None:
        job.details_json = {
            **details,
            "message": message,
        }
        self.db.add(job)
        self.db.commit()
        self.db.refresh(job)

    def _mark_step(self, details: dict[str, Any], step_key: str, status: str, result: dict | None) -> None:
        steps = details.get("steps") or []
        for step in steps:
            if step.get("key") == step_key:
                step["status"] = status
                if result is not None:
                    step["result"] = result
                break
        details["steps"] = steps

    def _step_label(self, step_key: str) -> str:
        for key, label in self.REFRESH_STEPS:
            if key == step_key:
                return label
        return step_key

    def _future_match_prediction_counts(self) -> tuple[int, int]:
        matches = self.list_future_matches(limit=256)
        total_matches = len(matches)
        updated_matches = sum(1 for item in matches if item["predictionStatus"] == "ready")
        return updated_matches, total_matches

    def _build_reason_items(self, snapshot: FeatureSnapshot | None, prediction: Prediction) -> list[dict[str, Any]]:
        if snapshot is None:
            return [
                {
                    "title": "解释数据不足",
                    "direction": "neutral",
                    "impactScore": 0.2,
                    "detail": "当前缺少最新特征快照，只能基于比分概率给出有限说明。",
                }
            ]

        diff = snapshot.diff_features_json or {}
        home_xg = self._number(prediction.home_expected_goals) or 0.0
        away_xg = self._number(prediction.away_expected_goals) or 0.0
        total_xg = home_xg + away_xg
        items: list[dict[str, Any]] = []

        items.append(
            self._reason_entry(
                title="整体实力对比",
                value=self._number(diff.get("elo_diff")) or 0.0,
                scale=120.0,
                detail_home="主队 Elo 更高，基础胜率略占优。",
                detail_away="客队 Elo 更高，基础胜率略占优。",
                detail_neutral="两队 Elo 接近，实力层面没有明显倾斜。",
            )
        )
        items.append(
            self._reason_entry(
                title="近期状态",
                value=self._number(diff.get("recent_ppm_diff")) or 0.0,
                scale=0.8,
                detail_home="主队近期拿分效率更好，比赛走势更容易向主队倾斜。",
                detail_away="客队近期拿分效率更好，比赛走势更容易向客队倾斜。",
                detail_neutral="两队近期拿分效率接近，状态差异有限。",
            )
        )
        items.append(
            self._reason_entry(
                title="攻防结构",
                value=(self._number(diff.get("attack_diff")) or 0.0) + (self._number(diff.get("defense_diff")) or 0.0),
                scale=0.55,
                detail_home="主队进攻和防守综合指标略好，更容易守住小胜比分。",
                detail_away="客队进攻和防守综合指标略好，更容易守住小胜比分。",
                detail_neutral="两队攻防指标接近，比分更容易落在一球范围内。",
            )
        )

        low_scoring = total_xg <= 2.45
        items.append(
            {
                "title": "总进球预期",
                "direction": "neutral",
                "impactScore": min(max(abs(total_xg - 2.4) / 1.2, 0.18), 0.95),
                "detail": (
                    f"两队合计预期进球约 {total_xg:.2f}，整体偏低，低比分更集中。"
                    if low_scoring
                    else f"两队合计预期进球约 {total_xg:.2f}，比赛开放度更高，不止一球的可能性更大。"
                ),
            }
        )

        if (self._number(diff.get("stage_is_knockout")) or 0.0) > 0:
            items.append(
                {
                    "title": "淘汰赛阶段",
                    "direction": "neutral",
                    "impactScore": 0.52,
                    "detail": "淘汰赛通常更保守，模型会适当压低总进球预期，因此 1:0、1:1、0:1 这类比分更常见。",
                }
            )

        data_quality = self._number(diff.get("data_quality_score")) or 0.0
        items.append(
            {
                "title": "数据完整度",
                "direction": "neutral",
                "impactScore": max(min(data_quality, 1.0), 0.12),
                "detail": (
                    f"当前数据完整度约 {data_quality:.2f}，结论可参考，但需要结合临场信息。"
                    if data_quality < 0.6
                    else f"当前数据完整度约 {data_quality:.2f}，解释结论相对稳定。"
                ),
            }
        )
        return items

    def _reason_entry(
        self,
        *,
        title: str,
        value: float,
        scale: float,
        detail_home: str,
        detail_away: str,
        detail_neutral: str,
    ) -> dict[str, Any]:
        if value > 0.01:
            return {
                "title": title,
                "direction": "home",
                "impactScore": min(max(abs(value) / scale, 0.14), 0.95),
                "detail": detail_home,
            }
        if value < -0.01:
            return {
                "title": title,
                "direction": "away",
                "impactScore": min(max(abs(value) / scale, 0.14), 0.95),
                "detail": detail_away,
            }
        return {
            "title": title,
            "direction": "neutral",
            "impactScore": 0.16,
            "detail": detail_neutral,
        }

    def _confidence_label(self, top_scorelines: list[dict[str, Any]]) -> str:
        if not top_scorelines:
            return "暂无可解释结论"
        top1 = self._number(top_scorelines[0].get("probability")) or 0.0
        top2 = self._number(top_scorelines[1].get("probability")) or 0.0 if len(top_scorelines) > 1 else 0.0
        gap = top1 - top2
        if gap >= 0.035:
            return "高置信度"
        if gap >= 0.015:
            return "中等置信度"
        return "低置信度"

    def _build_reason_summary(
        self,
        *,
        home_name: str,
        away_name: str,
        predicted_score: str | None,
        predicted_probability: float | None,
        top_scorelines: list[dict[str, Any]],
        outcome: dict[str, float],
    ) -> str:
        if predicted_score is None:
            return "当前还没有可展示的比分预测。"
        top2 = top_scorelines[1] if len(top_scorelines) > 1 else None
        predicted_probability_text = (
            f"{predicted_probability * 100:.1f}%"
            if predicted_probability is not None
            else "--"
        )
        outcome_label = max(
            (
                ("主胜", outcome.get("homeWin", 0.0)),
                ("平局", outcome.get("draw", 0.0)),
                ("客胜", outcome.get("awayWin", 0.0)),
            ),
            key=lambda item: item[1],
        )[0]
        if top2 is None:
            return f"{home_name}对阵{away_name}当前最高概率比分是 {predicted_score}，模型整体更偏向{outcome_label}。"

        top2_score = top2.get("score") or "--"
        top2_prob = self._number(top2.get("probability")) or 0.0
        gap = (predicted_probability or 0.0) - top2_prob
        if gap < 0.015:
            return (
                f"{home_name}对阵{away_name}当前最高概率比分是 {predicted_score}，概率约 {predicted_probability_text}。"
                f" 但它与 {top2_score} 的差距很小，属于接近分布，判断要结合临场信息。"
            )
        return (
            f"{home_name}对阵{away_name}当前最高概率比分是 {predicted_score}，概率约 {predicted_probability_text}。"
            f" 模型整体更偏向{outcome_label}，且该比分相对 {top2_score} 有一定优势。"
        )

    def _team_name_zh(self, name: str | None, fifa_code: str | None) -> str:
        if fifa_code and fifa_code in self.TEAM_CODE_ZH:
            return self.TEAM_CODE_ZH[fifa_code]
        if name and name in self.TEAM_NAME_ZH:
            return self.TEAM_NAME_ZH[name]
        return name or fifa_code or "待定"

    def _number(self, value: Any) -> float | None:
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

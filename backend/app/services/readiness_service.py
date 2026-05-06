from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.services.coverage_gap_report_service import CoverageGapReportService
from app.services.display import label_readiness_check, label_status
from app.services.monitoring_service import MonitoringService


class ReadinessService:
    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()

    def build_snapshot(self) -> dict[str, Any]:
        monitoring_service = MonitoringService(self.db, self.settings)
        monitoring = monitoring_service.build_summary(unmatched_preview_limit=5)
        freshness = monitoring["freshness"]
        coverage = monitoring["coverage"]
        recommendation = monitoring["recommendation"]
        latest_backtest = monitoring["latestBacktest"]
        latest_score_eval = monitoring["latestScoreEval"]
        alerts = monitoring.get("alerts", [])

        stale_sources = [item for item in freshness if item["isStale"]]
        critical_stale = [
            item
            for item in stale_sources
            if monitoring_service.is_critical_freshness_state(item["sourceName"], item["resourceKey"])
        ]
        open_unmatched = sum(item["openCount"] for item in monitoring["unmatched"])

        checks = [
            self._freshness_check(stale_sources=stale_sources, critical_stale=critical_stale),
            self._prediction_coverage_check(coverage["predictionCoverageRate"], coverage["upcomingMatches"]),
            self._price_coverage_check(
                coverage["priceCoverageRate"],
                coverage["upcomingMatchesWithH2HPrice"],
                coverage.get("priceCoverageWindowMatches", coverage["upcomingMatches"]),
            ),
            self._source_coverage_check(coverage["matchesWithStalePrice"], coverage["upcomingMatches"]),
            self._unmatched_check(open_unmatched),
            self._backtest_check(latest_backtest),
            self._score_eval_check(latest_score_eval),
            self._recommendation_check(recommendation),
            self._alerting_check(alerts),
        ]

        fail_count = sum(1 for item in checks if item["status"] == "fail")
        warn_count = sum(1 for item in checks if item["status"] == "warn")
        critical_fail = any(item["key"] in {"freshness", "prediction_coverage", "price_coverage", "backtest", "score_eval"} and item["status"] == "fail" for item in checks)

        if critical_fail or fail_count >= 2:
            overall_status = "blocked"
            headline = "自动链路仍在运行，但当前系统尚未达到可稳定投放的阈值。"
        elif fail_count == 1 or warn_count > 0:
            overall_status = "warning"
            headline = "自动链路可用，但价格覆盖、来源时效或推荐流转仍有明显缺口。"
        else:
            overall_status = "ready"
            headline = "自动更新链路健康，当前已满足基础覆盖和推荐流转要求。"

        return {
            "generatedAt": datetime.now(timezone.utc),
            "overallStatus": overall_status,
            "overallStatusLabel": label_status(overall_status),
            "headline": headline,
            "checks": checks,
            "metrics": {
                "staleSources": len(stale_sources),
                "criticalStaleSources": len(critical_stale),
                "openUnmatched": open_unmatched,
                "predictionCoverageRate": coverage["predictionCoverageRate"],
                "priceCoverageRate": coverage["priceCoverageRate"],
                "stalePriceMatches": coverage["matchesWithStalePrice"],
                "activeRecommendations": recommendation["activeCount"],
                "blockedRecommendations": recommendation["blockedCount"],
                "staleRecommendations": recommendation["staleCount"],
                "alertCount": len(alerts),
            },
            "latestBacktest": latest_backtest,
            "latestScoreEval": latest_score_eval,
            "reportPath": None,
        }

    def generate_report(self) -> dict[str, Any]:
        snapshot = self.build_snapshot()
        coverage_report = CoverageGapReportService(self.db, self.settings).generate_report()
        base_dir = Path(self.settings.reports_dir).resolve() / "readiness"
        base_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        markdown_path = base_dir / f"readiness-{timestamp}.md"
        latest_markdown_path = base_dir / "latest.md"
        json_path = base_dir / f"readiness-{timestamp}.json"
        latest_json_path = base_dir / "latest.json"

        json_ready_snapshot = self._json_ready(snapshot)
        json_ready_snapshot["coverageReportPath"] = coverage_report["markdownPath"]
        markdown = self._to_markdown(json_ready_snapshot)
        json_payload = json.dumps(json_ready_snapshot, indent=2, ensure_ascii=False)

        markdown_path.write_text(markdown, encoding="utf-8")
        latest_markdown_path.write_text(markdown, encoding="utf-8")
        json_path.write_text(json_payload, encoding="utf-8")
        latest_json_path.write_text(json_payload, encoding="utf-8")

        json_ready_snapshot["reportPath"] = str(markdown_path)
        return json_ready_snapshot

    def _freshness_check(self, *, stale_sources: list[dict[str, Any]], critical_stale: list[dict[str, Any]]) -> dict[str, str]:
        if not stale_sources:
            return self._check_payload("freshness", "pass", "0 个过期源", "全部关键数据源都在新鲜度阈值内。")
        if critical_stale:
            names = ", ".join(sorted({item["sourceLabel"] for item in critical_stale}))
            return self._check_payload("freshness", "fail", f"{len(stale_sources)} 个过期源", f"关键数据源已过期：{names}。")
        names = ", ".join(sorted({item["sourceLabel"] for item in stale_sources}))
        return self._check_payload("freshness", "warn", f"{len(stale_sources)} 个过期源", f"非关键数据源已过期：{names}。")

    def _prediction_coverage_check(self, rate: float, upcoming_matches: int) -> dict[str, str]:
        if rate >= 0.9:
            status = "pass"
        elif rate >= 0.6:
            status = "warn"
        else:
            status = "fail"
        covered_matches = int(round(rate * upcoming_matches))
        return self._check_payload(
            "prediction_coverage",
            status,
            f"{rate:.1%}",
            f"{covered_matches} / {upcoming_matches} 场未来比赛已有当前优先模型预测。",
        )

    def _price_coverage_check(self, rate: float, priced_matches: int, price_window_matches: int) -> dict[str, str]:
        if price_window_matches <= 0:
            return self._check_payload(
                "price_coverage",
                "pass",
                "100.0%",
                "当前价格考核窗口内没有临近开赛比赛，无需额外价格覆盖检查。",
            )
        if rate >= 0.5:
            status = "pass"
        elif rate >= 0.2:
            status = "warn"
        else:
            status = "fail"
        return self._check_payload(
            "price_coverage",
            status,
            f"{rate:.1%}",
            f"{priced_matches} / {price_window_matches} 场价格考核窗口内的比赛已有 h2h 价格。",
        )

    def _source_coverage_check(self, stale_matches: int, upcoming_matches: int) -> dict[str, str]:
        if stale_matches == 0:
            status = "pass"
        elif stale_matches <= max(int(upcoming_matches * 0.1), 2):
            status = "warn"
        else:
            status = "fail"
        return self._check_payload(
            "source_coverage",
            status,
            str(stale_matches),
            "该指标关注未来比赛中价格已存在但已超过可用时效窗口的场次。",
        )

    def _unmatched_check(self, open_unmatched: int) -> dict[str, str]:
        if open_unmatched <= self.settings.monitoring_alert_unmatched_warn:
            status = "pass"
        elif open_unmatched <= self.settings.monitoring_alert_unmatched_fail:
            status = "warn"
        else:
            status = "fail"
        return self._check_payload(
            "unmatched_queue",
            status,
            str(open_unmatched),
            "未匹配记录通常意味着外部源命名漂移，或者当前存在未纳入映射的赛事/球队。",
        )

    def _backtest_check(self, latest_backtest: dict[str, Any]) -> dict[str, str]:
        if latest_backtest["runId"] is None:
            return self._check_payload("backtest", "fail", "缺失", "当前还没有任何回测记录。")
        price_coverage = float(latest_backtest["priceCoverageRate"] or 0.0)
        log_loss = latest_backtest["logLoss"]
        bets_placed = int(latest_backtest["betsPlaced"] or 0)
        if bets_placed == 0 or price_coverage < 0.2:
            status = "warn"
        elif log_loss is not None and float(log_loss) <= 1.2:
            status = "pass"
        else:
            status = "warn"
        return self._check_payload(
            "backtest",
            status,
            latest_backtest["runLabel"] or "latest",
            f"下注数 {bets_placed}，价格覆盖率 {price_coverage:.1%}，Log Loss {float(log_loss or 0.0):.4f}。",
        )

    def _score_eval_check(self, latest_score_eval: dict[str, Any]) -> dict[str, str]:
        if latest_score_eval["runId"] is None:
            return self._check_payload("score_eval", "fail", "缺失", "当前没有可用比分评估记录。")
        matches = int(latest_score_eval["matchesEvaluated"] or 0)
        exact_hit_rate = float(latest_score_eval["exactHitRate"] or 0.0)
        top3_hit_rate = float(latest_score_eval["top3HitRate"] or 0.0)
        if matches == 0:
            status = "warn"
        elif exact_hit_rate >= 0.12 and top3_hit_rate >= 0.30:
            status = "pass"
        elif exact_hit_rate >= 0.08 or top3_hit_rate >= 0.22:
            status = "warn"
        else:
            status = "fail"
        return self._check_payload(
            "score_eval",
            status,
            f"Top1 {exact_hit_rate:.1%} / Top3 {top3_hit_rate:.1%}",
            f"最新比分评估样本 {matches} 场，均方误差与对数损失已写入报告。",
        )

    def _recommendation_check(self, recommendation: dict[str, Any]) -> dict[str, str]:
        active_count = int(recommendation["activeCount"])
        blocked_count = int(recommendation["blockedCount"])
        stale_count = int(recommendation["staleCount"])
        status = "pass" if active_count > 0 else "warn"
        return self._check_payload(
            "recommendation_flow",
            status,
            f"{active_count} 条可执行 / {blocked_count} 条阻塞 / {stale_count} 条价格过旧",
            "没有可执行推荐通常意味着价格覆盖不足、价格过期或阈值仍然偏紧。",
        )

    def _alerting_check(self, alerts: list[dict[str, Any]]) -> dict[str, str]:
        if not alerts:
            return self._check_payload("alerting", "pass", "0 条", "当前没有触发自动告警。")
        blocked = sum(1 for item in alerts if item["severity"] == "blocked")
        status = "fail" if blocked > 0 else "warn"
        return self._check_payload(
            "alerting",
            status,
            f"{len(alerts)} 条",
            "自动告警已经指出当前最需要优先处理的覆盖或时效问题。",
        )

    def _to_markdown(self, snapshot: dict[str, Any]) -> str:
        checks_lines = "\n".join(
            f"- {item['label']}: {item['statusLabel']} | {item['value']} | {item['detail']}" for item in snapshot["checks"]
        )
        latest_backtest = snapshot["latestBacktest"]
        return (
            "# 就绪度报告\n\n"
            f"- 生成时间: {snapshot['generatedAt']}\n"
            f"- 总体状态: {snapshot['overallStatusLabel']}\n"
            f"- 摘要: {snapshot['headline']}\n"
            f"- 覆盖缺口报告: {snapshot.get('coverageReportPath')}\n\n"
            f"## 检查项\n{checks_lines}\n\n"
            "## 指标\n"
            f"- 过期数据源数: {snapshot['metrics']['staleSources']}\n"
            f"- 关键过期数据源数: {snapshot['metrics']['criticalStaleSources']}\n"
            f"- 未匹配记录数: {snapshot['metrics']['openUnmatched']}\n"
            f"- 预测覆盖率: {snapshot['metrics']['predictionCoverageRate']:.1%}\n"
            f"- 价格覆盖率: {snapshot['metrics']['priceCoverageRate']:.1%}\n"
            f"- 价格过旧比赛数: {snapshot['metrics']['stalePriceMatches']}\n"
            f"- 可执行推荐数: {snapshot['metrics']['activeRecommendations']}\n"
            f"- 阻塞推荐数: {snapshot['metrics']['blockedRecommendations']}\n"
            f"- 价格过旧推荐数: {snapshot['metrics']['staleRecommendations']}\n"
            f"- 自动告警数: {snapshot['metrics']['alertCount']}\n\n"
            "## 最新回测\n"
            f"- 运行标签: {latest_backtest['runLabel']}\n"
            f"- 评估模式: {latest_backtest['evaluationMode']}\n"
            f"- 评估比赛数: {latest_backtest['matchesEvaluated']}\n"
            f"- 下注数: {latest_backtest['betsPlaced']}\n"
            f"- 价格覆盖率: {float(latest_backtest['priceCoverageRate'] or 0.0):.1%}\n"
            f"- Log Loss: {float(latest_backtest['logLoss'] or 0.0):.4f}\n"
            f"- Brier Score: {float(latest_backtest['brierScore'] or 0.0):.4f}\n"
            f"- ROI: {float(latest_backtest['roi'] or 0.0):.2%}\n"
            f"- 最大回撤: {float(latest_backtest['maxDrawdown'] or 0.0):.2%}\n"
        )

    def _json_ready(self, value: Any) -> Any:
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, dict):
            return {key: self._json_ready(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._json_ready(item) for item in value]
        return value

    def _check_payload(self, key: str, status: str, value: str, detail: str) -> dict[str, str]:
        return {
            "key": key,
            "label": label_readiness_check(key),
            "status": status,
            "statusLabel": label_status(status),
            "value": value,
            "detail": detail,
        }

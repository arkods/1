from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.services.monitoring_service import MonitoringService


class CoverageGapReportService:
    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()

    def generate_report(self) -> dict[str, Any]:
        summary = MonitoringService(self.db, self.settings).build_summary(unmatched_preview_limit=10)
        base_dir = Path(self.settings.reports_dir).resolve() / "coverage"
        base_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        markdown_path = base_dir / f"coverage-{timestamp}.md"
        latest_markdown_path = base_dir / "latest.md"
        json_path = base_dir / f"coverage-{timestamp}.json"
        latest_json_path = base_dir / "latest.json"

        markdown = self._to_markdown(summary)
        json_payload = json.dumps(self._json_ready(summary), indent=2, ensure_ascii=False)

        markdown_path.write_text(markdown, encoding="utf-8")
        latest_markdown_path.write_text(markdown, encoding="utf-8")
        json_path.write_text(json_payload, encoding="utf-8")
        latest_json_path.write_text(json_payload, encoding="utf-8")

        return {
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "markdownPath": str(markdown_path),
            "jsonPath": str(json_path),
            "gapCount": len(summary.get("coverageGaps", [])),
            "alertCount": len(summary.get("alerts", [])),
        }

    def _to_markdown(self, summary: dict[str, Any]) -> str:
        coverage = summary["coverage"]
        recommendation = summary["recommendation"]
        alerts_text = "\n".join(
            f"- [{item['severityLabel']}] {item['title']}: {item['detail']}" for item in summary.get("alerts", [])
        ) or "- 无"
        gaps_text = "\n".join(
            f"- {item['kickoffAt']} | {item['homeTeam']} vs {item['awayTeam']} | {item['issue']} | 来源: {', '.join(item['sourcesTried']) or '无'}"
            for item in summary.get("coverageGaps", [])[:20]
        ) or "- 无"
        source_text = "\n".join(
            f"- {item['sourceLabel']}: h2h {item['matchesWithH2HPrice']}/{item['upcomingMatches']}，新鲜价格 {item['matchesWithFreshPrice']}，过旧 {item['staleMatches']}"
            for item in summary.get("sourceCoverage", [])[:12]
        ) or "- 无"

        return (
            "# 覆盖缺口报告\n\n"
            f"- 生成时间: {summary['generatedAt']}\n"
            f"- 未来比赛: {coverage['upcomingMatches']}\n"
            f"- 预测覆盖率: {coverage['predictionCoverageRate']:.1%}\n"
            f"- h2h 价格覆盖率: {coverage['priceCoverageRate']:.1%}\n"
            f"- 价格过旧比赛: {coverage['matchesWithStalePrice']}\n"
            f"- 范围内未匹配: {coverage['scopedUnmatchedCount']}\n"
            f"- 已过滤噪声: {coverage['ignoredNoiseCount']}\n"
            f"- 可执行推荐: {recommendation['activeCount']}\n"
            f"- 阻塞推荐: {recommendation['blockedCount']}\n"
            f"- 价格过旧推荐: {recommendation['staleCount']}\n\n"
            "## 自动告警\n"
            f"{alerts_text}\n\n"
            "## 比赛缺口\n"
            f"{gaps_text}\n\n"
            "## 来源覆盖\n"
            f"{source_text}\n"
        )

    def _json_ready(self, value: Any) -> Any:
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, dict):
            return {key: self._json_ready(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._json_ready(item) for item in value]
        return value

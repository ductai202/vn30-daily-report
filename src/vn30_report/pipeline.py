from dataclasses import dataclass
from datetime import datetime
from typing import Any

from vn30_report.data_source import DataCollection
from vn30_report.models import ReportNarrative, ScoreResult
from vn30_report.report import render_report
from vn30_report.scoring import score_snapshot, select_candidates


@dataclass(frozen=True)
class ReportRun:
    html: str
    candidates: tuple[ScoreResult, ...]
    collection: DataCollection


def generate_report(
    data_source: Any,
    summarizer: Any,
    *,
    generated_at: datetime,
    minimum_score: float,
    minimum_coverage: float,
    limit: int,
) -> ReportRun:
    collection = data_source.collect()
    scored = [score_snapshot(snapshot) for snapshot in collection.snapshots]
    candidates = select_candidates(
        scored,
        minimum_score=minimum_score,
        minimum_coverage=minimum_coverage,
        limit=limit,
    )
    if candidates:
        narrative = summarizer.summarize(candidates)
    else:
        narrative = ReportNarrative(
            "Không có mã nào đạt đồng thời ngưỡng điểm và độ phủ dữ liệu hôm nay.",
            (),
        )
    html = render_report(
        candidates,
        narrative,
        collection_errors=collection.errors,
        generated_at=generated_at,
    )
    return ReportRun(html, tuple(candidates), collection)
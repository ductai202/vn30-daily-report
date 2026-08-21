from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from vn30_report.data_source import DataCollection
from vn30_report.models import DailyContext, ReportDiagnostics, ReportNarrative, ScoreResult
from vn30_report.report import render_report
from vn30_report.scoring import score_snapshot, select_candidates


@dataclass(frozen=True)
class ReportRun:
    html: str
    candidates: tuple[ScoreResult, ...]
    collection: DataCollection
    diagnostics: ReportDiagnostics
    context: DailyContext


def _reportable_results(results: list[ScoreResult]) -> list[ScoreResult]:
    reportable = [
        result
        for result in results
        if result.coverage > 0
        or result.snapshot.latest_price is not None
        or bool(result.snapshot.news)
    ]
    return sorted(
        reportable,
        key=lambda result: (result.total_score, result.coverage, result.snapshot.symbol),
        reverse=True,
    )


def generate_report(
    data_source: Any,
    summarizer: Any,
    *,
    generated_at: datetime,
    minimum_score: float,
    minimum_coverage: float,
    limit: int,
    context_source: Any | None = None,
    sector_by_symbol: dict[str, str] | None = None,
) -> ReportRun:
    collection = data_source.collect()
    scored = [score_snapshot(snapshot) for snapshot in collection.snapshots]
    qualified = select_candidates(
        scored,
        minimum_score=minimum_score,
        minimum_coverage=minimum_coverage,
        limit=limit,
    )
    diagnostics = ReportDiagnostics(
        evaluated_count=len(scored),
        qualified_count=len(qualified),
        insufficient_coverage_count=sum(result.coverage < minimum_coverage for result in scored),
        below_score_count=sum(
            result.coverage >= minimum_coverage and result.total_score < minimum_score
            for result in scored
        ),
        average_coverage=(
            sum(result.coverage for result in scored) / len(scored) if scored else 0.0
        ),
    )
    candidates = list(qualified)
    qualified_symbols = {result.snapshot.symbol for result in qualified}
    supplemental = [
        result
        for result in _reportable_results(scored)
        if result.snapshot.symbol not in qualified_symbols
    ][: max(0, limit - len(candidates))]
    candidates.extend(supplemental)

    context = DailyContext()
    if context_source is not None:
        companies = tuple(
            (candidate.snapshot.symbol, candidate.snapshot.company_name) for candidate in candidates
        )
        try:
            context = context_source.collect(companies=companies)
        except Exception as exc:
            context = DailyContext(errors=(f"Context: {type(exc).__name__}: {exc}",))

    if candidates:
        if context_source is None:
            narrative = summarizer.summarize(candidates)
        else:
            narrative = summarizer.summarize(
                candidates,
                context=context,
                sector_by_symbol=sector_by_symbol or {},
            )
        if supplemental:
            spotlight_warning = (
                f"{len(qualified)} mã đạt bộ lọc; báo cáo hiển thị thêm {len(supplemental)} mã "
                f"có dữ liệu tốt nhất để đủ tối đa {limit} mã phân tích. Các mã bổ sung chưa đạt "
                f"{minimum_score:.0f} điểm / {minimum_coverage:.0%} độ phủ và chỉ mang tính "
                "tham khảo."
            )
            warning = (
                f"{spotlight_warning} {narrative.warning}"
                if narrative.warning
                else spotlight_warning
            )
            narrative = replace(narrative, warning=warning)
    else:
        narrative = ReportNarrative(
            "Hôm nay không có dữ liệu thực để tạo tiêu điểm; hệ thống không gọi AI để tránh "
            "sinh nhận xét không có căn cứ.",
            (),
        )
    html = render_report(
        candidates,
        narrative,
        collection_errors=collection.errors,
        generated_at=generated_at,
        diagnostics=diagnostics,
        context=context,
        sector_by_symbol=sector_by_symbol or {},
    )
    return ReportRun(html, tuple(candidates), collection, diagnostics, context)

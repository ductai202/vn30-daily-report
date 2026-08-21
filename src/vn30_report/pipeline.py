from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from vn30_report.data_source import DataCollection
from vn30_report.models import (
    DailyContext,
    GlossaryItem,
    MarketSnapshot,
    ReportDiagnostics,
    ReportNarrative,
    ScoreResult,
)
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


def _enrich_market(
    market: MarketSnapshot | None,
    results: list[ScoreResult],
    sector_by_symbol: dict[str, str],
) -> MarketSnapshot | None:
    if market is None:
        return None
    sector_changes: dict[str, list[float]] = {}
    for result in results:
        change = result.snapshot.price_change_percent
        sector = sector_by_symbol.get(result.snapshot.symbol)
        if change is not None and sector:
            sector_changes.setdefault(sector, []).append(change)
    ranked = sorted(
        (
            (sector, sum(changes) / len(changes))
            for sector, changes in sector_changes.items()
            if changes
        ),
        key=lambda item: item[1],
        reverse=True,
    )
    return replace(
        market,
        leading_sectors=tuple(sector for sector, _change in ranked[:3]),
        lagging_sectors=tuple(sector for sector, _change in ranked[-3:]),
    )


GLOSSARY = {
    "roe": GlossaryItem("ROE", "Lợi nhuận tạo ra trên mỗi đồng vốn chủ sở hữu."),
    "pe": GlossaryItem("P/E", "Giá cổ phiếu so với lợi nhuận; cần so với ngành và lịch sử."),
    "pb": GlossaryItem("P/B", "Giá thị trường so với giá trị sổ sách của doanh nghiệp."),
    "net_interest_margin": GlossaryItem(
        "NIM", "Chênh lệch lãi suất đầu vào và đầu ra của ngân hàng."
    ),
    "non_performing_loan_ratio": GlossaryItem(
        "Nợ xấu", "Tỷ lệ khoản vay có rủi ro không được trả đúng hạn."
    ),
}


def _ensure_reader_aids(
    narrative: ReportNarrative,
    candidates: list[ScoreResult],
    context: DailyContext,
) -> ReportNarrative:
    metric_names = {
        name
        for candidate in candidates
        for name, value in candidate.snapshot.metrics.items()
        if value is not None
    }
    glossary = narrative.glossary or tuple(
        item for name, item in GLOSSARY.items() if name in metric_names
    )
    quick_takeaways = narrative.quick_takeaways
    if not quick_takeaways:
        quick_takeaways = tuple(item.title for item in context.items[:5])
    market_view = narrative.market_view
    if not market_view and context.market and context.market.indices:
        primary = context.market.indices[0]
        if primary.change_percent is not None:
            state = (
                "tích cực"
                if primary.change_percent > 0.005
                else "thận trọng"
                if primary.change_percent < -0.005
                else "trung tính"
            )
            market_view = (
                f"{state.capitalize()}: {primary.symbol} thay đổi "
                f"{primary.change_percent * 100:+.2f}% trong phiên gần nhất."
            )
    return replace(
        narrative,
        glossary=glossary,
        quick_takeaways=quick_takeaways,
        market_view=market_view,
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
    context = replace(
        context,
        market=_enrich_market(collection.market, scored, sector_by_symbol or {}),
    )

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
        narrative = _ensure_reader_aids(narrative, candidates, context)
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

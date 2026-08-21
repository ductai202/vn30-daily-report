import re
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from vn30_report.models import (
    DailyContext,
    ReportDiagnostics,
    ReportNarrative,
    ScoreResult,
)

PERCENT_METRICS = {
    "revenue_growth",
    "profit_growth",
    "roe",
    "net_margin",
    "net_interest_margin",
    "non_performing_loan_ratio",
    "loan_loss_reserve_ratio",
}
METRIC_LABELS = {
    "revenue_growth": "Tăng trưởng doanh thu (YoY)",
    "profit_growth": "Tăng trưởng lợi nhuận (YoY)",
    "roe": "ROE",
    "net_margin": "Biên lợi nhuận ròng",
    "operating_cash_flow_to_profit": "Dòng tiền HĐKD / Lợi nhuận",
    "debt_to_equity": "Nợ / Vốn chủ",
    "current_ratio": "Thanh toán hiện hành",
    "pe": "P/E",
    "pb": "P/B",
    "net_interest_margin": "NIM",
    "non_performing_loan_ratio": "Nợ xấu",
    "loan_loss_reserve_ratio": "Bao phủ nợ xấu",
}
SECTOR_LABELS = {
    "banking": "Ngân hàng",
    "real_estate": "Bất động sản",
    "insurance": "Bảo hiểm",
    "technology": "Công nghệ",
    "energy": "Năng lượng",
    "materials": "Vật liệu",
    "consumer": "Tiêu dùng",
    "retail": "Bán lẻ",
    "securities": "Chứng khoán",
    "transport": "Vận tải",
    "utilities": "Tiện ích",
    "conglomerate": "Tập đoàn đa ngành",
}
SOURCE_REF_RE = re.compile(r"(?:\\?\[)+ctx-(\d+)(?:\\?\])+")


def _format_metric(value: float | None, name: str) -> str:
    if value is None:
        return "N/A"
    if name in PERCENT_METRICS:
        return f"{value * 100:.1f}%"
    return f"{value:.2f}x"


def _safe_url(value: str) -> str:
    return value if urlsplit(value).scheme in {"http", "https"} else "#"


def _linkify_source_refs(value: str, context_sources: dict[str, object]) -> Markup:
    """Turn model-only source references into safe, clickable email links."""
    escaped = str(escape(value))

    def replace_ref(match: re.Match[str]) -> str:
        source_id = f"ctx-{match.group(1)}"
        source = context_sources.get(source_id)
        if source is None:
            return "[Nguồn không xác định]"
        return (
            f'<a href="{escape(_safe_url(source.url))}" style="color:#14532d;">'
            f"{escape(source.title)}</a>"
        )

    return Markup(SOURCE_REF_RE.sub(replace_ref, escaped))


def render_report(
    candidates: list[ScoreResult],
    narrative: ReportNarrative,
    *,
    collection_errors: tuple[str, ...],
    generated_at: datetime,
    diagnostics: ReportDiagnostics | None = None,
    context: DailyContext | None = None,
    sector_by_symbol: dict[str, str] | None = None,
) -> str:
    environment = Environment(
        loader=FileSystemLoader(Path(__file__).parent / "templates"),
        autoescape=select_autoescape(("html", "xml")),
    )
    environment.filters["metric"] = _format_metric
    environment.filters["metric_label"] = lambda name: METRIC_LABELS.get(name, name)
    environment.filters["sector_label"] = lambda name: SECTOR_LABELS.get(name, name)
    environment.filters["safe_url"] = _safe_url
    template = environment.get_template("report.html")
    context = context or DailyContext()
    sector_by_symbol = sector_by_symbol or {}
    context_sources = {f"ctx-{index}": item for index, item in enumerate(context.items, start=1)}
    linked_narrative = replace(
        narrative,
        overview=_linkify_source_refs(narrative.overview, context_sources),
        macro_overview=(
            _linkify_source_refs(narrative.macro_overview, context_sources)
            if narrative.macro_overview
            else None
        ),
        quick_takeaways=tuple(
            _linkify_source_refs(item, context_sources) for item in narrative.quick_takeaways
        ),
        market_view=(
            _linkify_source_refs(narrative.market_view, context_sources)
            if narrative.market_view
            else None
        ),
        watch_items=tuple(
            _linkify_source_refs(item, context_sources) for item in narrative.watch_items
        ),
        glossary=tuple(
            replace(
                item,
                explanation=_linkify_source_refs(item.explanation, context_sources),
            )
            for item in narrative.glossary
        ),
        companies=tuple(
            replace(
                company,
                thesis=_linkify_source_refs(company.thesis, context_sources),
                positives=tuple(
                    _linkify_source_refs(item, context_sources) for item in company.positives
                ),
                risks=tuple(
                    _linkify_source_refs(item, context_sources) for item in company.risks
                ),
                outside_context=(
                    _linkify_source_refs(company.outside_context, context_sources)
                    if company.outside_context
                    else None
                ),
                business_summary=(
                    _linkify_source_refs(company.business_summary, context_sources)
                    if company.business_summary
                    else None
                ),
                financial_change=(
                    _linkify_source_refs(company.financial_change, context_sources)
                    if company.financial_change
                    else None
                ),
                recent_operations=tuple(
                    _linkify_source_refs(item, context_sources)
                    for item in company.recent_operations
                ),
                plain_language_explanation=(
                    _linkify_source_refs(company.plain_language_explanation, context_sources)
                    if company.plain_language_explanation
                    else None
                ),
                watch_items=tuple(
                    _linkify_source_refs(item, context_sources) for item in company.watch_items
                ),
                data_quality=(
                    _linkify_source_refs(company.data_quality, context_sources)
                    if company.data_quality
                    else None
                ),
            )
            for company in narrative.companies
        ),
        sector_implications=tuple(
            replace(
                implication,
                impact=_linkify_source_refs(implication.impact, context_sources),
            )
            for implication in narrative.sector_implications
        ),
    )
    narratives = {company.symbol: company for company in linked_narrative.companies}
    brief_by_source = {item.source_id: item.summary for item in linked_narrative.daily_brief}
    company_context = {
        candidate.snapshot.symbol: tuple(
            item for item in context.items if candidate.snapshot.symbol in item.symbols
        )
        for candidate in candidates
    }
    return template.render(
        candidates=candidates,
        narrative=linked_narrative,
        narratives=narratives,
        collection_errors=collection_errors,
        generated_at=generated_at,
        diagnostics=diagnostics,
        context=context,
        macro_items=tuple(
            (f"ctx-{index}", item)
            for index, item in enumerate(context.items, start=1)
            if item.kind == "macro"
        ),
        company_context=company_context,
        context_sources=context_sources,
        brief_by_source=brief_by_source,
        sector_by_symbol=sector_by_symbol,
        sector_labels=SECTOR_LABELS,
    )

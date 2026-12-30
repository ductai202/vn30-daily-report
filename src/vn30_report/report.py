import re
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from vn30_report.charts import (
    overview_donut_chart_url,
    performance_comparison_chart_url,
    score_bar_chart_url,
    valuation_scatter_chart_url,
)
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


def _short_error(message: str) -> str:
    """Shorten verbose network/HTTP tracebacks for clean mobile email reading."""
    text = re.sub(r"\s+", " ", str(message)).strip()
    text = re.sub(r"HTTPSConnectionPool\([^)]*\):\s*", "", text)
    text = re.sub(r"\s*\(Caused by [^)]+\)+", "", text)
    text = re.sub(r"\s+for url:\s+\S+", "", text)
    text = re.sub(r"\s+at 0x[0-9a-fA-F]+", "", text)
    if len(text) > 140:
        text = text[:137].rstrip() + "..."
    return text


def _safe_url(value: str) -> str:
    return value if urlsplit(value).scheme in {"http", "https"} else "#"


def _format_price(value: float | None) -> str:
    if value is None:
        return "N/A"
    if value >= 1000:
        return f"{value:,.0f}".replace(",", ".") + " đ"
    return f"{value:.2f}"


def _rating_info(score: float) -> dict[str, str]:
    if score >= 75:
        return {
            "label": "Nổi bật",
            "bg": "#dcfce7",
            "fg": "#14532d",
            "bar": "#16a34a",
            "border": "#86efac",
        }
    if score >= 60:
        return {
            "label": "Khá tốt",
            "bg": "#e0f2fe",
            "fg": "#075985",
            "bar": "#0284c7",
            "border": "#7dd3fc",
        }
    return {
        "label": "Theo dõi",
        "bg": "#fef3c7",
        "fg": "#92400e",
        "bar": "#d97706",
        "border": "#fcd34d",
    }


def _score_bar_color(score: float) -> str:
    if score >= 70:
        return "#16a34a"
    if score >= 45:
        return "#d97706"
    return "#dc2626"


def _pick_tags(result: ScoreResult) -> tuple[str, ...]:
    metrics = result.snapshot.metrics
    tags: list[str] = []
    if (metrics.get("roe") or 0) >= 0.18:
        tags.append("Sinh lời cao (ROE)")
    if (metrics.get("profit_growth") or 0) >= 0.15:
        tags.append("Lợi nhuận tăng mạnh")
    elif (metrics.get("revenue_growth") or 0) >= 0.12:
        tags.append("Doanh thu tăng tốt")
    pe = metrics.get("pe")
    if pe is not None and 0 < pe <= 15:
        tags.append("Định giá hợp lý")
    de = metrics.get("debt_to_equity")
    if de is not None and de <= 0.8:
        tags.append("Nợ vay an toàn")
    ocf = metrics.get("operating_cash_flow_to_profit")
    if ocf is not None and ocf >= 0.8:
        tags.append("Dòng tiền khoẻ")
    if not tags and result.total_score >= 60:
        tags.append("Nền tảng ổn định")
    return tuple(tags[:2])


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
    environment.filters["price"] = _format_price
    environment.filters["score_bar_color"] = _score_bar_color
    environment.filters["short_error"] = _short_error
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
    ranked_candidates = sorted(candidates, key=lambda item: item.total_score, reverse=True)
    ratings = {item.snapshot.symbol: _rating_info(item.total_score) for item in candidates}
    tags_by_symbol = {item.snapshot.symbol: _pick_tags(item) for item in candidates}
    metric_scores_by_symbol = {
        item.snapshot.symbol: {ms.name: ms.score for ms in item.metrics}
        for item in candidates
    }
    best_score = max((item.total_score for item in candidates), default=None)
    breadth_total = 0
    if context.market and context.market.advancers is not None:
        breadth_total = (
            (context.market.advancers or 0)
            + (context.market.decliners or 0)
            + (context.market.unchanged or 0)
        )
    donut_chart_url, donut_chart_title = overview_donut_chart_url(
        ranked_candidates,
        context=context,
        sector_by_symbol=sector_by_symbol,
        sector_labels=SECTOR_LABELS,
    )
    charts = {
        "score_bar": score_bar_chart_url(ranked_candidates),
        "comparison": performance_comparison_chart_url(ranked_candidates),
        "valuation": valuation_scatter_chart_url(ranked_candidates),
        "donut": donut_chart_url,
        "donut_title": donut_chart_title,
    }
    return template.render(
        candidates=candidates,
        ranked_candidates=ranked_candidates,
        ratings=ratings,
        tags_by_symbol=tags_by_symbol,
        metric_scores_by_symbol=metric_scores_by_symbol,
        best_score=best_score,
        breadth_total=breadth_total,
        charts=charts,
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

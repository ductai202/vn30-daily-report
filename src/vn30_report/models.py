from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

CompanyType = Literal["bank", "securities", "insurance", "non_financial"]
SourceTier = Literal["official", "company", "established_media", "aggregator"]


@dataclass(frozen=True)
class NewsItem:
    title: str
    published_at: str | None = None
    url: str | None = None


@dataclass(frozen=True)
class ContextItem:
    title: str
    source: str
    url: str
    published_at: datetime
    retrieved_at: datetime
    kind: str
    topic: str
    symbols: tuple[str, ...] = ()
    relevant_sectors: tuple[str, ...] = ()
    summary: str | None = None
    source_tier: SourceTier = "aggregator"
    relevance_score: float = 0.0
    importance: Literal["high", "medium", "low"] = "medium"
    confidence: Literal["high", "medium", "low"] = "medium"


@dataclass(frozen=True)
class MarketIndexSnapshot:
    symbol: str
    close: float
    change_percent: float | None = None
    turnover: float | None = None
    average_turnover_20d: float | None = None


@dataclass(frozen=True)
class MarketSnapshot:
    as_of: str
    indices: tuple[MarketIndexSnapshot, ...] = ()
    advancers: int | None = None
    decliners: int | None = None
    unchanged: int | None = None
    foreign_net_value: float | None = None
    leading_sectors: tuple[str, ...] = ()
    lagging_sectors: tuple[str, ...] = ()
    source: str = "vnstock"
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class MacroIndicator:
    name: str
    value: float
    unit: str
    period: str
    source: str
    url: str
    previous_value: float | None = None
    published_at: datetime | None = None


@dataclass(frozen=True)
class DailyContext:
    items: tuple[ContextItem, ...] = ()
    errors: tuple[str, ...] = ()
    market: MarketSnapshot | None = None
    macro_indicators: tuple[MacroIndicator, ...] = ()


@dataclass(frozen=True)
class FundamentalSnapshot:
    symbol: str
    company_name: str
    company_type: CompanyType
    as_of: str
    metrics: dict[str, float | None]
    source: str = "vnstock"
    warnings: tuple[str, ...] = ()
    latest_price: float | None = None
    price_change_percent: float | None = None
    news: tuple[NewsItem, ...] = ()


@dataclass(frozen=True)
class MetricScore:
    name: str
    value: float
    score: float
    weight: float


@dataclass(frozen=True)
class ScoreResult:
    snapshot: FundamentalSnapshot
    total_score: float
    coverage: float
    metrics: tuple[MetricScore, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class CompanyNarrative:
    symbol: str
    thesis: str
    positives: tuple[str, ...]
    risks: tuple[str, ...]
    outside_context: str | None = None
    source_ids: tuple[str, ...] = ()
    business_summary: str | None = None
    financial_change: str | None = None
    recent_operations: tuple[str, ...] = ()
    plain_language_explanation: str | None = None
    watch_items: tuple[str, ...] = ()
    data_quality: str | None = None


@dataclass(frozen=True)
class SectorNarrative:
    sector: str
    impact: str
    source_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class BriefItem:
    source_id: str
    summary: str


@dataclass(frozen=True)
class GlossaryItem:
    term: str
    explanation: str


@dataclass(frozen=True)
class ReportNarrative:
    overview: str
    companies: tuple[CompanyNarrative, ...]
    warning: str | None = None
    macro_overview: str | None = None
    sector_implications: tuple[SectorNarrative, ...] = ()
    daily_brief: tuple[BriefItem, ...] = ()
    quick_takeaways: tuple[str, ...] = ()
    market_view: str | None = None
    watch_items: tuple[str, ...] = ()
    glossary: tuple[GlossaryItem, ...] = ()


@dataclass(frozen=True)
class ReportDiagnostics:
    evaluated_count: int
    qualified_count: int
    insufficient_coverage_count: int
    below_score_count: int
    average_coverage: float

from dataclasses import dataclass, field
from typing import Literal

CompanyType = Literal["bank", "non_financial"]


@dataclass(frozen=True)
class NewsItem:
    title: str
    published_at: str | None = None
    url: str | None = None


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


@dataclass(frozen=True)
class ReportNarrative:
    overview: str
    companies: tuple[CompanyNarrative, ...]
    warning: str | None = None


@dataclass(frozen=True)
class ReportDiagnostics:
    evaluated_count: int
    qualified_count: int
    insufficient_coverage_count: int
    below_score_count: int
    average_coverage: float

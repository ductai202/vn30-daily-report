import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ContextFeedSettings:
    name: str
    url: str
    kind: str
    topic: str


@dataclass(frozen=True)
class MacroQuerySettings:
    query: str
    topic: str


@dataclass(frozen=True)
class ReportSettings:
    minimum_score: float
    minimum_coverage: float
    limit: int
    gemini_model: str
    fallback_symbols: tuple[str, ...]
    kbs_probe_timeout_seconds: float
    financial_cache_max_age_days: int
    financial_cache_path: Path
    context_enabled: bool
    context_timeout_seconds: float
    context_lookback_hours: int
    context_max_items_per_source: int
    context_max_total_items: int
    company_search_enabled: bool
    context_feeds: tuple[ContextFeedSettings, ...]
    macro_queries: tuple[MacroQuerySettings, ...]
    sector_by_symbol: dict[str, str]
    sectors_by_topic: dict[str, tuple[str, ...]]


def load_settings(path: Path) -> ReportSettings:
    with path.open("rb") as config_file:
        config = tomllib.load(config_file)
    report = config["report"]
    resilience = config.get("resilience", {})
    context = config.get("context", {})
    settings = ReportSettings(
        minimum_score=float(report["minimum_score"]),
        minimum_coverage=float(report["minimum_coverage"]),
        limit=int(report["limit"]),
        gemini_model=str(report["gemini_model"]),
        fallback_symbols=tuple(str(symbol).upper() for symbol in report["fallback_symbols"]),
        kbs_probe_timeout_seconds=float(resilience.get("kbs_probe_timeout_seconds", 5)),
        financial_cache_max_age_days=int(resilience.get("financial_cache_max_age_days", 14)),
        financial_cache_path=Path(
            resilience.get("financial_cache_path", ".cache/vn30-fundamentals.json")
        ),
        context_enabled=bool(context.get("enabled", False)),
        context_timeout_seconds=float(context.get("timeout_seconds", 8)),
        context_lookback_hours=int(context.get("lookback_hours", 48)),
        context_max_items_per_source=int(context.get("max_items_per_source", 10)),
        context_max_total_items=int(context.get("max_total_items", 12)),
        company_search_enabled=bool(context.get("company_search_enabled", False)),
        context_feeds=tuple(
            ContextFeedSettings(
                name=str(feed["name"]),
                url=str(feed["url"]),
                kind=str(feed["kind"]),
                topic=str(feed["topic"]),
            )
            for feed in context.get("feeds", [])
        ),
        macro_queries=tuple(
            MacroQuerySettings(query=str(query["query"]), topic=str(query["topic"]))
            for query in context.get("macro_queries", [])
        ),
        sector_by_symbol={
            str(symbol).upper(): str(sector)
            for symbol, sector in context.get("sector_by_symbol", {}).items()
        },
        sectors_by_topic={
            str(topic): tuple(str(sector) for sector in sectors)
            for topic, sectors in context.get("sectors_by_topic", {}).items()
        },
    )
    if not 0 <= settings.minimum_score <= 100:
        raise ValueError("minimum_score must be between 0 and 100")
    if not 0 <= settings.minimum_coverage <= 1:
        raise ValueError("minimum_coverage must be between 0 and 1")
    if settings.limit < 1:
        raise ValueError("limit must be positive")
    if settings.kbs_probe_timeout_seconds <= 0:
        raise ValueError("kbs_probe_timeout_seconds must be positive")
    if settings.financial_cache_max_age_days < 1:
        raise ValueError("financial_cache_max_age_days must be positive")
    if settings.context_timeout_seconds <= 0:
        raise ValueError("context_timeout_seconds must be positive")
    if settings.context_lookback_hours < 1:
        raise ValueError("context_lookback_hours must be positive")
    if settings.context_max_items_per_source < 1:
        raise ValueError("context_max_items_per_source must be positive")
    if settings.context_max_total_items < 1:
        raise ValueError("context_max_total_items must be positive")
    return settings

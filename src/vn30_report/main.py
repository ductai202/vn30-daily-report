import argparse
import os
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from vn30_report.ai_summary import GeminiSummarizer
from vn30_report.cache import SnapshotCache
from vn30_report.context_source import (
    CompositeContextCollector,
    ContextFeed,
    ContextQuery,
    RssContextCollector,
)
from vn30_report.data_source import VnstockDataSource
from vn30_report.emailer import EmailSettings, send_email
from vn30_report.pipeline import generate_report
from vn30_report.resilience import KbsHealthProbe
from vn30_report.settings import load_settings


def _setup_vnstock_key(_api_key: str) -> None:
    """No-op after migrating off PyPI vnstock/vnai to direct KBS HTTP calls."""
    return None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate a daily VN30 fundamental report")
    parser.add_argument("--config", type=Path, default=Path("config/report.toml"))
    parser.add_argument("--output", type=Path, default=Path("reports/latest.html"))
    parser.add_argument("--send", action="store_true", help="Send the generated report by Gmail")
    return parser


def run(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] = os.environ,
    data_source_factory: Any = VnstockDataSource,
    summarizer_factory: Any = GeminiSummarizer,
    context_source_factory: Any = RssContextCollector,
    email_sender: Any = send_email,
    vnstock_key_setup: Any = _setup_vnstock_key,
) -> int:
    args = _parser().parse_args(argv)
    settings = load_settings(args.config)
    if api_key := environ.get("VNSTOCK_API_KEY"):
        vnstock_key_setup(api_key)
    data_source = data_source_factory(
        fallback_symbols=settings.fallback_symbols,
        health_probe=KbsHealthProbe(timeout_seconds=settings.kbs_probe_timeout_seconds).check,
        cache=SnapshotCache(settings.financial_cache_path),
        cache_max_age_days=settings.financial_cache_max_age_days,
    )
    summarizer = summarizer_factory(
        api_key=environ["GEMINI_API_KEY"],
        model=settings.gemini_model,
        openrouter_api_key=environ.get("OPENROUTER_KEY"),
    )
    context_source = None
    if settings.context_enabled:
        external_context_source = context_source_factory(
            feeds=tuple(
                ContextFeed(feed.name, feed.url, feed.kind, feed.topic)
                for feed in settings.context_feeds
            ),
            macro_queries=tuple(
                ContextQuery(query.query, query.topic) for query in settings.macro_queries
            ),
            sectors_by_topic=settings.sectors_by_topic,
            timeout_seconds=settings.context_timeout_seconds,
            lookback_hours=settings.context_lookback_hours,
            max_items_per_source=settings.context_max_items_per_source,
            max_total_items=settings.context_max_total_items,
            company_search_enabled=settings.company_search_enabled,
        )
        context_sources = [external_context_source]
        if hasattr(data_source, "collect_context"):
            context_sources.append(data_source)
        context_source = CompositeContextCollector(tuple(context_sources))
    generated_at = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
    report_run = generate_report(
        data_source,
        summarizer,
        generated_at=generated_at,
        minimum_score=settings.minimum_score,
        minimum_coverage=settings.minimum_coverage,
        limit=settings.limit,
        context_source=context_source,
        sector_by_symbol=settings.sector_by_symbol,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report_run.html, encoding="utf-8")
    if args.send:
        email_settings = EmailSettings(
            username=environ["GMAIL_USERNAME"],
            app_password=environ["GMAIL_APP_PASSWORD"],
            recipient=environ["REPORT_RECIPIENT"],
        )
        subject = f"Báo cáo VN30 - {generated_at:%d/%m/%Y}"
        email_sender(report_run.html, subject, email_settings)
    print(
        f"Report written to {args.output} "
        f"({len(report_run.candidates)} candidates, {len(report_run.collection.errors)} errors)"
    )
    return 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()

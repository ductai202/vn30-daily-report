import argparse
import os
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from vn30_report.ai_summary import GeminiSummarizer
from vn30_report.data_source import VnstockDataSource
from vn30_report.emailer import EmailSettings, send_email
from vn30_report.pipeline import generate_report
from vn30_report.settings import load_settings


def _setup_vnstock_key(api_key: str) -> None:
    from vnai import setup_api_key

    setup_api_key(api_key)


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
    email_sender: Any = send_email,
    vnstock_key_setup: Any = _setup_vnstock_key,
) -> int:
    args = _parser().parse_args(argv)
    settings = load_settings(args.config)
    if api_key := environ.get("VNSTOCK_API_KEY"):
        vnstock_key_setup(api_key)
    data_source = data_source_factory(fallback_symbols=settings.fallback_symbols)
    summarizer = summarizer_factory(
        api_key=environ["GEMINI_API_KEY"],
        model=settings.gemini_model,
    )
    generated_at = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
    report_run = generate_report(
        data_source,
        summarizer,
        generated_at=generated_at,
        minimum_score=settings.minimum_score,
        minimum_coverage=settings.minimum_coverage,
        limit=settings.limit,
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
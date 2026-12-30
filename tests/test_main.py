from pathlib import Path

from vn30_report.data_source import DataCollection
from vn30_report.main import run
from vn30_report.models import FundamentalSnapshot, ReportNarrative


def test_cli_dry_run_writes_report_without_email_credentials(tmp_path: Path) -> None:
    config = tmp_path / "report.toml"
    config.write_text(
        """
[report]
minimum_score = 60
minimum_coverage = 0.7
limit = 5
gemini_model = "test-model"
fallback_symbols = ["FPT"]
""",
        encoding="utf-8",
    )
    output = tmp_path / "report.html"
    snapshot = FundamentalSnapshot(
        "FPT",
        "FPT",
        "non_financial",
        "2026-Q2",
        {
            "revenue_growth": 0.2,
            "profit_growth": 0.2,
            "roe": 0.25,
            "net_margin": 0.16,
            "operating_cash_flow_to_profit": 1.1,
            "debt_to_equity": 0.4,
            "current_ratio": 1.7,
            "pe": 15.0,
            "pb": 2.0,
        },
    )

    class Source:
        def collect(self) -> DataCollection:
            return DataCollection((snapshot,), ())

    class Summarizer:
        def summarize(self, _candidates):
            return ReportNarrative("Tổng quan dry-run", ())

    configured_keys: list[str] = []
    summarizer_kwargs: dict[str, object] = {}

    def summarizer_factory(**kwargs):
        summarizer_kwargs.update(kwargs)
        return Summarizer()

    exit_code = run(
        ["--config", str(config), "--output", str(output)],
        environ={
            "GEMINI_API_KEY": "test-key",
            "OPENROUTER_KEY": "openrouter-test-key",
            "VNSTOCK_API_KEY": "vnstock-key",
        },
        data_source_factory=lambda **_kwargs: Source(),
        summarizer_factory=summarizer_factory,
        vnstock_key_setup=configured_keys.append,
    )

    assert exit_code == 0
    assert configured_keys == ["vnstock-key"]
    assert summarizer_kwargs["openrouter_api_key"] == "openrouter-test-key"
    assert "Tổng quan dry-run" in output.read_text(encoding="utf-8")


def test_cli_send_mode_uses_email_secrets(tmp_path: Path) -> None:
    config = tmp_path / "report.toml"
    config.write_text(
        """
[report]
minimum_score = 60
minimum_coverage = 0.7
limit = 5
gemini_model = "test-model"
fallback_symbols = ["FPT"]
""",
        encoding="utf-8",
    )

    class Source:
        def collect(self) -> DataCollection:
            return DataCollection((), ())

    calls: dict[str, object] = {}

    def email_sender(html, subject, settings):
        calls.update(html=html, subject=subject, settings=settings)

    exit_code = run(
        [
            "--config",
            str(config),
            "--output",
            str(tmp_path / "report.html"),
            "--send",
        ],
        environ={
            "GEMINI_API_KEY": "test-key",
            "GMAIL_USERNAME": "sender@gmail.com",
            "GMAIL_APP_PASSWORD": "app-password",
            "REPORT_RECIPIENT": "reader@gmail.com",
        },
        data_source_factory=lambda **_kwargs: Source(),
        summarizer_factory=lambda **_kwargs: object(),
        email_sender=email_sender,
    )

    assert exit_code == 0
    assert calls["settings"].recipient == "reader@gmail.com"
    assert "Báo cáo VN30" in calls["subject"]


def test_cli_wires_enabled_context_collector(tmp_path: Path) -> None:
    config = tmp_path / "report.toml"
    config.write_text(
        """
[report]
minimum_score = 60
minimum_coverage = 0.7
limit = 5
gemini_model = "test-model"
fallback_symbols = ["FPT"]

[context]
enabled = true
timeout_seconds = 6
lookback_hours = 24
max_items_per_source = 4
company_search_enabled = true

[[context.feeds]]
name = "Direct"
url = "https://example.com/rss"
kind = "macro"
topic = "growth"

[[context.macro_queries]]
query = "FDI Việt Nam"
topic = "growth"

[context.sector_by_symbol]
FPT = "technology"

[context.sectors_by_topic]
growth = ["technology"]
""",
        encoding="utf-8",
    )

    corporate_calls: list[tuple] = []

    class Source:
        def collect(self) -> DataCollection:
            return DataCollection((), ())

        def collect_context(self, *, companies):
            from vn30_report.models import DailyContext

            corporate_calls.append(companies)
            return DailyContext()

    collector_kwargs: dict[str, object] = {}

    class ContextSource:
        def collect(self, *, companies):
            from vn30_report.models import DailyContext

            assert companies == ()
            return DailyContext()

    def context_source_factory(**kwargs):
        collector_kwargs.update(kwargs)
        return ContextSource()

    exit_code = run(
        ["--config", str(config), "--output", str(tmp_path / "report.html")],
        environ={"GEMINI_API_KEY": "test-key"},
        data_source_factory=lambda **_kwargs: Source(),
        summarizer_factory=lambda **_kwargs: object(),
        context_source_factory=context_source_factory,
    )

    assert exit_code == 0
    assert collector_kwargs["timeout_seconds"] == 6
    assert collector_kwargs["feeds"][0].name == "Direct"
    assert collector_kwargs["macro_queries"][0].topic == "growth"
    assert collector_kwargs["sectors_by_topic"]["growth"] == ("technology",)
    assert corporate_calls == [()]

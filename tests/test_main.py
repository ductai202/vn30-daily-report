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
    exit_code = run(
        ["--config", str(config), "--output", str(output)],
        environ={"GEMINI_API_KEY": "test-key", "VNSTOCK_API_KEY": "vnstock-key"},
        data_source_factory=lambda **_kwargs: Source(),
        summarizer_factory=lambda **_kwargs: Summarizer(),
        vnstock_key_setup=configured_keys.append,
    )

    assert exit_code == 0
    assert configured_keys == ["vnstock-key"]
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
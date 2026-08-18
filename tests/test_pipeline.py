from datetime import datetime

from vn30_report.data_source import DataCollection
from vn30_report.models import FundamentalSnapshot, ReportNarrative
from vn30_report.pipeline import generate_report


def test_pipeline_scores_selects_summarizes_and_renders() -> None:
    strong = FundamentalSnapshot(
        "FPT",
        "FPT Corporation",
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
            return DataCollection((strong,), ())

    class Summarizer:
        def summarize(self, candidates):
            assert candidates[0].snapshot.symbol == "FPT"
            return ReportNarrative("Tổng quan kiểm thử", ())

    run = generate_report(
        Source(),
        Summarizer(),
        generated_at=datetime(2026, 8, 18, 8, 0),
        minimum_score=60,
        minimum_coverage=0.7,
        limit=5,
    )

    assert run.candidates[0].snapshot.symbol == "FPT"
    assert "Tổng quan kiểm thử" in run.html
from datetime import UTC, datetime

from vn30_report.data_source import DataCollection
from vn30_report.models import (
    ContextItem,
    DailyContext,
    FundamentalSnapshot,
    ReportNarrative,
)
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


def test_pipeline_uses_daily_spotlight_when_no_company_meets_filter() -> None:
    snapshots = tuple(
        FundamentalSnapshot(
            symbol,
            symbol,
            "non_financial",
            "2026-Q2",
            {"roe": roe, "pe": 25.0},
        )
        for symbol, roe in (("AAA", 0.09), ("BBB", 0.10))
    )

    class Source:
        def collect(self) -> DataCollection:
            return DataCollection(snapshots, ())

    summarized: list[str] = []

    class Summarizer:
        def summarize(self, candidates):
            summarized.extend(candidate.snapshot.symbol for candidate in candidates)
            return ReportNarrative("Phân tích mã tiêu điểm", ())

    run = generate_report(
        Source(),
        Summarizer(),
        generated_at=datetime(2026, 8, 18, 8, 0),
        minimum_score=60,
        minimum_coverage=0.7,
        limit=5,
    )

    assert len(run.candidates) == 2
    assert summarized == [candidate.snapshot.symbol for candidate in run.candidates]
    assert "chưa đạt" in run.html
    assert "Đã đánh giá 2 mã" in run.html
    assert "2 thiếu độ phủ dữ liệu" in run.html
    assert "0 đủ dữ liệu nhưng dưới ngưỡng điểm" in run.html


def test_pipeline_does_not_invent_spotlight_without_real_data() -> None:
    snapshot = FundamentalSnapshot(
        "AAA",
        "AAA",
        "non_financial",
        "unknown",
        {"roe": None, "pe": None},
    )

    class Source:
        def collect(self) -> DataCollection:
            return DataCollection((snapshot,), ())

    class Summarizer:
        def summarize(self, _candidates):
            raise AssertionError("Gemini must not be called without grounded data")

    run = generate_report(
        Source(),
        Summarizer(),
        generated_at=datetime(2026, 8, 18, 8, 0),
        minimum_score=60,
        minimum_coverage=0.7,
        limit=5,
    )

    assert not run.candidates
    assert "không có dữ liệu thực để tạo tiêu điểm" in run.html


def test_pipeline_collects_context_only_for_selected_companies() -> None:
    snapshot = FundamentalSnapshot(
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
            return DataCollection((snapshot,), ())

    requested_companies = []
    context = DailyContext(
        (
            ContextItem(
                "FDI công nghệ tăng",
                "Báo Kinh tế",
                "https://example.com/fdi-tech",
                datetime(2026, 8, 18, tzinfo=UTC),
                datetime(2026, 8, 18, tzinfo=UTC),
                "macro",
                "growth",
                relevant_sectors=("technology",),
            ),
        )
    )

    class ContextSource:
        def collect(self, *, companies):
            requested_companies.extend(companies)
            return context

    class Summarizer:
        def summarize(self, candidates, *, context, sector_by_symbol):
            assert context.items[0].topic == "growth"
            assert sector_by_symbol["FPT"] == "technology"
            return ReportNarrative("Có bối cảnh vĩ mô", ())

    run = generate_report(
        Source(),
        Summarizer(),
        generated_at=datetime(2026, 8, 18, 8, 0),
        minimum_score=60,
        minimum_coverage=0.7,
        limit=5,
        context_source=ContextSource(),
        sector_by_symbol={"FPT": "technology"},
    )

    assert requested_companies == [("FPT", "FPT Corporation")]
    assert run.context == context

from datetime import UTC, datetime

from vn30_report.models import (
    CompanyNarrative,
    ContextItem,
    DailyContext,
    FundamentalSnapshot,
    GlossaryItem,
    MarketIndexSnapshot,
    MarketSnapshot,
    NewsItem,
    ReportNarrative,
    ScoreResult,
    SectorNarrative,
)
from vn30_report.report import render_report


def test_report_escapes_ai_content_and_includes_disclaimer() -> None:
    snapshot = FundamentalSnapshot(
        "FPT",
        "FPT Corporation",
        "non_financial",
        "2026-Q2",
        {"roe": 0.25, "pe": 17.0, "loan_loss_reserve_ratio": 0.78},
        latest_price=105.0,
        price_change_percent=0.05,
        news=(NewsItem("Tin <b>mới</b>", "2026-08-18", "https://example.com"),),
    )
    narrative = ReportNarrative(
        "Tổng quan <script>alert(1)</script>",
        (CompanyNarrative("FPT", "Hiệu quả tốt", ("ROE cao",), ("Định giá",)),),
    )

    html = render_report(
        [ScoreResult(snapshot, 75.0, 0.8)],
        narrative,
        collection_errors=(),
        generated_at=datetime(2026, 8, 18, 8, 0),
    )

    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "75.0" in html
    assert "2026-Q2" in html
    assert "105.00" in html
    assert "78.0%" in html
    assert "Tin &lt;b&gt;mới&lt;/b&gt;" in html
    assert "không phải khuyến nghị đầu tư" in html


def test_report_renders_sourced_macro_sector_and_company_context() -> None:
    snapshot = FundamentalSnapshot("FPT", "FPT", "non_financial", "2026-Q2", {"roe": 0.25})
    context = DailyContext(
        items=(
            ContextItem(
                "FDI công nghệ tăng",
                "Báo Kinh tế",
                "https://example.com/fdi",
                datetime(2026, 8, 18, tzinfo=UTC),
                datetime(2026, 8, 18, tzinfo=UTC),
                "macro",
                "growth",
                relevant_sectors=("technology",),
            ),
            ContextItem(
                "FPT ký hợp đồng mới",
                "Báo Công nghệ",
                "https://example.com/fpt-contract",
                datetime(2026, 8, 18, tzinfo=UTC),
                datetime(2026, 8, 18, tzinfo=UTC),
                "company",
                "company",
                symbols=("FPT",),
            ),
        ),
        errors=("Nguồn lỗi: ConnectTimeout",),
    )
    narrative = ReportNarrative(
        overview="Tổng quan",
        companies=(
            CompanyNarrative(
                "FPT",
                "Hiệu quả tốt",
                (),
                (),
                outside_context="Có hợp đồng mới.",
                source_ids=("ctx-2",),
            ),
        ),
        macro_overview="FDI đang là chủ đề đáng chú ý.",
        sector_implications=(
            SectorNarrative("technology", "Nhu cầu có thể cải thiện.", ("ctx-1",)),
        ),
    )

    html = render_report(
        [ScoreResult(snapshot, 75.0, 0.8)],
        narrative,
        collection_errors=(),
        generated_at=datetime(2026, 8, 18, 8, 0),
        context=context,
        sector_by_symbol={"FPT": "technology"},
    )

    assert "Bối cảnh vĩ mô hôm nay" in html
    assert "Tác động theo ngành" in html
    assert "Hoạt động doanh nghiệp đáng chú ý" in html
    assert 'href="https://example.com/fdi"' in html
    assert "Nguồn lỗi: ConnectTimeout" in html


def test_report_renders_beginner_friendly_market_dashboard() -> None:
    snapshot = FundamentalSnapshot("FPT", "FPT", "non_financial", "2026-Q2", {"roe": 0.25})
    context = DailyContext(
        market=MarketSnapshot(
            as_of="2026-08-21",
            indices=(MarketIndexSnapshot("VNINDEX", 1515.0, 0.01, 24_000.0, 20_000.0),),
            advancers=20,
            decliners=8,
            unchanged=2,
            leading_sectors=("technology",),
            lagging_sectors=("real_estate",),
        )
    )
    narrative = ReportNarrative(
        "Tổng quan",
        (),
        quick_takeaways=("VN-Index tăng trong phiên gần nhất.",),
        market_view="Tích cực nhưng cần theo dõi thanh khoản.",
        watch_items=("Theo dõi độ rộng thị trường.",),
        glossary=(GlossaryItem("ROE", "Lợi nhuận trên vốn chủ sở hữu."),),
    )

    html = render_report(
        [ScoreResult(snapshot, 75.0, 0.8)],
        narrative,
        collection_errors=(),
        generated_at=datetime(2026, 8, 22, 7, 30),
        context=context,
    )

    assert "Đọc nhanh trong 2 phút" in html
    assert "Dashboard thị trường" in html
    assert "20 tăng · 8 giảm · 2 đứng giá" in html
    assert "Công nghệ" in html
    assert "Từ điển nhanh" in html

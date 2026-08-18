from datetime import datetime

from vn30_report.models import (
    CompanyNarrative,
    FundamentalSnapshot,
    NewsItem,
    ReportNarrative,
    ScoreResult,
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
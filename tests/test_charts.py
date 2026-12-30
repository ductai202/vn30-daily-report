from vn30_report.charts import (
    overview_donut_chart_url,
    performance_comparison_chart_url,
    score_bar_chart_url,
    valuation_scatter_chart_url,
)
from vn30_report.models import (
    DailyContext,
    FundamentalSnapshot,
    MarketSnapshot,
    ScoreResult,
)


def _sample_results() -> list[ScoreResult]:
    return [
        ScoreResult(
            FundamentalSnapshot(
                "FPT",
                "FPT",
                "non_financial",
                "2026-Q3",
                {"roe": 0.276, "revenue_growth": 0.14, "profit_growth": 0.21, "pe": 20.9},
            ),
            73.6,
            1.0,
        ),
        ScoreResult(
            FundamentalSnapshot(
                "HPG",
                "HPG",
                "non_financial",
                "2026-Q3",
                {"roe": 0.11, "revenue_growth": 0.22, "profit_growth": 0.165, "pe": 13.5},
            ),
            65.9,
            1.0,
        ),
    ]


def test_chart_urls_render_expected_quickchart_endpoints() -> None:
    results = _sample_results()

    score_url = score_bar_chart_url(results)
    comp_url = performance_comparison_chart_url(results)
    scatter_url = valuation_scatter_chart_url(results)
    donut_url, donut_title = overview_donut_chart_url(
        results,
        context=DailyContext(market=MarketSnapshot("2026-12-30", (), 18, 10, 2)),
        sector_by_symbol={"FPT": "technology", "HPG": "materials"},
        sector_labels={"technology": "Công nghệ", "materials": "Vật liệu"},
    )

    assert score_url and score_url.startswith("https://quickchart.io/chart?")
    assert comp_url and comp_url.startswith("https://quickchart.io/chart?")
    assert scatter_url and scatter_url.startswith("https://quickchart.io/chart?")
    assert donut_url and donut_url.startswith("https://quickchart.io/chart?")
    assert donut_title == "Độ rộng thị trường VN30"


def test_donut_chart_falls_back_to_sector_distribution_without_breadth() -> None:
    results = _sample_results()

    donut_url, donut_title = overview_donut_chart_url(
        results,
        context=DailyContext(),
        sector_by_symbol={"FPT": "technology", "HPG": "materials"},
        sector_labels={"technology": "Công nghệ", "materials": "Vật liệu"},
    )

    assert donut_url is not None
    assert donut_title == "Cơ cấu ngành của các mã nổi bật"

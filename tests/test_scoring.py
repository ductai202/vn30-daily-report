from vn30_report.models import FundamentalSnapshot
from vn30_report.scoring import score_snapshot, select_candidates


def test_strong_non_financial_company_exceeds_selection_threshold() -> None:
    snapshot = FundamentalSnapshot(
        symbol="FPT",
        company_name="FPT Corporation",
        company_type="non_financial",
        as_of="2026-Q2",
        metrics={
            "revenue_growth": 0.18,
            "profit_growth": 0.22,
            "roe": 0.26,
            "net_margin": 0.16,
            "operating_cash_flow_to_profit": 1.1,
            "debt_to_equity": 0.45,
            "current_ratio": 1.8,
            "pe": 17.0,
            "pb": 3.0,
        },
    )

    result = score_snapshot(snapshot)

    assert result.total_score >= 60
    assert result.coverage == 1.0


def test_candidate_selection_requires_score_and_data_coverage() -> None:
    def result(symbol: str, score: float, coverage: float):
        snapshot = FundamentalSnapshot(symbol, symbol, "non_financial", "2026-Q2", {})
        return score_snapshot(snapshot).__class__(snapshot, score, coverage)

    candidates = select_candidates(
        [
            result("AAA", 70, 0.9),
            result("BBB", 85, 0.6),
            result("CCC", 59, 1.0),
            result("DDD", 80, 0.8),
        ],
        minimum_score=60,
        minimum_coverage=0.7,
        limit=5,
    )

    assert [candidate.snapshot.symbol for candidate in candidates] == ["DDD", "AAA"]


def test_securities_company_uses_sector_specific_rules() -> None:
    snapshot = FundamentalSnapshot(
        "SSI",
        "SSI Securities",
        "securities",
        "2026-Q2",
        {
            "revenue_growth": 0.22,
            "profit_growth": 0.30,
            "roe": 0.18,
            "net_margin": 0.28,
            "pe": 11.0,
            "pb": 1.5,
        },
    )

    result = score_snapshot(snapshot)

    assert result.coverage == 1.0
    assert result.total_score >= 75

import pandas as pd
import pytest

from vn30_report.data_source import VnstockDataSource, build_snapshot


def frame(rows: dict[str, tuple[float, float]]) -> pd.DataFrame:
    result = pd.DataFrame(
        [
            {"item_id": item_id, "2025-Q2": values[0], "2026-Q2": values[1]}
            for item_id, values in rows.items()
        ]
    )
    result.attrs["periods"] = ["2025-Q2", "2026-Q2"]
    return result


def test_build_snapshot_calculates_metrics_from_standardized_frames() -> None:
    snapshot = build_snapshot(
        symbol="FPT",
        company_name="FPT Corporation",
        company_type="non_financial",
        ratios=frame(
            {
                "roe": (22.0, 25.0),
                "net_margin": (14.0, 15.0),
                "debt_to_equity": (0.5, 0.45),
                "current_ratio": (1.6, 1.7),
                "pe_ratio": (18.0, 17.0),
                "pb_ratio": (3.2, 3.0),
            }
        ),
        income=frame({"revenue": (100.0, 120.0), "net_profit": (15.0, 18.0)}),
        balance=frame({"total_liabilities": (45.0, 50.0), "equity": (90.0, 100.0)}),
        cash_flow=frame({"operating_cash_flow": (14.0, 19.8)}),
    )

    assert snapshot.as_of == "2026-Q2"
    assert snapshot.metrics["revenue_growth"] == pytest.approx(0.2)
    assert snapshot.metrics["profit_growth"] == pytest.approx(0.2)
    assert snapshot.metrics["operating_cash_flow_to_profit"] == pytest.approx(1.1)
    assert snapshot.metrics["pe"] == 17.0


def test_bank_percentage_ratios_use_percentage_point_units() -> None:
    snapshot = build_snapshot(
        symbol="SSB",
        company_name="SSB",
        company_type="bank",
        ratios=frame(
            {
                "roe": (1.8, 1.9),
                "net_interest_margin": (0.61, 0.64),
                "non_performing_loan_ratio": (1.9, 2.1),
                "loan_loss_reserve_ratio": (82.0, 78.0),
            }
        ),
        income=frame({}),
        balance=frame({}),
        cash_flow=frame({}),
    )

    assert snapshot.metrics["roe"] == pytest.approx(0.019)
    assert snapshot.metrics["net_interest_margin"] == pytest.approx(0.0064)
    assert snapshot.metrics["non_performing_loan_ratio"] == pytest.approx(0.021)
    assert snapshot.metrics["loan_loss_reserve_ratio"] == pytest.approx(0.78)
    assert all("net_margin" not in warning for warning in snapshot.warnings)
    assert all("current_ratio" not in warning for warning in snapshot.warnings)


def test_growth_is_unavailable_without_same_quarter_last_year() -> None:
    income = pd.DataFrame(
        [
            {"item_id": "revenue", "2026-Q1": 100.0, "2026-Q2": 120.0},
            {"item_id": "net_profit", "2026-Q1": 10.0, "2026-Q2": 15.0},
        ]
    )
    income.attrs["periods"] = ["2026-Q1", "2026-Q2"]

    snapshot = build_snapshot(
        symbol="FPT",
        company_name="FPT",
        company_type="non_financial",
        ratios=frame({}),
        income=income,
        balance=frame({}),
        cash_flow=frame({}),
    )

    assert snapshot.metrics["revenue_growth"] is None
    assert snapshot.metrics["profit_growth"] is None


def test_build_snapshot_includes_latest_price_change_and_recent_news() -> None:
    history = pd.DataFrame(
        [
            {"time": "2026-08-17", "close": 100.0},
            {"time": "2026-08-18", "close": 105.0},
        ]
    )
    news = pd.DataFrame(
        [
            {"title": "Tin mới nhất", "publish_date": "2026-08-18", "url": "https://example.com/1"},
            {"title": "Tin thứ hai", "publish_date": "2026-08-17", "url": "https://example.com/2"},
            {"title": "Tin cũ", "publish_date": "2026-08-16", "url": "https://example.com/3"},
        ]
    )

    snapshot = build_snapshot(
        symbol="FPT",
        company_name="FPT",
        company_type="non_financial",
        ratios=frame({}),
        income=frame({}),
        balance=frame({}),
        cash_flow=frame({}),
        price_history=history,
        news=news,
    )

    assert snapshot.latest_price == 105.0
    assert snapshot.price_change_percent == pytest.approx(0.05)
    assert [item.title for item in snapshot.news] == ["Tin mới nhất", "Tin thứ hai"]


def test_vnstock_source_collects_index_members_and_financial_reports() -> None:
    income = frame({"revenue": (100.0, 120.0), "net_profit": (15.0, 18.0)})
    reports = {
        "ratios": frame({"roe": (0.22, 0.25), "pe_ratio": (18.0, 17.0)}),
        "income_statement": income,
        "balance_sheet": frame({"total_liabilities": (45.0, 50.0), "equity": (90.0, 100.0)}),
        "cash_flow": frame({"operating_cash_flow": (14.0, 19.8)}),
    }

    class Equity:
        def __getattr__(self, name: str):
            return lambda **_kwargs: reports[name]

    class Fundamental:
        def equity(self, _symbol: str) -> Equity:
            return Equity()

    class Index:
        def members(self, **_kwargs) -> pd.DataFrame:
            return pd.DataFrame([{"symbol": "FPT", "organ_name": "FPT Corporation"}])

    class Reference:
        index = Index()

    collection = VnstockDataSource(
        reference=Reference(), fundamental=Fundamental()
    ).collect()

    assert not collection.errors
    assert collection.snapshots[0].symbol == "FPT"
    assert collection.snapshots[0].company_name == "FPT Corporation"


def test_vnstock_source_accepts_series_index_members() -> None:
    empty = frame({})

    class Equity:
        def __getattr__(self, _name: str):
            return lambda **_kwargs: empty

    class Fundamental:
        def equity(self, _symbol: str) -> Equity:
            return Equity()

    class Index:
        def members(self, **_kwargs) -> pd.Series:
            return pd.Series(["FPT", "VCB"], name="symbol")

    class Reference:
        index = Index()

    collection = VnstockDataSource(
        reference=Reference(), fundamental=Fundamental()
    ).collect()

    assert not collection.errors
    assert [snapshot.symbol for snapshot in collection.snapshots] == ["FPT", "VCB"]


def test_vnstock_source_enriches_snapshot_with_market_history_and_news() -> None:
    empty = frame({})

    class EquityFundamental:
        def __getattr__(self, _name: str):
            return lambda **_kwargs: empty

    class Fundamental:
        def equity(self, _symbol: str) -> EquityFundamental:
            return EquityFundamental()

    class EquityMarket:
        def ohlcv(self, **_kwargs):
            return pd.DataFrame(
                [
                    {"time": "2026-08-17", "close": 100},
                    {"time": "2026-08-18", "close": 105},
                ]
            )

    class Market:
        def equity(self, _symbol: str) -> EquityMarket:
            return EquityMarket()

    class Company:
        def news(self):
            return pd.DataFrame([{"title": "Kết quả kinh doanh mới", "publish_date": "2026-08-18"}])

    class Index:
        def members(self, **_kwargs):
            return pd.DataFrame([{"symbol": "FPT"}])

    class Reference:
        index = Index()

        def company(self, _symbol: str) -> Company:
            return Company()

    collection = VnstockDataSource(
        reference=Reference(), fundamental=Fundamental(), market=Market()
    ).collect()

    assert collection.snapshots[0].latest_price == 105
    assert collection.snapshots[0].news[0].title == "Kết quả kinh doanh mới"


def test_vnstock_source_uses_configured_fallback_when_index_lookup_fails() -> None:
    empty = frame({})

    class Equity:
        def __getattr__(self, _name: str):
            return lambda **_kwargs: empty

    class Fundamental:
        def equity(self, _symbol: str) -> Equity:
            return Equity()

    class Index:
        def members(self, **_kwargs) -> pd.DataFrame:
            raise ConnectionError("index unavailable")

    class Reference:
        index = Index()

    collection = VnstockDataSource(
        reference=Reference(),
        fundamental=Fundamental(),
        fallback_symbols=("FPT",),
    ).collect()

    assert collection.snapshots[0].symbol == "FPT"
    assert collection.errors[0].startswith("VN30:")


def test_vnstock_source_keeps_partial_snapshot_when_one_report_fails() -> None:
    empty = frame({})

    class Equity:
        def ratios(self, **_kwargs):
            return empty

        def income_statement(self, **_kwargs):
            return empty

        def balance_sheet(self, **_kwargs):
            return empty

        def cash_flow(self, **_kwargs):
            raise ConnectionError("cash flow unavailable")

    class Fundamental:
        def equity(self, _symbol: str) -> Equity:
            return Equity()

    class Index:
        def members(self, **_kwargs) -> pd.DataFrame:
            return pd.DataFrame([{"symbol": "FPT"}])

    class Reference:
        index = Index()

    collection = VnstockDataSource(
        reference=Reference(), fundamental=Fundamental()
    ).collect()

    assert collection.snapshots[0].symbol == "FPT"
    assert any("cash_flow" in warning for warning in collection.snapshots[0].warnings)
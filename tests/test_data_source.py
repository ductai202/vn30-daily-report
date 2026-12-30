from datetime import UTC, datetime

import pandas as pd
import pytest

from vn30_report.cache import SnapshotCache
from vn30_report.data_source import VnstockDataSource, _index_snapshot, build_snapshot
from vn30_report.resilience import SourceHealth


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


def test_non_positive_valuation_multiples_are_treated_as_missing() -> None:
    snapshot = build_snapshot(
        symbol="TCX",
        company_name="TCX",
        company_type="non_financial",
        ratios=frame({"pe_ratio": (0.0, 0.0), "pb_ratio": (-1.0, 0.0)}),
        income=frame({}),
        balance=frame({}),
        cash_flow=frame({}),
    )

    assert snapshot.metrics["pe"] is None
    assert snapshot.metrics["pb"] is None


def test_index_snapshot_calculates_change_and_turnover_ratio_inputs() -> None:
    history = pd.DataFrame(
        [
            {"time": "2026-08-20", "close": 1_500.0, "value": 20_000.0},
            {"time": "2026-08-21", "close": 1_515.0, "value": 24_000.0},
        ]
    )

    snapshot = _index_snapshot("VNINDEX", history)

    assert snapshot is not None
    assert snapshot.close == 1_515.0
    assert snapshot.change_percent == pytest.approx(0.01)
    assert snapshot.turnover == 24_000.0
    assert snapshot.average_turnover_20d == 22_000.0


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

    collection = VnstockDataSource(reference=Reference(), fundamental=Fundamental()).collect()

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

    collection = VnstockDataSource(reference=Reference(), fundamental=Fundamental()).collect()

    assert not collection.errors
    assert [snapshot.symbol for snapshot in collection.snapshots] == ["FPT", "VCB"]


def test_vnstock_source_skips_all_calls_when_kbs_probe_fails() -> None:
    calls: list[str] = []

    class Index:
        def members(self, **_kwargs):
            calls.append("members")
            return pd.Series(["FPT"], name="symbol")

    class Reference:
        index = Index()

    class Fundamental:
        def equity(self, _symbol: str):
            calls.append("fundamental")
            raise AssertionError("KBS must not be called while circuit is open")

    collection = VnstockDataSource(
        reference=Reference(),
        fundamental=Fundamental(),
        fallback_symbols=("FPT",),
        health_probe=lambda: SourceHealth("KBS", False, "connect timeout"),
    ).collect()

    assert calls == []
    assert collection.snapshots == ()
    assert collection.errors == ("KBS unavailable: connect timeout",)


def test_vnstock_source_uses_cached_fundamentals_when_kbs_probe_fails(tmp_path) -> None:
    cache = SnapshotCache(tmp_path / "fundamentals.json")
    cache.save(
        build_snapshot(
            symbol="FPT",
            company_name="FPT",
            company_type="non_financial",
            ratios=frame({"roe": (22.0, 25.0), "pe_ratio": (18.0, 17.0)}),
            income=frame({}),
            balance=frame({}),
            cash_flow=frame({}),
        ),
        fetched_at=datetime(2026, 8, 17, tzinfo=UTC),
    )

    collection = VnstockDataSource(
        reference=object(),
        fundamental=object(),
        fallback_symbols=("FPT", "VCB"),
        health_probe=lambda: SourceHealth("KBS", False, "connect timeout"),
        cache=cache,
        now=lambda: datetime(2026, 8, 18, tzinfo=UTC),
    ).collect()

    assert [snapshot.symbol for snapshot in collection.snapshots] == ["FPT"]
    assert "1 ngày tuổi" in collection.snapshots[0].warnings[-1]
    assert "1/2 mã từ cache" in collection.errors[-1]


def test_vnstock_source_opens_circuit_after_first_mid_run_connection_failure() -> None:
    calls: list[str] = []

    class Equity:
        def ratios(self, **_kwargs):
            calls.append("ratios")
            raise ConnectionError("connect timeout")

        def income_statement(self, **_kwargs):
            calls.append("income_statement")
            return frame({})

    class Fundamental:
        def equity(self, symbol: str) -> Equity:
            calls.append(f"equity:{symbol}")
            return Equity()

    class Index:
        def members(self, **_kwargs):
            return pd.Series(["FPT", "VCB"], name="symbol")

    class Reference:
        index = Index()

    collection = VnstockDataSource(
        reference=Reference(),
        fundamental=Fundamental(),
        health_probe=lambda: SourceHealth("KBS", True, "HTTP 200"),
    ).collect()

    assert calls == ["equity:FPT", "ratios"]
    assert collection.snapshots == ()
    assert collection.errors[0].startswith("KBS unavailable during FPT")


def test_vnstock_source_enriches_snapshot_with_market_history() -> None:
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

    class Index:
        def members(self, **_kwargs):
            return pd.DataFrame([{"symbol": "FPT"}])

    class Reference:
        index = Index()

    collection = VnstockDataSource(
        reference=Reference(), fundamental=Fundamental(), market=Market()
    ).collect()

    assert collection.snapshots[0].latest_price == 105
    assert collection.snapshots[0].news == ()


def test_vnstock_source_collects_corporate_context_only_for_requested_symbols() -> None:
    calls: list[str] = []

    class Company:
        def news(self):
            calls.append("FPT:news")
            return pd.DataFrame(
                [
                    {
                        "title": "FPT ký hợp đồng mới",
                        "publish_date": "2026-08-18T01:00:00+00:00",
                    }
                ]
            )

        def events(self):
            calls.append("FPT:events")
            return pd.DataFrame(
                [
                    {
                        "title": "FPT chốt quyền cổ tức",
                        "date": "2026-08-18T02:00:00+00:00",
                    }
                ]
            )

        def insider_trading(self):
            calls.append("FPT:insider")
            return pd.DataFrame()

    class Reference:
        def company(self, symbol: str) -> Company:
            assert symbol == "FPT"
            return Company()

    source = VnstockDataSource(
        reference=Reference(),
        fundamental=object(),
        now=lambda: datetime(2026, 8, 18, 3, tzinfo=UTC),
    )

    context = source.collect_context(companies=(("FPT", "FPT Corporation"),))

    assert calls == ["FPT:news", "FPT:events", "FPT:insider"]
    assert [item.title for item in context.items] == [
        "FPT chốt quyền cổ tức",
        "FPT ký hợp đồng mới",
    ]
    assert all(item.symbols == ("FPT",) for item in context.items)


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

    collection = VnstockDataSource(reference=Reference(), fundamental=Fundamental()).collect()

    assert collection.snapshots[0].symbol == "FPT"
    assert any("cash_flow" in warning for warning in collection.snapshots[0].warnings)

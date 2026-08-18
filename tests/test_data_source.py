import pandas as pd
import pytest

from vn30_report.data_source import VnstockDataSource, build_snapshot


def frame(rows: dict[str, tuple[float, float]]) -> pd.DataFrame:
    result = pd.DataFrame(
        [
            {"item_id": item_id, "2026-Q1": values[0], "2026-Q2": values[1]}
            for item_id, values in rows.items()
        ]
    )
    result.attrs["periods"] = ["2026-Q1", "2026-Q2"]
    return result


def test_build_snapshot_calculates_metrics_from_standardized_frames() -> None:
    snapshot = build_snapshot(
        symbol="FPT",
        company_name="FPT Corporation",
        company_type="non_financial",
        ratios=frame(
            {
                "roe": (0.22, 0.25),
                "net_margin": (0.14, 0.15),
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
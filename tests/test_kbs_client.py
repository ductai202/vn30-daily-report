import pytest

from vn30_report.data_source import build_snapshot
from vn30_report.kbs_client import (
    KbsFundamental,
    KbsMarket,
    KbsReference,
    _parse_finance_response,
    _parse_ohlcv_response,
)


class FakeHttpClient:
    def __init__(self, responses: dict[str, dict]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict | None]] = []

    def get_json(self, path: str, params: dict | None = None) -> dict:
        self.calls.append((path, params))
        if params and "type" in params:
            key = f"{path}:{params['type']}"
            if key in self.responses:
                return self.responses[key]
        return self.responses.get(path, {})


def _sample_head() -> list[dict]:
    return [
        {"ID": 1, "YearPeriod": 2026, "TermCode": "Q3", "TermName": "Quý 3"},
        {"ID": 2, "YearPeriod": 2026, "TermCode": "Q2", "TermName": "Quý 2"},
        {"ID": 3, "YearPeriod": 2026, "TermCode": "Q1", "TermName": "Quý 1"},
        {"ID": 1, "YearPeriod": 2025, "TermCode": "Q4", "TermName": "Quý 4"},
    ]


def test_kbs_reference_members_returns_uppercase_symbols() -> None:
    http = FakeHttpClient({"index/30/stocks": {"status": 200, "data": ["fpt", "VCB"]}})
    frame = KbsReference(http).index.members(symbol="VN30")

    assert list(frame["symbol"]) == ["FPT", "VCB"]


def test_parse_finance_response_maps_ratios_and_yoy_growth() -> None:
    payload = {
        "Head": _sample_head(),
        "Content": {
            "Nhóm chỉ số Định giá": [
                {
                    "ReportNormID": 55,
                    "NameEn": "P/E",
                    "Unit": "Lần",
                    "Value1": 20.96,
                    "Value2": 11.72,
                },
                {"ReportNormID": 57, "NameEn": "P/B", "Unit": "Lần", "Value1": 4.7, "Value2": 3.0},
            ],
            "Nhóm chỉ số Sinh lợi": [
                {
                    "ReportNormID": 44,
                    "NameEn": "Net profit margin",
                    "Unit": "%",
                    "Value1": 16.16,
                    "Value2": 18.64,
                },
                {
                    "ReportNormID": 122,
                    "NameEn": "ROE Trailling",
                    "Unit": "%",
                    "Value1": 27.62,
                    "Value2": 26.46,
                },
            ],
            "Nhóm chỉ số Tăng trưởng": [
                {"ReportNormID": 30, "NameEn": "Net revenue", "Unit": "%", "Value1": 13.94},
                {
                    "ReportNormID": 33,
                    "NameEn": "Profit after tax for shareholders of the parent company",
                    "Unit": "%",
                    "Value1": 20.93,
                },
            ],
            "Nhóm chỉ số Thanh khoản": [
                {"ReportNormID": 4, "NameEn": "Short-term ratio", "Unit": "Lần", "Value1": 1.36},
            ],
            "Nhóm chỉ số Đòn bẩy tài chính": [
                {"ReportNormID": 11, "NameEn": "Debt to equity", "Unit": "%", "Value1": 50.95},
            ],
        },
    }
    ratios = _parse_finance_response(payload, "ratios")
    snapshot = build_snapshot(
        symbol="FPT",
        company_name="FPT",
        company_type="non_financial",
        ratios=ratios,
        income=_parse_finance_response({}, "income_statement"),
        balance=_parse_finance_response({}, "balance_sheet"),
        cash_flow=_parse_finance_response({}, "cash_flow"),
    )

    assert snapshot.as_of == "2026-Q3"
    assert snapshot.metrics["pe"] == pytest.approx(20.96)
    assert snapshot.metrics["pb"] == pytest.approx(4.7)
    assert snapshot.metrics["roe"] == pytest.approx(0.2762)
    assert snapshot.metrics["net_margin"] == pytest.approx(0.1616)
    assert snapshot.metrics["current_ratio"] == pytest.approx(1.36)
    assert snapshot.metrics["debt_to_equity"] == pytest.approx(0.5095)
    assert snapshot.metrics["revenue_growth"] == pytest.approx(0.1394)
    assert snapshot.metrics["profit_growth"] == pytest.approx(0.2093)


def test_parse_finance_response_maps_bank_ratios() -> None:
    payload = {
        "Head": _sample_head(),
        "Content": {
            "Nhóm chỉ số Sinh lợi": [
                {
                    "ReportNormID": 108,
                    "NameEn": "Net interest margin (NIM)",
                    "Unit": "%",
                    "Value1": 0.66,
                },
                {
                    "ReportNormID": 122,
                    "NameEn": "ROE Trailling",
                    "Unit": "%",
                    "Value1": 17.51,
                },
            ],
            "Nhóm chỉ số Tăng trưởng": [
                {
                    "ReportNormID": 112,
                    "NameEn": "Net interest income",
                    "Unit": "%",
                    "Value1": -2.78,
                },
            ],
        },
    }
    ratios = _parse_finance_response(payload, "ratios")
    snapshot = build_snapshot(
        symbol="VCB",
        company_name="VCB",
        company_type="bank",
        ratios=ratios,
        income=_parse_finance_response({}, "income_statement"),
        balance=_parse_finance_response({}, "balance_sheet"),
        cash_flow=_parse_finance_response({}, "cash_flow"),
    )

    assert snapshot.metrics["net_interest_margin"] == pytest.approx(0.0066)
    assert snapshot.metrics["roe"] == pytest.approx(0.1751)
    assert snapshot.metrics["revenue_growth"] == pytest.approx(-0.0278)


def test_kbs_fundamental_requests_expected_report_types() -> None:
    http = FakeHttpClient({})
    equity = KbsFundamental(http).equity("fpt")
    equity.ratios(period="quarter")
    equity.income_statement(period="quarter")
    equity.balance_sheet(period="quarter")
    equity.cash_flow(period="quarter")

    assert [call[1]["type"] for call in http.calls] == ["CSTC", "KQKD", "CDKT", "LCTT"]
    assert all(call[0] == "stock/finance-info/FPT" for call in http.calls)


def test_parse_ohlcv_response_sorts_and_limits_rows() -> None:
    payload = {
        "symbol": "FPT",
        "data_day": [
            {"t": "2026-12-30 07:00", "o": 45500, "h": 45600, "l": 44600, "c": 44600, "v": 100},
            {
                "t": "2026-12-28 07:00",
                "o": 47200,
                "h": 47450,
                "l": 44750,
                "c": 44800,
                "v": 300,
                "va": 356,
            },
            {
                "t": "2026-12-29 07:00",
                "o": 44600,
                "h": 45600,
                "l": 44600,
                "c": 45400,
                "v": 200,
                "va": 164,
            },
        ],
    }
    frame = _parse_ohlcv_response(payload, count=2)

    assert list(frame["time"]) == ["2026-12-29 07:00", "2026-12-30 07:00"]
    assert list(frame["close"]) == [45400.0, 44600.0]


def test_kbs_market_calls_stock_and_index_paths() -> None:
    http = FakeHttpClient({})
    market = KbsMarket(http)
    market.equity("fpt").ohlcv(count=2)
    market.index("vnindex").ohlcv(count=21)

    assert [call[0] for call in http.calls] == [
        "stocks/FPT/data_day",
        "index/VNINDEX/data_day",
    ]

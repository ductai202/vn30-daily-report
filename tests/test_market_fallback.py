from datetime import UTC, datetime

import pytest

from vn30_report.market_fallback import (
    collect_fallback_market,
    enrich_snapshots_with_ssi,
    fetch_dnse_index_snapshot,
    fetch_ssi_vn30_quotes,
)
from vn30_report.models import FundamentalSnapshot


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


def test_fetch_ssi_vn30_quotes_parses_price_change_and_name() -> None:
    def requester(_url, **_kwargs):
        return FakeResponse(
            {
                "data": [
                    {
                        "stockSymbol": "fpt",
                        "companyNameVi": "Công ty Cổ phần FPT",
                        "matchedPrice": 44600,
                        "priceChange": -800,
                        "priceChangePercent": -1.76,
                    }
                ]
            }
        )

    quotes = fetch_ssi_vn30_quotes(requester=requester)

    assert quotes["FPT"]["price"] == 44600.0
    assert quotes["FPT"]["change_percent"] == pytest.approx(-0.0176)
    assert quotes["FPT"]["company_name"] == "Công ty Cổ phần FPT"


def test_fetch_dnse_index_snapshot_calculates_change_and_date() -> None:
    def requester(_url, **_kwargs):
        return FakeResponse({"t": [1798509600, 1798596000], "c": [1571.66, 1574.46]})

    snap, as_of = fetch_dnse_index_snapshot(
        "VNINDEX", requester=requester, now=datetime(2026, 12, 30, tzinfo=UTC)
    )

    assert snap is not None
    assert snap.symbol == "VNINDEX"
    assert snap.close == pytest.approx(1574.46)
    assert snap.change_percent == pytest.approx(1574.46 / 1571.66 - 1.0)
    assert as_of == "2026-12-30"


def test_collect_fallback_market_combines_ssi_breadth_and_dnse_indices() -> None:
    def requester(url, params=None, **_kwargs):
        if "iboard-query.ssi.com.vn" in url:
            return FakeResponse(
                {
                    "data": [
                        {
                            "stockSymbol": "FPT",
                            "companyNameVi": "Công ty Cổ phần FPT",
                            "matchedPrice": 44600,
                            "priceChange": 500,
                            "priceChangePercent": 1.1,
                        },
                        {
                            "stockSymbol": "VCB",
                            "matchedPrice": 44350,
                            "priceChange": -200,
                            "priceChangePercent": -0.45,
                        },
                        {
                            "stockSymbol": "HPG",
                            "matchedPrice": 18250,
                            "priceChange": 0,
                            "priceChangePercent": 0,
                        },
                    ]
                }
            )
        if params and params.get("symbol") == "VNINDEX":
            return FakeResponse({"t": [1798509600, 1798596000], "c": [1570.0, 1574.46]})
        return FakeResponse({"t": [1798509600, 1798596000], "c": [1665.0, 1670.04]})

    quotes, market, errors = collect_fallback_market(
        requester=requester, now=datetime(2026, 12, 30, tzinfo=UTC)
    )

    assert not errors
    assert market is not None
    assert market.source == "DNSE + SSI"
    assert market.advancers == 1
    assert market.decliners == 1
    assert market.unchanged == 1
    assert [idx.symbol for idx in market.indices] == ["VNINDEX", "VN30"]

    base = (FundamentalSnapshot("FPT", "FPT", "non_financial", "2026-Q3", {}),)
    enriched = enrich_snapshots_with_ssi(base, quotes)
    assert enriched[0].latest_price == 44600.0
    assert enriched[0].company_name == "Công ty Cổ phần FPT"
    assert enriched[0].price_change_percent == pytest.approx(0.011)

"""Lightweight direct HTTP client for KB Securities (KBS) public endpoints.

Replaces the removed PyPI ``vnstock`` v4 dependency with minimal ``requests``
calls returning the standardized DataFrame shapes expected by
``vn30_report.data_source``.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
import requests

KBS_BASE_URL = "https://kbbuddywts.kbsec.com.vn/iis-server/investment"
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/124 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
}
DEFAULT_TIMEOUT = (5.0, 15.0)

_GROUP_CODE = {
    "VN30": "30",
    "VN100": "100",
    "HOSE": "HOSE",
    "HNX": "HNX",
    "UPCOM": "UPCOM",
}

_REPORT_TYPE_CODE = {
    "ratios": "CSTC",
    "income_statement": "KQKD",
    "balance_sheet": "CDKT",
    "cash_flow": "LCTT",
}

# ReportNormID values observed on KBS finance-info (CSTC / KQKD / CDKT / LCTT).
# Using stable numeric IDs avoids breakage from whitespace or wording changes.
_RATIO_ID_MAP: dict[int, str] = {
    4: "current_ratio",
    11: "debt_to_equity_pct",
    12: "liabilities_to_equity_pct",
    30: "revenue_growth_yoy",
    33: "profit_growth_yoy",
    44: "net_margin",
    45: "roe_quarterly",
    55: "pe_ratio",
    57: "pb_ratio",
    108: "net_interest_margin",
    112: "revenue_growth_yoy",
    122: "roe",
}

_RATIO_NAME_MAP: dict[str, str] = {
    "p_e": "pe_ratio",
    "p_b": "pb_ratio",
    "roe": "roe_quarterly",
    "roe_trailling": "roe",
    "roe_trailing": "roe",
    "net_profit_margin": "net_margin",
    "short_term_ratio": "current_ratio",
    "current_ratio": "current_ratio",
    "debt_to_equity": "debt_to_equity_pct",
    "liabilities_to_equity": "liabilities_to_equity_pct",
    "net_interest_margin_nim": "net_interest_margin",
    "net_interest_margin": "net_interest_margin",
    "bad_debt_ratio": "non_performing_loan_ratio",
    "non_performing_loan_ratio": "non_performing_loan_ratio",
    "npl": "non_performing_loan_ratio",
    "loan_loss_reserve_ratio": "loan_loss_reserve_ratio",
    "provision_coverage_ratio": "loan_loss_reserve_ratio",
}

_STATEMENT_NAME_MAP: dict[str, str] = {
    "net_revenue": "revenue",
    "revenue": "revenue",
    "operating_income": "revenue",
    "net_interest_income": "revenue",
    "net_profit_after_tax": "net_profit",
    "profit_after_tax": "net_profit",
    "profit_after_tax_for_shareholders_of_the_parent_company": "net_profit",
    "short_term_assets": "current_assets",
    "current_assets": "current_assets",
    "liabilities": "total_liabilities",
    "total_liabilities": "total_liabilities",
    "short_term_liabilities": "current_liabilities",
    "current_liabilities": "current_liabilities",
    "owners_equity": "equity",
    "owner_s_equity": "equity",
    "equity": "equity",
    "net_cash_flows_from_operating_activities": "operating_cash_flow",
    "net_cash_flow_from_operating_activities": "operating_cash_flow",
    "operating_cash_flow": "operating_cash_flow",
}


def _normalize_name(name: str) -> str:
    cleaned = re.sub(r"^\s*(?:[IVX]+|\d+)\.\s*", "", str(name).strip())
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", cleaned.lower()).strip("_")
    return cleaned


def _to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _period_label(head: dict[str, Any]) -> str:
    year = str(head.get("YearPeriod", "")).strip()
    term_code = str(head.get("TermCode", "")).strip().upper()
    if re.fullmatch(r"Q[1-4]", term_code):
        return f"{year}-{term_code}" if year else term_code
    term_name = str(head.get("TermName", "")).strip()
    match = re.search(r"Qu[ýy]\s*([1-4])", term_name, re.IGNORECASE)
    if match:
        return f"{year}-Q{match.group(1)}" if year else f"Q{match.group(1)}"
    return year or "unknown"


def _parse_finance_response(payload: dict[str, Any], report_name: str) -> pd.DataFrame:
    head_list = payload.get("Head") or []
    content = payload.get("Content") or {}
    if not head_list or not content:
        return pd.DataFrame(columns=["item_id"])

    # KBS pairs Value1..ValueN with Head in the order returned on page 1.
    periods: list[str] = []
    for head in head_list:
        label = _period_label(head)
        unique_label = label
        suffix = 1
        while unique_label in periods:
            unique_label = f"{label}_{suffix}"
            suffix += 1
        periods.append(unique_label)

    rows: list[dict[str, Any]] = []
    seen_ids: dict[str, int] = {}
    is_ratios = report_name == "ratios"

    for group_rows in content.values():
        if not isinstance(group_rows, list):
            continue
        for record in group_rows:
            if not isinstance(record, dict):
                continue
            item_en = str(record.get("NameEn") or "").strip()
            item_vi = str(record.get("Name") or "").strip()
            norm_id = record.get("ReportNormID")
            raw_slug = _normalize_name(item_en or item_vi)

            if is_ratios:
                base_id = (
                    _RATIO_ID_MAP.get(int(norm_id))
                    if isinstance(norm_id, int)
                    else None
                ) or _RATIO_NAME_MAP.get(raw_slug, raw_slug)
            else:
                base_id = _STATEMENT_NAME_MAP.get(raw_slug, raw_slug)

            if not base_id:
                continue

            if base_id in seen_ids:
                seen_ids[base_id] += 1
                item_id = f"{base_id}_{seen_ids[base_id]}"
            else:
                seen_ids[base_id] = 1
                item_id = base_id

            row: dict[str, Any] = {
                "item": item_vi,
                "item_en": item_en,
                "item_id": item_id,
                "unit": record.get("Unit") or "",
            }
            for idx, period in enumerate(periods, 1):
                value = _to_float(record.get(f"Value{idx}"))
                if (
                    is_ratios
                    and item_id in ("debt_to_equity_pct", "liabilities_to_equity_pct")
                    and value is not None
                ):
                    value = value / 100.0
                row[period] = value
            rows.append(row)

    # Expose normalized debt_to_equity alias in ratio units (not percentage).
    if is_ratios:
        row_by_id = {row["item_id"]: row for row in rows}
        if "debt_to_equity" not in row_by_id:
            source_row = row_by_id.get("debt_to_equity_pct") or row_by_id.get(
                "liabilities_to_equity_pct"
            )
            if source_row is not None:
                alias_row = dict(source_row)
                alias_row["item_id"] = "debt_to_equity"
                rows.append(alias_row)

    frame = pd.DataFrame(rows) if rows else pd.DataFrame(columns=["item_id"])
    frame.attrs["periods"] = periods
    return frame


def _parse_ohlcv_response(payload: dict[str, Any], count: int | None = None) -> pd.DataFrame:
    items = payload.get("data_day") or []
    if not items:
        return pd.DataFrame(columns=["time", "open", "high", "low", "close", "volume", "value"])
    records = []
    for item in items:
        if not isinstance(item, dict):
            continue
        records.append(
            {
                "time": item.get("t"),
                "open": _to_float(item.get("o")),
                "high": _to_float(item.get("h")),
                "low": _to_float(item.get("l")),
                "close": _to_float(item.get("c")),
                "volume": _to_float(item.get("v")),
                "value": _to_float(item.get("va")),
            }
        )
    frame = pd.DataFrame(records)
    if "time" in frame.columns and not frame.empty:
        frame = frame.sort_values("time").reset_index(drop=True)
    if count is not None and count > 0 and len(frame) > count:
        frame = frame.tail(count).reset_index(drop=True)
    return frame


class _KbsHttpClient:
    def __init__(
        self,
        session: requests.Session | None = None,
        *,
        base_url: str = KBS_BASE_URL,
        timeout: tuple[float, float] = DEFAULT_TIMEOUT,
    ) -> None:
        self.session = session or requests.Session()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        response = self.session.get(
            url,
            params=params,
            headers=DEFAULT_HEADERS,
            timeout=self.timeout,
        )
        response.raise_for_status()
        data = response.json()
        return data if isinstance(data, dict) else {}


class _KbsIndexReference:
    def __init__(self, http: _KbsHttpClient) -> None:
        self._http = http

    def members(self, *, symbol: str = "VN30") -> pd.DataFrame:
        group = _GROUP_CODE.get(symbol.upper(), symbol.upper())
        payload = self._http.get_json(f"index/{group}/stocks")
        data = payload.get("data") or []
        return pd.DataFrame([{"symbol": str(item).upper()} for item in data])


class _KbsCompanyReference:
    def news(self) -> pd.DataFrame:
        return pd.DataFrame()

    def events(self) -> pd.DataFrame:
        return pd.DataFrame()

    def insider_trading(self) -> pd.DataFrame:
        return pd.DataFrame()


class KbsReference:
    def __init__(self, http: _KbsHttpClient | None = None) -> None:
        self._http = http or _KbsHttpClient()
        self.index = _KbsIndexReference(self._http)

    def company(self, symbol: str) -> _KbsCompanyReference:  # noqa: ARG002
        return _KbsCompanyReference()


class _KbsEquityFundamental:
    def __init__(self, http: _KbsHttpClient, symbol: str) -> None:
        self._http = http
        self._symbol = symbol.upper()

    def _fetch(self, report_name: str, *, period: str = "quarter") -> pd.DataFrame:
        term_type = 2 if period == "quarter" else 1
        code = _REPORT_TYPE_CODE[report_name]
        payload = self._http.get_json(
            f"stock/finance-info/{self._symbol}",
            params={
                "page": 1,
                "pageSize": 4,
                "type": code,
                "unit": 1_000_000_000,
                "termtype": term_type,
                "code": self._symbol,
                "languageid": 1,
            },
        )
        return _parse_finance_response(payload, report_name)

    def ratios(self, *, period: str = "quarter") -> pd.DataFrame:
        return self._fetch("ratios", period=period)

    def income_statement(self, *, period: str = "quarter") -> pd.DataFrame:
        return self._fetch("income_statement", period=period)

    def balance_sheet(self, *, period: str = "quarter") -> pd.DataFrame:
        return self._fetch("balance_sheet", period=period)

    def cash_flow(self, *, period: str = "quarter") -> pd.DataFrame:
        return self._fetch("cash_flow", period=period)


class KbsFundamental:
    def __init__(self, http: _KbsHttpClient | None = None) -> None:
        self._http = http or _KbsHttpClient()

    def equity(self, symbol: str) -> _KbsEquityFundamental:
        return _KbsEquityFundamental(self._http, symbol)


class _KbsOhlcvClient:
    def __init__(self, http: _KbsHttpClient, path: str) -> None:
        self._http = http
        self._path = path

    def ohlcv(self, *, count: int = 21) -> pd.DataFrame:
        end = datetime.now(UTC).date()
        # Look back generously to cover weekends and public holidays.
        start = end - timedelta(days=max(count * 3, 45))
        payload = self._http.get_json(
            self._path,
            params={
                "sdate": start.strftime("%d-%m-%Y"),
                "edate": end.strftime("%d-%m-%Y"),
            },
        )
        return _parse_ohlcv_response(payload, count=count)


class KbsMarket:
    def __init__(self, http: _KbsHttpClient | None = None) -> None:
        self._http = http or _KbsHttpClient()

    def equity(self, symbol: str) -> _KbsOhlcvClient:
        return _KbsOhlcvClient(self._http, f"stocks/{symbol.upper()}/data_day")

    def index(self, symbol: str) -> _KbsOhlcvClient:
        return _KbsOhlcvClient(self._http, f"index/{symbol.upper()}/data_day")

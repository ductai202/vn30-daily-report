"""Email-safe chart URL builders using QuickChart (Chart.js PNG rendering).

All charts share a warm, calm editorial palette matching ``report.html`` and
require no extra Python dependencies or inline SVG (which Gmail strips).
"""

from __future__ import annotations

import json
from collections import Counter
from urllib.parse import quote

from vn30_report.models import DailyContext, ScoreResult

QUICKCHART_BASE = "https://quickchart.io/chart"

# Editorial botanical palette (warm paper canvas, calm forest, warm amber, slate blue).
SURFACE_BG = "#FFFFFF"
EMERALD = "#1F6F50"
EMERALD_SOFT = "#3B9B73"
BLUE = "#356E96"
AMBER = "#C97A2B"
CORAL = "#C05652"
MUTED = "#8FA096"
GRID = "#ECE7DF"
INK = "#243129"
SECTOR_PALETTE = (EMERALD, BLUE, AMBER, "#6B7C93", "#7BA58B", CORAL)


def _chart_url(config: dict, *, width: int = 620, height: int = 260) -> str:
    encoded = quote(json.dumps(config, ensure_ascii=False, separators=(",", ":")), safe="")
    bkg = quote(SURFACE_BG)
    return f"{QUICKCHART_BASE}?w={width}&h={height}&devicePixelRatio=2&bkg={bkg}&c={encoded}"


def score_bar_chart_url(candidates: list[ScoreResult]) -> str | None:
    """Horizontal bar chart comparing overall fundamental scores (0-100)."""
    if not candidates:
        return None
    ranked = sorted(candidates, key=lambda item: item.total_score, reverse=True)
    labels = [item.snapshot.symbol for item in ranked]
    values = [round(item.total_score, 1) for item in ranked]
    colors = [
        EMERALD if score >= 75 else BLUE if score >= 60 else AMBER
        for score in values
    ]
    config = {
        "type": "horizontalBar",
        "data": {
            "labels": labels,
            "datasets": [
                {
                    "label": "Điểm cơ bản",
                    "data": values,
                    "backgroundColor": colors,
                    "borderRadius": 6,
                    "barThickness": 22,
                }
            ],
        },
        "options": {
            "legend": {"display": False},
            "layout": {"padding": {"right": 34, "left": 4, "top": 6, "bottom": 4}},
            "scales": {
                "xAxes": [
                    {
                        "ticks": {"min": 0, "max": 100, "stepSize": 25, "fontColor": MUTED},
                        "gridLines": {"color": GRID, "drawBorder": False},
                    }
                ],
                "yAxes": [
                    {
                        "ticks": {"fontColor": INK, "fontSize": 13, "fontStyle": "bold"},
                        "gridLines": {"display": False},
                    }
                ],
            },
            "plugins": {
                "datalabels": {
                    "anchor": "end",
                    "align": "right",
                    "color": INK,
                    "font": {"weight": "bold", "size": 12},
                }
            },
        },
    }
    height = max(170, 56 * len(ranked) + 46)
    return _chart_url(config, width=600, height=height)


def performance_comparison_chart_url(candidates: list[ScoreResult]) -> str | None:
    """Grouped bar chart comparing ROE and YoY revenue/profit growth (%)."""
    if not candidates:
        return None
    labels = [item.snapshot.symbol for item in candidates]
    roe = [
        round(item.snapshot.metrics["roe"] * 100, 1)
        if item.snapshot.metrics.get("roe") is not None
        else 0
        for item in candidates
    ]
    rev_growth = [
        round(item.snapshot.metrics["revenue_growth"] * 100, 1)
        if item.snapshot.metrics.get("revenue_growth") is not None
        else 0
        for item in candidates
    ]
    profit_growth = [
        round(item.snapshot.metrics["profit_growth"] * 100, 1)
        if item.snapshot.metrics.get("profit_growth") is not None
        else 0
        for item in candidates
    ]
    if not any(roe) and not any(rev_growth) and not any(profit_growth):
        return None
    config = {
        "type": "bar",
        "data": {
            "labels": labels,
            "datasets": [
                {"label": "ROE (%)", "data": roe, "backgroundColor": EMERALD},
                {"label": "Tăng DT (%)", "data": rev_growth, "backgroundColor": BLUE},
                {"label": "Tăng LN (%)", "data": profit_growth, "backgroundColor": AMBER},
            ],
        },
        "options": {
            "legend": {
                "position": "bottom",
                "labels": {"fontColor": INK, "boxWidth": 12, "padding": 14},
            },
            "scales": {
                "xAxes": [
                    {
                        "ticks": {"fontColor": INK, "fontStyle": "bold", "fontSize": 12},
                        "gridLines": {"display": False},
                    }
                ],
                "yAxes": [
                    {
                        "ticks": {"fontColor": MUTED},
                        "gridLines": {"color": GRID, "drawBorder": False},
                    }
                ],
            },
            "plugins": {"datalabels": {"display": False}},
        },
    }
    return _chart_url(config, width=600, height=265)


def valuation_scatter_chart_url(candidates: list[ScoreResult]) -> str | None:
    """Scatter chart plotting P/E (x) vs ROE % (y) with ticker labels."""
    points = []
    labels = []
    for item in candidates:
        pe = item.snapshot.metrics.get("pe")
        roe = item.snapshot.metrics.get("roe")
        if pe is None or roe is None or pe <= 0:
            continue
        points.append({"x": round(pe, 1), "y": round(roe * 100, 1)})
        labels.append(item.snapshot.symbol)
    if len(points) < 2:
        return None
    config = {
        "type": "scatter",
        "data": {
            "datasets": [
                {
                    "label": "Mã cổ phiếu",
                    "data": points,
                    "backgroundColor": EMERALD,
                    "pointRadius": 8,
                    "pointHoverRadius": 10,
                }
            ]
        },
        "options": {
            "legend": {"display": False},
            "layout": {"padding": {"top": 24, "right": 34, "left": 8, "bottom": 6}},
            "scales": {
                "xAxes": [
                    {
                        "scaleLabel": {
                            "display": True,
                            "labelString": "P/E (thấp hơn = giá mềm hơn)",
                            "fontColor": MUTED,
                        },
                        "ticks": {"fontColor": MUTED, "beginAtZero": True},
                        "gridLines": {"color": GRID, "drawBorder": False},
                    }
                ],
                "yAxes": [
                    {
                        "scaleLabel": {
                            "display": True,
                            "labelString": "ROE % (cao hơn = sinh lời tốt)",
                            "fontColor": MUTED,
                        },
                        "ticks": {"fontColor": MUTED, "beginAtZero": True},
                        "gridLines": {"color": GRID, "drawBorder": False},
                    }
                ],
            },
            "plugins": {
                "datalabels": {
                    "display": True,
                    "align": "top",
                    "offset": 6,
                    "color": INK,
                    "font": {"weight": "bold", "size": 12},
                    "formatter": labels,
                }
            },
        },
    }
    # Use a simple JS formatter function isn't safe in JSON; QuickChart renders
    # `label` cleanly when each symbol is its own dataset!
    datasets = [
        {
            "label": symbol,
            "data": [point],
            "backgroundColor": SECTOR_PALETTE[idx % len(SECTOR_PALETTE)],
            "pointRadius": 9,
        }
        for idx, (symbol, point) in enumerate(zip(labels, points, strict=True))
    ]
    config["data"]["datasets"] = datasets
    config["options"]["legend"] = {
        "display": True,
        "position": "bottom",
        "labels": {"fontColor": INK, "boxWidth": 10, "padding": 12, "usePointStyle": True},
    }
    config["options"]["plugins"]["datalabels"] = {"display": False}
    return _chart_url(config, width=600, height=275)


def overview_donut_chart_url(
    candidates: list[ScoreResult],
    *,
    context: DailyContext,
    sector_by_symbol: dict[str, str],
    sector_labels: dict[str, str],
) -> tuple[str | None, str | None]:
    """Return ``(url, title)`` for a doughnut chart of market breadth or sectors."""
    market = context.market
    if (
        market is not None
        and market.advancers is not None
        and (market.advancers + (market.decliners or 0) + (market.unchanged or 0)) > 0
    ):
        adv = market.advancers or 0
        unc = market.unchanged or 0
        dec = market.decliners or 0
        config = {
            "type": "doughnut",
            "data": {
                "labels": [f"Tăng ({adv})", f"Đứng ({unc})", f"Giảm ({dec})"],
                "datasets": [{"data": [adv, unc, dec], "backgroundColor": [EMERALD, MUTED, CORAL]}],
            },
            "options": {
                "cutoutPercentage": 62,
                "legend": {
                    "position": "bottom",
                    "labels": {"fontColor": INK, "boxWidth": 11, "padding": 12},
                },
                "plugins": {
                    "datalabels": {"display": False},
                    "doughnutlabel": {
                        "labels": [
                            {"text": str(adv + unc + dec), "font": {"size": 24, "weight": "bold"}},
                            {"text": "mã VN30", "font": {"size": 12}, "color": MUTED},
                        ]
                    },
                },
            },
        }
        return _chart_url(config, width=360, height=245), "Độ rộng thị trường VN30"

    if not candidates:
        return None, None
    counts = Counter(
        sector_labels.get(sector_by_symbol.get(item.snapshot.symbol, ""), "Khác")
        for item in candidates
    )
    labels = [f"{name} ({count})" for name, count in counts.items()]
    data = list(counts.values())
    colors = [SECTOR_PALETTE[idx % len(SECTOR_PALETTE)] for idx in range(len(labels))]
    config = {
        "type": "doughnut",
        "data": {
            "labels": labels,
            "datasets": [{"data": data, "backgroundColor": colors}],
        },
        "options": {
            "cutoutPercentage": 62,
            "legend": {
                "position": "bottom",
                "labels": {"fontColor": INK, "boxWidth": 11, "padding": 12},
            },
            "plugins": {
                "datalabels": {"display": False},
                "doughnutlabel": {
                    "labels": [
                        {"text": str(len(candidates)), "font": {"size": 24, "weight": "bold"}},
                        {"text": "mã nổi bật", "font": {"size": 12}, "color": MUTED},
                    ]
                },
            },
        },
    }
    return _chart_url(config, width=360, height=245), "Cơ cấu ngành của các mã nổi bật"

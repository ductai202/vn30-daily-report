from pathlib import Path

from vn30_report.settings import load_settings


def test_load_settings_reads_report_thresholds_and_fallback_symbols(tmp_path: Path) -> None:
    config = tmp_path / "report.toml"
    config.write_text(
        """
[report]
minimum_score = 65
minimum_coverage = 0.75
limit = 4
gemini_model = "test-model"
fallback_symbols = ["FPT", "VCB"]
""",
        encoding="utf-8",
    )

    settings = load_settings(config)

    assert settings.minimum_score == 65
    assert settings.minimum_coverage == 0.75
    assert settings.limit == 4
    assert settings.gemini_model == "test-model"
    assert settings.fallback_symbols == ("FPT", "VCB")


def test_production_settings_use_current_gemini_model() -> None:
    config = Path(__file__).parents[1] / "config" / "report.toml"

    settings = load_settings(config)

    assert settings.gemini_model == "gemini-3.5-flash-lite"


def test_production_settings_configure_kbs_resilience() -> None:
    config = Path(__file__).parents[1] / "config" / "report.toml"

    settings = load_settings(config)

    assert settings.kbs_probe_timeout_seconds == 12
    assert settings.financial_cache_max_age_days == 14
    assert settings.financial_cache_path == Path(".cache/vn30-fundamentals.json")


def test_production_settings_configure_hybrid_context_sources() -> None:
    config = Path(__file__).parents[1] / "config" / "report.toml"

    settings = load_settings(config)

    assert settings.context_enabled
    assert settings.context_timeout_seconds == 8
    assert settings.context_lookback_hours == 48
    assert settings.context_feeds[0].name == "VnExpress Kinh doanh"
    assert {query.topic for query in settings.macro_queries} == {
        "monetary",
            "growth",
            "market",
            "commodities",
    }
    assert settings.sector_by_symbol["ACB"] == "banking"
    assert "banking" in settings.sectors_by_topic["monetary"]

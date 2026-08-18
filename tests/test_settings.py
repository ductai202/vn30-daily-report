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
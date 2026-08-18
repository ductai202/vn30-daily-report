from vn30_report.ai_summary import GeminiSummarizer, build_prompt
from vn30_report.models import FundamentalSnapshot, NewsItem, ScoreResult


def test_gemini_summarizer_defaults_to_current_model() -> None:
    client = type("Client", (), {"models": object()})()

    summarizer = GeminiSummarizer(client=client)

    assert summarizer.model == "gemini-3.5-flash-lite"


def test_prompt_contains_only_grounded_metrics_and_prohibits_invented_advice() -> None:
    snapshot = FundamentalSnapshot(
        "FPT",
        "FPT Corporation",
        "non_financial",
        "2026-Q2",
        {"roe": 0.25, "pe": 17.0},
        latest_price=105.0,
        price_change_percent=0.05,
        news=(NewsItem("Kết quả kinh doanh mới", "2026-08-18", "https://example.com"),),
    )

    prompt = build_prompt([ScoreResult(snapshot, 75.0, 0.8)])

    assert '"symbol": "FPT"' in prompt
    assert '"pe": 17.0' in prompt
    assert '"latest_price": 105.0' in prompt
    assert "Kết quả kinh doanh mới" in prompt
    assert "không được tự thêm số liệu" in prompt
    assert "không đưa ra giá mục tiêu" in prompt


def test_gemini_summarizer_parses_structured_response() -> None:
    snapshot = FundamentalSnapshot("FPT", "FPT", "non_financial", "2026-Q2", {"roe": 0.25})
    candidate = ScoreResult(snapshot, 75.0, 0.8)

    class Models:
        def generate_content(self, **_kwargs):
            return type(
                "Response",
                (),
                {
                    "text": (
                        '{"overview":"Tăng trưởng tích cực.","companies":['
                        '{"symbol":"FPT","thesis":"Hiệu quả tốt.",'
                        '"positives":["ROE cao"],"risks":["Định giá cần theo dõi"]}]}'
                    )
                },
            )()

    client = type("Client", (), {"models": Models()})()
    narrative = GeminiSummarizer(client=client, model="test-model").summarize([candidate])

    assert narrative.overview == "Tăng trưởng tích cực."
    assert narrative.companies[0].symbol == "FPT"
    assert narrative.warning is None


def test_gemini_failure_returns_quantitative_report_fallback() -> None:
    snapshot = FundamentalSnapshot("FPT", "FPT", "non_financial", "2026-Q2", {"roe": 0.25})

    class Models:
        def generate_content(self, **_kwargs):
            raise RuntimeError("quota exceeded")

    client = type("Client", (), {"models": Models()})()
    narrative = GeminiSummarizer(client=client).summarize([ScoreResult(snapshot, 75.0, 0.8)])

    assert narrative.companies == ()
    assert narrative.warning is not None
    assert "quota exceeded" in narrative.warning
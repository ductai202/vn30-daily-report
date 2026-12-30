from datetime import UTC, datetime

from vn30_report.ai_summary import GeminiSummarizer, build_prompt
from vn30_report.models import (
    ContextItem,
    DailyContext,
    FundamentalSnapshot,
    MarketIndexSnapshot,
    MarketSnapshot,
    NewsItem,
    ScoreResult,
)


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


def test_prompt_includes_sourced_macro_context_and_candidate_sector() -> None:
    snapshot = FundamentalSnapshot("FPT", "FPT", "non_financial", "2026-Q2", {"roe": 0.25})
    context = DailyContext(
        (
            ContextItem(
                "FDI công nghệ tăng",
                "Báo Kinh tế",
                "https://example.com/fdi",
                datetime(2026, 8, 18, tzinfo=UTC),
                datetime(2026, 8, 18, tzinfo=UTC),
                "macro",
                "growth",
                relevant_sectors=("technology",),
            ),
        )
    )

    prompt = build_prompt(
        [ScoreResult(snapshot, 75.0, 0.8)],
        context=context,
        sector_by_symbol={"FPT": "technology"},
    )

    assert '"id": "ctx-1"' in prompt
    assert '"source": "Báo Kinh tế"' in prompt
    assert '"sector": "technology"' in prompt
    assert "chỉ được viện dẫn source ID" in prompt


def test_gemini_summarizer_filters_unknown_context_references() -> None:
    snapshot = FundamentalSnapshot("FPT", "FPT", "non_financial", "2026-Q2", {"roe": 0.25})
    candidate = ScoreResult(snapshot, 75.0, 0.8)
    context = DailyContext(
        (
            ContextItem(
                "FDI công nghệ tăng",
                "Báo Kinh tế",
                "https://example.com/fdi",
                datetime(2026, 8, 18, tzinfo=UTC),
                datetime(2026, 8, 18, tzinfo=UTC),
                "macro",
                "growth",
                relevant_sectors=("technology",),
            ),
        )
    )

    class Models:
        def generate_content(self, **_kwargs):
            return type(
                "Response",
                (),
                {
                    "text": (
                        '{"overview":"Tổng quan","macro_overview":"FDI tích cực.",'
                        '"sector_implications":[{"sector":"technology",'
                        '"impact":"Nhu cầu có thể tăng.","source_ids":["ctx-1","ctx-999"]}],'
                        '"companies":[{"symbol":"FPT","thesis":"Hiệu quả tốt.",'
                        '"positives":[],"risks":[],"outside_context":"Có hợp đồng mới.",'
                        '"source_ids":["ctx-999"]}]}'
                    )
                },
            )()

    client = type("Client", (), {"models": Models()})()
    narrative = GeminiSummarizer(client=client).summarize(
        [candidate],
        context=context,
        sector_by_symbol={"FPT": "technology"},
    )

    assert narrative.macro_overview == "FDI tích cực."
    assert narrative.sector_implications[0].source_ids == ("ctx-1",)
    assert narrative.companies[0].source_ids == ()


def test_prompt_includes_market_dashboard_data() -> None:
    snapshot = FundamentalSnapshot("FPT", "FPT", "non_financial", "2026-Q2", {"roe": 0.25})
    context = DailyContext(
        market=MarketSnapshot(
            "2026-08-21",
            (MarketIndexSnapshot("VNINDEX", 1515.0, 0.01, 24_000.0, 20_000.0),),
            advancers=20,
            decliners=8,
            unchanged=2,
        )
    )

    prompt = build_prompt([ScoreResult(snapshot, 75.0, 0.8)], context=context)

    assert '"symbol": "VNINDEX"' in prompt
    assert '"advancers": 20' in prompt
    assert "người mới tìm hiểu tài chính" in prompt


def test_gemini_summarizer_parses_reader_aids_and_company_operations() -> None:
    snapshot = FundamentalSnapshot("FPT", "FPT", "non_financial", "2026-Q2", {"roe": 0.25})
    candidate = ScoreResult(snapshot, 75.0, 0.8)

    class Models:
        def generate_content(self, **_kwargs):
            return type(
                "Response",
                (),
                {
                    "text": (
                        '{"overview":"Tổng quan","quick_takeaways":["Ý chính"],'
                        '"market_view":"Trung tính","watch_items":["Thanh khoản"],'
                        '"glossary":[{"term":"ROE","explanation":"Lợi nhuận trên vốn."}],'
                        '"companies":[{"symbol":"FPT","thesis":"Ổn định",'
                        '"positives":[],"risks":[],"business_summary":"Công nghệ",'
                        '"recent_operations":["Ký hợp đồng mới"],'
                        '"watch_items":["Doanh thu quốc tế"]}]}'
                    )
                },
            )()

    narrative = GeminiSummarizer(
        client=type("Client", (), {"models": Models()})()
    ).summarize([candidate])

    assert narrative.quick_takeaways == ("Ý chính",)
    assert narrative.glossary[0].term == "ROE"
    assert narrative.companies[0].recent_operations == ("Ký hợp đồng mới",)


def test_gemini_summarizer_retries_transient_503_error() -> None:
    snapshot = FundamentalSnapshot("FPT", "FPT", "non_financial", "2026-Q2", {"roe": 0.25})
    attempts: list[int] = []
    delays: list[float] = []

    class Models:
        def generate_content(self, **_kwargs):
            attempts.append(1)
            if len(attempts) == 1:
                raise RuntimeError("503 UNAVAILABLE: high demand")
            return type(
                "Response",
                (),
                {"text": '{"overview":"Ổn định sau retry.","companies":[]}'},
            )()

    narrative = GeminiSummarizer(
        client=type("Client", (), {"models": Models()})(),
        max_attempts=3,
        retry_delay_seconds=2.0,
        sleeper=delays.append,
    ).summarize([ScoreResult(snapshot, 75.0, 0.8)])

    assert len(attempts) == 2
    assert delays == [2.0]
    assert narrative.overview == "Ổn định sau retry."
    assert narrative.warning is None


def test_gemini_summarizer_falls_back_to_openrouter_free_model() -> None:
    snapshot = FundamentalSnapshot("FPT", "FPT", "non_financial", "2026-Q2", {"roe": 0.25})
    captured: dict[str, object] = {}

    class Models:
        def generate_content(self, **_kwargs):
            raise RuntimeError("503 UNAVAILABLE: high demand")

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "model": "google/gemma-4-26b-a4b-it:free",
                "choices": [
                    {
                        "message": {
                            "content": (
                                "```json\n"
                                '{"overview":"Phân tích từ OpenRouter.",'
                                '"companies":[{"symbol":"FPT","thesis":"Ổn định.",'
                                '"positives":["ROE cao"],"risks":["Cần theo dõi"]}]}\n'
                                "```"
                            )
                        }
                    }
                ],
            }

    def fake_post(url, headers, json, timeout):
        captured.update(url=url, headers=headers, json=json, timeout=timeout)
        return FakeResponse()

    narrative = GeminiSummarizer(
        client=type("Client", (), {"models": Models()})(),
        max_attempts=1,
        openrouter_api_key="or-test-key",
        openrouter_requester=fake_post,
    ).summarize([ScoreResult(snapshot, 75.0, 0.8)])

    assert captured["headers"]["Authorization"] == "Bearer or-test-key"
    assert captured["json"]["model"] == "nvidia/nemotron-3.5-lightning:free"
    assert narrative.overview == "Phân tích từ OpenRouter."
    assert narrative.companies[0].symbol == "FPT"
    assert narrative.warning is not None
    assert "OpenRouter" in narrative.warning


def test_gemini_and_openrouter_failure_returns_quantitative_fallback() -> None:
    snapshot = FundamentalSnapshot("FPT", "FPT", "non_financial", "2026-Q2", {"roe": 0.25})

    class Models:
        def generate_content(self, **_kwargs):
            raise RuntimeError("503 UNAVAILABLE")

    def fake_post(*_args, **_kwargs):
        raise RuntimeError("openrouter timeout")

    narrative = GeminiSummarizer(
        client=type("Client", (), {"models": Models()})(),
        max_attempts=1,
        openrouter_api_key="or-test-key",
        openrouter_requester=fake_post,
    ).summarize([ScoreResult(snapshot, 75.0, 0.8)])

    assert narrative.companies == ()
    assert narrative.warning is not None
    assert "Gemini unavailable" in narrative.warning
    assert "OpenRouter fallback failed" in narrative.warning


def test_extract_json_object_recovers_trailing_comma_and_extra_text() -> None:
    from vn30_report.ai_summary import _extract_json_object

    raw = 'Đây là kết quả:\n{"overview": "Ổn định", "companies": [],}\nHy vọng hữu ích!'
    parsed = _extract_json_object(raw)

    assert parsed["overview"] == "Ổn định"
    assert parsed["companies"] == []

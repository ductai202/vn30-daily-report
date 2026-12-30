import json
import re
import time
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

import requests

from vn30_report.models import (
    BriefItem,
    CompanyNarrative,
    DailyContext,
    GlossaryItem,
    ReportNarrative,
    ScoreResult,
    SectorNarrative,
)


def build_prompt(
    candidates: list[ScoreResult],
    *,
    context: DailyContext | None = None,
    sector_by_symbol: dict[str, str] | None = None,
) -> str:
    context = context or DailyContext()
    sector_by_symbol = sector_by_symbol or {}
    payload = [
        {
            "symbol": result.snapshot.symbol,
            "company_name": result.snapshot.company_name,
            "company_type": result.snapshot.company_type,
            "sector": sector_by_symbol.get(result.snapshot.symbol, "unknown"),
            "as_of": result.snapshot.as_of,
            "source": result.snapshot.source,
            "score": result.total_score,
            "coverage": result.coverage,
            "latest_price": result.snapshot.latest_price,
            "price_change_percent": result.snapshot.price_change_percent,
            "metrics": {
                name: value for name, value in result.snapshot.metrics.items() if value is not None
            },
            "recent_news": [
                {
                    "title": item.title,
                    "published_at": item.published_at,
                    "url": item.url,
                }
                for item in result.snapshot.news
            ],
            "warnings": list(result.snapshot.warnings),
        }
        for result in candidates
    ]
    context_payload = [
        {
            "id": f"ctx-{index}",
            "title": item.title,
            "source": item.source,
            "url": item.url,
            "published_at": item.published_at.isoformat(),
            "kind": item.kind,
            "topic": item.topic,
            "symbols": list(item.symbols),
            "relevant_sectors": list(item.relevant_sectors),
            "summary": item.summary,
            "source_tier": item.source_tier,
            "relevance_score": item.relevance_score,
            "importance": item.importance,
            "confidence": item.confidence,
        }
        for index, item in enumerate(context.items, start=1)
    ]
    data = json.dumps(
        {
            "market": asdict(context.market) if context.market else None,
            "macro_indicators": [
                {
                    **asdict(indicator),
                    "published_at": (
                        indicator.published_at.isoformat() if indicator.published_at else None
                    ),
                }
                for indicator in context.macro_indicators
            ],
            "context": context_payload,
            "companies": payload,
        },
        ensure_ascii=False,
        indent=2,
    )
    return f"""Bạn là biên tập viên báo cáo phân tích cơ bản chứng khoán Việt Nam.
Chỉ sử dụng dữ liệu JSON bên dưới. Bạn không được tự thêm số liệu, sự kiện hoặc nguồn;
không đưa ra giá mục tiêu, lệnh mua/bán hoặc khẳng định chắc chắn về lợi nhuận tương lai.
Nêu rõ dữ liệu thiếu và phân biệt dữ kiện với diễn giải. Viết tiếng Việt ngắn gọn.
Mọi nhận xét vĩ mô, ngành và hoạt động doanh nghiệp chỉ được viện dẫn source ID có trong input.
Không suy diễn quan hệ nhân quả nếu nguồn chỉ thể hiện tương quan hoặc bối cảnh.
Viết macro_overview thành 3-5 câu, nhóm theo chủ đề (tiền tệ, tăng trưởng, hàng hóa,
thị trường) và nêu tác động có thể theo ngành cùng mức độ chắc chắn; không chỉ lặp lại tiêu đề.
Tóm tắt từng tin trong daily_brief tối đa 25 từ, chỉ dựa trên title và summary của chính tin đó.
Không lặp danh sách chỉ số thiếu vào risks; hãy viết risks là rủi ro định lượng hoặc dữ liệu cần
theo dõi, còn việc thiếu dữ liệu sẽ do hệ thống hiển thị riêng.
Viết cho người mới tìm hiểu tài chính: câu ngắn, giải thích thuật ngữ ở lần xuất hiện đầu tiên,
không dùng số thập phân thô khi có thể diễn đạt thành phần trăm. Phân biệt dữ kiện và diễn giải.
Với từng công ty, mô tả doanh nghiệp làm gì, thay đổi tài chính, hoạt động gần đây và điều cần
theo dõi. Nếu không có nguồn hoạt động mới, ghi rõ "Chưa có cập nhật hoạt động đáng chú ý".

Trả về đúng một JSON object hợp lệ (không thêm chữ ngoài JSON, không dấu phẩy thừa) theo cấu trúc:
{{
  "overview": "nhận xét chung",
  "quick_takeaways": ["đúng 5 ý quan trọng nhất, ngôn ngữ dễ hiểu"],
  "market_view": "thận trọng, trung tính hoặc tích cực và lý do",
  "watch_items": ["3 biến số cần theo dõi trong phiên"],
  "macro_overview": "bối cảnh vĩ mô dựa trên nguồn hoặc null",
  "sector_implications": [
    {{"sector": "ngành có trong input", "impact": "diễn giải", "source_ids": ["ctx-1"]}}
  ],
  "daily_brief": [
    {{"source_id": "ctx-1", "summary": "một câu tóm tắt đúng theo nội dung nguồn"}}
  ],
  "companies": [
    {{
      "symbol": "mã có trong input",
      "thesis": "luận điểm chính",
      "positives": ["điểm tích cực"],
      "risks": ["rủi ro hoặc dữ liệu cần theo dõi"],
      "outside_context": "hoạt động ngoài số liệu hoặc null",
      "source_ids": ["ctx-1"],
      "business_summary": "doanh nghiệp làm gì",
      "financial_change": "kết quả tài chính thay đổi ra sao",
      "recent_operations": ["hoạt động/công bố mới"],
      "plain_language_explanation": "giải thích các chỉ số chính cho người mới",
      "watch_items": ["điều cần theo dõi"],
      "data_quality": "mức độ đầy đủ và giới hạn dữ liệu"
    }}
  ],
  "glossary": [{{"term": "ROE", "explanation": "giải thích tối đa 20 từ"}}]
}}

Dữ liệu đầu vào:
{data}
"""


def _string_list(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError("Gemini response must contain string arrays")
    return tuple(value)


def _optional_string_list(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    return _string_list(value)


def _source_ids(value: Any, allowed: set[str]) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str) and item in allowed)


OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_GEMINI_FALLBACK_MODELS = ("gemini-2.5-flash-lite", "gemini-2.5-flash")
DEFAULT_OPENROUTER_MODEL = "openrouter/free"
DEFAULT_OPENROUTER_MODELS = (
    "nvidia/nemotron-3.5-lightning:free",
    "z-ai/glm-5.3:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "liquid/lfm-3-1.7b:free",
    DEFAULT_OPENROUTER_MODEL,
)


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()
    candidates = [text]
    start = text.find("{")
    if start != -1:
        candidates.append(text[start:])
        end = text.rfind("}")
        if end > start:
            candidates.append(text[start : end + 1])

    decoder = json.JSONDecoder()
    last_error: Exception | None = None
    for candidate in candidates:
        cleaned = re.sub(r",\s*([}\]])", r"\1", candidate)
        for attempt in (candidate, cleaned):
            try:
                payload = json.loads(attempt)
                if isinstance(payload, dict):
                    return payload
            except json.JSONDecodeError as exc:
                last_error = exc
            try:
                payload, _end = decoder.raw_decode(attempt)
                if isinstance(payload, dict):
                    return payload
            except json.JSONDecodeError as exc:
                last_error = exc
    if last_error is not None:
        raise last_error
    raise ValueError("Model response must be a JSON object")


def _parse_narrative(
    payload: dict[str, Any],
    candidates: list[ScoreResult],
    *,
    context: DailyContext,
    sector_by_symbol: dict[str, str],
    warning: str | None = None,
) -> ReportNarrative:
    if not isinstance(payload.get("overview"), str):
        raise ValueError("Model response has an invalid overview")

    allowed_symbols = {candidate.snapshot.symbol for candidate in candidates}
    allowed_source_ids = {f"ctx-{index}" for index, _item in enumerate(context.items, start=1)}
    allowed_sectors = {
        sector_by_symbol[symbol] for symbol in allowed_symbols if symbol in sector_by_symbol
    }
    sector_implications: list[SectorNarrative] = []
    raw_sector_implications = payload.get("sector_implications", [])
    if isinstance(raw_sector_implications, list):
        for implication in raw_sector_implications:
            if (
                not isinstance(implication, dict)
                or implication.get("sector") not in allowed_sectors
                or not isinstance(implication.get("impact"), str)
            ):
                continue
            sector_implications.append(
                SectorNarrative(
                    sector=implication["sector"],
                    impact=implication["impact"],
                    source_ids=_source_ids(implication.get("source_ids"), allowed_source_ids),
                )
            )
    companies: list[CompanyNarrative] = []
    raw_companies = payload.get("companies", [])
    if not isinstance(raw_companies, list):
        raise ValueError("Model response has an invalid companies list")
    for company in raw_companies:
        if not isinstance(company, dict) or company.get("symbol") not in allowed_symbols:
            continue
        if not isinstance(company.get("thesis"), str):
            raise ValueError("Model response has an invalid thesis")
        companies.append(
            CompanyNarrative(
                symbol=company["symbol"],
                thesis=company["thesis"],
                positives=_string_list(company.get("positives")),
                risks=_string_list(company.get("risks")),
                outside_context=(
                    company.get("outside_context")
                    if isinstance(company.get("outside_context"), str)
                    else None
                ),
                source_ids=_source_ids(company.get("source_ids"), allowed_source_ids),
                business_summary=(
                    company.get("business_summary")
                    if isinstance(company.get("business_summary"), str)
                    else None
                ),
                financial_change=(
                    company.get("financial_change")
                    if isinstance(company.get("financial_change"), str)
                    else None
                ),
                recent_operations=_optional_string_list(company.get("recent_operations")),
                plain_language_explanation=(
                    company.get("plain_language_explanation")
                    if isinstance(company.get("plain_language_explanation"), str)
                    else None
                ),
                watch_items=_optional_string_list(company.get("watch_items")),
                data_quality=(
                    company.get("data_quality")
                    if isinstance(company.get("data_quality"), str)
                    else None
                ),
            )
        )
    brief: list[BriefItem] = []
    raw_brief = payload.get("daily_brief", [])
    if isinstance(raw_brief, list):
        for item in raw_brief:
            if (
                isinstance(item, dict)
                and isinstance(item.get("source_id"), str)
                and item["source_id"] in allowed_source_ids
                and isinstance(item.get("summary"), str)
                and item["summary"].strip()
            ):
                brief.append(BriefItem(item["source_id"], item["summary"].strip()))
    # Even if the model omits the optional field, retain source-backed
    # snippets so the email never degrades to a list of links only.
    known_brief_ids = {item.source_id for item in brief}
    for index, context_item in enumerate(context.items, start=1):
        source_id = f"ctx-{index}"
        if context_item.summary and source_id not in known_brief_ids:
            brief.append(BriefItem(source_id, context_item.summary))
    glossary: list[GlossaryItem] = []
    raw_glossary = payload.get("glossary", [])
    if isinstance(raw_glossary, list):
        for item in raw_glossary:
            if (
                isinstance(item, dict)
                and isinstance(item.get("term"), str)
                and isinstance(item.get("explanation"), str)
            ):
                glossary.append(GlossaryItem(item["term"], item["explanation"]))
    return ReportNarrative(
        overview=payload["overview"],
        companies=tuple(companies),
        macro_overview=(
            payload.get("macro_overview")
            if isinstance(payload.get("macro_overview"), str)
            else None
        ),
        sector_implications=tuple(sector_implications),
        daily_brief=tuple(brief),
        quick_takeaways=_optional_string_list(payload.get("quick_takeaways"))[:5],
        market_view=(
            payload.get("market_view") if isinstance(payload.get("market_view"), str) else None
        ),
        watch_items=_optional_string_list(payload.get("watch_items"))[:3],
        glossary=tuple(glossary[:8]),
        warning=warning,
    )


class GeminiSummarizer:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str = "gemini-3.5-flash-lite",
        client: Any | None = None,
        max_attempts: int = 2,
        retry_delay_seconds: float = 4.0,
        sleeper: Callable[[float], None] = time.sleep,
        gemini_fallback_models: tuple[str, ...] = DEFAULT_GEMINI_FALLBACK_MODELS,
        openrouter_api_key: str | None = None,
        openrouter_model: str | None = None,
        openrouter_models: tuple[str, ...] = DEFAULT_OPENROUTER_MODELS,
        openrouter_requester: Any = requests.post,
        openrouter_timeout_seconds: float = 60.0,
    ) -> None:
        if client is None:
            from google import genai

            if not api_key:
                raise ValueError("GEMINI_API_KEY is required")
            client = genai.Client(api_key=api_key)
        self.client = client
        self.model = model
        self.max_attempts = max(1, max_attempts)
        self.retry_delay_seconds = retry_delay_seconds
        self._sleeper = sleeper
        self.gemini_fallback_models = tuple(
            candidate for candidate in gemini_fallback_models if candidate != model
        )
        self.openrouter_api_key = openrouter_api_key or None
        self.openrouter_model = openrouter_model or openrouter_models[0]
        self.openrouter_models = (openrouter_model,) if openrouter_model else openrouter_models
        self._openrouter_requester = openrouter_requester
        self.openrouter_timeout_seconds = openrouter_timeout_seconds

    @staticmethod
    def _is_transient_error(exc: BaseException) -> bool:
        message = f"{type(exc).__name__}: {exc}".lower()
        return any(
            marker in message
            for marker in ("503", "429", "unavailable", "resource_exhausted", "high demand")
        )

    def _generate_gemini(self, prompt: str, model: str, *, attempts: int) -> Any:
        last_exc: BaseException | None = None
        for attempt in range(1, attempts + 1):
            try:
                return self.client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config={"response_mime_type": "application/json"},
                )
            except Exception as exc:
                last_exc = exc
                if attempt >= attempts or not self._is_transient_error(exc):
                    raise
                self._sleeper(self.retry_delay_seconds * (2 ** (attempt - 1)))
        raise last_exc  # pragma: no cover

    def _generate_with_retry(self, prompt: str) -> tuple[Any, str]:
        models = (self.model, *self.gemini_fallback_models)
        errors: list[str] = []
        for idx, model in enumerate(models):
            attempts = self.max_attempts if idx == 0 else 1
            try:
                return self._generate_gemini(prompt, model, attempts=attempts), model
            except Exception as exc:
                errors.append(f"{model}: {type(exc).__name__}: {exc}")
        raise RuntimeError("; ".join(errors))

    def _call_openrouter_model(self, prompt: str, model: str) -> tuple[dict[str, Any], str]:
        response = self._openrouter_requester(
            OPENROUTER_CHAT_URL,
            headers={
                "Authorization": f"Bearer {self.openrouter_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 6144,
            },
            timeout=self.openrouter_timeout_seconds,
        )
        response.raise_for_status()
        data = response.json()
        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise ValueError("OpenRouter response has no choices")
        message = choices[0].get("message") or {}
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            # Some OpenRouter reasoning models place output under `reasoning`
            # when their thinking budget fills `content`.
            reasoning = message.get("reasoning")
            if isinstance(reasoning, str) and "{" in reasoning and "}" in reasoning:
                content = reasoning
            else:
                raise ValueError("OpenRouter response content is empty")
        used_model = str(data.get("model") or model)
        return _extract_json_object(content), used_model

    def _call_openrouter(self, prompt: str) -> tuple[dict[str, Any], str]:
        errors: list[str] = []
        for model in self.openrouter_models:
            try:
                return self._call_openrouter_model(prompt, model)
            except Exception as exc:
                errors.append(f"{model}: {type(exc).__name__}: {exc}")
        raise RuntimeError("; ".join(errors) or "no OpenRouter models configured")

    def summarize(
        self,
        candidates: list[ScoreResult],
        *,
        context: DailyContext | None = None,
        sector_by_symbol: dict[str, str] | None = None,
    ) -> ReportNarrative:
        context = context or DailyContext()
        sector_by_symbol = sector_by_symbol or {}
        prompt = build_prompt(
            candidates,
            context=context,
            sector_by_symbol=sector_by_symbol,
        )
        try:
            response, used_model = self._generate_with_retry(prompt)
            payload = _extract_json_object(response.text)
            warning = (
                f"Đã dùng fallback Gemini ({used_model}) do {self.model} tạm lỗi."
                if used_model != self.model
                else None
            )
            return _parse_narrative(
                payload,
                candidates,
                context=context,
                sector_by_symbol=sector_by_symbol,
                warning=warning,
            )
        except Exception as gemini_exc:
            if self.openrouter_api_key:
                try:
                    payload, used_model = self._call_openrouter(prompt)
                    return _parse_narrative(
                        payload,
                        candidates,
                        context=context,
                        sector_by_symbol=sector_by_symbol,
                        warning=(
                            f"Đã dùng fallback OpenRouter ({used_model}) "
                            f"do Gemini lỗi: {type(gemini_exc).__name__}"
                        ),
                    )
                except Exception as openrouter_exc:
                    return ReportNarrative(
                        overview="Không có phần nhận xét AI; xem bảng điểm định lượng bên dưới.",
                        companies=(),
                        warning=(
                            f"Gemini unavailable: {type(gemini_exc).__name__}: {gemini_exc}; "
                            f"OpenRouter fallback failed: "
                            f"{type(openrouter_exc).__name__}: {openrouter_exc}"
                        ),
                    )
            return ReportNarrative(
                overview="Không có phần nhận xét AI; xem bảng điểm định lượng bên dưới.",
                companies=(),
                warning=f"Gemini unavailable: {type(gemini_exc).__name__}: {gemini_exc}",
            )

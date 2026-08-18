import json
from typing import Any

from vn30_report.models import CompanyNarrative, ReportNarrative, ScoreResult


def build_prompt(candidates: list[ScoreResult]) -> str:
    payload = [
        {
            "symbol": result.snapshot.symbol,
            "company_name": result.snapshot.company_name,
            "company_type": result.snapshot.company_type,
            "as_of": result.snapshot.as_of,
            "source": result.snapshot.source,
            "score": result.total_score,
            "coverage": result.coverage,
            "latest_price": result.snapshot.latest_price,
            "price_change_percent": result.snapshot.price_change_percent,
            "metrics": {
                name: value
                for name, value in result.snapshot.metrics.items()
                if value is not None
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
    data = json.dumps(payload, ensure_ascii=False, indent=2)
    return f"""Bạn là biên tập viên báo cáo phân tích cơ bản chứng khoán Việt Nam.
Chỉ sử dụng dữ liệu JSON bên dưới. Bạn không được tự thêm số liệu, sự kiện hoặc nguồn;
không đưa ra giá mục tiêu, lệnh mua/bán hoặc khẳng định chắc chắn về lợi nhuận tương lai.
Nêu rõ dữ liệu thiếu và phân biệt dữ kiện với diễn giải. Viết tiếng Việt ngắn gọn.

Trả về đúng một JSON object theo cấu trúc:
{{
  "overview": "nhận xét chung",
  "companies": [
    {{
      "symbol": "mã có trong input",
      "thesis": "luận điểm chính",
      "positives": ["điểm tích cực"],
      "risks": ["rủi ro hoặc dữ liệu cần theo dõi"]
    }}
  ]
}}

Dữ liệu đầu vào:
{data}
"""


def _string_list(value: Any) -> tuple[str, ...]:
  if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
    raise ValueError("Gemini response must contain string arrays")
  return tuple(value)


class GeminiSummarizer:
  def __init__(
    self,
    *,
    api_key: str | None = None,
    model: str = "gemini-3.5-flash-lite",
    client: Any | None = None,
  ) -> None:
    if client is None:
      from google import genai

      if not api_key:
        raise ValueError("GEMINI_API_KEY is required")
      client = genai.Client(api_key=api_key)
    self.client = client
    self.model = model

  def summarize(self, candidates: list[ScoreResult]) -> ReportNarrative:
    try:
      response = self.client.models.generate_content(
        model=self.model,
        contents=build_prompt(candidates),
        config={"response_mime_type": "application/json"},
      )
      payload = json.loads(response.text)
      if not isinstance(payload, dict) or not isinstance(payload.get("overview"), str):
        raise ValueError("Gemini response has an invalid overview")

      allowed_symbols = {candidate.snapshot.symbol for candidate in candidates}
      companies: list[CompanyNarrative] = []
      raw_companies = payload.get("companies", [])
      if not isinstance(raw_companies, list):
        raise ValueError("Gemini response has an invalid companies list")
      for company in raw_companies:
        if not isinstance(company, dict) or company.get("symbol") not in allowed_symbols:
          continue
        if not isinstance(company.get("thesis"), str):
          raise ValueError("Gemini response has an invalid thesis")
        companies.append(
          CompanyNarrative(
            symbol=company["symbol"],
            thesis=company["thesis"],
            positives=_string_list(company.get("positives")),
            risks=_string_list(company.get("risks")),
          )
        )
      return ReportNarrative(payload["overview"], tuple(companies))
    except Exception as exc:
      return ReportNarrative(
        overview="Không có phần nhận xét AI; xem bảng điểm định lượng bên dưới.",
        companies=(),
        warning=f"Gemini unavailable: {type(exc).__name__}: {exc}",
      )
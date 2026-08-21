# Kiến trúc và vận hành

## Luồng xử lý

1. `VnstockDataSource` lấy thành phần VN30, báo cáo tài chính, giá từng mã và lịch sử VN-Index/VN30.
2. Dữ liệu tài chính được chuẩn hóa thành `FundamentalSnapshot`; dữ liệu chỉ số thành
   `MarketSnapshot`.
3. `RssContextCollector` lấy feed trực tiếp, truy vấn nguồn chính thức và tin doanh nghiệp.
4. Context được chấm `source_tier`, `relevance_score`, loại tin không liên quan và loại trùng.
5. Scoring chọn mã đạt chuẩn, sau đó bổ sung mã có dữ liệu tốt nhất để đủ tối đa năm mã.
6. Gemini nhận duy nhất JSON đã chuẩn hóa và trả JSON narrative có cấu trúc.
7. Renderer escape toàn bộ nội dung AI, đổi source ID thành tiêu đề bài viết có link và tạo HTML.
8. CLI ghi artifact; tùy chọn `--send` gửi multipart email qua Gmail.

## Mô hình dữ liệu chính

- `MarketSnapshot`: phiên tham chiếu, VN-Index/VN30, thanh khoản, độ rộng, khối ngoại và ngành.
- `MacroIndicator`: giá trị, đơn vị, kỳ, kỳ trước, nguồn và ngày công bố. Collector có thể bổ sung
  chỉ báo mới mà không thay đổi renderer.
- `ContextItem`: tin/sự kiện cùng source tier, relevance, importance, confidence và mã liên quan.
- `FundamentalSnapshot`: chỉ số tài chính đã chuẩn hóa, giá, kỳ báo cáo và cảnh báo.
- `ScoreResult`: điểm chất lượng và độ phủ tách biệt.
- `ReportNarrative`: đọc nhanh, market view, vĩ mô, ngành, công ty, watchlist và glossary.

Các trường mới có default để cache và test fixture cũ tiếp tục đọc được.

## Nguồn và xếp hạng

`official > company > established_media > aggregator`. Relevance được cộng theo số từ khóa tài
chính phù hợp và source tier. Tin có từ khóa loại trừ bị bỏ trước dedup. Macro giữ tối đa
`context.max_total_items`; tin doanh nghiệp được giữ riêng cho các mã được phân tích.

Truy vấn chính thức hiện dùng Google News RSS với giới hạn domain để giảm phụ thuộc HTML selector
của từng website. Link đích và tên publisher vẫn được giữ. Collector được thiết kế fail-soft: lỗi
một feed chỉ được ghi vào `DailyContext.errors`.

## Scoring

- Ngân hàng: tăng trưởng, ROE, NIM, nợ xấu, bao phủ nợ xấu và định giá.
- Chứng khoán: tăng trưởng, ROE, biên lợi nhuận và định giá.
- Bảo hiểm: tăng trưởng, ROE, biên lợi nhuận, đòn bẩy và định giá.
- Phi tài chính: tăng trưởng, sinh lời, dòng tiền, đòn bẩy, thanh khoản và định giá.

Điểm được chuẩn hóa trên trọng số chỉ số có dữ liệu; coverage vẫn là cổng độc lập. Không được giảm
coverage bằng cách coi số 0 giả là dữ liệu hợp lệ.

## An toàn AI và HTML

- Prompt cấm thêm số liệu, giá mục tiêu hoặc lệnh mua/bán.
- Source ID không hợp lệ bị loại khi parse.
- Nội dung AI được escape trước khi source reference được linkify.
- URL chỉ chấp nhận `http` hoặc `https`.
- Nếu response JSON sai schema hoặc API lỗi, pipeline dùng báo cáo định lượng fallback.

## Cấu hình

`config/report.toml` quản lý ngưỡng điểm, độ phủ, limit, model, cache, timeout, feed, truy vấn,
source limits và mapping ngành. Thay đổi trọng số trong `scoring.py` phải đi kèm test.

Workflow chạy 07:30 thứ Hai–thứ Sáu theo `Asia/Ho_Chi_Minh`. GitHub Actions có thể xếp hàng trễ;
artifact HTML và cache diagnostics được lưu để điều tra.

## Kiểm thử và xử lý sự cố

Chạy:

```powershell
python -m pytest -q
python -m ruff check .
python -m vn30_report.main --output reports/latest.html
```

Kiểm tra artifact khi email thiếu phần:

- `Lỗi thu thập dữ liệu`: vnstock/KBS hoặc cache.
- `Lỗi nguồn bối cảnh`: RSS/Google News.
- `Gemini unavailable`: API key, quota, model hoặc JSON schema.
- Dashboard `N/A`: nguồn không trả trường đó; không phải lỗi render.

Không tắt SSL verification và không ghi secret vào source, artifact hoặc log.

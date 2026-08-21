# Báo cáo VN30 hằng ngày

Project lấy báo cáo tài chính của các mã VN30 qua `vnstock`, chấm điểm phân tích cơ bản, nhờ Gemini diễn giải dữ liệu đã tính và gửi báo cáo HTML bằng Gmail. GitHub Actions khởi chạy lúc 07:55 theo múi giờ Việt Nam để email đến gần 08:00.

## Nguyên tắc báo cáo

- Thành phần VN30 được lấy động; danh sách trong `config/report.toml` chỉ là fallback.
- Doanh nghiệp thường và ngân hàng dùng bộ tiêu chí khác nhau.
- Giá đóng cửa gần nhất và tối đa hai tin doanh nghiệp được hiển thị làm ngữ cảnh, không cộng vào điểm cơ bản.
- Năm và quý được đọc động từ dữ liệu; tăng trưởng chỉ so cùng kỳ năm trước (YoY), không so hai quý liền nhau. Nếu nguồn chưa có kỳ đối chiếu thì chỉ số để `N/A`.
- Chỉ chọn tối đa 5 mã có điểm từ 55 và độ phủ dữ liệu từ 50%; email vẫn hiển thị rõ độ phủ và chỉ số thiếu để tránh hiểu nhầm dữ liệu thiếu là tín hiệu tích cực.
- Nếu không mã nào đạt bộ lọc, hệ thống chọn luân phiên một mã còn dữ liệu thật làm tiêu điểm tham khảo và ghi rõ mã đó không đạt chuẩn.
- Email hiển thị số mã thiếu dữ liệu, số mã dưới ngưỡng điểm và độ phủ trung bình để phân biệt lỗi nguồn với bộ lọc quá chặt.
- KBS được probe một lần với timeout ngắn; timeout, 403 hoặc 429 sẽ mở circuit để tránh gọi lặp hàng chục phút.
- Báo cáo tài chính được cache tối đa 14 ngày; giá và tin hằng ngày không bị giả làm dữ liệu mới khi dùng cache.
- Khi KBS lỗi, email vẫn có thể gửi phần vĩ mô/tin ngoài số liệu và hiển thị tuổi cache rõ ràng.
- Gemini chỉ diễn giải JSON đã chuẩn hóa, không được thêm số liệu, giá mục tiêu hoặc lệnh mua/bán.
- Context hằng ngày dùng RSS trực tiếp và Google News RSS tùy chọn; mỗi tin giữ nguồn, URL, thời gian và được loại trùng.
- Nếu Gemini lỗi, báo cáo định lượng vẫn được tạo và ghi rõ phần AI không khả dụng.
- Dữ liệu thiếu hoặc endpoint lỗi được hiện trong email, không bị che giấu.

## 1. Lấy các thông tin cần thiết

### Gemini API key

1. Mở [Google AI Studio](https://aistudio.google.com/app/apikey).
2. Đăng nhập tài khoản Google và chọn **Create API key**.
3. Lưu giá trị này để tạo secret `GEMINI_API_KEY`.

Model mặc định là `gemini-3.5-flash-lite`. Có thể đổi `gemini_model` trong `config/report.toml` nếu model đó không còn thuộc free tier.

### Vnstock API key

1. Đăng ký miễn phí tại [vnstocks.com/login](https://vnstocks.com/login).
2. Mở trang [tài khoản vnstock](https://vnstocks.com/account) và lấy API key.
3. Lưu thành secret `VNSTOCK_API_KEY`.

Key này không bắt buộc để chạy thử, nhưng nên có khi xử lý toàn bộ VN30 vì guest mode bị giới hạn request thấp hơn.

### Gmail App Password

1. Bật **2-Step Verification** trong [Google Account Security](https://myaccount.google.com/security).
2. Mở [App Passwords](https://myaccount.google.com/apppasswords).
3. Tạo app password mới, ví dụ tên `VN30 Daily Report`.
4. Lưu chuỗi 16 ký tự, bỏ khoảng trắng, làm `GMAIL_APP_PASSWORD`.

App Password không phải mật khẩu Gmail chính. Một số tài khoản công ty/trường học hoặc Advanced Protection không cho tạo App Password; khi đó cần dùng Gmail cá nhân khác.

## 2. Tạo GitHub Secrets

Trong repository, mở **Settings → Secrets and variables → Actions → New repository secret**, rồi tạo:

| Secret | Giá trị |
|---|---|
| `GEMINI_API_KEY` | Key từ Google AI Studio |
| `VNSTOCK_API_KEY` | Key miễn phí từ vnstock |
| `GMAIL_USERNAME` | Địa chỉ Gmail gửi, ví dụ `abc@gmail.com` |
| `GMAIL_APP_PASSWORD` | App Password 16 ký tự |
| `REPORT_RECIPIENT` | Email nhận báo cáo; có thể trùng Gmail gửi |

Không ghi các giá trị thật vào `.env.example`, source code, commit hoặc log workflow.

## 3. Test trên GitHub

1. Mở tab **Actions**.
2. Chọn workflow **Daily VN30 report**.
3. Chọn **Run workflow → Run workflow**.
4. Theo dõi job `report` và kiểm tra Inbox/Spam của email nhận.
5. Trong workflow run, artifact `vn30-report-...` chứa HTML đã tạo để đối chiếu khi email lỗi.

Workflow được đặt lịch 07:55 `Asia/Ho_Chi_Minh`. GitHub Actions có thể xếp hàng trễ lúc tải cao, nên 08:00 là thời gian mục tiêu chứ không phải SLA chính xác. Cache fundamentals được GitHub Actions khôi phục/lưu tự động giữa các lần chạy.

## 4. Test cục bộ trên Windows

```powershell
Set-Location C:\Project\schedule
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"

$env:GEMINI_API_KEY = "key-cua-ban"
$env:VNSTOCK_API_KEY = "key-vnstock-cua-ban"
.\.venv\Scripts\python -m vn30_report.main
```

Lệnh trên chỉ tạo `reports/latest.html`, không gửi email. Để thử gửi thật:

```powershell
$env:GMAIL_USERNAME = "dia-chi-gui@gmail.com"
$env:GMAIL_APP_PASSWORD = "app-password-16-ky-tu"
$env:REPORT_RECIPIENT = "dia-chi-nhan@example.com"
.\.venv\Scripts\python -m vn30_report.main --send
```

Nếu máy công ty báo `CERTIFICATE_VERIFY_FAILED`, hãy cài CA/root certificate của tổ chức hoặc chạy test bằng GitHub Actions. Không tắt SSL verification.

## Tùy chỉnh

Sửa `config/report.toml` để thay ngưỡng điểm, độ phủ, số mã tối đa, model Gemini, resilience KBS, RSS feeds, macro queries và mapping ngành. Bộ trọng số nằm trong `src/vn30_report/scoring.py`; thay đổi trọng số cần cập nhật test tương ứng.

## Kiểm thử

```powershell
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python -m ruff check .
```

## Miễn trừ trách nhiệm

Dữ liệu do `vnstock` tổng hợp từ nguồn công khai có thể thiếu, chậm hoặc sai lệch. Project chỉ phục vụ nghiên cứu cá nhân, không phải khuyến nghị đầu tư hay cam kết lợi nhuận. Kiểm tra điều khoản và giấy phép của nguồn dữ liệu trước khi phân phối hoặc sử dụng thương mại.

# Ứng dụng dịch tài liệu kỹ thuật (Word / Excel / PDF)

Ứng dụng web chạy local, ghép lại toàn bộ các module đã kiểm chứng trong
quá trình xây dựng: kho từ điển thuật ngữ, dịch Word, dịch Excel, dịch PDF
(cả text layer sạch lẫn PDF ảnh/scan).

## 1. Cài đặt

```bash
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

Cần font DejaVuSans để chèn được dấu tiếng Việt vào PDF (Linux thường có sẵn
ở `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf`; nếu máy bạn không có,
tải font này về và sửa đường dẫn `FONT_PATH` trong `core/pipeline_pdf.py`).

## 2. Thiết lập nhà cung cấp model dịch (chọn 1 trong 2)

Ứng dụng hỗ trợ 2 nhà cung cấp, chọn qua biến môi trường `TRANSLATE_PROVIDER`
(mặc định `anthropic` nếu không set gì).

### Lựa chọn A - Anthropic (Claude) - mặc định, khuyến nghị cho tài liệu có yếu tố bảo mật

```bash
export TRANSLATE_PROVIDER=anthropic   # có thể bỏ qua dòng này vì là mặc định
export ANTHROPIC_API_KEY="sk-ant-..."
```
Lấy key tại https://console.anthropic.com/ (mục API Keys, cần thêm thẻ
thanh toán - không có gói miễn phí). Dữ liệu API mặc định KHÔNG dùng để
huấn luyện model.

### Lựa chọn B - Google Gemini - có gói miễn phí, cân nhắc kỹ với dữ liệu nhạy cảm

```bash
export TRANSLATE_PROVIDER=gemini
export GEMINI_API_KEY="AIza..."
```
Lấy key miễn phí tại https://aistudio.google.com/apikey (không cần thẻ).
**Trước khi dùng cho tài liệu thật, đọc kỹ 2 điểm:**
- Giới hạn tốc độ khá chặt (~10-15 request/phút, vài trăm-1.000 request/ngày
  tuỳ model) - dễ bị chặn (lỗi 429) khi dịch file nhiều trang.
- Ở gói free, nội dung gửi lên **có thể được Google dùng để cải thiện sản
  phẩm của họ** - nếu tài liệu là hồ sơ dự án/khách hàng có yếu tố bảo mật
  (như 2 file mẫu CISDI/Hòa Phát dùng để test app này), nên kiểm tra chính
  sách bảo mật dữ liệu của công ty bạn trước khi chọn phương án này.

Có thể đổi model cụ thể của từng provider qua biến `TRANSLATE_MODEL`. Với
Gemini, ngoài model mặc định, các bản mới hơn (miễn phí ở AI Studio tại thời
điểm viết README này) có thể dùng:

```bash
export TRANSLATE_MODEL="gemini-3.1-pro-preview"   # mạnh nhất, chậm/đắt hơn
export TRANSLATE_MODEL="gemini-3-flash-preview"   # cân bằng
# "3.6 Flash" / "3.7 Flash" - Google đổi tên/mã model khá thường xuyên,
# kiểm tra đúng mã hiện tại trong Google AI Studio (mục chọn model, phần
# "API" sẽ hiện đúng chuỗi model id) trước khi dùng, tránh chép nhầm từ bài
# viết/blog vì tên hiển thị và model id gửi qua API không phải lúc nào cũng
# giống nhau.
```

Với Anthropic, đổi qua `claude-haiku-4-5-20251001` (rẻ hơn) nếu muốn.

## 3. Chạy ứng dụng (trên máy bạn)

```bash
uvicorn main:app --reload --port 8000
```

Mở trình duyệt: http://localhost:8000

- Trang chủ: upload file .docx / .xlsx / .pdf để dịch.
- `/glossary`: xem và thêm thuật ngữ vào kho từ điển (file `data/glossary.xlsx`).

## 4. Đưa app lên web (không chỉ chạy trên máy bạn)

**Bắt buộc trước tiên - bật khoá đăng nhập.** Mặc định app KHÔNG có mật khẩu
(để tiện phát triển local) - nếu đưa lên web mà bỏ trống 2 biến dưới đây,
BẤT KỲ AI biết địa chỉ web cũng upload/tải được tài liệu của bạn:

```bash
export APP_USERNAME="ten-dang-nhap-ban-chon"
export APP_PASSWORD="mat-khau-manh-ban-chon"
```

(Trình duyệt sẽ hiện hộp thoại đăng nhập chuẩn của trình duyệt - không cần
trang login riêng.)

### Cách 1 - Render.com (dễ nhất, có gói miễn phí/giá rẻ)

1. Đẩy toàn bộ thư mục `webapp/` này lên một repo GitHub riêng (repo có thể
   để private).
2. Vào https://render.com → New → Web Service → chọn repo vừa tạo.
3. Render tự nhận diện `Dockerfile` có sẵn - chọn "Docker" làm runtime.
4. Mục Environment Variables, thêm:
   - `ANTHROPIC_API_KEY` (hoặc `TRANSLATE_PROVIDER=gemini` + `GEMINI_API_KEY`)
   - `APP_USERNAME`, `APP_PASSWORD` (bắt buộc, xem trên)
5. Deploy - Render cấp sẵn 1 địa chỉ dạng `https://ten-app.onrender.com`.

Lưu ý gói free của Render: server "ngủ" sau một thời gian không dùng, lần
truy cập đầu sau đó sẽ chậm (khởi động lại) - chấp nhận được cho công cụ
nội bộ dùng không liên tục.

### Cách 2 - VPS riêng (Droplet DigitalOcean, VPS bất kỳ...) bằng Docker

```bash
# trên VPS, sau khi cài Docker:
git clone <repo-cua-ban>
cd webapp
docker build -t app-dich-tai-lieu .
docker run -d -p 80:8000 \
  -e ANTHROPIC_API_KEY="sk-ant-..." \
  -e APP_USERNAME="..." -e APP_PASSWORD="..." \
  --name app-dich app-dich-tai-lieu
```

Muốn có HTTPS (khuyến nghị - đang truyền tài liệu công ty qua mạng) thì đặt
thêm Nginx hoặc Caddy làm reverse proxy phía trước, hoặc dùng Cloudflare Tunnel.

### Những điều cần biết thêm khi public lên web

- File `uploads/` và `outputs/` sẽ tích tụ dần trên server - nên dọn định kỳ
  hoặc thêm cron job xoá file cũ hơn N giờ.
- Vẫn xử lý đồng bộ (mục 5 nói rõ hơn) - nhiều người dùng cùng lúc, file lớn
  sẽ làm nhau chờ. Dùng nội bộ vài người thì ổn, không nên public rộng rãi
  ở dạng hiện tại.
- Cân nhắc dùng Anthropic thay vì Gemini free tier khi public thật, vì gói
  free của Gemini có giới hạn tốc độ thấp - nhiều người dùng cùng lúc sẽ va
  giới hạn rất nhanh.

## 5. Cấu trúc thư mục

```
main.py                   - FastAPI app, định tuyến các trang
core/
  glossary.py             - đọc/tra cứu/thêm thuật ngữ
  translator.py           - lớp điều phối, chọn provider theo TRANSLATE_PROVIDER
  providers/
    anthropic_provider.py - gọi Anthropic API (Claude)
    gemini_provider.py    - gọi Google Gemini API (có gói free, xem mục 2)
  pipeline_docx.py        - dịch Word, giữ định dạng
  pipeline_xlsx.py        - dịch Excel, giữ công thức
  pipeline_pdf.py         - dịch PDF (2 nhánh, xem mục 5)
templates/                - giao diện web (Jinja2)
data/glossary.xlsx         - kho từ điển thuật ngữ (95 mục đã gieo sẵn)
uploads/ , outputs/         - file tạm khi chạy (không commit vào git)
```

## 6. Giới hạn hiện tại - QUAN TRỌNG, đọc trước khi dùng cho việc thật

Đây là bản v1 ghép từ các nguyên mẫu đã kiểm chứng riêng lẻ trong quá trình
phát triển, **chưa test toàn bộ với API key thật** (môi trường build không
có key để gọi thử) - nhiều khả năng cần vài vòng sửa lỗi nhỏ khi bạn chạy
lần đầu với dữ liệu thật của mình. Cụ thể:

- **Word**: đã xử lý lỗi "run bị phân mảnh" (Word thật hay tách 1 câu thành
  nhiều run nhỏ do lịch sử sửa/spell-check) bằng bước gộp run cùng định dạng
  trước khi dịch. Nếu file có cấu trúc lạ hơn (text box, SmartArt...) có thể
  cần xử lý thêm.
- **Excel**: đã xử lý lỗi độ rộng cột/vùng in bị tràn sau khi dịch. Chỉ dịch
  ô có chữ Hán, bỏ qua công thức - nếu file dùng ngôn ngữ khác (không phải
  chữ Hán) cho phần cần dịch, cần sửa lại điều kiện lọc trong
  `pipeline_xlsx.py` (hiện đang lọc theo `source_lang`, mặc định zh).
- **PDF - nhánh text layer sạch**: đã xử lý lỗi font thiếu dấu, chữ tràn khung,
  viền bảng sót. Vẫn có thể gặp layout phức tạp hơn (nhiều cột, text lồng
  trong khung/textbox) mà logic tách bbox hiện tại chưa tính tới.
- **PDF - nhánh ảnh/scan/bản vẽ: CHƯA HOÀN CHỈNH.** Đây là phần khó nhất và
  quan trọng cần bạn biết rõ giới hạn: bản demo thủ công trong phiên chat đã
  dịch đè ĐÚNG VỊ TRÍ lên ảnh gốc (giữ nguyên hình vẽ, chỉ thay chữ) - nhưng
  việc đó cần xác định toạ độ từng vùng chữ **bằng tay**. App v1 này CHƯA có
  model tự động dò vị trí vùng chữ trên ảnh (layout detection), nên với PDF
  scan/bản vẽ, app hiện chỉ tạo ra một trang "bản dịch tham chiếu" (toàn bộ
  chữ trong trang được vision-model đọc + dịch, in thành text thuần ngay sau
  trang ảnh gốc) - KHÔNG overlay đúng vị trí lên hình vẽ. Để làm được như bản
  demo thủ công, cần tích hợp thêm một model/dịch vụ layout-detection (ví dụ
  Azure Document Intelligence, Google Document AI, hoặc PaddleOCR-Structure)
  để tự động lấy toạ độ từng vùng chữ - đây là việc cần làm ở bước tiếp theo,
  chưa có trong bản này.
- **Kho từ điển**: 95 thuật ngữ đã gieo sẵn từ 2 tài liệu mẫu, phần lớn còn ở
  trạng thái "Nháp - cần duyệt" - nên có kỹ sư chuyên ngành rà lại trước khi
  dùng để dịch tài liệu thật, đặc biệt các thuật ngữ ảnh hưởng an toàn/kỹ
  thuật (cường độ, kích thước, mã hiệu vật liệu...).
- Ứng dụng xử lý đồng bộ (synchronous) - file lớn/nhiều trang sẽ làm trình
  duyệt chờ lâu. Nếu dùng thật với file nhiều trang, nên chuyển sang xử lý
  nền (background job + trạng thái tiến độ) thay vì chờ trực tiếp.
- Chưa có xác thực người dùng (authentication) - nếu deploy lên server cho
  nhiều người dùng, cần thêm lớp đăng nhập/phân quyền trước khi mở ra ngoài.

## 7. Gợi ý bước tiếp theo

1. Set `ANTHROPIC_API_KEY` và thử dịch thật với 1 file Word/Excel nhỏ của
   bạn trước, kiểm tra chất lượng và sửa các lỗi phát sinh (nếu có).
2. Nhờ kỹ sư chuyên ngành duyệt lại kho từ điển trong `data/glossary.xlsx`
   (hoặc qua trang `/glossary`).
3. Nếu cần dịch PDF scan/bản vẽ đúng vị trí (không chỉ bản tham chiếu), tích
   hợp thêm dịch vụ layout-detection như đã nêu ở mục 5.
4. Khi ổn định, cân nhắc chuyển xử lý dịch sang hàng đợi nền (Celery/RQ hoặc
   FastAPI BackgroundTasks) để không bị chờ khi xử lý file lớn.

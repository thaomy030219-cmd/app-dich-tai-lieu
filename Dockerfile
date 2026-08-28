FROM python:3.11-slim

# Font DejaVuSans (dấu tiếng Việt) + thư viện hệ thống cho PyMuPDF/Pillow
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p uploads outputs

EXPOSE 8000
# PORT do nền tảng hosting cấp qua biến môi trường (Render/Railway...); nếu
# chạy Docker thủ công thì mặc định dùng cổng 8000.
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]

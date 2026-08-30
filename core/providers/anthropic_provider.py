# -*- coding: utf-8 -*-
"""
core/providers/anthropic_provider.py
---------------------------------------
Provider gọi Anthropic API (Claude). Không có gói miễn phí - trả theo token,
nhưng dữ liệu API mặc định KHÔNG dùng để huấn luyện model.
"""
from __future__ import annotations
import os
import base64
import time
import anthropic

MODEL = os.environ.get("TRANSLATE_MODEL", "claude-sonnet-5")
MAX_RETRIES = 3

_client: anthropic.Anthropic | None = None


def get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError(
                "Chưa thiết lập biến môi trường ANTHROPIC_API_KEY. Xem README.md."
            )
        _client = anthropic.Anthropic(api_key=api_key)
    return _client


def _call_with_retry(**kwargs):
    last_err = None
    for attempt in range(MAX_RETRIES):
        try:
            return get_client().messages.create(**kwargs)
        except anthropic.RateLimitError as e:
            last_err = e
            time.sleep(2 ** attempt)
        except anthropic.APIStatusError as e:
            last_err = e
            if e.status_code >= 500:
                time.sleep(2 ** attempt)
            else:
                raise
    raise last_err


def translate_text(text: str, glossary_block: str = "") -> str:
    if not text or not text.strip():
        return text
    prompt = (
        "Dịch đoạn văn bản kỹ thuật sau sang tiếng Việt. Giữ nguyên chính xác "
        "mọi số liệu, đơn vị đo, mã hiệu, ký hiệu tiêu chuẩn - không được làm "
        "tròn hay đổi bất kỳ con số nào.\n\n"
        f"\"{text}\"\n\n{glossary_block}\n\n"
        "Chỉ trả lời đúng bản dịch tiếng Việt, không thêm giải thích, không "
        "lặp lại văn bản gốc."
    )
    resp = _call_with_retry(model=MODEL, max_tokens=1500, messages=[{"role": "user", "content": prompt}])
    return "".join(b.text for b in resp.content if b.type == "text").strip()


def translate_image_region(image_bytes: bytes, media_type: str = "image/png",
                            glossary_block: str = "", context_hint: str = "") -> str:
    b64 = base64.b64encode(image_bytes).decode()
    prompt = (
        "Đây là ảnh cắt từ một tài liệu/bản vẽ kỹ thuật. Đọc chính xác toàn bộ "
        "chữ và số liệu trong ảnh (kể cả đơn vị đo), sau đó dịch sang tiếng Việt, "
        f"giữ nguyên chính xác mọi con số. {context_hint}\n\n{glossary_block}\n\n"
        "Chỉ trả lời bản dịch tiếng Việt, không mô tả lại ảnh, không giải thích thêm."
    )
    resp = _call_with_retry(
        model=MODEL, max_tokens=1500,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": b64}},
                {"type": "text", "text": prompt},
            ],
        }],
    )
    return "".join(b.text for b in resp.content if b.type == "text").strip()


def detect_text_regions(image_bytes: bytes, media_type: str = "image/png",
                         glossary_block: str = ""):
    """Claude hiện chưa hỗ trợ tin cậy việc trả toạ độ khung bao (bounding box)
    theo pixel cho vùng chữ trong ảnh - trả về None để pipeline_pdf.py tự biết
    chuyển sang phương án dự phòng (trang tham chiếu, không overlay đúng vị
    trí). Đây là khác biệt thật giữa 2 provider, không phải lỗi thiếu sót."""
    return None

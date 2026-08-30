# -*- coding: utf-8 -*-
"""
core/providers/gemini_provider.py
-------------------------------------
Provider gọi Google Gemini API. Có gói MIỄN PHÍ cho model Flash/Flash-Lite
(không cần thẻ thanh toán), nhưng có 2 điều cần biết trước khi dùng:

1. Giới hạn tốc độ khá chặt ở gói free (khoảng 10-15 request/phút, vài trăm
   đến ~1.000 request/ngày tuỳ model) - với tài liệu nhiều trang sẽ chậm/dễ
   bị chặn (lỗi 429), code này có retry + backoff nhưng không "vượt rào".
2. QUAN TRỌNG: ở gói free, Google có thể dùng nội dung bạn gửi để cải thiện
   sản phẩm của họ (khác gói trả phí). Nếu tài liệu là hồ sơ dự án/khách
   hàng có yếu tố bảo mật, nên kiểm tra chính sách công ty trước khi dùng
   gói free cho việc này.
"""
from __future__ import annotations
import os
import time
import json
from google import genai
from google.genai import types
from google.genai import errors as genai_errors
from pydantic import BaseModel

MODEL = os.environ.get("TRANSLATE_MODEL", "gemini-flash-latest")
MAX_RETRIES = 6

_client: genai.Client | None = None


def get_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "Chưa thiết lập biến môi trường GEMINI_API_KEY. Lấy key miễn phí tại "
                "https://aistudio.google.com/apikey rồi export GEMINI_API_KEY=... "
                "Xem README.md."
            )
        _client = genai.Client(api_key=api_key)
    return _client


def _call_with_retry(**kwargs):
    last_err = None
    for attempt in range(MAX_RETRIES):
        try:
            return get_client().models.generate_content(**kwargs)
        except genai_errors.ClientError as e:
            # 429 = vượt quota gói free - chờ lâu hơn rồi thử lại
            last_err = e
            wait = 5 * (2 ** attempt) if getattr(e, "code", None) == 429 else (2 ** attempt)
            time.sleep(wait)
        except genai_errors.ServerError as e:
            # 503 "high demand" - lỗi phía Google, thường tạm thời nhưng có
            # thể kéo dài hơn 429 - chờ lâu hơn hẳn trước khi thử lại
            last_err = e
            time.sleep(min(10 * (attempt + 1), 60))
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
    resp = _call_with_retry(model=MODEL, contents=[prompt])
    return (resp.text or "").strip()


def translate_image_region(image_bytes: bytes, media_type: str = "image/png",
                            glossary_block: str = "", context_hint: str = "") -> str:
    prompt = (
        "Đây là ảnh cắt từ một tài liệu/bản vẽ kỹ thuật. Đọc chính xác toàn bộ "
        "chữ và số liệu trong ảnh (kể cả đơn vị đo), sau đó dịch sang tiếng Việt, "
        f"giữ nguyên chính xác mọi con số. {context_hint}\n\n{glossary_block}\n\n"
        "Chỉ trả lời bản dịch tiếng Việt, không mô tả lại ảnh, không giải thích thêm."
    )
    image_part = types.Part.from_bytes(data=image_bytes, mime_type=media_type)
    resp = _call_with_retry(model=MODEL, contents=[prompt, image_part])
    return (resp.text or "").strip()


class TextRegion(BaseModel):
    box_2d: list[int]     # [y0, x0, y1, x1] chuẩn hoá 0-1000 theo kích thước ảnh
    text_zh: str          # nguyên văn đọc được (chữ Hán/nước ngoài)
    text_vi: str          # bản dịch tiếng Việt


def detect_text_regions(image_bytes: bytes, media_type: str = "image/png",
                         glossary_block: str = ""):
    """Dò TOÀN BỘ vùng chứa chữ trên ảnh (bản vẽ/tài liệu scan) và dịch luôn
    trong CÙNG 1 lần gọi - trả về toạ độ khung bao (box_2d, chuẩn hoá 0-1000
    theo trục [y0,x0,y1,x1]) để vẽ đè bản dịch đúng vị trí, không cần tự xác
    định toạ độ bằng tay như cách làm thủ công trước đây.

    Đây là khả năng ĐẶC THÙ của Gemini (grounded bounding box) - Anthropic
    hiện chưa hỗ trợ tin cậy nên không có hàm tương ứng bên anthropic_provider.
    Trả về [] nếu model không trả được định dạng hợp lệ (để pipeline tự
    chuyển sang phương án dự phòng)."""
    prompt = (
        "Đây là một trang bản vẽ/tài liệu kỹ thuật dạng ảnh scan, có chữ xen giữa "
        "hình vẽ, bảng biểu, khung tên. Hãy DÒ TOÀN BỘ vùng có chữ trên trang - mỗi "
        "vùng là MỘT DÒNG hoặc MỘT CỤM NGẮN LIỀN MẠCH về vị trí (không gộp nhiều "
        "dòng cách xa nhau thành 1 vùng, không bỏ sót chữ nhỏ hoặc nằm sát nét vẽ, "
        "kể cả chữ trong khung tên/tiêu đề/nhãn kích thước). Với mỗi vùng, trả về "
        "toạ độ khung bao, nguyên văn đọc được, và bản dịch tiếng Việt - giữ nguyên "
        "chính xác mọi số liệu/đơn vị/mã hiệu khi dịch, KHÔNG dùng markdown trong "
        "bản dịch.\n\n"
        f"{glossary_block}"
    )
    image_part = types.Part.from_bytes(data=image_bytes, mime_type=media_type)
    try:
        resp = _call_with_retry(
            model=MODEL,
            contents=[prompt, image_part],
            config={
                "response_mime_type": "application/json",
                "response_schema": list[TextRegion],
            },
        )
    except Exception:
        return []

    parsed = getattr(resp, "parsed", None)
    if parsed:
        return [p.model_dump() if hasattr(p, "model_dump") else p for p in parsed]
    try:
        return json.loads(resp.text)
    except Exception:
        return []

# -*- coding: utf-8 -*-
"""
core/translator.py
---------------------
Lớp điều phối - chọn nhà cung cấp model dịch qua biến môi trường
TRANSLATE_PROVIDER ("anthropic" mặc định, hoặc "gemini").

Toàn bộ pipeline (docx/xlsx/pdf) chỉ import từ module này (translate_text,
translate_image_region) - không cần biết đang chạy provider nào, nên đổi
provider chỉ cần đổi biến môi trường, không sửa code pipeline.

So sánh nhanh 2 lựa chọn (xem chi tiết trong README.md):
- anthropic (Claude): KHÔNG có gói miễn phí, trả theo token, nhưng dữ liệu
  API mặc định không dùng để huấn luyện model. Phù hợp khi tài liệu có yếu
  tố bảo mật/khách hàng.
- gemini: CÓ gói miễn phí (model Flash/Flash-Lite, giới hạn tốc độ khá
  chặt), nhưng ở gói free nội dung gửi lên có thể được Google dùng để cải
  thiện sản phẩm - cân nhắc kỹ nếu tài liệu là hồ sơ dự án/khách hàng.
"""
from __future__ import annotations
import os

PROVIDER = os.environ.get("TRANSLATE_PROVIDER", "anthropic").strip().lower()

if PROVIDER == "gemini":
    from .providers import gemini_provider as _provider
elif PROVIDER == "anthropic":
    from .providers import anthropic_provider as _provider
else:
    raise RuntimeError(
        f"TRANSLATE_PROVIDER='{PROVIDER}' không hợp lệ. Chỉ nhận 'anthropic' hoặc 'gemini'."
    )

def translate_text(text: str, glossary_block: str = "", source_lang_hint: str = "") -> str:
    return _provider.translate_text(text, glossary_block=glossary_block)


def translate_image_region(image_bytes: bytes, media_type: str = "image/png",
                            glossary_block: str = "", context_hint: str = "") -> str:
    return _provider.translate_image_region(
        image_bytes, media_type=media_type, glossary_block=glossary_block, context_hint=context_hint
    )


def detect_text_regions(image_bytes: bytes, media_type: str = "image/png", glossary_block: str = ""):
    """Trả về list vùng chữ [{box_2d, text_zh, text_vi}, ...] nếu provider hỗ
    trợ (hiện chỉ Gemini), hoặc None nếu không hỗ trợ - pipeline_pdf.py sẽ tự
    chuyển sang phương án dự phòng khi nhận None."""
    fn = getattr(_provider, "detect_text_regions", None)
    if fn is None:
        return None
    return fn(image_bytes, media_type=media_type, glossary_block=glossary_block)


def current_provider() -> str:
    return PROVIDER

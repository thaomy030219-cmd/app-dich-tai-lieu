# -*- coding: utf-8 -*-
"""
core/pipeline_pdf.py
------------------------
Nhánh 1 - PDF có text layer sạch: trích theo bbox (bảng qua pdfplumber, đoạn
văn qua PyMuPDF), dịch, vẽ đè đúng vị trí bằng font Unicode (DejaVuSans - bắt
buộc, font mặc định "helv" KHÔNG có dấu tiếng Việt), tự co chữ/giãn hàng nếu
bản dịch dài hơn bản gốc.

Nhánh 2 - PDF ảnh/scan/bản vẽ (không có text layer dùng được): đây là nhánh
CHƯA tự động hoá đầy đủ trong bản v1 này. Việc dò vị trí từng vùng chữ trên
ảnh (để vẽ đè bản dịch đúng chỗ, như đã làm thủ công với 1 trang mẫu trong
phiên chat) cần một model layout-detection chuyên dụng mà app này chưa tích
hợp. Ở bản v1: mỗi trang scan được gửi cho vision-model đọc + dịch TOÀN
TRANG, kết quả là 1 trang PDF song ngữ (ảnh gốc + bản dịch dạng văn bản bên
dưới) - CHƯA overlay đúng vị trí như bản demo thủ công. Xem README phần
"Giới hạn" để biết bước cần làm tiếp.
"""
from __future__ import annotations
import io
import fitz
import pdfplumber
from PIL import Image
from .glossary import Glossary
from .translator import translate_text, translate_image_region, detect_text_regions

FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONTNAME = "dejavu"
LINE_SPACING = 1.32
CELL_PAD = 3.0
TEXT_LAYER_MIN_CHARS = 20  # dưới ngưỡng này coi như không có text layer dùng được


def _wrap_lines(font, text, fontsize, max_width):
    words = text.split(" ")
    lines, cur = [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if font.text_length(trial, fontsize=fontsize) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _best_fit(font, text, max_width, max_height, start_size, min_size=7.5):
    size = start_size
    while size >= min_size:
        lines = _wrap_lines(font, text, size, max_width)
        if len(lines) * size * LINE_SPACING <= max_height:
            return size, lines
        size -= 0.5
    return min_size, _wrap_lines(font, text, min_size, max_width)


def _draw_wrapped(page, x0, y_top, lines, fontsize):
    y = y_top + fontsize
    for line in lines:
        page.insert_text((x0, y), line, fontsize=fontsize, fontname=FONTNAME)
        y += fontsize * LINE_SPACING


def _bbox_overlaps(b1, b2):
    x0, y0, x1, y1 = b1
    X0, Y0, X1, Y1 = b2
    return not (x1 < X0 or X1 < x0 or y1 < Y0 or Y1 < y0)


def _translate_text_layer_page(fitz_page, pl_page, gl, source_lang, progress_cb):
    font = fitz.Font(fontfile=FONT_PATH)
    fitz_page.insert_font(fontname=FONTNAME, fontfile=FONT_PATH)

    table_bboxes = []
    for table in pl_page.find_tables():
        table_bboxes.append(table.bbox)
        rows = {}
        for row in table.rows:
            for cell_bbox in row.cells:
                if cell_bbox is None:
                    continue
                text = (pl_page.crop(cell_bbox).extract_text() or "").strip()
                if not text:
                    continue
                rows.setdefault(round(cell_bbox[1], 1), []).append((cell_bbox, text))

        row_keys = sorted(rows.keys())
        if not row_keys:
            continue
        col_x = sorted({round(c[0][0], 1) for c in sum(rows.values(), [])} |
                        {round(c[0][2], 1) for c in sum(rows.values(), [])})
        x_left, x_right = col_x[0], col_x[-1]
        orig_top = row_keys[0]
        orig_bottom = max(c[0][3] for cells in rows.values() for c in cells)
        EDGE_PAD = 1.5
        fitz_page.draw_rect(
            fitz.Rect(x_left - EDGE_PAD, orig_top - EDGE_PAD, x_right + EDGE_PAD, orig_bottom + EDGE_PAD),
            color=None, fill=(1, 1, 1),
        )

        cur_y = orig_top
        new_bounds = []
        plan = []
        for key in row_keys:
            cells = sorted(rows[key], key=lambda c: c[0][0])
            cell_plans = []
            row_h = 14.0
            for cell_bbox, text in cells:
                cx0, _, cx1, _ = cell_bbox
                block = gl.build_prompt_context(text, lang=source_lang)
                vi = translate_text(text, glossary_block=block)
                if progress_cb:
                    progress_cb(text, vi)
                width = (cx1 - cx0) - 2 * CELL_PAD
                size, lines = _best_fit(font, vi, width, 400, 9.5)
                needed_h = len(lines) * size * LINE_SPACING + 2 * CELL_PAD
                row_h = max(row_h, needed_h)
                cell_plans.append((cx0, lines, size))
            plan.append((cell_plans, cur_y, cur_y + row_h))
            new_bounds.append((cur_y, cur_y + row_h))
            cur_y += row_h

        for cell_plans, y_top, _y_bottom in plan:
            for cx0, lines, size in cell_plans:
                _draw_wrapped(fitz_page, cx0 + CELL_PAD, y_top + CELL_PAD - 2, lines, size)

        y_final = cur_y
        for y_top, _ in new_bounds:
            fitz_page.draw_line((x_left, y_top), (x_right, y_top), color=(0.55, 0.55, 0.55), width=0.6)
        fitz_page.draw_line((x_left, y_final), (x_right, y_final), color=(0.55, 0.55, 0.55), width=0.6)
        for x in col_x:
            fitz_page.draw_line((x, orig_top), (x, y_final), color=(0.55, 0.55, 0.55), width=0.6)

    blocks = fitz_page.get_text("dict")["blocks"]
    for b in blocks:
        if b["type"] != 0:
            continue
        bbox = b["bbox"]
        if any(_bbox_overlaps(bbox, tb) for tb in table_bboxes):
            continue
        text = "".join(span["text"] for line in b["lines"] for span in line["spans"]).strip()
        if not text:
            continue
        sizes = [span["size"] for line in b["lines"] for span in line["spans"]]
        base_size = min((sum(sizes) / len(sizes)) if sizes else 11, 14)
        x0, y0, x1, y1 = bbox
        block_ctx = gl.build_prompt_context(text, lang=source_lang)
        vi = translate_text(text, glossary_block=block_ctx)
        if progress_cb:
            progress_cb(text, vi)
        fitz_page.draw_rect(fitz.Rect(x0, y0 - 1, x1 + 250, y1 + 1), color=None, fill=(1, 1, 1))
        size, lines = _best_fit(font, vi, 470, 200, base_size)
        _draw_wrapped(fitz_page, x0, y0 - 2, lines, size)


def _strip_markdown(text: str) -> str:
    """Lọc bỏ ký hiệu Markdown (**, *, #, gạch đầu dòng, --- phân cách...) vì
    text sẽ được chèn thẳng vào PDF dạng chữ thường - Markdown còn sót sẽ
    hiện nguyên si các dấu *, #, --- rất rối mắt (lỗi thực tế đã gặp).

    LƯU Ý: dấu # cũng có thể là một phần mã hiệu vật liệu thật trong tài
    liệu kỹ thuật gốc (vd "xi măng số 2#") - KHÔNG được xoá nhầm loại này,
    chỉ xoá # khi nó đứng đầu dòng kiểu tiêu đề Markdown ("# ...", "## ...").
    """
    import re
    t = text
    t = re.sub(r"^\s*-{3,}\s*$", "", t, flags=re.MULTILINE)   # dòng "---" phân cách
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)                     # **đậm** -> đậm
    t = re.sub(r"^#{1,6}\s+", "", t, flags=re.MULTILINE)       # tiêu đề "# ...", "## ..." đầu dòng
    t = re.sub(r"^\s*[*\-]\s+", "- ", t, flags=re.MULTILINE)   # bullet * -> gạch đầu dòng thường
    t = re.sub(r"[*`]", "", t)                                  # các dấu * ` còn sót (KHÔNG xoá #)
    t = re.sub(r"\n{3,}", "\n\n", t)                            # gộp dòng trống thừa
    return t.strip()


def _overlay_regions_on_page(page, regions):
    """Vẽ đè bản dịch lên ĐÚNG VỊ TRÍ từng vùng chữ đã dò được (box_2d chuẩn
    hoá 0-1000 theo [y0,x0,y1,x1]) - phủ trắng đúng khung đó rồi chèn chữ
    tiếng Việt, giữ nguyên toàn bộ phần còn lại của ảnh (hình vẽ, nét kỹ
    thuật). Tự co cỡ chữ nếu bản dịch dài hơn khung gốc, cho phép tràn nhẹ
    xuống dưới nếu vẫn không đủ chỗ (kỹ thuật giống hệt nhánh text-layer)."""
    page.insert_font(fontname=FONTNAME, fontfile=FONT_PATH)
    font = fitz.Font(fontfile=FONT_PATH)
    pw, ph = page.rect.width, page.rect.height

    n_ok, n_skip = 0, 0
    for reg in regions:
        try:
            y0n, x0n, y1n, x1n = reg["box_2d"]
            vi = (reg.get("text_vi") or "").strip()
        except Exception:
            n_skip += 1
            continue
        if not vi:
            n_skip += 1
            continue

        x0, x1 = x0n / 1000 * pw, x1n / 1000 * pw
        y0, y1 = y0n / 1000 * ph, y1n / 1000 * ph
        if x1 <= x0 or y1 <= y0:
            n_skip += 1
            continue

        pad = 3.5
        page.draw_rect(fitz.Rect(x0 - pad, y0 - pad, x1 + pad, y1 + pad), color=None, fill=(1, 1, 1))
        box_h = y1 - y0
        base_size = max(min(box_h * 0.75, 13), 6)
        # cho phép tràn thêm tối đa ~2x chiều cao khung gốc xuống dưới, vì
        # tiếng Việt thường dài hơn chữ Hán gốc khá nhiều
        size, lines = _best_fit(font, vi, (x1 - x0) - 2 * pad, box_h * 2 + 20, base_size, min_size=5.5)
        _draw_wrapped(page, x0 + pad, y0 + pad - 1, lines, size)
        n_ok += 1

    return n_ok, n_skip


def _translate_scan_page(page, gl, source_lang, progress_cb):
    """Ưu tiên: dò TOÀN BỘ vùng chữ + toạ độ + dịch trong 1 lần gọi (hiện chỉ
    Gemini hỗ trợ), rồi vẽ đè ĐÚNG VỊ TRÍ lên trang - giữ nguyên hình vẽ, tự
    động hoá hoàn toàn bước trước đây phải xác định toạ độ bằng tay.

    Nếu provider không hỗ trợ (Anthropic) hoặc model không trả được định
    dạng hợp lệ, TỰ ĐỘNG CHUYỂN sang phương án dự phòng: dịch nguyên trang
    thành 1 khối text, chèn thêm 1 trang tham chiếu ngay sau (không overlay
    đúng vị trí) - trả về khác None để translate_pdf() biết cần chèn trang đó.
    """
    pix = page.get_pixmap(dpi=200)
    img_bytes = pix.tobytes("png")
    glossary_block = gl.full_prompt_block(lang=source_lang)

    regions = None
    try:
        regions = detect_text_regions(img_bytes, media_type="image/png", glossary_block=glossary_block)
    except Exception:
        regions = None

    if regions:
        n_ok, n_skip = _overlay_regions_on_page(page, regions)
        if progress_cb:
            progress_cb("[trang scan - overlay đúng vị trí]", f"{n_ok} vùng đã dịch, {n_skip} vùng bỏ qua")
        return None  # đã xử lý trực tiếp trên trang, không cần trang tham chiếu phụ

    # --- Phương án dự phòng (Anthropic, hoặc Gemini không trả được vùng) ---
    vi_text = translate_image_region(
        img_bytes, media_type="image/png",
        context_hint=(
            "Đây là một trang tài liệu/bản vẽ kỹ thuật dạng ảnh scan. "
            "Trả lời bằng VĂN XUÔI THUẦN, tuyệt đối KHÔNG dùng cú pháp Markdown "
            "(không **, không *, không #, không dùng '---' để phân cách, không "
            "tiêu đề in hoa dạng **TIÊU ĐỀ**) vì văn bản sẽ được chèn thẳng vào "
            "PDF dạng chữ thường - Markdown sẽ hiện nguyên ký hiệu, rất rối mắt. "
            "Có thể xuống dòng để tách ý, không cần bullet."
        ),
        glossary_block=glossary_block,
    )
    vi_text = _strip_markdown(vi_text)
    if progress_cb:
        progress_cb("[trang scan - dự phòng, chưa overlay]", vi_text[:80])
    return img_bytes, vi_text


def translate_pdf(input_path: str, output_path: str, glossary_path: str,
                   source_lang: str = "zh", progress_cb=None) -> dict:
    gl = Glossary.load_cached(glossary_path)
    doc = fitz.open(input_path)
    pl_doc = pdfplumber.open(input_path)
    stats = {"pages": len(doc), "text_layer_pages": 0, "scan_pages_overlaid": 0, "scan_pages_fallback": 0}

    scan_pages_content = []  # (page_index, img_bytes, vi_text) - chỉ trang KHÔNG overlay được

    for i in range(len(doc)):
        page = doc[i]
        text_len = len(page.get_text().strip())
        if text_len >= TEXT_LAYER_MIN_CHARS:
            stats["text_layer_pages"] += 1
            _translate_text_layer_page(page, pl_doc.pages[i], gl, source_lang, progress_cb)
        else:
            result = _translate_scan_page(page, gl, source_lang, progress_cb)
            if result is None:
                stats["scan_pages_overlaid"] += 1  # đã dịch đè đúng vị trí ngay trên trang
            else:
                stats["scan_pages_fallback"] += 1
                img_bytes, vi_text = result
                scan_pages_content.append((i, img_bytes, vi_text))

    pl_doc.close()

    # chỉ những trang KHÔNG overlay được (provider không hỗ trợ, hoặc model
    # không trả được định dạng hợp lệ) mới cần thêm trang tham chiếu phụ này
    for page_index, _img_bytes, vi_text in reversed(scan_pages_content):
        new_page = doc.new_page(pno=page_index + 1, width=doc[page_index].rect.width,
                                 height=doc[page_index].rect.height)
        new_page.insert_font(fontname=FONTNAME, fontfile=FONT_PATH)
        font = fitz.Font(fontfile=FONT_PATH)
        margin = 40
        max_w = new_page.rect.width - 2 * margin
        max_h = new_page.rect.height - 2 * margin
        size, lines = _best_fit(font, vi_text, max_w, max_h, 12, min_size=8)
        new_page.insert_text((margin, margin), "[Bản dịch tham chiếu - trang scan, chưa overlay đúng vị trí]",
                              fontsize=9, fontname=FONTNAME, color=(0.5, 0.5, 0.5))
        _draw_wrapped(new_page, margin, margin + 16, lines, size)

    doc.save(output_path)
    return stats

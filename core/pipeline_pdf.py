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
from .translator import translate_text, translate_image_region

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


def _translate_scan_page(doc, page_index, gl, source_lang, progress_cb):
    """v1: dịch nguyên trang qua vision-model, trả về text đã dịch để in bên
    dưới ảnh gốc (bilingual reference) - KHÔNG overlay đúng vị trí (xem
    docstring đầu file)."""
    pix = doc[page_index].get_pixmap(dpi=200)
    img_bytes = pix.tobytes("png")
    vi_text = translate_image_region(
        img_bytes, media_type="image/png",
        context_hint="Đây là một trang tài liệu/bản vẽ kỹ thuật dạng ảnh scan.",
    )
    if progress_cb:
        progress_cb("[trang scan]", vi_text[:80])
    return img_bytes, vi_text


def translate_pdf(input_path: str, output_path: str, glossary_path: str,
                   source_lang: str = "zh", progress_cb=None) -> dict:
    gl = Glossary.load_cached(glossary_path)
    doc = fitz.open(input_path)
    pl_doc = pdfplumber.open(input_path)
    stats = {"pages": len(doc), "text_layer_pages": 0, "scan_pages": 0}

    scan_pages_content = []  # (page_index, img_bytes, vi_text) - ghép cuối file

    for i in range(len(doc)):
        page = doc[i]
        text_len = len(page.get_text().strip())
        if text_len >= TEXT_LAYER_MIN_CHARS:
            stats["text_layer_pages"] += 1
            _translate_text_layer_page(page, pl_doc.pages[i], gl, source_lang, progress_cb)
        else:
            stats["scan_pages"] += 1
            img_bytes, vi_text = _translate_scan_page(doc, i, gl, source_lang, progress_cb)
            scan_pages_content.append((i, img_bytes, vi_text))

    pl_doc.close()

    # với trang scan: chèn thêm 1 trang PDF "bản dịch tham chiếu" ngay sau
    # trang ảnh gốc (giữ trang gốc nguyên vẹn, không sửa/đè lên ảnh)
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

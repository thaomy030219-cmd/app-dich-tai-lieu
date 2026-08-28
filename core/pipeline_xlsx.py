# -*- coding: utf-8 -*-
"""
core/pipeline_xlsx.py
------------------------
Dịch file .xlsx: chỉ dịch Ô CHỮ, tuyệt đối không đụng vào công thức/số liệu.
Sau khi dịch, TỰ GIÃN LẠI độ rộng cột (tiếng Việt luôn dài hơn chữ Hán gốc)
và set fit-to-page để xuất PDF/in không bị mất cột - cả hai lỗi này đã gặp
thực tế khi test và được xử lý ở đây ngay từ đầu.
"""
from __future__ import annotations
import re
import openpyxl
from .glossary import Glossary
from .translator import translate_text

HAN_RE = re.compile(r"[\u4e00-\u9fff]")


def _autosize_columns(ws, min_width=6, max_width=45, padding=4):
    widths = {}
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is None:
                continue
            col = cell.column_letter
            length = len(str(cell.value))
            widths[col] = max(widths.get(col, 0), length)
    for col, length in widths.items():
        ws.column_dimensions[col].width = max(min_width, min(max_width, length + padding))


def _fit_print_area(ws):
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"


def translate_xlsx(input_path: str, output_path: str, glossary_path: str,
                    source_lang: str = "zh", progress_cb=None) -> dict:
    wb = openpyxl.load_workbook(input_path, data_only=False)
    gl = Glossary.load_cached(glossary_path)
    stats = {"segments": 0, "translated": 0}

    touched_sheets = set()
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                val = cell.value
                if not isinstance(val, str):
                    continue
                if val.startswith("="):
                    continue  # công thức - KHÔNG dịch
                if not HAN_RE.search(val):
                    continue  # không có chữ Hán - bỏ qua (mã hiệu, số dạng text...)
                stats["segments"] += 1
                block = gl.build_prompt_context(val, lang=source_lang)
                new_val = translate_text(val, glossary_block=block)
                cell.value = new_val
                touched_sheets.add(ws.title)
                stats["translated"] += 1
                if progress_cb:
                    progress_cb(stats["translated"], val, new_val)

    for sheet_name in touched_sheets:
        ws = wb[sheet_name]
        _autosize_columns(ws)
        _fit_print_area(ws)

    wb.save(output_path)
    return stats

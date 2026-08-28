# -*- coding: utf-8 -*-
"""
core/pipeline_docx.py
------------------------
Dịch file .docx, giữ nguyên định dạng (bold/italic/màu/style Heading/bảng...).

Khác với bản demo trong chat: có thêm bước GỘP RUN bị phân mảnh trước khi
tách đoạn cần dịch - vì Word thật (đã qua chỉnh sửa nhiều lần) hay tách một
câu thành rất nhiều run nhỏ do lịch sử gõ/sửa/spell-check. Nếu không gộp,
dịch từng mảnh câu rời rạc sẽ sai ngữ nghĩa.
"""
from __future__ import annotations
from docx import Document
from docx.oxml.ns import qn
from .glossary import Glossary
from .translator import translate_text


def _rpr_key(run) -> str:
    rPr = run._element.find(qn("w:rPr"))
    return rPr.xml if rPr is not None else ""


def merge_runs_in_paragraph(paragraph) -> None:
    """Gộp các run liền kề có CÙNG định dạng (rPr giống hệt nhau) thành 1 run
    duy nhất - để dịch theo câu/đoạn trọn vẹn thay vì từng mảnh vụn."""
    runs = paragraph.runs
    if len(runs) <= 1:
        return
    groups: list[tuple[str, list]] = []
    for run in runs:
        key = _rpr_key(run)
        if groups and groups[-1][0] == key:
            groups[-1][1].append(run)
        else:
            groups.append((key, [run]))
    for _key, group in groups:
        if len(group) > 1:
            group[0].text = "".join(r.text for r in group)
            for r in group[1:]:
                r._element.getparent().remove(r._element)


def merge_runs_in_doc(doc: Document) -> None:
    for p in doc.paragraphs:
        merge_runs_in_paragraph(p)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    merge_runs_in_paragraph(p)


def translate_docx(input_path: str, output_path: str, glossary_path: str,
                    source_lang: str = "zh", progress_cb=None) -> dict:
    """Trả về thống kê {'segments': n, 'translated': n} để hiển thị tiến độ."""
    doc = Document(input_path)
    merge_runs_in_doc(doc)  # bắt buộc - xem docstring module

    gl = Glossary.load_cached(glossary_path)
    stats = {"segments": 0, "translated": 0}

    def process_paragraphs(paragraphs):
        for p in paragraphs:
            for run in p.runs:
                text = run.text
                if not text or not text.strip():
                    continue
                stats["segments"] += 1
                block = gl.build_prompt_context(text, lang=source_lang)
                run.text = translate_text(text, glossary_block=block)
                stats["translated"] += 1
                if progress_cb:
                    progress_cb(stats["translated"], text, run.text)

    process_paragraphs(doc.paragraphs)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                process_paragraphs(cell.paragraphs)

    doc.save(output_path)
    return stats

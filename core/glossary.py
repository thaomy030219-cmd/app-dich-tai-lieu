# -*- coding: utf-8 -*-
"""
core/glossary.py
------------------
Đọc kho từ điển thuật ngữ (.xlsx) và tra cứu thuật ngữ khớp trong một đoạn
văn bản nguồn. Giống hệt cơ chế đã kiểm chứng trong phiên chat (glossary_matcher.py),
đóng gói lại thành module dùng chung cho toàn bộ ứng dụng.
"""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import threading
import openpyxl


@dataclass
class Term:
    id: str
    domain: str
    lang: str
    source: str
    target: str
    kind: str
    note: str
    status: str
    ref: str


class Glossary:
    _cache: dict[str, tuple[float, "Glossary"]] = {}
    _lock = threading.Lock()

    def __init__(self, xlsx_path: str, sheet_name: str = "Từ_điển", approved_only: bool = False):
        self.xlsx_path = Path(xlsx_path)
        self.sheet_name = sheet_name
        self.approved_only = approved_only
        self.terms: list[Term] = []
        self._by_lang: dict[str, list[Term]] = {}
        self._load()

    @classmethod
    def load_cached(cls, xlsx_path: str, **kwargs) -> "Glossary":
        """Nạp lại từ đĩa nếu file glossary đã thay đổi kể từ lần đọc trước -
        tránh phải đọc lại xlsx cho MỌI đoạn văn bản cần dịch (rất tốn) trong
        khi vẫn phản ánh đúng khi người dùng vừa thêm thuật ngữ mới qua UI."""
        p = Path(xlsx_path)
        mtime = p.stat().st_mtime
        with cls._lock:
            cached = cls._cache.get(str(p))
            if cached and cached[0] == mtime:
                return cached[1]
            gl = cls(xlsx_path, **kwargs)
            cls._cache[str(p)] = (mtime, gl)
            return gl

    def _load(self) -> None:
        wb = openpyxl.load_workbook(self.xlsx_path, data_only=True)
        if self.sheet_name not in wb.sheetnames:
            raise ValueError(f"Không tìm thấy sheet '{self.sheet_name}' trong {self.xlsx_path}")
        ws = wb[self.sheet_name]
        for row in ws.iter_rows(min_row=2, values_only=True):
            if row is None or row[0] is None:
                continue
            term_id = str(row[0])
            if term_id.startswith("VD-"):
                continue
            tid, domain, lang, source, target, kind, note, status, ref, *_rest = list(row) + [None] * (10 - len(row))
            if not source or not target:
                continue
            if self.approved_only and status != "Đã duyệt":
                continue
            t = Term(
                id=str(tid or ""), domain=str(domain or ""), lang=str(lang or "").strip().lower(),
                source=str(source).strip(), target=str(target).strip(), kind=str(kind or ""),
                note=str(note or ""), status=str(status or ""), ref=str(ref or ""),
            )
            self.terms.append(t)
            self._by_lang.setdefault(t.lang, []).append(t)
        for lang in self._by_lang:
            self._by_lang[lang].sort(key=lambda t: len(t.source), reverse=True)

    def find_matches(self, text: str, lang: str = "zh") -> list[Term]:
        lang = lang.strip().lower()
        candidates = self._by_lang.get(lang, [])
        matched: list[Term] = []
        covered = [False] * len(text)
        for t in candidates:
            idx = text.find(t.source)
            while idx != -1:
                span = range(idx, idx + len(t.source))
                if not any(covered[i] for i in span):
                    matched.append(t)
                    for i in span:
                        covered[i] = True
                idx = text.find(t.source, idx + 1)
        return matched

    def build_prompt_context(self, text: str, lang: str = "zh") -> str:
        matches = self.find_matches(text, lang)
        if not matches:
            return ""
        lines = ["Dùng ĐÚNG các thuật ngữ chuẩn sau khi dịch các từ/cụm tương ứng xuất hiện "
                 "trong văn bản, không dịch tự do các từ này:"]
        seen = set()
        for t in matches:
            key = (t.source, t.target)
            if key in seen:
                continue
            seen.add(key)
            flag = "" if t.status == "Đã duyệt" else " [CHƯA DUYỆT - dùng thận trọng]"
            lines.append(f"- {t.source} → {t.target}{flag}")
        return "\n".join(lines)

    def add_term(self, domain: str, lang: str, source: str, target: str,
                 kind: str = "", note: str = "", ref: str = "manual UI") -> None:
        """Thêm 1 thuật ngữ mới (trạng thái mặc định 'Nháp - cần duyệt') và ghi
        thẳng xuống file xlsx - dùng cho form 'thêm thuật ngữ' trên web UI."""
        wb = openpyxl.load_workbook(self.xlsx_path)
        ws = wb[self.sheet_name]
        next_row = ws.max_row + 1
        next_id = next_row - 2
        from datetime import date
        row = [f"T-{next_id:03d}", domain, lang, source, target, kind, note, "Nháp - cần duyệt", ref, date.today().isoformat()]
        for col, val in enumerate(row, start=1):
            ws.cell(row=next_row, column=col, value=val)
        wb.save(self.xlsx_path)

    def all_terms_sorted(self) -> list[Term]:
        return sorted(self.terms, key=lambda t: (t.domain, t.source))

    def full_prompt_block(self, lang: str = "zh", max_terms: int = 150) -> str:
        """Trả về TOÀN BỘ thuật ngữ (không lọc theo văn bản cụ thể) dạng khối
        text để đưa vào prompt - dùng khi dịch cả trang trong 1 lần gọi (dò
        vùng chữ + dịch gộp), lúc đó chưa biết trước nội dung để lọc khớp như
        build_prompt_context(). Giới hạn max_terms để prompt không quá dài."""
        terms = [t for t in self.terms if t.lang == lang.strip().lower()][:max_terms]
        if not terms:
            return ""
        lines = ["Danh sách thuật ngữ chuẩn của ngành - dùng ĐÚNG khi gặp từ/cụm tương ứng:"]
        for t in terms:
            flag = "" if t.status == "Đã duyệt" else " [nháp]"
            lines.append(f"- {t.source} → {t.target}{flag}")
        return "\n".join(lines)

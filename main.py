# -*- coding: utf-8 -*-
"""
main.py
---------
Ứng dụng web dịch tài liệu kỹ thuật - điểm vào chính.

Chạy: uvicorn main:app --reload --port 8000
(xem README.md để biết cách cài đặt và set ANTHROPIC_API_KEY)
"""
import os
import secrets
import shutil
import traceback
import uuid
from pathlib import Path

from fastapi import FastAPI, Request, UploadFile, File, Form, Depends, HTTPException
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles

from core.glossary import Glossary
from core.pipeline_docx import translate_docx
from core.pipeline_xlsx import translate_xlsx
from core.pipeline_pdf import translate_pdf

BASE_DIR = Path(__file__).parent
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "outputs"
GLOSSARY_PATH = BASE_DIR / "data" / "glossary.xlsx"
for d in (UPLOAD_DIR, OUTPUT_DIR):
    d.mkdir(exist_ok=True)

app = FastAPI(title="Ứng dụng dịch tài liệu kỹ thuật")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
if (BASE_DIR / "static").exists():
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

SUPPORTED = {".docx": translate_docx, ".xlsx": translate_xlsx, ".pdf": translate_pdf}

# --- Bảo vệ bằng mật khẩu (HTTP Basic Auth) khi đưa app lên web công khai ---
# Set APP_USERNAME + APP_PASSWORD để bật khoá đăng nhập. Nếu KHÔNG set (mặc
# định khi chạy local để phát triển), app mở tự do - CHỈ chấp nhận được khi
# chạy trên máy riêng của bạn, TUYỆT ĐỐI không deploy lên web công khai mà
# bỏ trống 2 biến này, vì bất kỳ ai biết địa chỉ web cũng upload/tải được
# tài liệu của bạn.
_security = HTTPBasic(auto_error=False)


def require_auth(credentials: HTTPBasicCredentials = Depends(_security)):
    app_user = os.environ.get("APP_USERNAME")
    app_pass = os.environ.get("APP_PASSWORD")
    if not app_user or not app_pass:
        return  # chưa bật khoá (chế độ chạy local) - bỏ qua
    ok_user = credentials is not None and secrets.compare_digest(credentials.username, app_user)
    ok_pass = credentials is not None and secrets.compare_digest(credentials.password, app_pass)
    if not (ok_user and ok_pass):
        raise HTTPException(status_code=401, detail="Sai tài khoản/mật khẩu",
                             headers={"WWW-Authenticate": "Basic"})


@app.get("/", response_class=HTMLResponse)
def index(request: Request, _auth=Depends(require_auth)):
    from core.translator import current_provider
    provider = current_provider()
    key_var = "GEMINI_API_KEY" if provider == "gemini" else "ANTHROPIC_API_KEY"
    api_key_set = bool(os.environ.get(key_var))
    return templates.TemplateResponse(request, "index.html", {
        "api_key_set": api_key_set, "provider": provider, "key_var": key_var,
    })


@app.post("/translate", response_class=HTMLResponse)
async def translate(request: Request, file: UploadFile = File(...), source_lang: str = Form("zh"), _auth=Depends(require_auth)):
    ext = Path(file.filename).suffix.lower()
    if ext not in SUPPORTED:
        return templates.TemplateResponse(request, "result.html", {
            "ok": False,
            "error": f"Định dạng '{ext}' chưa được hỗ trợ. Chỉ nhận .docx, .xlsx, .pdf.",
        })

    job_id = uuid.uuid4().hex[:10]
    in_path = UPLOAD_DIR / f"{job_id}{ext}"
    out_name = f"{Path(file.filename).stem}_vi{ext}"
    out_path = OUTPUT_DIR / f"{job_id}_{out_name}"

    with in_path.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    log_lines = []

    def progress_cb(*args):
        if len(args) == 3:
            _n, src, vi = args
            log_lines.append(f"• {src[:40]} → {vi[:40]}")
        else:
            src, vi = args
            log_lines.append(f"• {src[:40]} → {vi[:40]}")

    try:
        pipeline_fn = SUPPORTED[ext]
        stats = pipeline_fn(str(in_path), str(out_path), str(GLOSSARY_PATH),
                             source_lang=source_lang, progress_cb=progress_cb)
        return templates.TemplateResponse(request, "result.html", {
            "ok": True, "stats": stats,
            "download_name": out_path.name, "log_lines": log_lines[-30:],
            "log_total": len(log_lines),
        })
    except Exception as e:
        return templates.TemplateResponse(request, "result.html", {
            "ok": False,
            "error": f"{type(e).__name__}: {e}",
            "trace": traceback.format_exc() if os.environ.get("DEBUG") else None,
        })


@app.get("/download/{filename}")
def download(filename: str, _auth=Depends(require_auth)):
    path = OUTPUT_DIR / filename
    if not path.exists():
        return HTMLResponse("Không tìm thấy file.", status_code=404)
    return FileResponse(str(path), filename=filename.split("_", 1)[-1])


@app.get("/glossary", response_class=HTMLResponse)
def glossary_view(request: Request, _auth=Depends(require_auth)):
    gl = Glossary(str(GLOSSARY_PATH))
    return templates.TemplateResponse(request, "glossary.html", {
        "terms": gl.all_terms_sorted(), "count": len(gl.terms),
    })


@app.post("/glossary/add")
def glossary_add(domain: str = Form(...), lang: str = Form("zh"), source: str = Form(...),
                  target: str = Form(...), kind: str = Form(""), note: str = Form(""), _auth=Depends(require_auth)):
    gl = Glossary(str(GLOSSARY_PATH))
    gl.add_term(domain=domain, lang=lang, source=source, target=target, kind=kind, note=note, ref="Thêm qua web UI")
    return HTMLResponse(
        '<script>window.location.href="/glossary";</script>'
    )

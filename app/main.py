# Copyright (C) 2026 hidefbi
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import annots, documents, edit, export, fonts, ocr, pages, session, watermark
from .config import STATIC_DIR


app = FastAPI(title="PDF Studio")

# Blocks DNS rebinding: a page on another domain cannot reach the server through the browser.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@app.middleware("http")
async def check_write_requests(request: Request, call_next):
    # Our pages always send the X-PDF-Studio header on writes. A page on another site
    # cannot add it without a CORS preflight, and this app never allows one.
    if request.method not in SAFE_METHODS:
        origin = request.headers.get("origin")
        host = request.headers.get("host", "")
        if request.headers.get("x-pdf-studio") != "1" or (origin is not None and origin != f"http://{host}"):
            return JSONResponse({"detail": "forbidden"}, status_code=403)
    return await call_next(request)


SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; "
        "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


class NoCacheStatic(StaticFiles):

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-store"
        return response


app.include_router(documents.router)
app.include_router(pages.router)
app.include_router(ocr.router)
app.include_router(edit.router)
app.include_router(export.router)
app.include_router(watermark.router)
app.include_router(annots.router)
app.include_router(fonts.router)
app.include_router(session.router)


app.mount("/", NoCacheStatic(directory=STATIC_DIR, html=True), name="static")

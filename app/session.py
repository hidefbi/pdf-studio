# Copyright (C) 2026 hidefbi
from __future__ import annotations

import os
import threading
import time

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .version import VERSION


router = APIRouter()


HEARTBEAT_TIMEOUT = 120.0  # fallback when a tab vanishes without a leave signal (background tabs are throttled)

LEAVE_GRACE = 3.0          # time allowed for a page reload to register again

STARTUP_GRACE = 30.0       # time to wait for the first browser tab

_clients: dict[str, float] = {}  # client id -> expiry time (monotonic clock)

_clients_lock = threading.Lock()

_started_at = time.monotonic()

_ever_connected = False


@router.get("/api/identity")
def identity():
    return {"app": "pdf-studio"}


@router.get("/api/version")
def version():
    return {"version": VERSION}


class ClientMessage(BaseModel):
    id: str = Field(min_length=1, max_length=64)


def _exit_soon() -> None:
    threading.Timer(0.3, lambda: os._exit(0)).start()


def _watchdog() -> None:
    while True:
        time.sleep(2)
        now = time.monotonic()
        with _clients_lock:
            for cid in [c for c, expiry in _clients.items() if expiry < now]:
                del _clients[cid]
            if _clients:
                continue
            if _ever_connected or now - _started_at > STARTUP_GRACE:
                os._exit(0)


@router.post("/api/heartbeat")
def heartbeat(body: ClientMessage):
    global _ever_connected
    with _clients_lock:
        _clients[body.id] = time.monotonic() + HEARTBEAT_TIMEOUT
        _ever_connected = True
    return {"ok": True}


@router.post("/api/leave")
def leave(body: ClientMessage):
    with _clients_lock:
        if body.id in _clients:
            _clients[body.id] = min(_clients[body.id], time.monotonic() + LEAVE_GRACE)
    return {"ok": True}


@router.post("/api/shutdown")
def shutdown():
    _exit_soon()
    return {"ok": True}


if not os.environ.get("PDF_STUDIO_NO_WATCHDOG"):
    threading.Thread(target=_watchdog, daemon=True).start()

import difflib
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from . import storage
from .structure import html_to_plain_text, html_to_structure_json
from .suggestions import generate_suggestions


@asynccontextmanager
async def lifespan(_: FastAPI):
    storage.init_db()
    yield


app = FastAPI(title="WRITINGBOT", lifespan=lifespan)
templates = Jinja2Templates(directory="app/templates")
app.mount("/static", StaticFiles(directory="app/static"), name="static")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SettingsIn(BaseModel):
    document_id: int = 1
    capture_interval_sec: int = Field(ge=1, le=3600)
    suggestion_interval_sec: int = Field(ge=5, le=86400)
    font_size_pt: int = Field(ge=6, le=72)


class SnapshotIn(BaseModel):
    document_id: int = 1
    html: str


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    doc = storage.get_document(1)
    settings = storage.get_settings(1)
    return templates.TemplateResponse(
        request,
        "index.html",
        {"title": (doc.title if doc else "WRITINGBOT"), "settings": settings},
    )


@app.get("/api/document")
def get_document() -> JSONResponse:
    doc = storage.get_document(1)
    if doc is None:
        return JSONResponse({"error": "document_not_found"}, status_code=404)
    settings = storage.get_settings(doc.id)
    latest_id = storage.latest_snapshot_id(doc.id)
    return JSONResponse(
        {
            "document": {"id": doc.id, "title": doc.title, "created_at": doc.created_at},
            "settings": settings,
            "latest_snapshot_id": latest_id,
            "server_time": _utc_now_iso(),
        }
    )


@app.post("/api/settings")
def set_settings(payload: SettingsIn) -> JSONResponse:
    settings = storage.update_settings(
        payload.document_id,
        capture_interval_sec=payload.capture_interval_sec,
        suggestion_interval_sec=payload.suggestion_interval_sec,
        font_size_pt=payload.font_size_pt,
    )
    return JSONResponse({"settings": settings})


def _build_delta(prev_text: str, next_text: str) -> dict[str, Any]:
    sm = difflib.SequenceMatcher(a=prev_text, b=next_text)
    ops = []
    for tag, a0, a1, b0, b1 in sm.get_opcodes():
        if tag == "equal":
            continue
        ops.append(
            {
                "tag": tag,
                "a0": a0,
                "a1": a1,
                "b0": b0,
                "b1": b1,
                "from_excerpt": prev_text[a0:a1][:200],
                "to_excerpt": next_text[b0:b1][:200],
            }
        )
    return {"type": "sequence_matcher", "ratio": sm.ratio(), "ops": ops}


@app.post("/api/snapshots")
def create_snapshot(payload: SnapshotIn) -> JSONResponse:
    document_id = payload.document_id
    html = payload.html or ""
    plain_text = html_to_plain_text(html)
    ast = html_to_structure_json(html)

    prev_id = storage.latest_snapshot_id(document_id)
    prev_text: Optional[str] = None
    if prev_id is not None:
        prev_text = storage.get_snapshot_plain_text(prev_id)
    prev_text = prev_text or ""

    changed = plain_text != prev_text
    delta = None if prev_id is None else _build_delta(prev_text, plain_text)

    words = [w for w in plain_text.split(" ") if w]
    stats = {
        "word_count": len(words),
        "char_count": len(plain_text),
        "line_count": plain_text.count("\n") + 1 if plain_text else 0,
        "changed": changed,
    }

    snapshot_id = storage.insert_snapshot(
        document_id=document_id,
        html=html,
        plain_text=plain_text,
        ast=ast,
        stats=stats,
        prev_snapshot_id=prev_id,
        delta=delta,
        changed=changed,
    )

    compaction = storage.compact_old_snapshots(document_id, keep_last=200, max_to_compact=1000)
    return JSONResponse(
        {
            "snapshot": {
                "id": snapshot_id,
                "prev_snapshot_id": prev_id,
                "changed": changed,
                "stats": stats,
            },
            "compaction": compaction,
        }
    )


@app.get("/api/snapshots")
def recent_snapshots(limit: int = 50) -> JSONResponse:
    return JSONResponse({"snapshots": storage.list_recent_snapshots(1, limit=limit)})


@app.get("/api/suggestions")
def suggestions(keep_last: int = 50, window_sec: int = 300, max_deltas: int = 500) -> JSONResponse:
    context = storage.get_latest_context(1, keep_last=keep_last)
    window_sec = max(5, min(int(window_sec), 86400))
    since_iso = (datetime.now(timezone.utc) - timedelta(seconds=window_sec)).isoformat()
    deltas = storage.list_deltas_since(1, since_iso=since_iso, limit=max_deltas)
    try:
        out = generate_suggestions(context, deltas)
        out["context_meta"] = {
            "snapshots_used": len(context.get("snapshots", [])),
            "summaries_used": len(context.get("summaries", [])),
            "deltas_used": len(deltas),
            "window_sec": window_sec,
            "since": since_iso,
        }
        return JSONResponse(out)
    except Exception as e:
        return JSONResponse(
            {
                "error": "suggestions_failed",
                "message": str(e),
                "context_meta": {
                    "snapshots_used": len(context.get("snapshots", [])),
                    "summaries_used": len(context.get("summaries", [])),
                    "deltas_used": len(deltas),
                    "window_sec": window_sec,
                    "since": since_iso,
                },
            },
            status_code=500,
        )

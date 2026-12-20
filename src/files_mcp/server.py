import asyncio
import base64
import functools
import importlib.util
import hmac
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse

from . import pdf as pdfmod
from .cloud import cloud_backend
from .core import DEFAULT_CHARS, MAX_INLINE_BYTES, Store, decode_text, is_probably_text, page
from .pdf import extract_pdf_text, is_pdf
from .webui import INDEX_HTML

log = logging.getLogger("filesmcp")
logging.basicConfig(level=logging.INFO)

# ---- global state ----
STORE: Store
_ready = False
_init_lock = threading.Lock()


def ensure_init() -> None:
    global STORE, _ready
    if _ready:
        return
    with _init_lock:
        if not _ready:
            root = os.environ.get("FILESMCP_DATA") or os.path.join(os.getcwd(), "filesmcp_data")
            enabled, storage, kv = cloud_backend()
            STORE = Store(root, storage=storage, kv=kv)
            _ready = True
            log.info("FilesMCP storage: %s (root: %s)", "B2+Neon" if enabled else "locale", STORE.root)


def _token() -> str:
    return os.environ.get("MCP_TOKEN", "")


def _ok(candidate: str | None) -> bool:
    t = _token()
    return bool(t and candidate) and hmac.compare_digest(candidate.encode(), t.encode())


def _bearer(headers) -> str | None:
    h = headers.get("authorization", "")
    if h[:7].lower() == "bearer ":
        return h[7:].strip()
    return headers.get("x-api-key")


async def bg(fn, *a, **k):
    try:
        return await asyncio.to_thread(fn, *a, **k)
    except (ValueError, KeyError, FileNotFoundError, LookupError) as e:
        raise HTTPException(400, str(e))


# ---- MCP tool implementations ----
def t_storage_info() -> dict[str, Any]:
    """Show storage info: data directory, file count, total size, pending requests."""
    return STORE.info()


def t_files_list(query: str | None = None, limit: int = 100) -> dict[str, Any]:
    """List stored files. Optional query filters by name/id/notes/mime."""
    return {"files": STORE.list_files(query, limit)}


def t_file_info(file_id: str) -> dict[str, Any]:
    """Get metadata for a stored file."""
    return STORE.get_file(file_id)


def _pdf_content(result: dict) -> str:
    text = result.get("text") or ""
    if text.strip():
        return text
    warnings = result.get("warnings") or []
    detail = ": " + "; ".join(str(w) for w in warnings) if warnings else ""
    return f"[PDF senza testo estraibile{detail}]"


def t_file_read_text(file_id: str, offset: int = 0, max_chars: int = DEFAULT_CHARS) -> dict[str, Any]:
    """Read a file as text. PDFs are extracted locally (with optional OCR); other files are decoded as UTF-8. Paginated."""
    rec, data = STORE.read_bytes(file_id)
    if is_pdf(rec.get("mime"), data, rec.get("name")):
        result = extract_pdf_text(data)
        meta = {"file": rec, "format": "pdf", **{k: v for k, v in result.items() if k != "text"}}
        return page(meta, _pdf_content(result), f"pdf:{file_id}", offset, max_chars)
    text = decode_text(data)
    return page({"file": rec, "encoding": "utf-8"}, text, f"file:{file_id}", offset, max_chars)


def t_file_extract_text(file_id: str, pages: str | None = None, ocr: bool = True,
                        offset: int = 0, max_chars: int = DEFAULT_CHARS) -> dict[str, Any]:
    """Extract text from a PDF stored in FilesMCP. pages: '2', '1-3', '1,4' or omitted for all. OCR requires the optional extra."""
    rec, data = STORE.read_bytes(file_id)
    if not is_pdf(rec.get("mime"), data, rec.get("name")):
        raise ValueError("Il file non è un PDF")
    result = extract_pdf_text(data, pages=pages, ocr=ocr)
    meta = {"file": rec, "format": "pdf", "pages": pages, "ocr": ocr,
            **{k: v for k, v in result.items() if k != "text"}}
    key = f"pdf:{file_id}:{pages or 'all'}:{bool(ocr)}"
    return page(meta, _pdf_content(result), key, offset, max_chars)


def t_file_read_base64(file_id: str) -> dict[str, Any]:
    """Return a stored file content as base64. Use for binary files (max 5MB)."""
    rec, data = STORE.read_bytes(file_id)
    if len(data) > MAX_INLINE_BYTES:
        raise ValueError(f"File troppo grande per base64 inline ({len(data)} bytes, max {MAX_INLINE_BYTES}). Usa il download dal sito web.")
    return {"file": rec, "encoding": "base64", "data_base64": base64.b64encode(data).decode("ascii")}


def t_file_import_base64(name: str, data_base64: str, notes: str = "") -> dict[str, Any]:
    """Import/upload a file sent as base64. Use for small files (max ~5MB decoded)."""
    try:
        data = base64.b64decode(data_base64, validate=True)
    except Exception as e:
        raise ValueError(f"Base64 non valido: {e}") from None
    if len(data) > MAX_INLINE_BYTES:
        raise ValueError(f"File troppo grande ({len(data)} bytes, max {MAX_INLINE_BYTES})")
    return STORE.import_bytes(data, name, notes=notes, source="mcp-base64")


def t_file_delete(file_id: str) -> dict[str, Any]:
    """Delete a stored file."""
    return STORE.delete_file(file_id)


def t_request_file(title: str, description: str = "", suggested_name: str = "") -> dict[str, Any]:
    """Ask the human user to upload a file via the web UI. Creates a pending request the user can see and fulfill."""
    return STORE.create_request(title, description, suggested_name)


def t_requests_list(status: str | None = None) -> dict[str, Any]:
    """List file requests. status filter: pending, fulfilled, cancelled (or omit for all)."""
    return {"requests": STORE.list_requests(status)}


def t_request_cancel(request_id: str) -> dict[str, Any]:
    """Cancel a pending file request."""
    return STORE.resolve_request(request_id, "cancelled")


TOOLS = [
    t_storage_info,
    t_files_list,
    t_file_info,
    t_file_read_text,
    t_file_extract_text,
    t_file_read_base64,
    t_file_import_base64,
    t_file_delete,
    t_request_file,
    t_requests_list,
    t_request_cancel,
]

INSTRUCTIONS = (
    "FilesMCP espone file generici caricati dall'utente tramite interfaccia web. "
    "Usa files_list per vedere i file disponibili, file_info per i metadati, file_read_text per leggere file di testo "
    "e PDF (estrazione locale, paginata con offset/next_offset), file_extract_text per scegliere le pagine di un PDF "
    "e vedere se è stato usato l'OCR opzionale, file_read_base64 per file binari piccoli. "
    "Se ti serve un file che non è presente, usa request_file: l'utente lo vedrà nella UI web e potrà caricarlo; "
    "poi controlla requests_list o files_list. file_import_base64 permette di caricare file piccoli direttamente via MCP. "
    "I file grandi vanno caricati dalla UI web."
)


def _tool_error_cls():
    try:
        from mcp.server.fastmcp.exceptions import ToolError
        return ToolError
    except ImportError:
        try:
            from mcp.server.mcpserver.exceptions import ToolError
            return ToolError
        except ImportError:
            return RuntimeError


def _aio(fn):
    ToolError = _tool_error_cls()

    @functools.wraps(fn)
    async def w(*a, **k):
        try:
            return await asyncio.to_thread(fn, *a, **k)
        except ToolError:
            raise
        except (ValueError, KeyError, FileNotFoundError, LookupError) as e:
            raise ToolError(f"{fn.__name__[2:]}: {e}") from None
        except Exception as e:
            log.exception("Errore tool %s", fn.__name__)
            raise ToolError(f"{fn.__name__[2:]}: {type(e).__name__}: {e}") from None
    return w


def _transport_security():
    from mcp.server.transport_security import TransportSecuritySettings
    return TransportSecuritySettings(enable_dns_rebinding_protection=False)


def build_mcp():
    try:
        from mcp.server.fastmcp import FastMCP as Srv
        v2 = False
    except ImportError:
        from mcp.server.mcpserver import MCPServer as Srv
        v2 = True
    srv = Srv("files-mcp", instructions=INSTRUCTIONS) if v2 else \
        Srv("files-mcp", instructions=INSTRUCTIONS, stateless_http=True, json_response=True,
            transport_security=_transport_security())
    for fn in TOOLS:
        kwargs = {"name": fn.__name__[2:]}
        if v2:
            kwargs["structured_output"] = True
        srv.tool(**kwargs)(_aio(fn))

    @srv.resource("files://list", mime_type="application/json")
    def res_list() -> str:
        return json.dumps(STORE.list_files(limit=500), ensure_ascii=False)

    @srv.resource("files://{file_id}", mime_type="application/json")
    def res_file(file_id: str) -> str:
        rec, data = STORE.read_bytes(file_id)
        out = dict(rec)
        if is_pdf(rec.get("mime"), data):
            result = extract_pdf_text(data, ocr=False)
            out["pdf"] = {k: v for k, v in result.items() if k != "text"}
            if result["text"]:
                out["content_text"] = result["text"][:200_000]
            else:
                out["content_note"] = "PDF senza testo estraibile: usa file_extract_text con ocr=true."
        elif rec.get("is_text") and len(data) <= 200_000:
            out["content_text"] = decode_text(data)
        else:
            out["content_note"] = "Usa file_read_text/file_read_base64 per il contenuto."
        return json.dumps(out, ensure_ascii=False)

    @srv.prompt()
    def usa_file(file_id: str) -> str:
        """Leggi un file e riassumi cosa contiene."""
        return (f"Usa file_info('{file_id}') e poi file_read_text('{file_id}') (o file_read_base64 se binario). "
                "Riassumi contenuto, struttura e punti utili.")

    return srv, v2


def mcp_asgi_app():
    srv, v2 = build_mcp()
    if v2:
        return srv.streamable_http_app(stateless_http=True, json_response=True, transport_security=_transport_security())
    return srv.streamable_http_app()


# ---- Web/API app ----
api = FastAPI(title="FilesMCP", docs_url=None, redoc_url=None, openapi_url=None)


async def auth(request: Request) -> None:
    if not _token():
        raise HTTPException(503, "MCP_TOKEN non configurato")
    if not _ok(_bearer(request.headers)):
        raise HTTPException(401, "Token non valido")
    await asyncio.to_thread(ensure_init)


@api.get("/", response_class=HTMLResponse)
async def index():
    return HTMLResponse(INDEX_HTML, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                              "Referrer-Policy": "no-referrer"})


@api.get("/health")
async def health():
    return {
        "ok": True,
        "app": "FilesMCP",
        "token_configured": bool(_token()),
        "pdf_extraction": pdfmod.fitz is not None,
        "ocr_available": importlib.util.find_spec("numpy") is not None
        and importlib.util.find_spec("onnxruntime") is not None
        and importlib.util.find_spec("rapidocr_onnxruntime") is not None,
    }


@api.get("/api/status", dependencies=[Depends(auth)])
async def status():
    return await bg(STORE.info)


@api.get("/api/files", dependencies=[Depends(auth)])
async def list_files(q: str | None = None):
    return {"files": await bg(STORE.list_files, q, 1000)}


@api.post("/api/files", dependencies=[Depends(auth)])
async def upload_file(file: UploadFile = File(...), notes: str = Form("")):
    data = await file.read()
    if not data:
        raise HTTPException(400, "File vuoto")
    if len(data) > MAX_INLINE_BYTES * 4:
        raise HTTPException(413, "File troppo grande")
    return await bg(STORE.import_bytes, data, file.filename or "file", notes, "web-upload")


@api.get("/api/files/{file_id}", dependencies=[Depends(auth)])
async def get_file_meta(file_id: str):
    return await bg(STORE.get_file, file_id)


@api.get("/api/files/{file_id}/content", dependencies=[Depends(auth)])
async def get_file_content(file_id: str, download: bool = False):
    rec, data = await bg(STORE.read_bytes, file_id)
    disp = "attachment" if download else "inline"
    name = rec.get("name", "file").replace('"', "")
    return Response(data, media_type=rec.get("mime") or "application/octet-stream",
                    headers={"Content-Disposition": f'{disp}; filename="{name}"'})


@api.delete("/api/files/{file_id}", dependencies=[Depends(auth)])
async def delete_file(file_id: str):
    return await bg(STORE.delete_file, file_id)


@api.get("/api/requests", dependencies=[Depends(auth)])
async def list_requests(status: str | None = None):
    return {"requests": await bg(STORE.list_requests, status)}


@api.post("/api/requests", dependencies=[Depends(auth)])
async def create_request(request: Request):
    body = await request.json()
    return await bg(STORE.create_request, body.get("title", ""), body.get("description", ""), body.get("suggested_name", ""))


@api.post("/api/requests/{request_id}/cancel", dependencies=[Depends(auth)])
async def cancel_request(request_id: str):
    return await bg(STORE.resolve_request, request_id, "cancelled", None)


@api.post("/api/requests/{request_id}/fulfill", dependencies=[Depends(auth)])
async def fulfill_request(request_id: str, file: UploadFile = File(...), notes: str = Form("")):
    data = await file.read()
    if not data:
        raise HTTPException(400, "File vuoto")
    return await bg(STORE.fulfill_request, request_id, data, file.filename or "file", notes)


# ---- ASGI gateway (MCP + web) ----
async def _plain(send, status: int, text: str, extra: list | None = None):
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json")] + (extra or [])})
    await send({"type": "http.response.body", "body": json.dumps({"error": text}).encode()})


async def handle_mcp(scope, receive, send):
    if not _token():
        return await _plain(send, 503, "MCP_TOKEN non configurato")
    path = scope["path"].rstrip("/")
    headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
    # allow /mcp/<token> as convenience (like reference repo)
    m = None
    if path.startswith("/mcp/"):
        candidate = path[len("/mcp/"):].strip("/")
        if candidate and _ok(candidate):
            m = candidate
    if not (_ok(_bearer(headers)) or m):
        return await _plain(send, 401, "Unauthorized", [(b"www-authenticate", b'Bearer realm="filesmcp"')])
    await asyncio.to_thread(ensure_init)
    inner = mcp_asgi_app()
    sc = dict(scope, path="/mcp", raw_path=b"/mcp", root_path="")
    async with inner.router.lifespan_context(inner):
        await inner(sc, receive, send)


class Gateway:
    def __init__(self, web):
        self.web = web

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and (scope["path"] == "/mcp" or scope["path"].startswith("/mcp/")):
            return await handle_mcp(scope, receive, send)
        await self.web(scope, receive, send)


app = Gateway(api)


def main():
    import uvicorn
    ensure_init()
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("files_mcp.server:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()

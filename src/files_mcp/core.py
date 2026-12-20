import base64
import binascii
import hashlib
import json
import mimetypes
import os
import re
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

APP = "FilesMCP"
VERSION = "0.1.0"
DEFAULT_CHARS = 60_000
MAX_INLINE_BYTES = 5 * 1024 * 1024  # max for base64 import/read-b64

TEXT_MIME_PREFIXES = ("text/",)
TEXT_MIME_EXACT = {
    "application/json", "application/xml", "application/javascript",
    "application/x-yaml", "application/yaml", "application/toml",
    "application/sql", "application/graphql", "application/x-sh",
    "application/x-httpd-php", "application/xhtml+xml", "image/svg+xml",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def safe_name(name: str, maxlen: int = 120) -> str:
    name = os.path.basename(name or "").strip().replace("\x00", "")
    name = re.sub(r"[^A-Za-z0-9._ -]+", "_", name).strip("._ ") or "file"
    if len(name) > maxlen:
        stem, dot, ext = name.rpartition(".")
        if dot and stem:
            keep = maxlen - len(ext) - 10
            name = stem[: max(8, keep)] + "_" + hashlib.sha1(name.encode()).hexdigest()[:8] + "." + ext
        else:
            name = name[: maxlen - 9] + "_" + hashlib.sha1(name.encode()).hexdigest()[:8]
    return name


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def guess_mime(name: str) -> str:
    mime, _ = mimetypes.guess_type(name)
    return mime or "application/octet-stream"


def is_probably_text(mime: str, data: bytes) -> bool:
    if mime.startswith(TEXT_MIME_PREFIXES) or mime in TEXT_MIME_EXACT:
        return True
    if not data:
        return True
    sample = data[:4096]
    if b"\x00" in sample:
        return False
    # heuristic: mostly printable/whitespace
    bad = sum(1 for b in sample if b < 9 or (13 < b < 32) or b == 127)
    return bad / len(sample) < 0.10


def decode_text(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace")


def page(meta: dict, text: str, key: str, offset: int = 0, max_chars: int = DEFAULT_CHARS) -> dict:
    offset = max(0, int(offset))
    max_chars = max(1000, min(int(max_chars), 400_000))
    chunk = text[offset: offset + max_chars]
    nxt = offset + len(chunk)
    return {**meta, "key": key, "total_chars": len(text), "offset": offset,
            "next_offset": nxt if nxt < len(text) else None, "content": chunk}


class Store:
    """Local directory storage. Layout:
    <root>/files/<id>__<safe_name>   - file content
    <root>/meta/index.json            - file index
    <root>/meta/requests.json         - pending file requests from agent
    """

    def __init__(self, root: str | Path, storage=None, kv=None):
        self.root = Path(root).expanduser().resolve()
        self.storage = storage
        self.kv = kv
        self.files_dir = self.root / "files"
        self.meta_dir = self.root / "meta"
        if not self.storage:
            self.files_dir.mkdir(parents=True, exist_ok=True)
            self.meta_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.meta_dir / "index.json"
        self.requests_path = self.meta_dir / "requests.json"
        if not self.kv:
            self._ensure_json(self.index_path, {"version": 1, "files": []})
            self._ensure_json(self.requests_path, {"version": 1, "requests": []})

    @staticmethod
    def _ensure_json(path: Path, default: Any) -> None:
        if not path.exists():
            path.write_text(json.dumps(default, ensure_ascii=False, indent=2), encoding="utf-8")

    def _read_json(self, path: Path, default: Any) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    def _write_json(self, path: Path, obj: Any) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    # ---- index ----
    def load_index(self) -> dict:
        if self.kv:
            return self.kv.get("index", {"version": 1, "files": []})
        return self._read_json(self.index_path, {"version": 1, "files": []})

    def save_index(self, idx: dict) -> None:
        if self.kv:
            return self.kv.set("index", idx)
        self._write_json(self.index_path, idx)

    def list_files(self, q: str | None = None, limit: int = 200) -> list[dict]:
        items = list(self.load_index().get("files", []))
        if q:
            qq = q.lower()
            items = [f for f in items if qq in f.get("name", "").lower() or qq in f.get("id", "").lower()
                     or qq in (f.get("notes") or "").lower() or qq in (f.get("mime") or "").lower()]
        items.sort(key=lambda x: x.get("uploaded_at", ""), reverse=True)
        return items[: max(1, min(int(limit), 5000))]

    def get_file(self, file_id: str) -> dict:
        for f in self.load_index().get("files", []):
            if f.get("id") == file_id:
                return f
        raise KeyError(f"File non trovato: {file_id}")

    def _resolve_path(self, rec: dict) -> Path:
        p = self.root / rec["path"]
        rp = p.resolve()
        if self.root not in rp.parents and rp != self.root:
            raise ValueError("Percorso non valido")
        return rp

    def read_bytes(self, file_id: str) -> tuple[dict, bytes]:
        rec = self.get_file(file_id)
        if self.storage:
            data = self.storage.get(rec["path"])
            if data is None:
                raise FileNotFoundError(f"Contenuto mancante nello storage per: {file_id}")
            return rec, data
        p = self._resolve_path(rec)
        if not p.is_file():
            raise FileNotFoundError(f"Contenuto mancante sul disco per: {file_id}")
        return rec, p.read_bytes()

    def import_bytes(self, data: bytes, filename: str, notes: str = "", source: str = "upload") -> dict:
        if not isinstance(data, (bytes, bytearray)):
            raise ValueError("Dati file non validi")
        data = bytes(data)
        if len(data) > MAX_INLINE_BYTES * 4:
            raise ValueError(f"File troppo grande ({len(data)} bytes)")
        name = safe_name(filename or "file")
        fid = uuid.uuid4().hex[:12]
        stored = f"{fid}__{name}"
        rel = f"files/{stored}"
        if self.storage:
            self.storage.put(rel, data, guess_mime(name))
        else:
            (self.files_dir / stored).write_bytes(data)
        mime = guess_mime(name)
        rec = {
            "id": fid,
            "name": name,
            "path": rel,
            "size": len(data),
            "sha256": sha256_bytes(data),
            "mime": mime,
            "is_text": is_probably_text(mime, data),
            "uploaded_at": now_iso(),
            "source": source,
            "notes": (notes or "").strip()[:500],
        }
        idx = self.load_index()
        idx.setdefault("files", []).append(rec)
        self.save_index(idx)
        return rec

    def delete_file(self, file_id: str) -> dict:
        idx = self.load_index()
        files = idx.get("files", [])
        rec = None
        rest = []
        for f in files:
            if f.get("id") == file_id and rec is None:
                rec = f
            else:
                rest.append(f)
        if rec is None:
            raise KeyError(f"File non trovato: {file_id}")
        idx["files"] = rest
        self.save_index(idx)
        if self.storage:
            self.storage.delete(rec["path"])
        else:
            p = self._resolve_path(rec)
            if p.exists():
                p.unlink()
        return {"deleted": True, "id": file_id, "name": rec.get("name")}

    # ---- file requests (agent -> user) ----
    def load_requests(self) -> dict:
        if self.kv:
            return self.kv.get("requests", {"version": 1, "requests": []})
        return self._read_json(self.requests_path, {"version": 1, "requests": []})

    def save_requests(self, obj: dict) -> None:
        if self.kv:
            return self.kv.set("requests", obj)
        self._write_json(self.requests_path, obj)

    def create_request(self, title: str, description: str = "", suggested_name: str = "") -> dict:
        req = {
            "id": uuid.uuid4().hex[:10],
            "title": (title or "").strip()[:140] or "File richiesto",
            "description": (description or "").strip()[:1000],
            "suggested_name": safe_name(suggested_name) if suggested_name else "",
            "status": "pending",  # pending | fulfilled | cancelled
            "created_at": now_iso(),
            "fulfilled_file_id": None,
        }
        data = self.load_requests()
        data.setdefault("requests", []).append(req)
        self.save_requests(data)
        return req

    def list_requests(self, status: str | None = None) -> list[dict]:
        items = list(self.load_requests().get("requests", []))
        if status:
            items = [r for r in items if r.get("status") == status]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items

    def resolve_request(self, request_id: str, status: str, file_id: str | None = None) -> dict:
        data = self.load_requests()
        found = None
        for r in data.get("requests", []):
            if r.get("id") == request_id:
                r["status"] = status
                r["updated_at"] = now_iso()
                if file_id:
                    r["fulfilled_file_id"] = file_id
                found = r
                break
        if not found:
            raise KeyError(f"Richiesta non trovata: {request_id}")
        self.save_requests(data)
        return found

    def fulfill_request(self, request_id: str, data: bytes, filename: str, notes: str = "") -> dict:
        req = None
        for r in self.load_requests().get("requests", []):
            if r.get("id") == request_id:
                req = r
                break
        if req is None:
            raise KeyError(f"Richiesta non trovata: {request_id}")
        if req.get("status") == "cancelled":
            raise ValueError("La richiesta è stata annullata")
        rec = self.import_bytes(data, filename, notes=notes or f"Per richiesta: {req.get('title','')}", source=f"request:{request_id}")
        updated = self.resolve_request(request_id, "fulfilled", rec["id"])
        return {"request": updated, "file": rec}

    def info(self) -> dict:
        idx = self.load_index()
        files = idx.get("files", [])
        total = sum(int(f.get("size") or 0) for f in files)
        pending = len([r for r in self.load_requests().get("requests", []) if r.get("status") == "pending"])
        return {
            "app": APP,
            "version": VERSION,
            "root": str(self.root),
            "backend": "backblaze-b2 + neon-postgres" if (self.storage and self.kv) else "directory locale",
            "files_count": len(files),
            "total_bytes": total,
            "pending_requests": pending,
        }

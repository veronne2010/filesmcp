import re
import threading
from typing import Any

try:
    import pymupdf as fitz
except ImportError:
    try:
        import fitz
    except ImportError:
        fitz = None

MIN_TEXT_CHARS = 24
MAX_PAGES = 200
MAX_TEXT_CHARS = 2_000_000

_OCR_ENGINE = None
_OCR_LOCK = threading.Lock()


def is_pdf(mime: str | None, data: bytes, name: str | None = None) -> bool:
    """Return True for PDF files, by MIME type, filename or %PDF- signature."""
    if (mime or "").strip().lower() == "application/pdf":
        return True
    if (name or "").lower().endswith(".pdf"):
        return True
    return b"%PDF-" in bytes(data[:1024])


def parse_pages(spec: str | None, total: int) -> tuple[list[int], str | None]:
    """Parse a 1-based page spec like '2', '1-3', '1,4,7-9'. Returns page numbers."""
    if total <= 0:
        return [], "PDF senza pagine"
    if spec is None or str(spec).strip().lower() in ("", "all", "*", "tutte"):
        selected = list(range(1, total + 1))
    else:
        selected: list[int] = []
        for token in re.split(r"[,\s]+", str(spec).strip()):
            if not token:
                continue
            try:
                if "-" in token:
                    a, b = token.split("-", 1)
                    start, end = int(a), int(b)
                    if start > end:
                        start, end = end, start
                    selected.extend(range(start, end + 1))
                else:
                    selected.append(int(token))
            except ValueError:
                raise ValueError(f"Specifica pagine non valida: {token!r}. Usa es. '2', '1-3', '1,4'") from None
        selected = sorted({p for p in selected if 1 <= p <= total})
        if not selected:
            raise ValueError(f"Nessuna pagina valida (il PDF ha {total} pagine)")
    warning = None
    if len(selected) > MAX_PAGES:
        selected = selected[:MAX_PAGES]
        warning = f"Processate solo le prime {MAX_PAGES} pagine richieste su {total}"
    return selected, warning


def _page_text(page: Any) -> str:
    parts = []
    for block in page.get_text("blocks", sort=True):
        if len(block) >= 5:
            text = (block[4] or "").strip()
            if text:
                parts.append(text)
    return "\n\n".join(parts).strip()


def _ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        with _OCR_LOCK:
            if _OCR_ENGINE is None:
                from rapidocr_onnxruntime import RapidOCR
                _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _ocr_page(page: Any) -> tuple[str, str | None]:
    try:
        import numpy as np
    except ImportError:
        return "", "OCR non disponibile: installa rapidocr-onnxruntime e numpy"
    try:
        engine = _ocr_engine()
    except ImportError:
        return "", "OCR non disponibile: installa rapidocr-onnxruntime"
    except Exception as e:
        return "", f"OCR non inizializzabile ({type(e).__name__}: {e})"
    try:
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        if img.shape[2] == 3:
            img = img[:, :, ::-1]
        result, _ = engine(img)
        lines = []
        for item in result or []:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                text = str(item[1] or "").strip()
            else:
                text = str(item).strip()
            if text:
                lines.append(text)
        return "\n".join(lines), None
    except Exception as e:
        return "", f"OCR fallito ({type(e).__name__}: {e})"


def extract_pdf_text(data: bytes, pages: str | None = None, ocr: bool = True) -> dict:
    """Extract text from a PDF. Handles FlateDecode, multipage files and optional local OCR."""
    if fitz is None:
        raise RuntimeError("PyMuPDF non installato (pip install PyMuPDF)")
    if not is_pdf(None, data):
        raise ValueError("Il file non sembra un PDF valido (firma %PDF- assente)")
    try:
        doc = fitz.open(stream=bytes(data), filetype="pdf")
    except Exception as e:
        raise ValueError(f"PDF non valido o corrotto: {e}") from None
    try:
        if doc.needs_pass:
            doc.authenticate("")
        if doc.needs_pass:
            raise ValueError("PDF protetto da password: impossibile leggere il testo")
        total = doc.page_count
        selected, warning = parse_pages(pages, total)
        warnings = [warning] if warning else []
        ocr_pages = []
        chunks = []
        truncated = False
        used_chars = 0
        for number in selected:
            page = doc.load_page(number - 1)
            text = _page_text(page)
            if ocr and len(text.strip()) < MIN_TEXT_CHARS:
                ocr_text, ocr_warning = _ocr_page(page)
                if ocr_warning:
                    warnings.append(f"pagina {number}: {ocr_warning}")
                if ocr_text.strip():
                    text = ocr_text.strip()
                    ocr_pages.append(number)
            if not text.strip():
                warnings.append(f"pagina {number}: nessun testo estratto (possibile scansione)")
            header = f"===== Pagina {number} =====" if len(selected) > 1 or pages else ""
            block = (header + "\n" + text.strip()).strip()
            if used_chars + len(block) > MAX_TEXT_CHARS:
                chunks.append(block[: max(0, MAX_TEXT_CHARS - used_chars)])
                truncated = True
                break
            chunks.append(block)
            used_chars += len(block) + 2
        if truncated:
            warnings.append(f"Testo troncato a {MAX_TEXT_CHARS} caratteri")
        text = "\n\n".join(chunks).strip()
        if text:
            status = "ok"
        elif ocr:
            status = "needs_ocr"
        else:
            status = "no_text"
        return {
            "text": text,
            "status": status,
            "pages_total": total,
            "pages_processed": selected[: len(chunks)],
            "ocr_used": bool(ocr_pages),
            "ocr_pages": ocr_pages,
            "method": "pymupdf+rapidocr" if ocr_pages else "pymupdf",
            "warnings": warnings,
        }
    finally:
        doc.close()

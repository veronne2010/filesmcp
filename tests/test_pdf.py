import asyncio

import pytest

try:
    import pymupdf as fitz
except ImportError:
    import fitz

from files_mcp import pdf as pdfmod
from files_mcp import server
from files_mcp.core import Store


def make_native_pdf(tmp_path):
    doc = fitz.open()
    first = doc.new_page()
    first.insert_text((72, 72), "Paragrafo uno")
    first.insert_text((72, 96), "Prima riga di prova")
    second = doc.new_page()
    second.insert_text((72, 72), "Paragrafo due")
    second.insert_text((72, 96), "Seconda pagina di prova")
    path = tmp_path / "native.pdf"
    doc.save(str(path), deflate=True, garbage=4)
    doc.close()
    return path.read_bytes()


def make_long_pdf(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    for i in range(80):
        page.insert_text((72, 72 + i * 8), f"Riga {i:03d} ABCDEFGHILMNOPQRSTUVZ", fontsize=7)
    path = tmp_path / "long.pdf"
    doc.save(str(path), deflate=True)
    doc.close()
    return path.read_bytes()


def make_scanned_pdf(tmp_path):
    src = fitz.open()
    page = src.new_page()
    page.insert_text((72, 72), "TESTO SCANSIONATO")
    pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
    src.close()
    out = fitz.open()
    image_page = out.new_page(width=pix.width, height=pix.height)
    image_page.insert_image(image_page.rect, pixmap=pix, keep_proportion=False)
    path = tmp_path / "scan.pdf"
    out.save(str(path), deflate=True)
    out.close()
    return path.read_bytes()


def make_store(tmp_path):
    store = Store(tmp_path / "data")
    server.STORE = store
    return store


def test_native_pdf_extraction_and_flatedecode(tmp_path):
    data = make_native_pdf(tmp_path)
    assert b"/FlateDecode" in data
    result = pdfmod.extract_pdf_text(data)
    assert result["pages_total"] == 2
    assert result["pages_processed"] == [1, 2]
    assert "Paragrafo uno" in result["text"]
    assert "Paragrafo due" in result["text"]
    assert "Pagina 1" in result["text"]
    assert "Pagina 2" in result["text"]
    assert result["ocr_used"] is False
    assert result["method"] == "pymupdf"


def test_page_selection(tmp_path):
    data = make_native_pdf(tmp_path)
    result = pdfmod.extract_pdf_text(data, pages="2")
    assert result["pages_processed"] == [2]
    assert "Paragrafo due" in result["text"]
    assert "Paragrafo uno" not in result["text"]


def test_invalid_page_spec(tmp_path):
    data = make_native_pdf(tmp_path)
    with pytest.raises(ValueError, match="Specifica pagine non valida"):
        pdfmod.extract_pdf_text(data, pages="x-y")


def test_scanned_pdf_uses_ocr_fallback(monkeypatch, tmp_path):
    data = make_scanned_pdf(tmp_path)
    doc = fitz.open(stream=data, filetype="pdf")
    assert pdfmod._page_text(doc[0]).strip() == ""
    doc.close()
    monkeypatch.setattr(pdfmod, "_ocr_page", lambda page: ("TESTO OCR", None))
    result = pdfmod.extract_pdf_text(data)
    assert result["ocr_used"] is True
    assert result["ocr_pages"] == [1]
    assert result["method"] == "pymupdf+rapidocr"
    assert "TESTO OCR" in result["text"]


def test_scanned_pdf_without_ocr_reports_warning(tmp_path):
    data = make_scanned_pdf(tmp_path)
    result = pdfmod.extract_pdf_text(data, ocr=False)
    assert result["ocr_used"] is False
    assert result["text"].strip() == ""
    assert any("nessun testo" in w for w in result["warnings"])


def test_ocr_unavailable_reports_warning(monkeypatch, tmp_path):
    data = make_scanned_pdf(tmp_path)
    monkeypatch.setattr(pdfmod, "_ocr_page", lambda page: ("", "OCR non disponibile: installa rapidocr-onnxruntime"))
    result = pdfmod.extract_pdf_text(data)
    assert result["ocr_used"] is False
    assert any("OCR non disponibile" in w for w in result["warnings"])


def test_invalid_pdf(tmp_path):
    with pytest.raises(ValueError, match="non sembra un PDF"):
        pdfmod.extract_pdf_text(b"questo non e un pdf")
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"%PDF-1.4\nrottura")
    with pytest.raises(ValueError, match="PDF non valido"):
        pdfmod.extract_pdf_text(path.read_bytes())


def test_encrypted_pdf(tmp_path):
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Segreto")
    path = tmp_path / "locked.pdf"
    doc.save(str(path), encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user")
    doc.close()
    with pytest.raises(ValueError, match="password"):
        pdfmod.extract_pdf_text(path.read_bytes())


def test_file_read_text_pdf_integration(tmp_path):
    store = make_store(tmp_path)
    rec = store.import_bytes(make_native_pdf(tmp_path), "native.pdf")
    out = server.t_file_read_text(rec["id"], max_chars=1000)
    assert out["format"] == "pdf"
    assert out["file"]["id"] == rec["id"]
    assert "Paragrafo uno" in out["content"]
    assert out["next_offset"] is None


def test_file_read_text_pagination(tmp_path):
    store = make_store(tmp_path)
    rec = store.import_bytes(make_long_pdf(tmp_path), "long.pdf")
    first = server.t_file_read_text(rec["id"], max_chars=1000)
    assert first["next_offset"] is not None
    assert first["total_chars"] > 1000
    second = server.t_file_read_text(rec["id"], offset=first["next_offset"], max_chars=1000)
    assert second["offset"] == first["next_offset"]
    assert second["content"] != first["content"]


def test_tools_expose_structured_content(tmp_path):
    store = make_store(tmp_path)
    rec = store.import_bytes(make_native_pdf(tmp_path), "native.pdf")
    srv, v2 = server.build_mcp()
    if not v2:
        pytest.skip("mcp 1.x non espone structuredContent")
    result = asyncio.run(srv.call_tool("file_read_text", {"file_id": rec["id"]}))
    assert result.structured_content["status"] == "ok"
    assert "Paragrafo uno" in result.structured_content["content"]


def test_file_extract_text_tool(tmp_path):
    store = make_store(tmp_path)
    rec = store.import_bytes(make_native_pdf(tmp_path), "native.pdf")
    out = server.t_file_extract_text(rec["id"], pages="2", ocr=False)
    assert out["pages"] == "2"
    assert out["pages_processed"] == [2]
    assert out["ocr"] is False
    assert "Paragrafo due" in out["content"]
    assert "Paragrafo uno" not in out["content"]


def test_non_pdf_text_unchanged(tmp_path):
    store = make_store(tmp_path)
    rec = store.import_bytes(b"ciao mondo", "note.txt")
    out = server.t_file_read_text(rec["id"])
    assert out["encoding"] == "utf-8"
    assert out["content"] == "ciao mondo"
    assert out["total_chars"] == 10


def test_is_pdf_with_leading_bytes_or_filename():
    assert pdfmod.is_pdf("application/octet-stream", b"\xef\xbb\xbf%PDF-1.7\n")
    assert pdfmod.is_pdf(None, b"qualunque", "Termini.pdf")
    assert not pdfmod.is_pdf(None, b"qualunque", "Termini.txt")


def test_extract_status_ok_and_needs_ocr(monkeypatch, tmp_path):
    assert pdfmod.extract_pdf_text(make_native_pdf(tmp_path), ocr=False)["status"] == "ok"
    monkeypatch.setattr(pdfmod, "_ocr_page", lambda page: ("", "OCR non disponibile"))
    result = pdfmod.extract_pdf_text(make_scanned_pdf(tmp_path))
    assert result["status"] == "needs_ocr"
    assert result["text"] == ""


def test_file_read_text_no_text_returns_explicit_content(monkeypatch, tmp_path):
    store = make_store(tmp_path)
    rec = store.import_bytes(make_scanned_pdf(tmp_path), "scansione.pdf")
    monkeypatch.setattr(pdfmod, "_ocr_page", lambda page: ("", "OCR non disponibile"))
    out = server.t_file_read_text(rec["id"])
    assert out["status"] == "needs_ocr"
    assert "PDF senza testo estraibile" in out["content"]
    assert "OCR non disponibile" in out["content"]

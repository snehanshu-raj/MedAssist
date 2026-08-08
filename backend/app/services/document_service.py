"""File storage and preparing documents for the vision model."""
from __future__ import annotations

import logging
import re
import uuid
from pathlib import Path

from ..config import UPLOAD_DIR

log = logging.getLogger(__name__)

# Kept to what the vision model actually accepts. GIF is deliberately
# excluded: it uploads fine but Gemini rejects it, so the failure would
# surface late and confusingly instead of at the upload boundary.
ALLOWED_MIME = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "application/pdf": ".pdf",
}
MAX_BYTES = 20 * 1024 * 1024  # 20 MB
MAX_PDF_PAGES = 8             # cap what we send to the model per document


def safe_name(filename: str) -> str:
    stem = Path(filename).stem[:60]
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_") or "prescription"
    return stem


def store_upload(data: bytes, filename: str, mime: str) -> str:
    """Write the upload to disk and return its stored filename."""
    ext = ALLOWED_MIME.get(mime) or Path(filename).suffix or ".bin"
    stored = f"{uuid.uuid4().hex[:12]}_{safe_name(filename)}{ext}"
    (UPLOAD_DIR / stored).write_bytes(data)
    return stored


def load_upload(stored_name: str) -> bytes | None:
    path = UPLOAD_DIR / stored_name
    return path.read_bytes() if path.exists() else None


def to_model_attachments(data: bytes, mime: str) -> tuple[list[tuple[bytes, str]], str]:
    """Convert an upload into image parts the vision model can read.

    PDFs are rasterised page by page (Gemini reads scanned prescriptions far
    more reliably from page images than from a PDF's embedded text layer,
    which is usually absent on a photographed or scanned script).

    Returns ``(attachments, note)`` where note describes what was attached.
    """
    if mime != "application/pdf":
        return [(data, mime)], "1 image"

    try:
        import pymupdf  # PyMuPDF ships as both `fitz` and `pymupdf`
    except ImportError:  # pragma: no cover
        import fitz as pymupdf  # type: ignore[no-redef]

    attachments: list[tuple[bytes, str]] = []
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            total = doc.page_count
            for index in range(min(total, MAX_PDF_PAGES)):
                # 200 dpi keeps small print legible without bloating the request.
                pix = doc[index].get_pixmap(dpi=200)
                attachments.append((pix.tobytes("png"), "image/png"))
    except Exception as exc:  # noqa: BLE001
        log.warning("PDF rasterisation failed: %s", exc)
        return [], f"PDF could not be rendered ({exc})"

    note = f"{len(attachments)} page image(s)"
    if total > MAX_PDF_PAGES:
        note += f" (first {MAX_PDF_PAGES} of {total} pages)"
    return attachments, note


def render_preview(data: bytes, mime: str, max_width: int = 900) -> bytes | None:
    """Render a document to a PNG the browser can always display.

    Images are just downscaled. PDFs get their first page rasterised, because
    browsers refuse to render a PDF inside <img> and are inconsistent about
    <object> — so a server-rendered page is the only reliable preview.
    """
    from io import BytesIO

    from PIL import Image

    try:
        if mime == "application/pdf":
            try:
                import pymupdf
            except ImportError:  # pragma: no cover
                import fitz as pymupdf  # type: ignore[no-redef]
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                if not doc.page_count:
                    return None
                # 110 dpi is plenty for a preview and keeps the render quick.
                raw = doc[0].get_pixmap(dpi=110).tobytes("png")
            image = Image.open(BytesIO(raw))
        else:
            image = Image.open(BytesIO(data))

        image = image.convert("RGB")
        if image.width > max_width:
            height = round(image.height * max_width / image.width)
            image = image.resize((max_width, height), Image.LANCZOS)

        out = BytesIO()
        image.save(out, "PNG", optimize=True)
        return out.getvalue()
    except Exception as exc:  # noqa: BLE001 — a failed preview must not 500 the page
        log.warning("Preview render failed (%s): %s", mime, exc)
        return None


def extract_pdf_text(data: bytes) -> str:
    """Pull any embedded text layer out of a PDF — stored for keyword search."""
    try:
        import pymupdf
    except ImportError:  # pragma: no cover
        try:
            import fitz as pymupdf  # type: ignore[no-redef]
        except ImportError:
            return ""
    try:
        chunks = []
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            for page in doc:
                chunks.append(page.get_text())
        return "\n".join(chunks).strip()
    except Exception as exc:  # noqa: BLE001
        log.info("No extractable PDF text: %s", exc)
        return ""

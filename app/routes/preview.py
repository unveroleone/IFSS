import io
import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user

router = APIRouter(prefix="/files", tags=["preview"])

_PREVIEW_TEXT_BYTES = 4096
_THUMB_SIZE = (320, 320)


def _safe_path(relative: str) -> str:
    upload_root = os.path.realpath(settings.UPLOAD_DIR)
    full = os.path.realpath(os.path.join(upload_root, relative))
    if not full.startswith(upload_root + os.sep) and full != upload_root:
        raise HTTPException(status_code=400, detail="Invalid file path")
    return full


@router.get("/{file_id}/preview")
async def preview_file(
    file_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        """
        SELECT * FROM files
        WHERE id = $1 AND deleted_at IS NULL
          AND (owner_id = $2 OR visibility IN ('public', 'unlisted'))
        """,
        file_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    abs_path = _safe_path(row["file_path"])
    if not os.path.isfile(abs_path):
        raise HTTPException(status_code=404, detail="File data not found on disk")

    mime: str = row["mime_type"] or ""

    # ── Images ────────────────────────────────────────────────────────────
    if mime.startswith("image/"):
        try:
            from PIL import Image
        except ImportError:
            raise HTTPException(status_code=501, detail="Pillow not installed")

        with Image.open(abs_path) as img:
            img.thumbnail(_THUMB_SIZE)
            buf = io.BytesIO()
            fmt = "JPEG" if img.mode in ("RGB", "L") else "PNG"
            if img.mode == "RGBA" and fmt == "JPEG":
                img = img.convert("RGB")
            img.save(buf, format=fmt)
            buf.seek(0)
        media_type = "image/jpeg" if fmt == "JPEG" else "image/png"
        return StreamingResponse(buf, media_type=media_type)

    # ── PDFs ──────────────────────────────────────────────────────────────
    if mime == "application/pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(abs_path)
            text = ""
            for page in reader.pages:
                text += page.extract_text() or ""
                if len(text) >= _PREVIEW_TEXT_BYTES:
                    break
            preview = text[:_PREVIEW_TEXT_BYTES].strip() or "(no extractable text)"
            return Response(content=preview, media_type="text/plain")
        except ImportError:
            raise HTTPException(status_code=501, detail="pypdf not installed")
        except Exception:
            raise HTTPException(status_code=422, detail="Could not read PDF")

    # ── Text / code ───────────────────────────────────────────────────────
    if mime.startswith("text/") or mime in (
        "application/json",
        "application/xml",
        "application/javascript",
        "application/x-yaml",
    ):
        with open(abs_path, "rb") as f:
            raw = f.read(_PREVIEW_TEXT_BYTES)
        try:
            content = raw.decode("utf-8", errors="replace")
        except Exception:
            content = raw.decode("latin-1", errors="replace")
        return Response(content=content, media_type="text/plain")

    raise HTTPException(
        status_code=415,
        detail=f"Preview not supported for type '{mime}'",
    )

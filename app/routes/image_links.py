import os
import secrets
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models.share import ImageLinkCreate, ImageLinkOut

router = APIRouter(tags=["image-links"])

_IMAGE_MIME_PREFIXES = ("image/",)
# SVG and XML-based image types can execute embedded JavaScript when rendered inline.
_IMAGE_MIME_SCRIPTABLE = frozenset({"image/svg+xml", "image/svg", "image/xml"})


def _safe_path(relative: str) -> str:
    upload_root = os.path.realpath(settings.UPLOAD_DIR)
    full = os.path.realpath(os.path.join(upload_root, relative))
    if not full.startswith(upload_root + os.sep) and full != upload_root:
        raise HTTPException(status_code=400, detail="Invalid file path")
    return full


def _assert_image(mime_type: Optional[str]) -> None:
    if (
        not mime_type
        or not any(mime_type.startswith(p) for p in _IMAGE_MIME_PREFIXES)
        or mime_type in _IMAGE_MIME_SCRIPTABLE
    ):
        raise HTTPException(
            status_code=400,
            detail="Direct image links are only supported for image files",
        )


# ── Owner: create a direct image link ────────────────────────────────────────

@router.post(
    "/files/{file_id}/image-links",
    response_model=ImageLinkOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_image_link(
    file_id: int,
    body: ImageLinkCreate,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT id, mime_type FROM files WHERE id = $1 AND owner_id = $2 AND deleted_at IS NULL",
        file_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    _assert_image(row["mime_type"])

    token = secrets.token_urlsafe(32)
    link = await db.fetchrow(
        """
        INSERT INTO image_links (file_id, token, expires_at)
        VALUES ($1, $2, $3)
        RETURNING *
        """,
        file_id,
        token,
        body.expires_at,
    )
    return dict(link)


# ── Owner: list image links for a file ───────────────────────────────────────

@router.get("/files/{file_id}/image-links", response_model=list[ImageLinkOut])
async def list_image_links(
    file_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT id FROM files WHERE id = $1 AND owner_id = $2 AND deleted_at IS NULL",
        file_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    rows = await db.fetch(
        "SELECT * FROM image_links WHERE file_id = $1 AND deleted_at IS NULL ORDER BY created_at DESC",
        file_id,
    )
    return [dict(r) for r in rows]


# ── Owner: revoke an image link ───────────────────────────────────────────────

@router.delete(
    "/files/{file_id}/image-links/{link_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def revoke_image_link(
    file_id: int,
    link_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        """
        SELECT il.id FROM image_links il
        JOIN files f ON f.id = il.file_id
        WHERE il.id = $1 AND il.file_id = $2 AND f.owner_id = $3 AND il.deleted_at IS NULL
        """,
        link_id,
        file_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="Image link not found")

    await db.execute(
        "UPDATE image_links SET deleted_at = $1 WHERE id = $2",
        datetime.now(timezone.utc).replace(tzinfo=None),
        link_id,
    )


# ── Public: view raw image via token ─────────────────────────────────────────

@router.get("/i/{token}", include_in_schema=True)
async def view_image(token: str, db=Depends(get_db)):
    link = await db.fetchrow(
        """
        SELECT il.*, f.mime_type, f.file_path, f.name, f.deleted_at AS file_deleted_at
        FROM image_links il
        JOIN files f ON f.id = il.file_id
        WHERE il.token = $1 AND il.deleted_at IS NULL
        """,
        token,
    )
    if not link:
        raise HTTPException(status_code=404, detail="Image link not found")

    link = dict(link)

    if link["file_deleted_at"] is not None:
        raise HTTPException(status_code=404, detail="File no longer exists")

    if link["expires_at"]:
        expires = link["expires_at"]
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires < datetime.now(timezone.utc):
            raise HTTPException(status_code=410, detail="Image link has expired")

    _assert_image(link["mime_type"])

    abs_path = _safe_path(link["file_path"])
    if not os.path.isfile(abs_path):
        raise HTTPException(status_code=404, detail="File data not found on disk")

    return FileResponse(
        path=abs_path,
        media_type=link["mime_type"],
        headers={"Content-Disposition": "inline"},
    )

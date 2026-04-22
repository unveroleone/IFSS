import hashlib
import json
import mimetypes
import os
from datetime import datetime, timezone
from typing import Optional

import aiofiles
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models.file import FileOut, FileUpdate

router = APIRouter(prefix="/files", tags=["files"])


def _safe_path(relative: str) -> str:
    """Resolve and validate that path stays within UPLOAD_DIR."""
    upload_root = os.path.realpath(settings.UPLOAD_DIR)
    full = os.path.realpath(os.path.join(upload_root, relative))
    if not full.startswith(upload_root + os.sep) and full != upload_root:
        raise HTTPException(status_code=400, detail="Invalid file path")
    return full


@router.post("/upload", response_model=FileOut, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    is_public: bool = Form(False),
    tags: Optional[str] = Form(None),       # JSON array string, e.g. '["tag1","tag2"]'
    metadata: Optional[str] = Form(None),   # JSON object string
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    # Parse optional JSON fields
    parsed_tags: list[str] | None = None
    if tags:
        try:
            parsed_tags = json.loads(tags)
            if not isinstance(parsed_tags, list):
                raise ValueError
        except (json.JSONDecodeError, ValueError):
            raise HTTPException(status_code=400, detail="tags must be a JSON array string")

    parsed_metadata: dict | None = None
    if metadata:
        try:
            parsed_metadata = json.loads(metadata)
            if not isinstance(parsed_metadata, dict):
                raise ValueError
        except (json.JSONDecodeError, ValueError):
            raise HTTPException(status_code=400, detail="metadata must be a JSON object string")

    content = await file.read()
    checksum = hashlib.sha256(content).hexdigest()

    original_name = file.filename or "unknown"
    _, dot_ext = os.path.splitext(original_name)
    ext = dot_ext.lstrip(".") or None
    mime_type = file.content_type or (mimetypes.guess_type(original_name)[0])
    size = len(content)

    # Store files as: uploads/<owner_id>/<checksum>[.ext]
    filename = f"{checksum}.{ext}" if ext else checksum
    relative_path = os.path.join(str(current_user["id"]), filename)
    abs_path = _safe_path(relative_path)

    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    async with aiofiles.open(abs_path, "wb") as f:
        await f.write(content)

    row = await db.fetchrow(
        """
        INSERT INTO files (name, extension, owner_id, size, mime_type, file_path, checksum, is_public, tags, metadata)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
        RETURNING *
        """,
        original_name,
        ext,
        current_user["id"],
        size,
        mime_type,
        relative_path,
        checksum,
        is_public,
        parsed_tags,
        json.dumps(parsed_metadata) if parsed_metadata else None,
    )
    return _row_to_dict(row)


@router.get("/", response_model=list[FileOut])
async def list_files(
    skip: int = 0,
    limit: int = 50,
    extension: Optional[str] = None,
    is_public: Optional[bool] = None,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    query = "SELECT * FROM files WHERE owner_id = $1 AND deleted_at IS NULL"
    params: list = [current_user["id"]]

    if extension is not None:
        params.append(extension)
        query += f" AND extension = ${len(params)}"
    if is_public is not None:
        params.append(is_public)
        query += f" AND is_public = ${len(params)}"

    params.extend([limit, skip])
    query += f" ORDER BY created_at DESC LIMIT ${len(params) - 1} OFFSET ${len(params)}"

    rows = await db.fetch(query, *params)
    return [_row_to_dict(r) for r in rows]


@router.get("/{file_id}", response_model=FileOut)
async def get_file(
    file_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        """
        SELECT * FROM files
        WHERE id = $1 AND deleted_at IS NULL
          AND (owner_id = $2 OR is_public = TRUE)
        """,
        file_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="File not found")
    return _row_to_dict(row)


@router.get("/{file_id}/download")
async def download_file(
    file_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        """
        SELECT * FROM files
        WHERE id = $1 AND deleted_at IS NULL
          AND (owner_id = $2 OR is_public = TRUE)
        """,
        file_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    abs_path = _safe_path(row["file_path"])
    if not os.path.isfile(abs_path):
        raise HTTPException(status_code=404, detail="File data not found on disk")

    return FileResponse(
        path=abs_path,
        filename=row["name"],
        media_type=row["mime_type"] or "application/octet-stream",
    )


@router.patch("/{file_id}", response_model=FileOut)
async def update_file(
    file_id: int,
    update: FileUpdate,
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

    updates = {k: v for k, v in update.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    set_clauses = []
    params: list = []
    for key, value in updates.items():
        params.append(value)
        set_clauses.append(f"{key} = ${len(params)}")

    params.append(file_id)
    query = f"UPDATE files SET {', '.join(set_clauses)} WHERE id = ${len(params)} RETURNING *"

    updated = await db.fetchrow(query, *params)
    return _row_to_dict(updated)


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(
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

    await db.execute(
        "UPDATE files SET deleted_at = $1 WHERE id = $2",
        datetime.now(timezone.utc),
        file_id,
    )


def _row_to_dict(row) -> dict:
    d = dict(row)
    # asyncpg returns JSONB as str in some driver versions — normalise to dict
    if isinstance(d.get("metadata"), str):
        try:
            d["metadata"] = json.loads(d["metadata"])
        except (json.JSONDecodeError, TypeError):
            d["metadata"] = None
    return d

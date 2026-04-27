import hashlib
import json
import mimetypes
import os
import shutil
from datetime import datetime, timezone
from typing import Optional

import aiofiles
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models.file import (
    ActivityOut, BatchRequest, BatchOperation, BatchResult,
    FileOut, FileUpdate, FileRename, FileVersionOut, FolderCreate, FolderOut,
    MetadataUpdate, MoveFile, TagUpdate, VisibilityUpdate, FolderMoveIn,
)
from app.models.share import Visibility
from app.utils.webhooks import fire_webhooks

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
    background: BackgroundTasks,
    file: UploadFile = File(...),
    is_public: bool = Form(False),
    visibility: Visibility = Form(Visibility.private),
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
        INSERT INTO files (name, extension, owner_id, size, mime_type, file_path, checksum, is_public, visibility, tags, metadata)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
        RETURNING *
        """,
        original_name,
        ext,
        current_user["id"],
        size,
        mime_type,
        relative_path,
        checksum,
        visibility == Visibility.public,
        visibility.value,
        parsed_tags,
        json.dumps(parsed_metadata) if parsed_metadata else None,
    )
    result = _row_to_dict(row)
    background.add_task(
        fire_webhooks, db, current_user["id"], "file.uploaded",
        {"file_id": result["id"], "name": result["name"], "size": result["size"]},
    )
    return result


@router.get("/search", response_model=list[FileOut])
async def search_files(
    q: Optional[str] = None,
    tags: Optional[str] = None,        # comma-separated
    extension: Optional[str] = None,
    visibility: Optional[Visibility] = None,
    min_size: Optional[int] = None,
    max_size: Optional[int] = None,
    from_date: Optional[datetime] = None,
    to_date: Optional[datetime] = None,
    skip: int = 0,
    limit: int = 50,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    query = "SELECT * FROM files WHERE owner_id = $1 AND deleted_at IS NULL"
    params: list = [current_user["id"]]

    if q:
        params.append(f"%{q}%")
        query += f" AND name ILIKE ${len(params)}"
    if extension:
        params.append(extension)
        query += f" AND extension = ${len(params)}"
    if visibility:
        params.append(visibility.value)
        query += f" AND visibility = ${len(params)}"
    if min_size is not None:
        params.append(min_size)
        query += f" AND size >= ${len(params)}"
    if max_size is not None:
        params.append(max_size)
        query += f" AND size <= ${len(params)}"
    if from_date:
        params.append(from_date)
        query += f" AND created_at >= ${len(params)}"
    if to_date:
        params.append(to_date)
        query += f" AND created_at <= ${len(params)}"
    if tags:
        tag_list = [t.strip() for t in tags.split(",") if t.strip()]
        if tag_list:
            params.append(tag_list)
            query += f" AND tags && ${len(params)}::TEXT[]"

    params.extend([limit, skip])
    query += f" ORDER BY created_at DESC LIMIT ${len(params) - 1} OFFSET ${len(params)}"

    rows = await db.fetch(query, *params)
    return [_row_to_dict(r) for r in rows]


@router.get("/", response_model=list[FileOut])
async def list_files(
    skip: int = 0,
    limit: int = 50,
    extension: Optional[str] = None,
    visibility: Optional[Visibility] = None,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    query = "SELECT * FROM files WHERE owner_id = $1 AND deleted_at IS NULL"
    params: list = [current_user["id"]]

    if extension is not None:
        params.append(extension)
        query += f" AND extension = ${len(params)}"
    if visibility is not None:
        params.append(visibility.value)
        query += f" AND visibility = ${len(params)}"

    params.extend([limit, skip])
    query += f" ORDER BY created_at DESC LIMIT ${len(params) - 1} OFFSET ${len(params)}"

    rows = await db.fetch(query, *params)
    return [_row_to_dict(r) for r in rows]


# ── Trash / recent / batch / folders  (must be before /{file_id}) ────────────

@router.get("/trash", response_model=list[FileOut])
async def list_trash(
    skip: int = 0, limit: int = 50,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    rows = await db.fetch(
        """SELECT * FROM files WHERE owner_id = $1 AND deleted_at IS NOT NULL
           ORDER BY deleted_at DESC LIMIT $2 OFFSET $3""",
        current_user["id"], limit, skip,
    )
    return [_row_to_dict(r) for r in rows]


@router.get("/recent", response_model=list[FileOut])
async def recent_files(
    limit: int = 20,
    sort_by: str = "created_at",   # created_at | updated_at | size
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    allowed_sorts = {"created_at", "updated_at", "size"}
    col = sort_by if sort_by in allowed_sorts else "created_at"
    rows = await db.fetch(
        f"SELECT * FROM files WHERE owner_id = $1 AND deleted_at IS NULL"
        f" ORDER BY {col} DESC LIMIT $2",
        current_user["id"], limit,
    )
    return [_row_to_dict(r) for r in rows]


@router.post("/batch", response_model=BatchResult)
async def batch_operation(
    body: BatchRequest,
    background: BackgroundTasks,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    succeeded: list[int] = []
    failed: list[int] = []
    now = datetime.now(timezone.utc)

    for fid in body.file_ids:
        try:
            row = await db.fetchrow(
                "SELECT id, name, tags FROM files WHERE id = $1 AND owner_id = $2",
                fid, current_user["id"],
            )
            if not row:
                failed.append(fid)
                continue

            if body.operation == BatchOperation.delete:
                await db.execute(
                    "UPDATE files SET deleted_at = $1 WHERE id = $2", now, fid,
                )
                background.add_task(fire_webhooks, db, current_user["id"], "file.deleted",
                                    {"file_id": fid, "name": row["name"]})

            elif body.operation == BatchOperation.restore:
                await db.execute("UPDATE files SET deleted_at = NULL WHERE id = $1", fid)

            elif body.operation == BatchOperation.visibility:
                vis = (body.data or {}).get("visibility", "private")
                await db.execute(
                    "UPDATE files SET visibility = $1, is_public = $2 WHERE id = $3",
                    vis, vis == "public", fid,
                )

            elif body.operation == BatchOperation.add_tags:
                new_tags = (body.data or {}).get("tags", [])
                existing = list(row["tags"] or [])
                merged = list(dict.fromkeys(existing + new_tags))
                await db.execute("UPDATE files SET tags = $1 WHERE id = $2", merged, fid)

            elif body.operation == BatchOperation.remove_tags:
                remove = set((body.data or {}).get("tags", []))
                existing = list(row["tags"] or [])
                updated_tags = [t for t in existing if t not in remove]
                await db.execute("UPDATE files SET tags = $1 WHERE id = $2", updated_tags, fid)

            succeeded.append(fid)
        except Exception:
            failed.append(fid)

    return {"succeeded": succeeded, "failed": failed}


@router.post("/folders", response_model=FolderOut, status_code=status.HTTP_201_CREATED)
async def create_folder(
    body: FolderCreate,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    if body.parent_id is not None:
        parent = await db.fetchrow(
            "SELECT id FROM folders WHERE id = $1 AND owner_id = $2",
            body.parent_id, current_user["id"],
        )
        if not parent:
            raise HTTPException(status_code=404, detail="Parent folder not found")

    row = await db.fetchrow(
        "INSERT INTO folders (owner_id, name, parent_id) VALUES ($1,$2,$3) RETURNING *",
        current_user["id"], body.name.strip(), body.parent_id,
    )
    return dict(row)

@router.patch("/folders/{folder_id}", response_model=FolderOut)
async def move_folder(
    folder_id: int,
    body: FolderMoveIn,
    user=Depends(get_current_user),
    db=Depends(get_db),
):
    row = await db.fetchrow(
        "UPDATE folders SET parent_id = $1 WHERE id = $2 AND owner_id = $3 RETURNING *",
        body.parent_id, folder_id, user["id"]
    )
    if not row:
        raise HTTPException(404)
    return dict(row)


@router.get("/folders", response_model=list[FolderOut])
async def list_folders(
    parent_id: Optional[int] = None,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    if parent_id is None:
        rows = await db.fetch(
            "SELECT * FROM folders WHERE owner_id = $1 AND parent_id IS NULL ORDER BY name",
            current_user["id"],
        )
    else:
        rows = await db.fetch(
            "SELECT * FROM folders WHERE owner_id = $1 AND parent_id = $2 ORDER BY name",
            current_user["id"], parent_id,
        )
    return [dict(r) for r in rows]


@router.delete("/folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_folder(
    folder_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT id FROM folders WHERE id = $1 AND owner_id = $2",
        folder_id, current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="Folder not found")
    # Files in folder are set to NULL folder_id via ON DELETE SET NULL
    await db.execute("DELETE FROM folders WHERE id = $1", folder_id)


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
          AND (owner_id = $2 OR visibility IN ('public', 'unlisted'))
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
    request: Request,
    background: BackgroundTasks,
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

    await db.execute(
        """
        INSERT INTO file_activity (file_id, event, ip_address, user_agent, actor_id)
        VALUES ($1, 'download', $2, $3, $4)
        """,
        file_id,
        request.client.host if request.client else None,
        request.headers.get("user-agent"),
        current_user["id"],
    )
    background.add_task(
        fire_webhooks, db, current_user["id"], "file.downloaded",
        {"file_id": file_id, "name": row["name"]},
    )

    return FileResponse(
        path=abs_path,
        filename=row["name"],
        media_type=row["mime_type"] or "application/octet-stream",
    )


@router.patch("/{file_id}/metadata", response_model=FileOut)
async def update_metadata(
    file_id: int,
    body: MetadataUpdate,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT * FROM files WHERE id = $1 AND owner_id = $2 AND deleted_at IS NULL",
        file_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    # Merge metadata: start from existing, overlay new values
    existing_meta: dict = {}
    if row["metadata"]:
        try:
            existing_meta = json.loads(row["metadata"]) if isinstance(row["metadata"], str) else dict(row["metadata"])
        except (json.JSONDecodeError, TypeError):
            existing_meta = {}

    if body.metadata:
        existing_meta.update(body.metadata)
    if body.description is not None:
        existing_meta["description"] = body.description

    set_clauses = ["metadata = $1"]
    params: list = [json.dumps(existing_meta)]

    if body.tags is not None:
        params.append(body.tags)
        set_clauses.append(f"tags = ${len(params)}")

    params.append(file_id)
    updated = await db.fetchrow(
        f"UPDATE files SET {', '.join(set_clauses)} WHERE id = ${len(params)} RETURNING *",
        *params,
    )
    return _row_to_dict(updated)


@router.get("/{file_id}/activity", response_model=list[ActivityOut])
async def get_activity(
    file_id: int,
    skip: int = 0,
    limit: int = 50,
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
        """
        SELECT * FROM file_activity
        WHERE file_id = $1
        ORDER BY created_at DESC
        LIMIT $2 OFFSET $3
        """,
        file_id, limit, skip,
    )
    return [dict(r) for r in rows]


@router.post("/{file_id}/copy", response_model=FileOut, status_code=status.HTTP_201_CREATED)
async def copy_file(
    file_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT * FROM files WHERE id = $1 AND owner_id = $2 AND deleted_at IS NULL",
        file_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    src_path = _safe_path(row["file_path"])
    if not os.path.isfile(src_path):
        raise HTTPException(status_code=404, detail="File data not found on disk")

    # New file gets a new checksum-based path with a copy suffix
    _, dot_ext = os.path.splitext(row["name"])
    copy_name = f"{os.path.splitext(row['name'])[0]}_copy{dot_ext}"
    new_relative = os.path.join(str(current_user["id"]), f"{row['checksum']}_copy{dot_ext or ''}")
    dst_path = _safe_path(new_relative)
    os.makedirs(os.path.dirname(dst_path), exist_ok=True)
    shutil.copy2(src_path, dst_path)

    ext = dot_ext.lstrip(".") or None
    existing_meta = row["metadata"]
    new_row = await db.fetchrow(
        """
        INSERT INTO files (name, extension, owner_id, size, mime_type, file_path,
                           checksum, is_public, visibility, tags, metadata)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
        RETURNING *
        """,
        copy_name,
        ext,
        current_user["id"],
        row["size"],
        row["mime_type"],
        new_relative,
        row["checksum"],
        row["is_public"],
        row["visibility"],
        row["tags"],
        json.dumps(dict(existing_meta)) if existing_meta else None,
    )
    return _row_to_dict(new_row)


@router.patch("/{file_id}/visibility", response_model=FileOut)
async def set_visibility(
    file_id: int,
    body: VisibilityUpdate,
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

    updated = await db.fetchrow(
        "UPDATE files SET visibility = $1, is_public = $2 WHERE id = $3 RETURNING *",
        body.visibility.value,
        body.visibility == Visibility.public,
        file_id,
    )
    return _row_to_dict(updated)


@router.patch("/{file_id}/rename", response_model=FileOut)
async def rename_file(
    file_id: int,
    body: FileRename,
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

    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name cannot be empty")

    # Derive new extension from the new name
    _, dot_ext = os.path.splitext(name)
    new_ext = dot_ext.lstrip(".") or None

    updated = await db.fetchrow(
        "UPDATE files SET name = $1, extension = $2 WHERE id = $3 RETURNING *",
        name,
        new_ext,
        file_id,
    )
    return _row_to_dict(updated)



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
    background: BackgroundTasks,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT id, name FROM files WHERE id = $1 AND owner_id = $2 AND deleted_at IS NULL",
        file_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    await db.execute(
        "UPDATE files SET deleted_at = $1 WHERE id = $2",
        datetime.now(timezone.utc).replace(tzinfo=None),
        file_id,
    )
    background.add_task(
        fire_webhooks, db, current_user["id"], "file.deleted",
        {"file_id": file_id, "name": row["name"]},
    )


# ── Soft-delete restore ──────────────────────────────────────────────────────

@router.patch("/{file_id}/restore", response_model=FileOut)
async def restore_file(
    file_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT id FROM files WHERE id = $1 AND owner_id = $2 AND deleted_at IS NOT NULL",
        file_id, current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="File not found in trash")
    updated = await db.fetchrow(
        "UPDATE files SET deleted_at = NULL WHERE id = $1 RETURNING *", file_id,
    )
    return _row_to_dict(updated)


# ── Tag management ────────────────────────────────────────────────────────────

@router.patch("/{file_id}/tags", response_model=FileOut)
async def update_tags(
    file_id: int,
    body: TagUpdate,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT id, tags FROM files WHERE id = $1 AND owner_id = $2 AND deleted_at IS NULL",
        file_id, current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    if body.replace is not None:
        new_tags = body.replace
    else:
        existing = list(row["tags"] or [])
        if body.add:
            existing = list(dict.fromkeys(existing + body.add))
        if body.remove:
            remove_set = set(body.remove)
            existing = [t for t in existing if t not in remove_set]
        new_tags = existing

    updated = await db.fetchrow(
        "UPDATE files SET tags = $1 WHERE id = $2 RETURNING *", new_tags, file_id,
    )
    return _row_to_dict(updated)


# ── Move to folder ────────────────────────────────────────────────────────────

@router.patch("/{file_id}/move", response_model=FileOut)
async def move_file(
    file_id: int,
    body: MoveFile,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT id FROM files WHERE id = $1 AND owner_id = $2 AND deleted_at IS NULL",
        file_id, current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    if body.folder_id is not None:
        folder = await db.fetchrow(
            "SELECT id FROM folders WHERE id = $1 AND owner_id = $2",
            body.folder_id, current_user["id"],
        )
        if not folder:
            raise HTTPException(status_code=404, detail="Folder not found")

    updated = await db.fetchrow(
        "UPDATE files SET folder_id = $1 WHERE id = $2 RETURNING *",
        body.folder_id, file_id,
    )
    return _row_to_dict(updated)


# ── File versions ─────────────────────────────────────────────────────────────

@router.get("/{file_id}/versions", response_model=list[FileVersionOut])
async def list_versions(
    file_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT id FROM files WHERE id = $1 AND owner_id = $2",
        file_id, current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    rows = await db.fetch(
        "SELECT * FROM file_versions WHERE file_id = $1 ORDER BY version DESC", file_id,
    )
    return [dict(r) for r in rows]


@router.post("/{file_id}/versions", response_model=FileVersionOut, status_code=status.HTTP_201_CREATED)
async def upload_new_version(
    file_id: int,
    file: UploadFile = File(...),
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    existing = await db.fetchrow(
        "SELECT * FROM files WHERE id = $1 AND owner_id = $2 AND deleted_at IS NULL",
        file_id, current_user["id"],
    )
    if not existing:
        raise HTTPException(status_code=404, detail="File not found")

    content = await file.read()
    checksum = hashlib.sha256(content).hexdigest()
    size = len(content)

    # Save current version snapshot first
    current_version = await db.fetchval(
        "SELECT COALESCE(MAX(version), 0) FROM file_versions WHERE file_id = $1", file_id,
    )
    await db.execute(
        """INSERT INTO file_versions (file_id, version, file_path, size, checksum, created_by)
           VALUES ($1, $2, $3, $4, $5, $6)""",
        file_id, current_version + 1,
        existing["file_path"], existing["size"], existing["checksum"], current_user["id"],
    )

    # Write new file to disk
    _, dot_ext = os.path.splitext(existing["name"])
    ext = dot_ext.lstrip(".") or None
    filename = f"{checksum}.{ext}" if ext else checksum
    relative_path = os.path.join(str(current_user["id"]), filename)
    abs_path = _safe_path(relative_path)
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    async with aiofiles.open(abs_path, "wb") as f:
        await f.write(content)

    # Update files record
    await db.execute(
        "UPDATE files SET file_path = $1, size = $2, checksum = $3 WHERE id = $4",
        relative_path, size, checksum, file_id,
    )

    new_version = await db.fetchrow(
        "SELECT * FROM file_versions WHERE file_id = $1 ORDER BY version DESC LIMIT 1", file_id,
    )
    return dict(new_version)


def _row_to_dict(row) -> dict:
    d = dict(row)
    # asyncpg returns JSONB as str in some driver versions — normalise to dict
    if isinstance(d.get("metadata"), str):
        try:
            d["metadata"] = json.loads(d["metadata"])
        except (json.JSONDecodeError, TypeError):
            d["metadata"] = None
    return d

import hashlib
import os
import secrets
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models.share import ShareLinkCreate, ShareLinkOut, ShareLinkAccess, ShareLinkUpdate, ShareLinkStatsOut, BulkShareCreate
from app.utils.webhooks import fire_webhooks

router = APIRouter(tags=["share"])


def _hash_password(plain: str) -> str:
    return hashlib.sha256(plain.encode()).hexdigest()


def _safe_path(relative: str) -> str:
    upload_root = os.path.realpath(settings.UPLOAD_DIR)
    full = os.path.realpath(os.path.join(upload_root, relative))
    if not full.startswith(upload_root + os.sep) and full != upload_root:
        raise HTTPException(status_code=400, detail="Invalid file path")
    return full


def _row_to_share(row) -> dict:
    d = dict(row)
    d["has_password"] = d.pop("password_hash") is not None
    return d


# ── Owner: create a share link ──────────────────────────────────────────────

@router.post("/files/{file_id}/links", response_model=ShareLinkOut, status_code=status.HTTP_201_CREATED)
async def create_share_link(
    file_id: int,
    body: ShareLinkCreate,
    background: BackgroundTasks,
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

    token = secrets.token_urlsafe(32)
    password_hash = _hash_password(body.password) if body.password else None

    link = await db.fetchrow(
        """
        INSERT INTO share_links (file_id, token, password_hash, max_uses, expires_at)
        VALUES ($1, $2, $3, $4, $5)
        RETURNING *
        """,
        file_id,
        token,
        password_hash,
        body.max_uses,
        body.expires_at,
    )
    result = _row_to_share(link)
    background.add_task(
        fire_webhooks, db, current_user["id"], "file.shared",
        {"file_id": file_id, "token": token, "max_uses": body.max_uses},
    )
    return result


# ── Owner: list share links for a file ──────────────────────────────────────

@router.get("/files/{file_id}/links", response_model=list[ShareLinkOut])
async def list_share_links(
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
        "SELECT * FROM share_links WHERE file_id = $1 AND deleted_at IS NULL ORDER BY created_at DESC",
        file_id,
    )
    return [_row_to_share(r) for r in rows]


# ── Owner: revoke a share link ───────────────────────────────────────────────

@router.delete("/files/{file_id}/links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_share_link(
    file_id: int,
    link_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    # Verify ownership via the file
    row = await db.fetchrow(
        """
        SELECT sl.id FROM share_links sl
        JOIN files f ON f.id = sl.file_id
        WHERE sl.id = $1 AND sl.file_id = $2 AND f.owner_id = $3 AND sl.deleted_at IS NULL
        """,
        link_id,
        file_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="Share link not found")

    await db.execute(
        "UPDATE share_links SET deleted_at = $1 WHERE id = $2",
        datetime.now(timezone.utc).replace(tzinfo=None),
        link_id,
    )


# ── Public: get file info via share link ─────────────────────────────────────

@router.post("/share/{token}", response_model=dict)
async def get_shared_file_info(
    token: str,
    body: ShareLinkAccess = ShareLinkAccess(),
    db=Depends(get_db),
):
    link, file = await _resolve_link(token, body.password, db)
    return {
        "name": file["name"],
        "size": file["size"],
        "mime_type": file["mime_type"],
        "extension": file["extension"],
        "created_at": file["created_at"],
        "uses_remaining": (
            (link["max_uses"] - link["use_count"]) if link["max_uses"] else None
        ),
    }


# ── Public: download via share link ──────────────────────────────────────────

@router.post("/share/{token}/download")
async def download_shared_file(
    token: str,
    request: Request,
    body: ShareLinkAccess = ShareLinkAccess(),
    db=Depends(get_db),
):
    link, file = await _resolve_link(token, body.password, db)

    abs_path = _safe_path(file["file_path"])
    if not os.path.isfile(abs_path):
        raise HTTPException(status_code=404, detail="File data not found on disk")

    await db.execute(
        "UPDATE share_links SET use_count = use_count + 1 WHERE id = $1",
        link["id"],
    )
    await db.execute(
        """
        INSERT INTO file_activity (file_id, share_token, event, ip_address, user_agent)
        VALUES ($1, $2, 'download', $3, $4)
        """,
        link["file_id"],
        token,
        request.client.host if request.client else None,
        request.headers.get("user-agent"),
    )

    return FileResponse(
        path=abs_path,
        filename=file["name"],
        media_type=file["mime_type"] or "application/octet-stream",
    )


# ── Owner: update a share link ────────────────────────────────────────────────

@router.patch("/files/{file_id}/links/{link_id}", response_model=ShareLinkOut)
async def update_share_link(
    file_id: int,
    link_id: int,
    body: ShareLinkUpdate,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        """
        SELECT sl.id FROM share_links sl
        JOIN files f ON f.id = sl.file_id
        WHERE sl.id = $1 AND sl.file_id = $2 AND f.owner_id = $3 AND sl.deleted_at IS NULL
        """,
        link_id,
        file_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="Share link not found")

    set_clauses: list[str] = []
    params: list = []

    if body.remove_password:
        set_clauses.append("password_hash = NULL")
    elif body.password is not None:
        params.append(_hash_password(body.password))
        set_clauses.append(f"password_hash = ${len(params)}")

    if body.remove_expiry:
        set_clauses.append("expires_at = NULL")
    elif body.expires_at is not None:
        params.append(body.expires_at)
        set_clauses.append(f"expires_at = ${len(params)}")

    if body.max_uses is not None:
        params.append(body.max_uses)
        set_clauses.append(f"max_uses = ${len(params)}")

    if not set_clauses:
        raise HTTPException(status_code=400, detail="No fields to update")

    params.append(link_id)
    updated = await db.fetchrow(
        f"UPDATE share_links SET {', '.join(set_clauses)} WHERE id = ${len(params)} RETURNING *",
        *params,
    )
    return _row_to_share(updated)


# ── Helper ────────────────────────────────────────────────────────────────────

async def _resolve_link(token: str, password: Optional[str], db) -> tuple[dict, dict]:
    """Validate token, password, expiry, use limit. Returns (link, file)."""
    link = await db.fetchrow(
        """
        SELECT sl.*, f.name, f.size, f.mime_type, f.extension,
               f.file_path, f.created_at, f.deleted_at AS file_deleted_at
        FROM share_links sl
        JOIN files f ON f.id = sl.file_id
        WHERE sl.token = $1 AND sl.deleted_at IS NULL
        """,
        token,
    )
    if not link:
        raise HTTPException(status_code=404, detail="Share link not found")

    link = dict(link)

    if link["file_deleted_at"] is not None:
        raise HTTPException(status_code=404, detail="File no longer exists")

    now = datetime.now(timezone.utc)
    if link["expires_at"] and link["expires_at"].replace(tzinfo=timezone.utc) < now:
        raise HTTPException(status_code=410, detail="Share link has expired")

    if link["max_uses"] is not None and link["use_count"] >= link["max_uses"]:
        raise HTTPException(status_code=410, detail="Share link has reached its use limit")

    if link["password_hash"]:
        if not password:
            raise HTTPException(status_code=401, detail="Password required")
        if _hash_password(password) != link["password_hash"]:
            raise HTTPException(status_code=401, detail="Incorrect password")

    file = {
        "name": link.pop("name"),
        "size": link.pop("size"),
        "mime_type": link.pop("mime_type"),
        "extension": link.pop("extension"),
        "file_path": link.pop("file_path"),
        "created_at": link.pop("created_at"),
    }
    link.pop("file_deleted_at")

    return link, file


# ── Share link stats ──────────────────────────────────────────────────────────

@router.get("/files/{file_id}/links/{link_id}/stats", response_model=ShareLinkStatsOut)
async def share_link_stats(
    file_id: int,
    link_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    link = await db.fetchrow(
        """SELECT * FROM share_links
           WHERE id = $1 AND file_id = $2 AND deleted_at IS NULL""",
        link_id, file_id,
    )
    if not link:
        raise HTTPException(status_code=404, detail="Share link not found")

    # Verify caller owns the file
    file_row = await db.fetchrow(
        "SELECT id FROM files WHERE id = $1 AND owner_id = $2",
        file_id, current_user["id"],
    )
    if not file_row:
        raise HTTPException(status_code=403, detail="Not authorised")

    recent = await db.fetch(
        """SELECT event, ip_address, created_at FROM file_activity
           WHERE share_token = $1 ORDER BY created_at DESC LIMIT 10""",
        link["token"],
    )

    d = dict(link)
    d["has_password"] = d.pop("password_hash") is not None
    d["recent_downloads"] = [dict(r) for r in recent]
    # Ensure view_count key (added by migration 005, default 0)
    d.setdefault("view_count", 0)
    d.setdefault("last_accessed_at", None)
    return d


# ── Bulk share create ─────────────────────────────────────────────────────────

@router.post("/files/{file_id}/share-bulk", response_model=list[dict])
async def bulk_share(
    file_id: int,
    body: BulkShareCreate,
    background: BackgroundTasks,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT id FROM files WHERE id = $1 AND owner_id = $2 AND deleted_at IS NULL",
        file_id, current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    ph = _hash_password(body.password) if body.password else None
    results = []

    for recipient in body.recipients:
        token = secrets.token_urlsafe(32)
        link = await db.fetchrow(
            """INSERT INTO share_links
               (file_id, token, password_hash, max_uses, expires_at)
               VALUES ($1,$2,$3,$4,$5) RETURNING id, token""",
            file_id, token, ph, body.max_uses, body.expires_at,
        )
        results.append({
            "recipient": recipient,
            "token": link["token"],
            "link_id": link["id"],
        })

    background.add_task(
        fire_webhooks, db, current_user["id"], "file.shared",
        {"file_id": file_id, "bulk": True, "count": len(results)},
    )
    return results

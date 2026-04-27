import asyncio
import ipaddress
import secrets
import socket
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, status

from app.database import get_db
from app.dependencies import get_current_user
from app.models.webhook import WebhookCreate, WebhookOut, WebhookUpdate

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


async def _assert_public_url(url: str) -> None:
    """Reject URLs that resolve to private/loopback/link-local hosts (SSRF prevention)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="Webhook URL must use http or https")
    hostname = parsed.hostname
    if not hostname:
        raise HTTPException(status_code=400, detail="Invalid webhook URL")
    loop = asyncio.get_event_loop()
    try:
        infos = await loop.run_in_executor(
            None, lambda: socket.getaddrinfo(hostname, None)
        )
    except socket.gaierror:
        raise HTTPException(status_code=400, detail="Webhook URL hostname could not be resolved")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise HTTPException(status_code=400, detail="Webhook URL must point to a public host")

@router.get("/types", response_model=list[str])
async def get_webhook_types(
    db=Depends(get_db),
):
    rows= await db.fetch(
        "SELECT * FROM webhook_types"
    )

    return [r["name"] for r in rows]

@router.post("/", response_model=WebhookOut, status_code=status.HTTP_201_CREATED)
async def create_webhook(
    body: WebhookCreate,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    await _assert_public_url(str(body.url))
    secret = secrets.token_hex(32)
    row = await db.fetchrow(
        """
        INSERT INTO webhooks (owner_id, url, events, secret, template_type)
        VALUES ($1, $2, $3, $4, $5)
        RETURNING *
        """,
        current_user["id"],
        str(body.url),
        [e.value for e in body.events],
        secret,
        body.template_type,
    )
    return dict(row)


@router.get("/", response_model=list[WebhookOut])
async def list_webhooks(
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    rows = await db.fetch(
        "SELECT * FROM webhooks WHERE owner_id = $1 ORDER BY created_at DESC",
        current_user["id"],
    )
    return [dict(r) for r in rows]


@router.get("/{webhook_id}", response_model=WebhookOut)
async def get_webhook(
    webhook_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT * FROM webhooks WHERE id = $1 AND owner_id = $2",
        webhook_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="Webhook not found")
    return dict(row)


@router.patch("/{webhook_id}", response_model=WebhookOut)
async def update_webhook(
    webhook_id: int,
    body: WebhookUpdate,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT id FROM webhooks WHERE id = $1 AND owner_id = $2",
        webhook_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="Webhook not found")

    set_clauses: list[str] = []
    params: list = []

    if body.url is not None:
        await _assert_public_url(str(body.url))
        params.append(str(body.url))
        set_clauses.append(f"url = ${len(params)}")
    if body.events is not None:
        params.append([e.value for e in body.events])
        set_clauses.append(f"events = ${len(params)}")
    if body.is_active is not None:
        params.append(body.is_active)
        set_clauses.append(f"is_active = ${len(params)}")

    if not set_clauses:
        raise HTTPException(status_code=400, detail="No fields to update")

    params.append(webhook_id)
    updated = await db.fetchrow(
        f"UPDATE webhooks SET {', '.join(set_clauses)} WHERE id = ${len(params)} RETURNING *",
        *params,
    )
    return dict(updated)


@router.post("/{webhook_id}/rotate-secret", response_model=dict)
async def rotate_secret(
    webhook_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT id FROM webhooks WHERE id = $1 AND owner_id = $2",
        webhook_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="Webhook not found")

    new_secret = secrets.token_hex(32)
    await db.execute(
        "UPDATE webhooks SET secret = $1 WHERE id = $2",
        new_secret,
        webhook_id,
    )
    return {"secret": new_secret}


@router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_webhook(
    webhook_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT id FROM webhooks WHERE id = $1 AND owner_id = $2",
        webhook_id,
        current_user["id"],
    )
    if not row:
        raise HTTPException(status_code=404, detail="Webhook not found")
    await db.execute("DELETE FROM webhooks WHERE id = $1", webhook_id)

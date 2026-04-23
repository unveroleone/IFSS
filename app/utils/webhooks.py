import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone

import httpx

logger = logging.getLogger(__name__)


def _sign(secret: str, payload: str) -> str:
    return "sha256=" + hmac.new(
        secret.encode(), payload.encode(), hashlib.sha256
    ).hexdigest()

def _format_payload(template_type: str, event:str, data:str):
        if template_type == "discord":
            return json.dumps({"content": f"Event: {event}"})
        elif template_type == "slack":
            return json.dumps({"text": f"Event: {event}"})
        else:  
            return json.dumps({"event": event, "timestamp": ..., "data": data})


async def fire_webhooks(
    db,
    owner_id: str,
    event: str,
    data: dict,
) -> None:
    """Fetch matching webhooks and POST to each. Called as a BackgroundTask."""
    try:
        rows = await db.fetch(
            """
            SELECT id, url, secret FROM webhooks
            WHERE owner_id = $1 AND is_active = TRUE AND $2 = ANY(events)
            """,
            owner_id,
            event,
        )
    except Exception as exc:
        logger.error("webhook fetch failed: %s", exc)
        return

    if not rows:
        return

    payload = _format_payload(row["template_type"], event, data)

    async with httpx.AsyncClient(timeout=10.0) as client:
        for row in rows:
            sig = _sign(row["secret"], payload)
            try:
                await client.post(
                    row["url"],
                    content=payload,
                    headers={
                        "Content-Type": "application/json",
                        "X-IFSS-Signature": sig,
                        "X-IFSS-Event": event,
                    },
                )
            except Exception as exc:
                logger.warning("webhook %s delivery failed: %s", row["id"], exc)

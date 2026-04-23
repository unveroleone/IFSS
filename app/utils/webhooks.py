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

def _build_payload(template_type: str, event: str, data: dict) -> str:
    if template_type == "discord":
        payload = {
            "content": f"**{event}**",
            "embeds": [{
                "title": event,
                "description": json.dumps(data, indent=2),
                "color": 5814783,
            }],
        }
    elif template_type == "slack":
        payload = {
            "text": f"*{event}*",
            "blocks": [{
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*{event}*\n```{json.dumps(data, indent=2)}```",
                },
            }],
        }
    else:  # generic
        payload = {
            "event": event,
            "data": data,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    return json.dumps(payload)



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
            SELECT id, url, template_type, secret FROM webhooks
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

    

    async with httpx.AsyncClient(timeout=10.0) as client:
        for row in rows:
            payload = _build_payload(row["template_type"] or "generic", event, data)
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

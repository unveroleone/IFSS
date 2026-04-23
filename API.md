# IFSS API Documentation

**Base URL:** `http://localhost:8000`  
**Interactive docs:** `http://localhost:8000/docs` (Swagger UI) · `http://localhost:8000/redoc`

---

## Authentication

All protected endpoints require the **full signed session token** as a Bearer header:

```
Authorization: Bearer <token.signature>
```

Obtain this token via `POST /auth/sign-in` (see below). Do **not** use the token from Neon Auth's sign-in JSON response directly — it is missing the HMAC signature required for session validation.

---

## Rate Limiting

Global limit: **120 requests / minute** per IP address.  
Exceeded requests receive `429 Too Many Requests`. Remaining quota is reported in response headers:

```
X-RateLimit-Limit: 120
X-RateLimit-Remaining: 95
X-RateLimit-Reset: 1714000000
```

---

## Data Types

| Type         | Format                                    |
| ------------ | ----------------------------------------- |
| `id`         | Integer                                   |
| `owner_id`   | UUID string (Neon Auth user ID)           |
| `datetime`   | ISO 8601 UTC, e.g. `2026-04-22T10:00:00`  |
| `visibility` | `"private"` \| `"public"` \| `"unlisted"` |
| `tags`       | Array of strings                          |
| `metadata`   | Arbitrary JSON object                     |

---

## Schemas

<details>
<summary><strong>FileOut</strong></summary>

```json
{
  "id": 1,
  "name": "report.pdf",
  "extension": "pdf",
  "owner_id": "uuid-string",
  "size": 204800,
  "mime_type": "application/pdf",
  "created_at": "2026-04-22T10:00:00",
  "updated_at": "2026-04-22T10:00:00",
  "deleted_at": null,
  "file_path": "uuid/abc123.pdf",
  "checksum": "sha256hex",
  "is_public": false,
  "visibility": "private",
  "tags": ["report", "2026"],
  "metadata": { "description": "Q1 report" },
  "folder_id": null
}
```

</details>

<details>
<summary><strong>ShareLinkOut</strong></summary>

```json
{
  "id": 1,
  "file_id": 1,
  "token": "urlsafe-random-token",
  "has_password": false,
  "max_uses": 10,
  "use_count": 3,
  "created_at": "2026-04-22T10:00:00",
  "expires_at": "2026-05-22T10:00:00"
}
```

</details>

<details>
<summary><strong>WebhookOut</strong></summary>

```json
{
  "id": 1,
  "owner_id": "uuid-string",
  "url": "https://example.com/hook",
  "events": ["file.uploaded", "file.deleted"],
  "secret": "hex-secret",
  "is_active": true,
  "created_at": "2026-04-22T10:00:00"
}
```

</details>

<details>
<summary><strong>FolderOut</strong></summary>

```json
{
  "id": 1,
  "owner_id": "uuid-string",
  "name": "Projects",
  "parent_id": null,
  "created_at": "2026-04-22T10:00:00"
}
```

</details>

---

## Endpoints

### Auth

#### `POST /auth/sign-in`

Sign in with email and password. Proxies to Neon Auth and returns the **full signed token** (including HMAC signature) that must be used as the Bearer token on all subsequent requests.

**Request body**

```json
{
  "email": "user@example.com",
  "password": "yourpassword"
}
```

**Response `200`**

```json
{
  "token": "TUqfHRDuj7D1RsxGTasR5DAKUJOGEBv2.j0a8GtPHhfTCJIz1eYu9o6RN8cnZF9NHumCT13UBUys=",
  "user": {
    "id": "uuid-string",
    "email": "user@example.com",
    "name": "Ramon"
  }
}
```

Store `token` and send it as `Authorization: Bearer <token>` on every request.

**Error responses**

- `401` — invalid email or password
- `502` — Neon Auth service unreachable

---

#### `POST /auth/sign-out`

Invalidates the current session. Requires authentication.

**Response `200`**

```json
{ "detail": "Signed out" }
```

---

#### `GET /auth/me`

Returns the current user's profile and storage quota.

**Response `200`**

```json
{
  "id": "uuid-string",
  "email": "user@example.com",
  "name": "Ramon",
  "storage_used": 10485760,
  "storage_quota": 10737418240,
  "storage_remaining": 10726932480
}
```

---

#### `GET /auth/quota`

Returns only storage quota fields.

**Response `200`**

```json
{
  "storage_used": 10485760,
  "storage_quota": 10737418240,
  "storage_remaining": 10726932480
}
```

---

### Files

#### `POST /files/upload`

Upload a new file. Uses `multipart/form-data`.

**Form fields**

| Field        | Type    | Required | Description                                      |
| ------------ | ------- | -------- | ------------------------------------------------ |
| `file`       | file    | ✅       | File binary                                      |
| `visibility` | string  | —        | `private` (default) \| `public` \| `unlisted`    |
| `is_public`  | boolean | —        | Shorthand for `visibility=public`                |
| `tags`       | string  | —        | JSON array string, e.g. `["tag1","tag2"]`        |
| `metadata`   | string  | —        | JSON object string, e.g. `{"description":"..."}` |

**Response `201`** → `FileOut`

---

#### `GET /files/`

List all non-deleted files owned by the current user.

**Query parameters**

| Param        | Type   | Description                         |
| ------------ | ------ | ----------------------------------- |
| `skip`       | int    | Offset (default `0`)                |
| `limit`      | int    | Max results (default `50`)          |
| `extension`  | string | Filter by extension, e.g. `pdf`     |
| `visibility` | string | `private` \| `public` \| `unlisted` |

**Response `200`** → `FileOut[]`

---

#### `GET /files/search`

Full-text and faceted search across owned files.

**Query parameters**

| Param        | Type     | Description                                  |
| ------------ | -------- | -------------------------------------------- |
| `q`          | string   | Name contains (case-insensitive)             |
| `tags`       | string   | Comma-separated tag list, e.g. `report,2026` |
| `extension`  | string   | e.g. `pdf`                                   |
| `visibility` | string   | `private` \| `public` \| `unlisted`          |
| `min_size`   | int      | Minimum size in bytes                        |
| `max_size`   | int      | Maximum size in bytes                        |
| `from_date`  | datetime | Created at or after                          |
| `to_date`    | datetime | Created at or before                         |
| `skip`       | int      | Offset (default `0`)                         |
| `limit`      | int      | Max results (default `50`)                   |

**Response `200`** → `FileOut[]`

---

#### `GET /files/recent`

Most recently created/modified files.

**Query parameters**

| Param     | Type   | Description                                      |
| --------- | ------ | ------------------------------------------------ |
| `limit`   | int    | Max results (default `20`)                       |
| `sort_by` | string | `created_at` (default) \| `updated_at` \| `size` |

**Response `200`** → `FileOut[]`

---

#### `GET /files/trash`

List soft-deleted files.

**Query parameters**

| Param   | Type | Description                |
| ------- | ---- | -------------------------- |
| `skip`  | int  | Offset (default `0`)       |
| `limit` | int  | Max results (default `50`) |

**Response `200`** → `FileOut[]`

---

#### `POST /files/batch`

Apply one operation to multiple files at once.

**Request body**

```json
{
  "operation": "delete",
  "file_ids": [1, 2, 3],
  "data": {}
}
```

| `operation`   | `data` fields              | Description          |
| ------------- | -------------------------- | -------------------- |
| `delete`      | —                          | Soft-delete files    |
| `restore`     | —                          | Restore from trash   |
| `visibility`  | `{"visibility": "public"}` | Change visibility    |
| `add_tags`    | `{"tags": ["tag1"]}`       | Append tags          |
| `remove_tags` | `{"tags": ["tag1"]}`       | Remove specific tags |

**Response `200`**

```json
{
  "succeeded": [1, 2],
  "failed": [3]
}
```

---

#### `POST /files/folders`

Create a folder.

**Request body**

```json
{
  "name": "Projects",
  "parent_id": null
}
```

**Response `201`** → `FolderOut`

---

#### `GET /files/folders`

List folders. Defaults to root-level folders.

**Query parameters**

| Param       | Type | Description                                  |
| ----------- | ---- | -------------------------------------------- |
| `parent_id` | int  | List children of this folder. Omit for root. |

**Response `200`** → `FolderOut[]`

---

#### `DELETE /files/folders/{folder_id}`

Delete a folder. Files inside are moved to root (no `folder_id`).

**Response `204`**

---

#### `GET /files/{file_id}`

Get a single file's metadata. Accessible if owner or file is `public`/`unlisted`.

**Response `200`** → `FileOut`

---

#### `GET /files/{file_id}/download`

Download the file binary. Logs a download activity event and fires the `file.downloaded` webhook.

**Response `200`** — file binary with `Content-Disposition: attachment`

---

#### `PATCH /files/{file_id}/metadata`

Update tags and/or metadata (merged, not replaced).

**Request body**

```json
{
  "tags": ["report"],
  "metadata": { "description": "Updated Q1 report" },
  "description": "shorthand for metadata.description"
}
```

**Response `200`** → `FileOut`

---

#### `PATCH /files/{file_id}/tags`

Granular tag management.

**Request body**

```json
{
  "add": ["new-tag"],
  "remove": ["old-tag"],
  "replace": null
}
```

If `replace` is provided, it overwrites all existing tags and `add`/`remove` are ignored.

**Response `200`** → `FileOut`

---

#### `PATCH /files/{file_id}/visibility`

Change file visibility.

**Request body**

```json
{
  "visibility": "public"
}
```

**Response `200`** → `FileOut`

---

#### `PATCH /files/{file_id}/rename`

Rename a file.

**Request body**

```json
{
  "name": "new-filename.pdf"
}
```

**Response `200`** → `FileOut`

---

#### `PATCH /files/{file_id}/move`

Move a file into a folder. Pass `null` to move to root.

**Request body**

```json
{
  "folder_id": 5
}
```

**Response `200`** → `FileOut`

---

#### `PATCH /files/{file_id}/restore`

Restore a soft-deleted file from trash.

**Response `200`** → `FileOut`

---

#### `DELETE /files/{file_id}`

Soft-delete a file (moves to trash). Fires `file.deleted` webhook.

**Response `204`**

---

#### `POST /files/{file_id}/copy`

Create a copy of an existing file.

**Response `201`** → `FileOut`

---

#### `GET /files/{file_id}/activity`

Activity log for a file (downloads, share accesses, etc.).

**Query parameters**

| Param   | Type | Description                |
| ------- | ---- | -------------------------- |
| `skip`  | int  | Offset (default `0`)       |
| `limit` | int  | Max results (default `50`) |

**Response `200`**

```json
[
  {
    "id": 1,
    "file_id": 1,
    "share_token": null,
    "event": "download",
    "ip_address": "127.0.0.1",
    "user_agent": "curl/8.0",
    "actor_id": "uuid-string",
    "created_at": "2026-04-22T10:00:00"
  }
]
```

---

#### `GET /files/{file_id}/preview`

Generate a preview of the file.

| MIME type         | Preview                      |
| ----------------- | ---------------------------- |
| `image/*`         | JPEG/PNG thumbnail (320×320) |
| `application/pdf` | First 4 KB of extracted text |
| `text/*`          | First 4 KB of raw text       |

**Response `200`** — image binary or `text/plain`  
**Response `501`** — if Pillow is not installed (images only)

---

#### `GET /files/{file_id}/versions`

List all saved versions of a file.

**Response `200`**

```json
[
  {
    "id": 1,
    "file_id": 1,
    "version": 2,
    "size": 20480,
    "checksum": "sha256hex",
    "created_at": "2026-04-22T10:00:00",
    "created_by": "uuid-string"
  }
]
```

---

#### `POST /files/{file_id}/versions`

Upload a new version of a file. The current file on disk is snapshotted as a version entry, then replaced.

**Form fields**

| Field  | Type | Required | Description     |
| ------ | ---- | -------- | --------------- |
| `file` | file | ✅       | New file binary |

**Response `201`** → `FileVersionOut`

---

### Share Links

#### `POST /files/{file_id}/links`

Create a share link for a file. Fires `file.shared` webhook.

**Request body**

```json
{
  "password": "optional-password",
  "max_uses": 10,
  "expires_at": "2026-05-22T10:00:00"
}
```

All fields are optional. **Response `201`** → `ShareLinkOut`

---

#### `GET /files/{file_id}/links`

List all active share links for a file.

**Response `200`** → `ShareLinkOut[]`

---

#### `PATCH /files/{file_id}/links/{link_id}`

Update a share link.

**Request body**

```json
{
  "password": "new-password",
  "remove_password": false,
  "max_uses": 20,
  "expires_at": "2026-06-01T00:00:00",
  "remove_expiry": false
}
```

All fields are optional. Set `remove_password: true` to clear the password. Set `remove_expiry: true` to make the link never expire.

**Response `200`** → `ShareLinkOut`

---

#### `DELETE /files/{file_id}/links/{link_id}`

Revoke (soft-delete) a share link.

**Response `204`**

---

#### `GET /files/{file_id}/links/{link_id}/stats`

Analytics for a single share link.

**Response `200`**

```json
{
  "id": 1,
  "file_id": 1,
  "token": "abc123",
  "use_count": 14,
  "view_count": 30,
  "last_accessed_at": "2026-04-22T09:00:00",
  "created_at": "2026-04-01T00:00:00",
  "expires_at": null,
  "max_uses": null,
  "has_password": false,
  "recent_downloads": [
    { "event": "download", "ip_address": "1.2.3.4", "created_at": "..." }
  ]
}
```

---

#### `POST /files/{file_id}/share-bulk`

Create one share link per recipient. All links share the same password/expiry settings. Fires `file.shared` webhook.

**Request body**

```json
{
  "recipients": ["alice@example.com", "bob@example.com"],
  "password": null,
  "max_uses": 1,
  "expires_at": "2026-05-01T00:00:00"
}
```

**Response `200`**

```json
[
  { "recipient": "alice@example.com", "token": "abc...", "link_id": 5 },
  { "recipient": "bob@example.com", "token": "xyz...", "link_id": 6 }
]
```

---

#### `POST /share/{token}`

Access a shared file (no authentication required). Increments view count.

**Request body**

```json
{
  "password": "optional-if-link-has-password"
}
```

**Response `200`** — file info (name, size, mime_type, etc.)

---

#### `POST /share/{token}/download`

Download a file via share link. Logs activity.

**Request body**

```json
{
  "password": "optional"
}
```

**Response `200`** — file binary

---

### Webhooks

Webhooks are called with a `POST` request to your configured URL for each event. The payload is signed with HMAC-SHA256:

```
X-IFSS-Signature: sha256=<hex>
```

Verify with: `hmac.new(secret, payload_bytes, sha256).hexdigest()`

**Events:** `file.uploaded` · `file.deleted` · `file.downloaded` · `file.shared`

---

#### `POST /webhooks/`

Create a webhook.

**Request body**

```json
{
  "url": "https://example.com/hook",
  "events": ["file.uploaded", "file.deleted"]
}
```

**Response `201`** → `WebhookOut`

---

#### `GET /webhooks/`

List all webhooks for the current user.

**Response `200`** → `WebhookOut[]`

---

#### `GET /webhooks/{webhook_id}`

Get a single webhook.

**Response `200`** → `WebhookOut`

---

#### `PATCH /webhooks/{webhook_id}`

Update a webhook.

**Request body**

```json
{
  "url": "https://example.com/new-hook",
  "events": ["file.uploaded"],
  "is_active": false
}
```

All fields optional. **Response `200`** → `WebhookOut`

---

#### `DELETE /webhooks/{webhook_id}`

Delete a webhook.

**Response `204`**

---

#### `POST /webhooks/{webhook_id}/rotate-secret`

Rotate the HMAC signing secret for a webhook.

**Response `200`**

```json
{
  "secret": "new-hex-secret"
}
```

---

## Error Responses

All errors follow this shape:

```json
{
  "detail": "Human-readable error message"
}
```

| Status | Meaning                                            |
| ------ | -------------------------------------------------- |
| `400`  | Bad request (invalid input)                        |
| `401`  | Missing or invalid authentication / wrong password |
| `403`  | Forbidden (resource belongs to another user)       |
| `404`  | Resource not found                                 |
| `410`  | Share link expired or use limit reached            |
| `422`  | Validation error (FastAPI schema)                  |
| `429`  | Rate limit exceeded                                |
| `500`  | Internal server error                              |
| `501`  | Feature not available (e.g. Pillow not installed)  |

-- ============================================================
--  IFSS – File Hosting Service  |  PostgreSQL / Neon schema
-- ============================================================
-- owner_id stores the Neon Auth user UUID (sub claim from JWT)

-- Files table
CREATE TABLE IF NOT EXISTS files (
    id         SERIAL PRIMARY KEY,
    name       VARCHAR(255) NOT NULL,
    extension  VARCHAR(50),
    owner_id   TEXT NOT NULL,  -- Neon Auth user UUID
    size       BIGINT NOT NULL,
    mime_type  VARCHAR(255),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    deleted_at TIMESTAMP,
    file_path  VARCHAR(500),
    checksum   VARCHAR(64),
    is_public  BOOLEAN DEFAULT FALSE,
    tags       TEXT[],
    metadata   JSONB
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_files_owner_id   ON files(owner_id);
CREATE INDEX IF NOT EXISTS idx_files_created_at ON files(created_at);
CREATE INDEX IF NOT EXISTS idx_files_extension  ON files(extension);
CREATE INDEX IF NOT EXISTS idx_files_deleted_at ON files(deleted_at);
CREATE INDEX IF NOT EXISTS idx_files_checksum   ON files(checksum);
CREATE INDEX IF NOT EXISTS idx_files_tags       ON files USING GIN(tags);

-- Direct image links table
CREATE TABLE IF NOT EXISTS image_links (
    id         SERIAL PRIMARY KEY,
    file_id    INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    token      VARCHAR(64) NOT NULL UNIQUE,
    expires_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    deleted_at TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_image_links_token      ON image_links(token);
CREATE INDEX IF NOT EXISTS idx_image_links_file_id    ON image_links(file_id);
CREATE INDEX IF NOT EXISTS idx_image_links_expires_at ON image_links(expires_at);

-- Auto-update updated_at trigger
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS update_files_updated_at ON files;
CREATE TRIGGER update_files_updated_at
BEFORE UPDATE ON files
FOR EACH ROW
EXECUTE FUNCTION update_updated_at_column();

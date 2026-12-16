-- Idempotent schema and migration from the original expense-only version.
CREATE TABLE IF NOT EXISTS operations (
    id UUID PRIMARY KEY,
    amount NUMERIC(14,2) NOT NULL CHECK (amount > 0),
    category TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'expense' CHECK (kind IN ('income', 'expense')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE operations ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'expense'
    CHECK (kind IN ('income', 'expense'));
CREATE TABLE IF NOT EXISTS outbox (
    id UUID PRIMARY KEY,
    payload TEXT NOT NULL
);
-- Events are independent creation snapshots. Deleting an operation must not
-- delete a pending event or fail while the broker is temporarily unavailable.
ALTER TABLE outbox DROP CONSTRAINT IF EXISTS outbox_id_fkey;

-- A failed Redis DEL must not resurrect stale data, even after a DELETE.
-- No FK: the marker must survive removal of the operation itself.
CREATE TABLE IF NOT EXISTS pending_cache_deletes (
    id UUID PRIMARY KEY,
    expires_at TIMESTAMPTZ NOT NULL
);

-- HW7: one shared ledger. Roles and sessions apply across all API replicas.
CREATE TABLE IF NOT EXISTS app_users (
    id UUID PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('viewer', 'editor', 'admin')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS app_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user_idx ON app_sessions(user_id);
CREATE INDEX IF NOT EXISTS sessions_expiry_idx ON app_sessions(expires_at);

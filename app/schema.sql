CREATE TABLE IF NOT EXISTS users (
    id serial PRIMARY KEY,
    username text UNIQUE NOT NULL,
    password_hash text NOT NULL,
    role text NOT NULL CHECK (role IN ('viewer', 'editor', 'admin'))
);
CREATE TABLE IF NOT EXISTS operations (
    id serial PRIMARY KEY,
    amount numeric(12,2) NOT NULL CHECK (amount > 0),
    category text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('expense','income')),
    created_at timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS outbox (id int PRIMARY KEY);

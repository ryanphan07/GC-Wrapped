-- Serve mode (D154). gcw_serve is set up as gcw_ask is in 009: only its existence here, so that dbt
-- can grant on the views it builds in any warehouse. `gcw serve-up` gives it the rest.
DO $$
BEGIN
    CREATE ROLE gcw_serve NOLOGIN;
EXCEPTION
    WHEN duplicate_object OR unique_violation THEN NULL;
END
$$;

-- App state, not warehouse data: dbt reads serve.links and builds its serving views beside these.
CREATE SCHEMA serve;

-- One row per invite link. Only the token's sha256 is stored, never the token. member_key is the
-- warehouse's (thread, sender display name) key; no name is stored here.
CREATE TABLE serve.links (
    link_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    member_key   text NOT NULL,
    token_sha256 text NOT NULL UNIQUE CHECK (token_sha256 ~ '^[0-9a-f]{64}$'),
    created_at   timestamptz NOT NULL DEFAULT now(),
    revoked_at   timestamptz
);
CREATE UNIQUE INDEX links_one_active_per_member ON serve.links (member_key)
    WHERE revoked_at IS NULL;

-- Counts only: no token, address, user agent or text. A refused request has no link and no page.
CREATE TABLE serve.usage (
    link_id bigint REFERENCES serve.links (link_id) ON DELETE CASCADE,
    page    text CHECK (page IN ('activity', 'wrapped')),
    at      timestamptz NOT NULL DEFAULT now(),
    outcome text NOT NULL CHECK (outcome IN ('ok', 'refused')),
    CHECK (
        CASE outcome
            WHEN 'ok' THEN link_id IS NOT NULL AND page IS NOT NULL
            ELSE link_id IS NULL AND page IS NULL
        END
    )
);

-- The start of the usage window (D155): written by the first successful go-live, then never moved.
CREATE TABLE serve.go_live (
    only_row   boolean PRIMARY KEY DEFAULT true CHECK (only_row),
    started_at timestamptz NOT NULL DEFAULT now()
);

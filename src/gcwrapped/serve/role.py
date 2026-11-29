"""gcw_serve, the role serve mode connects as (D154): SELECT on the serving views, INSERT on the
usage table, nothing else, and no way into any other database of the cluster.

`gcw serve-up` runs `ensure` through the pipeline's superuser connection and passes the container a
password made for that start, which is written to no file. The server only receives its SCRAM
verifier.

What PostgreSQL cannot do: stop a role from running ALTER ROLE on its own settings and password.
`ensure` resets both on every start, nothing gcw_serve may do depends on a setting, and the app
runs no SQL a visitor wrote.
"""

import secrets

import psycopg
from psycopg import sql

ROLE = "gcw_serve"
# `access.SCOPES` and the lookup view; dbt_project.yml grants the same ones.
VIEWS = (
    "serve_daily",
    "serve_hours",
    "serve_leaderboard",
    "serve_links",
    "serve_thread",
    "serve_wrapped",
)
USAGE_COLUMNS = ("link_id", "page", "outcome")  # not `at`: the database sets the time
# These reach databases through PUBLIC's CONNECT, revoked below, so they are granted it by name.
OTHER_ROLES = ("gcw_reader", "gcw_ask")


def new_password() -> str:
    return secrets.token_urlsafe(32)


def ensure(url: str, password: str) -> None:
    """Create or update the role and leave it exactly the rights above, in one transaction.
    `url` is a superuser connection to the target database."""
    role = sql.Identifier(ROLE)
    with psycopg.connect(url) as conn:

        def run(statement: str, *parts: sql.Composable) -> None:
            conn.execute(sql.SQL(statement).format(*parts, role=role))

        def exists(name: str) -> bool:
            row = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone()
            return row is not None

        if not exists(ROLE):
            run("CREATE ROLE {role}")
        verifier = conn.pgconn.encrypt_password(password.encode(), ROLE.encode(), b"scram-sha-256")
        run(
            "ALTER ROLE {role} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION "
            "NOBYPASSRLS NOINHERIT PASSWORD {}",
            sql.Literal(verifier.decode()),
        )
        run("ALTER ROLE {role} RESET ALL")
        # Revoke first, so a grant made by hand or by an older version does not survive.
        schemas = conn.execute(
            "SELECT nspname FROM pg_namespace "
            "WHERE nspname !~ '^pg_' AND nspname <> 'information_schema'"
        ).fetchall()
        for (name,) in schemas:
            schema = sql.Identifier(name)
            run("REVOKE ALL ON ALL TABLES IN SCHEMA {} FROM {role}", schema)
            run("REVOKE ALL ON ALL SEQUENCES IN SCHEMA {} FROM {role}", schema)
            run("REVOKE ALL ON SCHEMA {} FROM {role}", schema)
        run("GRANT USAGE ON SCHEMA serve TO {role}")
        for view in VIEWS:  # fails on a warehouse that is not built yet
            run("GRANT SELECT ON serve.{} TO {role}", sql.Identifier(view))
        columns = sql.SQL(", ").join(sql.Identifier(c) for c in USAGE_COLUMNS)
        run("GRANT INSERT ({}) ON serve.usage TO {role}", columns)

        others = [sql.Identifier(name) for name in OTHER_ROLES if exists(name)]
        for (name,) in conn.execute("SELECT datname FROM pg_database").fetchall():
            database = sql.Identifier(name)
            run("ALTER ROLE {role} IN DATABASE {} RESET ALL", database)
            run("REVOKE ALL ON DATABASE {} FROM {role}", database)
            # TEMPORARY too: it writes without a grant on any schema.
            run("REVOKE CONNECT, TEMPORARY ON DATABASE {} FROM PUBLIC", database)
            for other in others:
                run("GRANT CONNECT ON DATABASE {} TO {}", database, other)
        run("GRANT CONNECT ON DATABASE {} TO {role}", sql.Identifier(conn.info.dbname))
        # Large objects are the other way to write with no grant, given to everyone by default.
        run(
            "REVOKE EXECUTE ON FUNCTION lo_creat(integer), lo_create(oid), "
            "lo_from_bytea(oid, bytea) FROM PUBLIC"
        )

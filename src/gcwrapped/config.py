"""Runtime configuration, read from environment variables (and an optional local .env).

Split in two so that code which never touches the database (e.g. `gcw parse`) does not need
DB credentials: `Settings` has defaults only, `DatabaseSettings` has required fields.
"""

import os
from functools import lru_cache
from typing import Any

from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_HOST = "localhost"
ENV_FILE_VAR = "ENV_FILE"
DEFAULT_ENV_FILE = ".env"


class EnvFileMissingError(ValueError):
    """ENV_FILE names a file that does not exist. The message never includes the path."""


def env_file_path() -> str:
    """The one env file host-side settings read: ENV_FILE if set and non-empty, else `.env`.

    A named file other than `.env` must exist (decisions.md, 2026-11-05): a typo would otherwise
    fall back to process-environment settings only. Unset, empty or `.env` is allowed to be
    missing, because containers have no `.env`.

    A run that names another file never falls back to the repo's `.env` (decisions.md,
    2026-11-05), so a key missing from that file cannot be filled with a dev value.
    """
    named = os.environ.get(ENV_FILE_VAR) or DEFAULT_ENV_FILE
    if named != DEFAULT_ENV_FILE and not os.path.isfile(named):
        raise EnvFileMissingError(f"{ENV_FILE_VAR} names a file that does not exist")
    return named


class _HostSettings(BaseSettings):
    """Base of every settings class: reads the process environment plus `env_file_path()`.

    Process environment wins over the file. An explicit `_env_file=` argument (tests) overrides it.
    """

    model_config = SettingsConfigDict(extra="ignore")

    def __init__(self, **values: Any) -> None:
        values.setdefault("_env_file", env_file_path())
        super().__init__(**values)


def resolve_url(
    explicit: SecretStr,
    *,
    user: str,
    password: SecretStr,
    host: str,
    port: int,
    dbname: str,
) -> SecretStr:
    """The connection string for `dbname`: the explicit URL if given and it agrees, else built.

    GCW_DB_NAME is the one variable that picks the target database. An explicit URL (empty means
    unset) is only accepted when it names that same database, so ingest and dbt cannot silently
    diverge.
    """
    if not explicit.get_secret_value():
        return SecretStr(
            make_conninfo(
                host=host, port=port, user=user, password=password.get_secret_value(), dbname=dbname
            )
        )
    url_db = conninfo_to_dict(explicit.get_secret_value()).get("dbname")
    if url_db != dbname:  # names only: database names are not secrets, the URL is
        raise ValueError(f"URL targets database {url_db!r} but GCW_DB_NAME is {dbname!r}")
    return explicit


class Settings(_HostSettings):
    """Typed view of the environment that needs no credentials. Fields map to upper-case vars."""

    log_level: str = "INFO"


class ConsentSettings(_HostSettings):
    """The consent allowlist as written, parsed by `gcwrapped.consent`.

    Kept as a plain string on purpose: a pydantic validator error would echo the raw value, and a
    mistyped entry could be a person's name.
    """

    gcw_thread_allowlist: str = ""


class LedgerSettings(_HostSettings):
    """Where the per-sender consent ledger (CSV) lives. Empty means not configured."""

    gcw_consent_ledger: str = ""


class LabelSettings(_HostSettings):
    """Where the labeling tool keeps labels and the frozen samples (D86). Empty means not set.

    A plain string, checked by `gcwrapped.labeling.commands.resolve_label_dir`, which refuses
    anything inside the repo.
    """

    gcw_label_dir: str = ""


class ComposeSettings(_HostSettings):
    """The compose project this run's env file names; empty means the compose file's own `name:`."""

    compose_project_name: str = ""


class TaggingSettings(_HostSettings):
    """Where the local llama.cpp server is (D89) and where the model file lives (D90).

    Plain strings, validated by `gcwrapped.tagging`. `gcw_llm_url` empty means "use the compose
    default on this machine" for `gcw tag` and "skip" for the Airflow task.
    """

    gcw_llm_url: str = ""
    gcw_llm_port: int = 8081
    gcw_model_dir: str = ""


class EmbeddingSettings(_HostSettings):
    """Where the local embedding server is (D102). Empty URL means "use the compose default on
    this machine"; the URL is checked to be local by the client."""

    gcw_embed_url: str = ""
    gcw_embed_port: int = 8082


class DatabaseSettings(_HostSettings):
    """Postgres connection settings. Required only by code that connects to the database."""

    gcw_db_name: str
    postgres_user: str
    postgres_password: SecretStr
    postgres_host: str = DEFAULT_HOST
    postgres_port: int = 5432
    # Optional: built from the parts above when empty; checked against gcw_db_name when set.
    database_url: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def _resolve_database_url(self) -> "DatabaseSettings":
        self.database_url = resolve_url(
            self.database_url,
            user=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            dbname=self.gcw_db_name,
        )
        return self


class DashboardSettings(_HostSettings):
    """Dashboard connection. Must be the read-only gcw_reader role, never the pipeline user."""

    gcw_db_name: str
    gcw_reader_password: SecretStr
    postgres_host: str = DEFAULT_HOST
    postgres_port: int = 5432
    dashboard_database_url: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def _resolve_dashboard_url(self) -> "DashboardSettings":
        self.dashboard_database_url = resolve_url(
            self.dashboard_database_url,
            user="gcw_reader",
            password=self.gcw_reader_password,
            host=self.postgres_host,
            port=self.postgres_port,
            dbname=self.gcw_db_name,
        )
        return self


class AskSettings(_HostSettings):
    """The Ask page's connection (D127): the gcw_ask role, never the pipeline's credentials."""

    gcw_db_name: str
    gcw_ask_password: SecretStr = Field(min_length=1)
    postgres_host: str = DEFAULT_HOST
    postgres_port: int = 5432

    def ask_database_url(self) -> str:
        """Never log it: it contains the password."""
        return resolve_url(
            SecretStr(""),
            user="gcw_ask",
            password=self.gcw_ask_password,
            host=self.postgres_host,
            port=self.postgres_port,
            dbname=self.gcw_db_name,
        ).get_secret_value()


class ServeSettings(_HostSettings):
    """Serve mode's connection (D154): the gcw_serve role, never the pipeline's credentials."""

    gcw_db_name: str
    gcw_serve_password: SecretStr = Field(min_length=1)
    postgres_host: str = DEFAULT_HOST
    postgres_port: int = 5432

    def serve_database_url(self) -> str:
        """Never log it: it contains the password."""
        return resolve_url(
            SecretStr(""),
            user="gcw_serve",
            password=self.gcw_serve_password,
            host=self.postgres_host,
            port=self.postgres_port,
            dbname=self.gcw_db_name,
        ).get_secret_value()


class GoLiveSettings(_HostSettings):
    """What the go-live targets read (D154, D155). Empty means not set.

    Plain strings, checked by `gcwrapped.serve.commands`: a validation error would echo the value.
    """

    gcw_serve_port: str = "8601"
    gcw_public_url: str = ""  # overrides the host `tailscale status` reports
    gcw_invite_file: str = ""  # outside the repo on real data: names and tokens
    gcw_owner_member: str = ""  # the owner's member id, left out of usage counts


class PasswordSettings(_HostSettings):
    """Every password the env file holds, so that gcw_ask's can be required to be its own
    (D127). Empty means unset."""

    gcw_ask_password: SecretStr = SecretStr("")
    postgres_password: SecretStr = SecretStr("")
    gcw_reader_password: SecretStr = SecretStr("")
    database_url: SecretStr = SecretStr("")
    dashboard_database_url: SecretStr = SecretStr("")

    def other_passwords(self) -> frozenset[str]:
        """The passwords of every other role, those inside the two optional URLs included."""
        found = {
            self.postgres_password.get_secret_value(),
            self.gcw_reader_password.get_secret_value(),
        }
        for url in (self.database_url, self.dashboard_database_url):
            if url.get_secret_value():
                found.add(str(conninfo_to_dict(url.get_secret_value()).get("password") or ""))
        return frozenset(found - {""})


@lru_cache
def get_settings() -> Settings:
    """Load settings once per process."""
    return Settings()


@lru_cache
def get_database_settings() -> DatabaseSettings:
    """Load DB settings once per process. Raises if the DB env vars are missing."""
    return DatabaseSettings()


@lru_cache
def get_dashboard_settings() -> DashboardSettings:
    """Load dashboard DB settings once per process. Raises if DASHBOARD_DATABASE_URL is unset."""
    return DashboardSettings()

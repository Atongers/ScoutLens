"""Storage repository factory selecting SQLite (default) or optional PostgreSQL."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from app.config import Settings
from app.storage.postgres import PostgresCacheRepository, redact_database_url
from app.storage.protocol import CacheRepositoryProtocol
from app.storage.repository import SQLiteCacheRepository


def _sqlite_target_from_url(url: str) -> Path | str:
    if url.strip().lower() in {"sqlite:///:memory:", "sqlite://:memory:"}:
        return ":memory:"
    parsed = urlsplit(url)
    # Strip single leading slash on POSIX/relative SQLite URLs (e.g. sqlite:///path/to/db).
    raw_path = parsed.path or ""
    if raw_path == "/:memory:":
        return ":memory:"
    if raw_path.startswith("/") and len(raw_path) > 2 and raw_path[2] == ":":
        # Windows drive URL such as sqlite:///C:/data/scoutlens.db
        raw_path = raw_path[1:]
    elif raw_path.startswith("/") and not parsed.netloc:
        raw_path = raw_path[1:]
    if not raw_path:
        raise ValueError("SQLite DATABASE_URL must include a database path or :memory:.")
    return Path(raw_path)


def create_cache_repository(
    settings: Settings,
    *,
    postgres_connection_factory: Callable[[], Any] | None = None,
) -> CacheRepositoryProtocol:
    """Instantiate the configured storage repository (SQLite by default)."""
    raw_url = settings.get_database_url_value()
    if raw_url is None:
        return SQLiteCacheRepository(settings.db_path)

    scheme = urlsplit(raw_url).scheme.lower()
    if scheme in {"postgresql", "postgres"}:
        return PostgresCacheRepository(
            raw_url,
            connection_factory=postgres_connection_factory,
        )
    if scheme == "sqlite":
        return SQLiteCacheRepository(_sqlite_target_from_url(raw_url))

    raise ValueError(
        f"Unsupported DATABASE_URL scheme {scheme!r} ({redact_database_url(raw_url)}); "
        "expected 'sqlite://' or 'postgresql://'."
    )

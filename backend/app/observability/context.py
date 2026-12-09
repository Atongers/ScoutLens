"""Request-scoped observability context variables."""

from __future__ import annotations

from contextvars import ContextVar, Token

_REQUEST_ID_CTX: ContextVar[str | None] = ContextVar("scoutlens_request_id", default=None)


def get_request_id() -> str | None:
    """Return the active request ID for the current async/thread context."""
    return _REQUEST_ID_CTX.get()


def set_request_id(request_id: str | None) -> Token[str | None]:
    """Bind a request ID to the current context and return the reset token."""
    return _REQUEST_ID_CTX.set(request_id)


def reset_request_id(token: Token[str | None]) -> None:
    """Restore the previous request ID context using its token."""
    _REQUEST_ID_CTX.reset(token)

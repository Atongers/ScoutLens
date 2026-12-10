"""Provider and raw snapshot schemas."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ProviderSourceLiteral = Literal["api-football", "local-fixture", "soccerdata"]
DataSourceLiteral = Literal["api-football", "local-fixture", "sqlite-cache", "soccerdata"]


class ProviderResponse(BaseModel):
    """Envelope returned by any FootballDataProvider implementation."""

    payload: dict[str, Any]
    source: ProviderSourceLiteral
    fetched_at: str
    endpoint: str = "/players"
    params: dict[str, Any] = Field(default_factory=dict)
    pages_fetched: int = 1
    rate_limit_remaining: int | None = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if args:
            positional_fields = (
                "payload",
                "source",
                "fetched_at",
                "endpoint",
                "params",
                "pages_fetched",
                "rate_limit_remaining",
            )
            if len(args) > len(positional_fields):
                raise TypeError(
                    f"ProviderResponse takes at most {len(positional_fields)} positional arguments"
                )
            for name, value in zip(positional_fields, args, strict=False):
                if name in kwargs:
                    raise TypeError(
                        f"ProviderResponse got multiple values for argument '{name}'"
                    )
                kwargs[name] = value
        super().__init__(**kwargs)


class RawSnapshot(BaseModel):
    """Cached raw JSON snapshot persisted in SQLite."""

    id: int | None = None
    endpoint: str
    params_hash: str
    params_json: str = "{}"
    payload: dict[str, Any]
    source: ProviderSourceLiteral
    fetched_at: str
    created_at: str | None = None

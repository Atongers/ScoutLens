"""Application configuration and secret-safe environment loading for ScoutLens."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
DEFAULT_ENV_FILE = REPO_ROOT / ".env"
DEFAULT_FIXTURES_DIR = BACKEND_DIR / "fixtures"
DEFAULT_DB_PATH = BACKEND_DIR / "data" / "scoutlens.db"

DEFAULT_API_BASE_URL = "https://v3.football.api-sports.io"
DEFAULT_LEAGUE_ID = 140
DEFAULT_LEAGUE_NAME = "La Liga"
DEFAULT_SEASONS: tuple[int, ...] = (2025, 2026)

VERY_SMALL_SAMPLE_MINUTES = 450
SMALL_SAMPLE_MINUTES = 900
DEFAULT_RATE_LIMIT_PER_MINUTE = 120
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60
DEFAULT_API_MAX_RETRIES = 3
DEFAULT_API_RETRY_BASE_DELAY_SECONDS = 0.5
DEFAULT_API_RETRY_MAX_DELAY_SECONDS = 8.0
DEFAULT_API_MAX_PAGES = 20
DEFAULT_API_PAGE_DELAY_SECONDS = 0.0
DEFAULT_CACHE_TTL_ACTIVE_SEASON_SECONDS = 86400
DEFAULT_CACHE_TTL_COMPLETED_SEASON_SECONDS = 2592000
DEFAULT_AUTO_FALLBACK_COOLDOWN_SECONDS = 300
DEFAULT_SOCCERDATA_LEAGUE = "ESP-La Liga"
DEFAULT_SOCCERDATA_CACHE_DIR = BACKEND_DIR / "data" / "soccerdata"
DEFAULT_SOCCERDATA_NO_STORE = False
DEFAULT_SOCCERDATA_ENABLE_UNDERSTAT = True

LlmProvider = Literal["auto", "openai_compat", "template"]
_VALID_LLM_PROVIDERS = frozenset({"auto", "openai_compat", "template"})
DEFAULT_LLM_PROVIDER: LlmProvider = "auto"
DEFAULT_LLM_BASE_URL = ""
DEFAULT_LLM_MODEL = ""
DEFAULT_LLM_TIMEOUT_SECONDS = 30.0
DEFAULT_LLM_MAX_TOKENS = 900
DEFAULT_AI_CACHE_TTL_SECONDS = 86400
DEFAULT_AI_RATE_LIMIT_PER_MINUTE = 10

LogFormat = Literal["json", "text"]
DEFAULT_LOG_LEVEL = "INFO"
DEFAULT_LOG_FORMAT: LogFormat = "json"
_VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
_VALID_LOG_FORMATS = frozenset({"json", "text"})

DataMode = Literal["auto", "fixture", "live", "soccerdata"]
_VALID_DATA_MODES = frozenset({"auto", "fixture", "live", "soccerdata"})


class Settings(BaseModel):
    """Immutable runtime settings with secret redaction for API credentials."""

    model_config = ConfigDict(frozen=True)

    api_key: SecretStr | None = Field(default=None, repr=False)
    api_football_base_url: str = DEFAULT_API_BASE_URL
    data_mode: DataMode = "auto"
    db_path: Path = DEFAULT_DB_PATH
    database_url: SecretStr | None = Field(default=None, repr=False)
    fixtures_dir: Path = DEFAULT_FIXTURES_DIR
    default_league_id: int = DEFAULT_LEAGUE_ID
    default_league_name: str = DEFAULT_LEAGUE_NAME
    default_seasons: tuple[int, ...] = DEFAULT_SEASONS
    very_small_sample_minutes: int = VERY_SMALL_SAMPLE_MINUTES
    small_sample_minutes: int = SMALL_SAMPLE_MINUTES
    request_timeout_seconds: float = 15.0
    max_pages_per_query: int = DEFAULT_API_MAX_PAGES
    api_page_delay_seconds: float = DEFAULT_API_PAGE_DELAY_SECONDS
    api_max_retries: int = DEFAULT_API_MAX_RETRIES
    api_retry_base_delay_seconds: float = DEFAULT_API_RETRY_BASE_DELAY_SECONDS
    api_retry_max_delay_seconds: float = DEFAULT_API_RETRY_MAX_DELAY_SECONDS
    cache_ttl_active_season_seconds: int = DEFAULT_CACHE_TTL_ACTIVE_SEASON_SECONDS
    cache_ttl_completed_season_seconds: int = DEFAULT_CACHE_TTL_COMPLETED_SEASON_SECONDS
    auto_fallback_cooldown_seconds: int = DEFAULT_AUTO_FALLBACK_COOLDOWN_SECONDS
    soccerdata_league: str = DEFAULT_SOCCERDATA_LEAGUE
    soccerdata_cache_dir: Path = DEFAULT_SOCCERDATA_CACHE_DIR
    soccerdata_no_store: bool = DEFAULT_SOCCERDATA_NO_STORE
    soccerdata_enable_understat: bool = DEFAULT_SOCCERDATA_ENABLE_UNDERSTAT
    llm_provider: LlmProvider = DEFAULT_LLM_PROVIDER
    llm_base_url: str = DEFAULT_LLM_BASE_URL
    llm_api_key: SecretStr | None = Field(default=None, repr=False)
    llm_model: str = DEFAULT_LLM_MODEL
    llm_timeout_seconds: float = DEFAULT_LLM_TIMEOUT_SECONDS
    llm_max_tokens: int = DEFAULT_LLM_MAX_TOKENS
    ai_cache_ttl_seconds: int = DEFAULT_AI_CACHE_TTL_SECONDS
    ai_rate_limit_per_minute: int = DEFAULT_AI_RATE_LIMIT_PER_MINUTE
    rate_limit_enabled: bool = True
    rate_limit_per_minute: int = DEFAULT_RATE_LIMIT_PER_MINUTE
    rate_limit_window_seconds: int = DEFAULT_RATE_LIMIT_WINDOW_SECONDS
    log_level: str = DEFAULT_LOG_LEVEL
    log_format: LogFormat = DEFAULT_LOG_FORMAT
    cors_origins: tuple[str, ...] = (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        "http://localhost:3000",
    )

    @field_validator("api_football_base_url")
    @classmethod
    def _strip_trailing_slash(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not cleaned:
            raise ValueError("api_football_base_url must not be empty")
        return cleaned

    @field_validator("soccerdata_league")
    @classmethod
    def _validate_soccerdata_league(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("soccerdata_league must not be empty")
        return cleaned

    @field_validator("llm_provider", mode="before")
    @classmethod
    def _validate_llm_provider(cls, value: str) -> str:
        normalized = str(value).strip().lower()
        if normalized not in _VALID_LLM_PROVIDERS:
            raise ValueError(
                f"Invalid llm_provider={value!r}; expected one of {sorted(_VALID_LLM_PROVIDERS)}"
            )
        return normalized

    @field_validator("llm_base_url")
    @classmethod
    def _validate_llm_base_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not cleaned:
            return ""
        parsed = urlsplit(cleaned)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(
                f"Invalid llm_base_url={value!r}; expected an http:// or https:// URL"
            )
        return cleaned

    @field_validator("llm_model")
    @classmethod
    def _strip_llm_model(cls, value: str) -> str:
        return value.strip()

    @field_validator(
        "very_small_sample_minutes",
        "small_sample_minutes",
        "max_pages_per_query",
        "llm_max_tokens",
        "ai_rate_limit_per_minute",
        "rate_limit_per_minute",
        "rate_limit_window_seconds",
    )
    @classmethod
    def _positive_threshold(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("Threshold values must be positive integers")
        return value

    @field_validator(
        "api_max_retries",
        "cache_ttl_active_season_seconds",
        "cache_ttl_completed_season_seconds",
        "auto_fallback_cooldown_seconds",
        "ai_cache_ttl_seconds",
    )
    @classmethod
    def _non_negative_int(cls, value: int) -> int:
        if value < 0:
            raise ValueError("Retry counts and TTL values must be non-negative integers")
        return value

    @field_validator(
        "api_retry_base_delay_seconds",
        "api_retry_max_delay_seconds",
        "llm_timeout_seconds",
    )
    @classmethod
    def _positive_delay(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("Retry delay and timeout values must be positive numbers")
        return value

    @field_validator("api_page_delay_seconds")
    @classmethod
    def _non_negative_float(cls, value: float) -> float:
        if value < 0:
            raise ValueError("Pagination delay must be a non-negative number")
        return value

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in _VALID_LOG_LEVELS:
            raise ValueError(
                f"Invalid log_level={value!r}; expected one of {sorted(_VALID_LOG_LEVELS)}"
            )
        return normalized

    @field_validator("log_format", mode="before")
    @classmethod
    def _validate_log_format(cls, value: str) -> str:
        normalized = str(value).strip().lower()
        if normalized not in _VALID_LOG_FORMATS:
            raise ValueError(
                f"Invalid log_format={value!r}; expected one of {sorted(_VALID_LOG_FORMATS)}"
            )
        return normalized

    @model_validator(mode="after")
    def _validate_sample_thresholds(self) -> Settings:
        if self.very_small_sample_minutes >= self.small_sample_minutes:
            raise ValueError(
                "very_small_sample_minutes must be strictly less than small_sample_minutes"
            )
        if self.api_retry_max_delay_seconds < self.api_retry_base_delay_seconds:
            raise ValueError(
                "api_retry_max_delay_seconds must be >= api_retry_base_delay_seconds"
            )
        return self

    @property
    def has_api_key(self) -> bool:
        """Return True when a non-blank API key is configured."""
        return self.get_api_key_value() is not None

    def get_api_key_value(self) -> str | None:
        """Return the raw API key string only when needed for HTTP headers."""
        if self.api_key is None:
            return None
        value = self.api_key.get_secret_value().strip()
        return value or None

    @property
    def has_database_url(self) -> bool:
        """Return True when a non-blank DATABASE_URL is configured."""
        return self.get_database_url_value() is not None

    def get_database_url_value(self) -> str | None:
        """Return raw DATABASE_URL only when initializing a storage backend."""
        if self.database_url is None:
            return None
        value = self.database_url.get_secret_value().strip()
        return value or None

    @property
    def has_llm_api_key(self) -> bool:
        """Return True when a non-blank LLM API key is configured."""
        return self.get_llm_api_key_value() is not None

    def get_llm_api_key_value(self) -> str | None:
        """Return the raw LLM API key string only when needed for HTTP Authorization headers."""
        if self.llm_api_key is None:
            return None
        value = self.llm_api_key.get_secret_value().strip()
        return value or None

    @property
    def has_llm_endpoint(self) -> bool:
        """Return True when both an OpenAI-compatible base URL and model name are configured."""
        return bool(self.llm_base_url and self.llm_model)

    def _safe_llm_base_url_for_repr(self) -> str:
        """Mask embedded userinfo passwords if a caller supplies one in llm_base_url."""
        if not self.llm_base_url:
            return ""
        parsed = urlsplit(self.llm_base_url)
        if parsed.password is None:
            return self.llm_base_url
        hostname = parsed.hostname or ""
        if ":" in hostname and not hostname.startswith("["):
            hostname = f"[{hostname}]"
        port_part = f":{parsed.port}" if parsed.port is not None else ""
        user_part = parsed.username or ""
        netloc = f"{user_part}:***@{hostname}{port_part}"
        return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))

    def __repr__(self) -> str:
        # Never expose api_key, llm_api_key, or database credentials in repr output or tracebacks.
        key_state = "SecretStr('**********')" if self.has_api_key else "None"
        db_url_state = "SecretStr('**********')" if self.has_database_url else "None"
        llm_key_state = "SecretStr('**********')" if self.has_llm_api_key else "None"
        return (
            "Settings("
            f"api_key={key_state}, "
            f"api_football_base_url={self.api_football_base_url!r}, "
            f"data_mode={self.data_mode!r}, "
            f"db_path={self.db_path!r}, "
            f"database_url={db_url_state}, "
            f"fixtures_dir={self.fixtures_dir!r}, "
            f"default_league_id={self.default_league_id!r}, "
            f"default_seasons={self.default_seasons!r}, "
            f"very_small_sample_minutes={self.very_small_sample_minutes!r}, "
            f"small_sample_minutes={self.small_sample_minutes!r}, "
            f"llm_provider={self.llm_provider!r}, "
            f"llm_base_url={self._safe_llm_base_url_for_repr()!r}, "
            f"llm_api_key={llm_key_state}, "
            f"llm_model={self.llm_model!r}"
            ")"
        )

    def __str__(self) -> str:
        return self.__repr__()


def _parse_seasons(raw_value: str | None) -> tuple[int, ...]:
    if raw_value is None or not raw_value.strip():
        return DEFAULT_SEASONS
    parsed: list[int] = []
    for chunk in raw_value.split(","):
        token = chunk.strip()
        if not token:
            continue
        parsed.append(int(token))
    if not parsed:
        return DEFAULT_SEASONS
    return tuple(parsed)


def _parse_positive_int(raw_value: str | None, default: int, name: str) -> int:
    if raw_value is None or not raw_value.strip():
        return default
    value = int(raw_value.strip())
    if value <= 0:
        raise ValueError(f"{name} must be positive, got {value}")
    return value


def _parse_non_negative_int(raw_value: str | None, default: int, name: str) -> int:
    if raw_value is None or not raw_value.strip():
        return default
    value = int(raw_value.strip())
    if value < 0:
        raise ValueError(f"{name} must be non-negative, got {value}")
    return value


def _parse_positive_float(raw_value: str | None, default: float, name: str) -> float:
    if raw_value is None or not raw_value.strip():
        return default
    value = float(raw_value.strip())
    if value <= 0:
        raise ValueError(f"{name} must be positive, got {value}")
    return value


def _parse_non_negative_float(raw_value: str | None, default: float, name: str) -> float:
    if raw_value is None or not raw_value.strip():
        return default
    value = float(raw_value.strip())
    if value < 0:
        raise ValueError(f"{name} must be non-negative, got {value}")
    return value


def _parse_bool(raw_value: str | None, default: bool, name: str) -> bool:
    if raw_value is None or not raw_value.strip():
        return default
    normalized = raw_value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean value, got {raw_value!r}")


def _resolve_path(raw_value: str | None, default: Path) -> Path:
    if raw_value is None or not raw_value.strip():
        return default
    candidate = Path(raw_value.strip())
    if candidate.is_absolute():
        return candidate
    # Align repo-root-relative paths (e.g. "backend/data/scoutlens.db") regardless of cwd.
    if candidate.parts and candidate.parts[0] == "backend":
        return REPO_ROOT / candidate
    return candidate


def get_settings(env_file: Path | None = None, *, use_dotenv: bool = True) -> Settings:
    """Load Settings from environment variables with optional .env fallback.

    Process environment variables take precedence over `.env`. If either
    `API_KEY` or `API_FOOTBALL_KEY` is explicitly defined in `os.environ`
    (even as an empty string), `.env` credential values are ignored so tests
    can deterministically force keyless execution.
    """
    if env_file is not None:
        resolved_env_file = env_file
    else:
        env_override = os.environ.get("SCOUTLENS_ENV_FILE")
        resolved_env_file = Path(env_override) if env_override else DEFAULT_ENV_FILE

    file_values: dict[str, str | None] = {}
    if use_dotenv and resolved_env_file.is_file():
        file_values = dict(dotenv_values(resolved_env_file))

    def _resolve_env(key: str) -> str | None:
        if key in os.environ:
            return os.environ[key]
        return file_values.get(key)

    # Resolve API_KEY primary, API_FOOTBALL_KEY fallback, respecting explicit env overrides.
    if "API_KEY" in os.environ or "API_FOOTBALL_KEY" in os.environ:
        raw_api_key = os.environ.get("API_KEY", "").strip() or os.environ.get(
            "API_FOOTBALL_KEY", ""
        ).strip()
    else:
        raw_api_key = (file_values.get("API_KEY") or "").strip() or (
            file_values.get("API_FOOTBALL_KEY") or ""
        ).strip()

    api_key = SecretStr(raw_api_key) if raw_api_key else None

    raw_mode = (_resolve_env("SCOUTLENS_DATA_MODE") or "auto").strip().lower()
    if raw_mode not in _VALID_DATA_MODES:
        raise ValueError(
            f"Invalid SCOUTLENS_DATA_MODE={raw_mode!r}; expected one of {sorted(_VALID_DATA_MODES)}"
        )
    data_mode: DataMode = raw_mode  # type: ignore[assignment]

    db_path = _resolve_path(_resolve_env("SCOUTLENS_DB_PATH"), DEFAULT_DB_PATH)
    raw_database_url = (_resolve_env("DATABASE_URL") or "").strip()
    database_url = SecretStr(raw_database_url) if raw_database_url else None
    fixtures_dir = _resolve_path(_resolve_env("SCOUTLENS_FIXTURES_DIR"), DEFAULT_FIXTURES_DIR)
    base_url = (_resolve_env("API_FOOTBALL_BASE_URL") or DEFAULT_API_BASE_URL).strip()
    default_league_id = _parse_positive_int(
        _resolve_env("SCOUTLENS_DEFAULT_LEAGUE_ID"),
        DEFAULT_LEAGUE_ID,
        "SCOUTLENS_DEFAULT_LEAGUE_ID",
    )
    default_seasons = _parse_seasons(_resolve_env("SCOUTLENS_DEFAULT_SEASONS"))
    very_small_minutes = _parse_positive_int(
        _resolve_env("SCOUTLENS_VERY_SMALL_SAMPLE_MINUTES"),
        VERY_SMALL_SAMPLE_MINUTES,
        "SCOUTLENS_VERY_SMALL_SAMPLE_MINUTES",
    )
    small_minutes = _parse_positive_int(
        _resolve_env("SCOUTLENS_SMALL_SAMPLE_MINUTES"),
        SMALL_SAMPLE_MINUTES,
        "SCOUTLENS_SMALL_SAMPLE_MINUTES",
    )
    rate_limit_enabled = _parse_bool(
        _resolve_env("SCOUTLENS_RATE_LIMIT_ENABLED"),
        True,
        "SCOUTLENS_RATE_LIMIT_ENABLED",
    )
    rate_limit_per_minute = _parse_positive_int(
        _resolve_env("SCOUTLENS_RATE_LIMIT_PER_MINUTE"),
        DEFAULT_RATE_LIMIT_PER_MINUTE,
        "SCOUTLENS_RATE_LIMIT_PER_MINUTE",
    )
    rate_limit_window_seconds = _parse_positive_int(
        _resolve_env("SCOUTLENS_RATE_LIMIT_WINDOW_SECONDS"),
        DEFAULT_RATE_LIMIT_WINDOW_SECONDS,
        "SCOUTLENS_RATE_LIMIT_WINDOW_SECONDS",
    )
    api_max_retries = _parse_non_negative_int(
        _resolve_env("SCOUTLENS_API_MAX_RETRIES"),
        DEFAULT_API_MAX_RETRIES,
        "SCOUTLENS_API_MAX_RETRIES",
    )
    api_retry_base_delay_seconds = _parse_positive_float(
        _resolve_env("SCOUTLENS_API_RETRY_BASE_DELAY_SECONDS"),
        DEFAULT_API_RETRY_BASE_DELAY_SECONDS,
        "SCOUTLENS_API_RETRY_BASE_DELAY_SECONDS",
    )
    api_retry_max_delay_seconds = _parse_positive_float(
        _resolve_env("SCOUTLENS_API_RETRY_MAX_DELAY_SECONDS"),
        DEFAULT_API_RETRY_MAX_DELAY_SECONDS,
        "SCOUTLENS_API_RETRY_MAX_DELAY_SECONDS",
    )
    max_pages_per_query = _parse_positive_int(
        _resolve_env("SCOUTLENS_API_MAX_PAGES"),
        DEFAULT_API_MAX_PAGES,
        "SCOUTLENS_API_MAX_PAGES",
    )
    api_page_delay_seconds = _parse_non_negative_float(
        _resolve_env("SCOUTLENS_API_PAGE_DELAY_SECONDS"),
        DEFAULT_API_PAGE_DELAY_SECONDS,
        "SCOUTLENS_API_PAGE_DELAY_SECONDS",
    )
    cache_ttl_active_season_seconds = _parse_non_negative_int(
        _resolve_env("SCOUTLENS_CACHE_TTL_ACTIVE_SEASON_SECONDS"),
        DEFAULT_CACHE_TTL_ACTIVE_SEASON_SECONDS,
        "SCOUTLENS_CACHE_TTL_ACTIVE_SEASON_SECONDS",
    )
    cache_ttl_completed_season_seconds = _parse_non_negative_int(
        _resolve_env("SCOUTLENS_CACHE_TTL_COMPLETED_SEASON_SECONDS"),
        DEFAULT_CACHE_TTL_COMPLETED_SEASON_SECONDS,
        "SCOUTLENS_CACHE_TTL_COMPLETED_SEASON_SECONDS",
    )
    auto_fallback_cooldown_seconds = _parse_non_negative_int(
        _resolve_env("SCOUTLENS_AUTO_FALLBACK_COOLDOWN_SECONDS"),
        DEFAULT_AUTO_FALLBACK_COOLDOWN_SECONDS,
        "SCOUTLENS_AUTO_FALLBACK_COOLDOWN_SECONDS",
    )
    raw_soccerdata_league = _resolve_env("SCOUTLENS_SOCCERDATA_LEAGUE")
    soccerdata_league = (
        DEFAULT_SOCCERDATA_LEAGUE if raw_soccerdata_league is None else raw_soccerdata_league
    )
    soccerdata_cache_dir = _resolve_path(
        _resolve_env("SCOUTLENS_SOCCERDATA_CACHE_DIR"),
        DEFAULT_SOCCERDATA_CACHE_DIR,
    )
    soccerdata_no_store = _parse_bool(
        _resolve_env("SCOUTLENS_SOCCERDATA_NO_STORE"),
        DEFAULT_SOCCERDATA_NO_STORE,
        "SCOUTLENS_SOCCERDATA_NO_STORE",
    )
    soccerdata_enable_understat = _parse_bool(
        _resolve_env("SCOUTLENS_SOCCERDATA_ENABLE_UNDERSTAT"),
        DEFAULT_SOCCERDATA_ENABLE_UNDERSTAT,
        "SCOUTLENS_SOCCERDATA_ENABLE_UNDERSTAT",
    )

    # Resolve SCOUTLENS_LLM_API_KEY primary, LLM_API_KEY fallback, respecting explicit env overrides.
    if "SCOUTLENS_LLM_API_KEY" in os.environ or "LLM_API_KEY" in os.environ:
        raw_llm_api_key = os.environ.get("SCOUTLENS_LLM_API_KEY", "").strip() or os.environ.get(
            "LLM_API_KEY", ""
        ).strip()
    else:
        raw_llm_api_key = (file_values.get("SCOUTLENS_LLM_API_KEY") or "").strip() or (
            file_values.get("LLM_API_KEY") or ""
        ).strip()
    llm_api_key = SecretStr(raw_llm_api_key) if raw_llm_api_key else None

    raw_llm_provider = (
        (_resolve_env("SCOUTLENS_LLM_PROVIDER") or DEFAULT_LLM_PROVIDER).strip().lower()
    )
    if raw_llm_provider not in _VALID_LLM_PROVIDERS:
        raise ValueError(
            f"Invalid SCOUTLENS_LLM_PROVIDER={raw_llm_provider!r}; "
            f"expected one of {sorted(_VALID_LLM_PROVIDERS)}"
        )
    llm_provider: LlmProvider = raw_llm_provider  # type: ignore[assignment]
    llm_base_url = (_resolve_env("SCOUTLENS_LLM_BASE_URL") or DEFAULT_LLM_BASE_URL).strip()
    llm_model = (_resolve_env("SCOUTLENS_LLM_MODEL") or DEFAULT_LLM_MODEL).strip()
    llm_timeout_seconds = _parse_positive_float(
        _resolve_env("SCOUTLENS_LLM_TIMEOUT_SECONDS"),
        DEFAULT_LLM_TIMEOUT_SECONDS,
        "SCOUTLENS_LLM_TIMEOUT_SECONDS",
    )
    llm_max_tokens = _parse_positive_int(
        _resolve_env("SCOUTLENS_LLM_MAX_TOKENS"),
        DEFAULT_LLM_MAX_TOKENS,
        "SCOUTLENS_LLM_MAX_TOKENS",
    )
    ai_cache_ttl_seconds = _parse_non_negative_int(
        _resolve_env("SCOUTLENS_AI_CACHE_TTL_SECONDS"),
        DEFAULT_AI_CACHE_TTL_SECONDS,
        "SCOUTLENS_AI_CACHE_TTL_SECONDS",
    )
    ai_rate_limit_per_minute = _parse_positive_int(
        _resolve_env("SCOUTLENS_AI_RATE_LIMIT_PER_MINUTE"),
        DEFAULT_AI_RATE_LIMIT_PER_MINUTE,
        "SCOUTLENS_AI_RATE_LIMIT_PER_MINUTE",
    )

    log_level = (_resolve_env("SCOUTLENS_LOG_LEVEL") or DEFAULT_LOG_LEVEL).strip().upper()
    log_format_raw = (_resolve_env("SCOUTLENS_LOG_FORMAT") or DEFAULT_LOG_FORMAT).strip().lower()
    if log_format_raw not in _VALID_LOG_FORMATS:
        raise ValueError(
            f"Invalid SCOUTLENS_LOG_FORMAT={log_format_raw!r}; expected one of {sorted(_VALID_LOG_FORMATS)}"
        )
    log_format: LogFormat = log_format_raw  # type: ignore[assignment]

    return Settings(
        api_key=api_key,
        api_football_base_url=base_url,
        data_mode=data_mode,
        db_path=db_path,
        database_url=database_url,
        fixtures_dir=fixtures_dir,
        default_league_id=default_league_id,
        default_seasons=default_seasons,
        very_small_sample_minutes=very_small_minutes,
        small_sample_minutes=small_minutes,
        rate_limit_enabled=rate_limit_enabled,
        rate_limit_per_minute=rate_limit_per_minute,
        rate_limit_window_seconds=rate_limit_window_seconds,
        api_max_retries=api_max_retries,
        api_retry_base_delay_seconds=api_retry_base_delay_seconds,
        api_retry_max_delay_seconds=api_retry_max_delay_seconds,
        max_pages_per_query=max_pages_per_query,
        api_page_delay_seconds=api_page_delay_seconds,
        cache_ttl_active_season_seconds=cache_ttl_active_season_seconds,
        cache_ttl_completed_season_seconds=cache_ttl_completed_season_seconds,
        auto_fallback_cooldown_seconds=auto_fallback_cooldown_seconds,
        soccerdata_league=soccerdata_league,
        soccerdata_cache_dir=soccerdata_cache_dir,
        soccerdata_no_store=soccerdata_no_store,
        soccerdata_enable_understat=soccerdata_enable_understat,
        llm_provider=llm_provider,
        llm_base_url=llm_base_url,
        llm_api_key=llm_api_key,
        llm_model=llm_model,
        llm_timeout_seconds=llm_timeout_seconds,
        llm_max_tokens=llm_max_tokens,
        ai_cache_ttl_seconds=ai_cache_ttl_seconds,
        ai_rate_limit_per_minute=ai_rate_limit_per_minute,
        log_level=log_level,
        log_format=log_format,
    )


@lru_cache(maxsize=1)
def get_cached_settings() -> Settings:
    """Return a cached Settings instance for dependency injection."""
    return get_settings()

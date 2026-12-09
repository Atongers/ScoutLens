"""Offline tests for structured logging, secret redaction, request tracing, and /api/health."""

from __future__ import annotations

import io
import json
import logging
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_FIXTURES_DIR, Settings, get_settings
from app.main import create_app
from app.observability import configure_logging, redact_log_text
from app.version import FALLBACK_APP_VERSION, get_app_version


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "data_mode": "fixture",
        "db_path": tmp_path / "obs_test.db",
        "fixtures_dir": DEFAULT_FIXTURES_DIR,
    }
    values.update(overrides)
    return Settings(**values)


def test_dynamic_version_resolution_and_openapi_sync(tmp_path: Path) -> None:
    assert get_app_version() == "0.4.0"
    missing_pyproject = tmp_path / "missing_pyproject.toml"
    # Test explicit missing path falls back safely when a custom path does not exist.
    assert get_app_version(missing_pyproject) == FALLBACK_APP_VERSION

    custom_pyproject = tmp_path / "pyproject.toml"
    custom_pyproject.write_text('[project]\nname = "demo"\nversion = "9.8.7"\n', encoding="utf-8")
    assert get_app_version(custom_pyproject) == "9.8.7"

    app = create_app(_settings(tmp_path))
    assert app.version == "0.4.0"
    with TestClient(app) as client:
        openapi = client.get("/openapi.json")
        assert openapi.status_code == 200
        assert openapi.json()["info"]["version"] == "0.4.0"


def test_logging_settings_env_parsing_and_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("", encoding="utf-8")
    monkeypatch.setenv("SCOUTLENS_LOG_LEVEL", "debug")
    monkeypatch.setenv("SCOUTLENS_LOG_FORMAT", "text")

    settings = get_settings(env_file=env_file, use_dotenv=False)
    assert settings.log_level == "DEBUG"
    assert settings.log_format == "text"

    monkeypatch.setenv("SCOUTLENS_LOG_LEVEL", "TRACE")
    with pytest.raises(ValueError, match="log_level"):
        get_settings(env_file=env_file, use_dotenv=False)

    monkeypatch.setenv("SCOUTLENS_LOG_LEVEL", "INFO")
    monkeypatch.setenv("SCOUTLENS_LOG_FORMAT", "xml")
    with pytest.raises(ValueError, match="SCOUTLENS_LOG_FORMAT"):
        get_settings(env_file=env_file, use_dotenv=False)


def test_structured_json_and_text_logging_redact_secrets_and_tracebacks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret_api_key = "supersecretapikey1234567890abcdef"
    secret_alt_key = "altkey9876543210fedcba9876543210"
    secret_db_pass = "pgSuperSecretPass99"
    secret_db_url = f"postgresql://scoutlens:{secret_db_pass}@db.internal:5432/scoutlens"

    monkeypatch.setenv("API_KEY", secret_api_key)
    monkeypatch.setenv("API_FOOTBALL_KEY", secret_alt_key)
    monkeypatch.setenv("DATABASE_URL", secret_db_url)

    json_stream = io.StringIO()
    json_settings = _settings(
        tmp_path,
        api_key=secret_api_key,
        database_url=secret_db_url,
        log_level="INFO",
        log_format="json",
    )
    app_logger = configure_logging(json_settings, stream=json_stream)
    test_logger = logging.getLogger("app.tests.redaction")

    test_logger.info(
        "Request failed with API_KEY=%s x-apisports-key: %s alt=%s db=%s",
        secret_api_key,
        "inline-header-token",
        secret_alt_key,
        secret_db_url,
    )
    try:
        raise RuntimeError(
            f"Upstream error using key={secret_api_key} and x-apisports-key={secret_alt_key} db={secret_db_url}"
        )
    except RuntimeError:
        test_logger.exception("Unhandled exception while calling upstream")

    raw_json_lines = [line for line in json_stream.getvalue().splitlines() if line.strip()]
    assert len(raw_json_lines) == 2

    first_entry = json.loads(raw_json_lines[0])
    second_entry = json.loads(raw_json_lines[1])
    for entry in (first_entry, second_entry):
        assert {"timestamp", "level", "logger", "message"}.issubset(entry.keys())
        assert entry["timestamp"].endswith("Z")

    assert "exception" in second_entry
    full_json_dump = json_stream.getvalue()
    for leaked in (secret_api_key, secret_alt_key, secret_db_pass, "inline-header-token"):
        assert leaked not in full_json_dump
    assert "***" in full_json_dump

    # Text format also emits redacted structured single-line logs.
    text_stream = io.StringIO()
    text_settings = _settings(
        tmp_path,
        api_key=secret_api_key,
        log_level="INFO",
        log_format="text",
    )
    configure_logging(text_settings, stream=text_stream)
    test_logger.warning("Header x-apisports-key: %s leaked?", secret_api_key)
    text_output = text_stream.getvalue()
    assert secret_api_key not in text_output
    assert "app.tests.redaction" in text_output
    assert "***" in text_output
    assert len(app_logger.handlers) >= 1

    # Helper directly preserves hyphenated UUID request IDs while masking 32-char hex API tokens.
    sample_uuid = "123e4567-e89b-12d3-a456-426614174000"
    assert sample_uuid in redact_log_text(f"request_id={sample_uuid}")


def test_request_tracing_middleware_headers_and_structured_http_logs(tmp_path: Path) -> None:
    stream = io.StringIO()
    settings = _settings(
        tmp_path,
        rate_limit_enabled=True,
        rate_limit_per_minute=3,
        rate_limit_window_seconds=60,
        log_format="json",
    )
    app = create_app(settings)
    configure_logging(settings, stream=stream)

    with TestClient(app) as client:
        # 1. Generates valid UUID when no X-Request-ID header is sent
        resp_auto = client.get("/api/health")
        assert resp_auto.status_code == 200
        auto_id = resp_auto.headers.get("x-request-id")
        assert auto_id is not None
        assert str(uuid.UUID(auto_id)) == auto_id

        # 2. Propagates valid caller X-Request-ID
        caller_id = "trace-req-001.alpha"
        resp_custom = client.get("/api/health", headers={"X-Request-ID": caller_id})
        assert resp_custom.status_code == 200
        assert resp_custom.headers.get("x-request-id") == caller_id

        # 3. Replaces unsafe/invalid caller X-Request-ID on 404 before rate limit triggers
        resp_unsafe = client.get("/api/nonexistent", headers={"X-Request-ID": "bad id/with spaces"})
        assert resp_unsafe.status_code == 404
        replaced_id = resp_unsafe.headers.get("x-request-id")
        assert replaced_id is not None and replaced_id != "bad id/with spaces"
        assert str(uuid.UUID(replaced_id)) == replaced_id

        # 4. Emits X-Request-ID on 429 rate-limit response and on CORS OPTIONS preflight
        resp_limited = client.get("/api/health", headers={"X-Request-ID": "trace-limit-429"})
        assert resp_limited.status_code == 429
        assert resp_limited.headers.get("x-request-id") == "trace-limit-429"

        preflight = client.options(
            "/api/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
                "X-Request-ID": "cors-preflight-1",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("x-request-id") == "cors-preflight-1"

    http_entries = [
        json.loads(line)
        for line in stream.getvalue().splitlines()
        if line.strip() and json.loads(line).get("logger") == "app.http"
    ]
    assert len(http_entries) == 5
    by_req_id = {entry["request_id"]: entry for entry in http_entries}
    assert by_req_id[auto_id]["status_code"] == 200
    assert by_req_id[caller_id]["path"] == "/api/health"
    assert by_req_id["trace-limit-429"]["status_code"] == 429
    assert by_req_id[replaced_id]["status_code"] == 404
    assert by_req_id["cors-preflight-1"]["method"] == "OPTIONS"
    for entry in http_entries:
        assert isinstance(entry["duration_ms"], float) and entry["duration_ms"] >= 0.0


def test_health_observability_counters_and_freshness_track_cache_activity(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    with TestClient(app) as client:
        before = client.get("/api/health").json()
        assert {"status", "mode", "cache_ready", "version", "observability"}.issubset(before.keys())
        obs_before = before["observability"]
        assert obs_before["storage_backend"] == "sqlite"
        assert obs_before["stale_hits"] == 0
        assert obs_before["latest_ingestion_at"] is not None
        assert set(obs_before["seasons_freshness"].keys()) == {"2025", "2026"}

        search_resp = client.get("/api/players/search", params={"league_id": 140, "season": 2026})
        assert search_resp.status_code == 200
        comps_resp = client.get("/api/competitions")
        assert comps_resp.status_code == 200
        comps_cached = client.get("/api/competitions")
        assert comps_cached.status_code == 200

        after = client.get("/api/health").json()
        obs_after = after["observability"]
        assert obs_after["cache_hits"] > obs_before["cache_hits"]
        assert obs_after["cache_misses"] >= 1

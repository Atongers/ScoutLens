"""Offline unit tests for Phase 6 AI config, schemas, and LLM secret redaction."""

from __future__ import annotations

import io
import json
import logging
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import (
    DEFAULT_AI_CACHE_TTL_SECONDS,
    DEFAULT_AI_RATE_LIMIT_PER_MINUTE,
    DEFAULT_FIXTURES_DIR,
    DEFAULT_LLM_MAX_TOKENS,
    DEFAULT_LLM_TIMEOUT_SECONDS,
    Settings,
    get_settings,
)
from app.observability import configure_logging, redact_log_text
from app.schemas import (
    AiCitation,
    AiClaim,
    AiProvenance,
    AiScoutingReportResponse,
    AiScoutingSections,
    AiSummaryRequest,
    ReliabilityMetadata,
)


def _clear_llm_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "SCOUTLENS_LLM_PROVIDER",
        "SCOUTLENS_LLM_BASE_URL",
        "SCOUTLENS_LLM_API_KEY",
        "LLM_API_KEY",
        "SCOUTLENS_LLM_MODEL",
        "SCOUTLENS_LLM_TIMEOUT_SECONDS",
        "SCOUTLENS_LLM_MAX_TOKENS",
        "SCOUTLENS_AI_CACHE_TTL_SECONDS",
        "SCOUTLENS_AI_RATE_LIMIT_PER_MINUTE",
    ):
        monkeypatch.delenv(key, raising=False)


def _sample_reliability(*, minutes_played: int | None = 1800) -> ReliabilityMetadata:
    return ReliabilityMetadata(
        fetched_at="2026-12-29T10:00:00Z",
        source="local-fixture",
        is_cached=True,
        is_stale=False,
        completeness_ratio=0.95,
        missing_fields=[],
        validation_warnings=[],
        minutes_played=minutes_played,
        sample_tier="zero_minutes" if (minutes_played is None or minutes_played <= 0) else "sufficient",
        small_sample_warning=(
            "Player has zero recorded minutes."
            if (minutes_played is None or minutes_played <= 0)
            else None
        ),
        peer_group_size=12,
    )


def test_llm_settings_defaults_and_env_parsing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_llm_env(monkeypatch)
    empty_env = tmp_path / ".env"
    empty_env.write_text("", encoding="utf-8")

    defaults = get_settings(env_file=empty_env, use_dotenv=False)
    assert defaults.llm_provider == "auto"
    assert defaults.llm_base_url == ""
    assert defaults.llm_model == ""
    assert defaults.has_llm_api_key is False
    assert defaults.has_llm_endpoint is False
    assert defaults.llm_timeout_seconds == DEFAULT_LLM_TIMEOUT_SECONDS
    assert defaults.llm_max_tokens == DEFAULT_LLM_MAX_TOKENS
    assert defaults.ai_cache_ttl_seconds == DEFAULT_AI_CACHE_TTL_SECONDS
    assert defaults.ai_rate_limit_per_minute == DEFAULT_AI_RATE_LIMIT_PER_MINUTE

    monkeypatch.setenv("SCOUTLENS_LLM_PROVIDER", "OPENAI_COMPAT")
    monkeypatch.setenv("SCOUTLENS_LLM_BASE_URL", "https://api.example.com/v1///")
    monkeypatch.setenv("SCOUTLENS_LLM_API_KEY", "  sk-primary-secret-token  ")
    monkeypatch.setenv("SCOUTLENS_LLM_MODEL", "  gpt-test-mini  ")
    monkeypatch.setenv("SCOUTLENS_LLM_TIMEOUT_SECONDS", "12.5")
    monkeypatch.setenv("SCOUTLENS_LLM_MAX_TOKENS", "512")
    monkeypatch.setenv("SCOUTLENS_AI_CACHE_TTL_SECONDS", "0")
    monkeypatch.setenv("SCOUTLENS_AI_RATE_LIMIT_PER_MINUTE", "7")

    parsed = get_settings(env_file=empty_env, use_dotenv=False)
    assert parsed.llm_provider == "openai_compat"
    assert parsed.llm_base_url == "https://api.example.com/v1"
    assert parsed.llm_model == "gpt-test-mini"
    assert parsed.has_llm_api_key is True
    assert parsed.has_llm_endpoint is True
    assert parsed.get_llm_api_key_value() == "sk-primary-secret-token"
    assert parsed.llm_timeout_seconds == 12.5
    assert parsed.llm_max_tokens == 512
    assert parsed.ai_cache_ttl_seconds == 0
    assert parsed.ai_rate_limit_per_minute == 7


def test_llm_settings_allow_empty_endpoint_for_graceful_fallback() -> None:
    settings = Settings(
        data_mode="fixture",
        fixtures_dir=DEFAULT_FIXTURES_DIR,
        llm_provider="openai_compat",
        llm_base_url="",
        llm_model="",
        llm_api_key=None,
    )
    assert settings.llm_provider == "openai_compat"
    assert settings.has_llm_endpoint is False
    assert settings.has_llm_api_key is False


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    [
        ("llm_provider", "anthropic_only"),
        ("llm_base_url", "ftp://example.com/v1"),
        ("llm_base_url", "not-a-url"),
        ("llm_timeout_seconds", 0.0),
        ("llm_timeout_seconds", -2.5),
        ("llm_max_tokens", 0),
        ("llm_max_tokens", -10),
        ("ai_cache_ttl_seconds", -1),
        ("ai_rate_limit_per_minute", 0),
    ],
)
def test_llm_settings_validation_rejects_invalid_values(
    field_name: str,
    bad_value: object,
) -> None:
    with pytest.raises(ValidationError):
        Settings(data_mode="fixture", **{field_name: bad_value})


def test_llm_env_validation_rejects_invalid_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_llm_env(monkeypatch)
    empty_env = tmp_path / ".env"
    empty_env.write_text("", encoding="utf-8")
    monkeypatch.setenv("SCOUTLENS_LLM_PROVIDER", "invalid_mode")

    with pytest.raises(ValueError, match="SCOUTLENS_LLM_PROVIDER"):
        get_settings(env_file=empty_env, use_dotenv=False)


def test_llm_api_key_fallback_override_and_repr_redaction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_llm_env(monkeypatch)
    dotenv_file = tmp_path / ".env"
    dotenv_file.write_text(
        "SCOUTLENS_LLM_API_KEY=sk-from-dotenv\nLLM_API_KEY=sk-fallback-dotenv\n",
        encoding="utf-8",
    )

    from_dotenv = get_settings(env_file=dotenv_file, use_dotenv=True)
    assert from_dotenv.get_llm_api_key_value() == "sk-from-dotenv"

    # Explicit LLM_API_KEY in os.environ overrides dotenv SCOUTLENS_LLM_API_KEY.
    monkeypatch.setenv("LLM_API_KEY", "sk-from-env-fallback")
    from_fallback = get_settings(env_file=dotenv_file, use_dotenv=True)
    assert from_fallback.get_llm_api_key_value() == "sk-from-env-fallback"

    # Explicit empty SCOUTLENS_LLM_API_KEY suppresses dotenv credentials for offline tests.
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("SCOUTLENS_LLM_API_KEY", "")
    keyless = get_settings(env_file=dotenv_file, use_dotenv=True)
    assert keyless.has_llm_api_key is False
    assert keyless.get_llm_api_key_value() is None

    secret_settings = Settings(
        data_mode="fixture",
        llm_provider="openai_compat",
        llm_base_url="https://user:urlsecret@api.example.com/v1",
        llm_api_key="sk-must-never-leak",
        llm_model="test-model",
    )
    rendered_repr = repr(secret_settings)
    rendered_str = str(secret_settings)
    for text in (rendered_repr, rendered_str):
        assert "sk-must-never-leak" not in text
        assert "urlsecret" not in text
        assert "SecretStr('**********')" in text


def test_ai_schemas_round_trip_and_zero_vs_none_semantics() -> None:
    req = AiSummaryRequest()
    assert req.force_refresh is False
    with pytest.raises(ValidationError):
        AiSummaryRequest(force_refresh=False, unexpected_field="nope")

    with pytest.raises(ValidationError):
        AiClaim(text="   ", citations=["goals_total"])
    with pytest.raises(ValidationError):
        AiClaim(text="Valid statement.", citations=["   "])
    with pytest.raises(ValidationError):
        AiCitation(
            key=" ",
            label="Goals",
            category="Attacking",
            source_section="metrics",
        )

    report = AiScoutingReportResponse(
        player_id=10,
        player_name="Test Player",
        selected_season=2026,
        selected_team_id=529,
        selected_team_name="Barcelona",
        league_id=140,
        league_name="La Liga",
        position_group="Attacker",
        available=True,
        sections=AiScoutingSections(
            executive_summary=[
                AiClaim(
                    text="Recorded 0 goals and unreported expected assists.",
                    citations=["goals_total", "xa"],
                )
            ],
            strengths=[],
            risks=[],
            role_fit=[],
        ),
        citations={
            "goals_total": AiCitation(
                key="goals_total",
                label="Goals",
                category="Attacking",
                source_section="metrics",
                raw_value=0,
                per_90=0.0,
                percentile=12.5,
            ),
            "xa": AiCitation(
                key="xa",
                label="xA",
                category="Expected",
                source_section="metrics",
                raw_value=None,
                per_90=None,
                percentile=None,
            ),
        },
        provenance=AiProvenance(
            provider="template",
            model="deterministic-v1",
            prompt_version="v1",
            context_hash="abc123",
            generation_mode="template",
            verification_status="verified",
            is_cached=False,
            generated_at="2026-12-29T10:00:00Z",
        ),
        reliability=_sample_reliability(minutes_played=1800),
        warnings=[],
        disclaimer="Generated from verified ScoutLens analytics only.",
    )
    payload = report.model_dump_json()
    restored = AiScoutingReportResponse.model_validate_json(payload)
    assert restored.citations["goals_total"].raw_value == 0
    assert restored.citations["goals_total"].raw_value is not None
    assert restored.citations["goals_total"].per_90 == 0.0
    assert restored.citations["xa"].raw_value is None
    assert restored.citations["xa"].per_90 is None

    zero_min_report = AiScoutingReportResponse(
        player_id=11,
        player_name="Zero Minute Player",
        selected_season=2026,
        selected_team_id=529,
        selected_team_name="Barcelona",
        league_id=140,
        league_name="La Liga",
        position_group="Defender",
        available=False,
        unavailable_reason="zero_minutes",
        sections=None,
        citations={},
        provenance=AiProvenance(
            provider="template",
            model="deterministic-v1",
            prompt_version="v1",
            context_hash="def456",
            generation_mode="unavailable",
            verification_status="skipped_zero_minutes",
            is_cached=False,
            generated_at="2026-12-29T10:00:00Z",
        ),
        reliability=_sample_reliability(minutes_played=0),
        warnings=["zero_minutes"],
        disclaimer="Insufficient minutes for AI scouting report.",
    )
    assert zero_min_report.available is False
    assert zero_min_report.sections is None
    assert zero_min_report.reliability.minutes_played == 0


def test_logging_redacts_llm_keys_and_bearer_tokens_in_json_and_text(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primary_llm_key = "sk-proj-primary-llm-secret-XYZ123"
    fallback_llm_key = "sk-fallback-llm-secret-ABC789"
    bearer_token = "tok_live_bearer_secret_999"
    settings_only_key = "ollama-proxy-secret-555"

    monkeypatch.setenv("SCOUTLENS_LLM_API_KEY", primary_llm_key)
    monkeypatch.setenv("LLM_API_KEY", fallback_llm_key)

    json_stream = io.StringIO()
    json_settings = Settings(
        data_mode="fixture",
        db_path=tmp_path / "llm_redaction.db",
        llm_api_key=settings_only_key,
        log_level="INFO",
        log_format="json",
    )
    configure_logging(json_settings, stream=json_stream)
    logger = logging.getLogger("app.tests.ai_redaction")

    logger.info(
        "SCOUTLENS_LLM_API_KEY=%s LLM_API_KEY=%s headers={'Authorization': 'Bearer %s'}",
        primary_llm_key,
        fallback_llm_key,
        bearer_token,
        extra={"error": f"Authorization: Bearer {settings_only_key}"},
    )
    try:
        raise RuntimeError(f"LLM failed with Bearer {bearer_token} and key={settings_only_key}")
    except RuntimeError:
        logger.exception("AI provider failure")

    json_output = json_stream.getvalue()
    lines = [json.loads(line) for line in json_output.splitlines() if line.strip()]
    assert len(lines) == 2
    assert "exception" in lines[1]
    for leaked in (primary_llm_key, fallback_llm_key, bearer_token, settings_only_key):
        assert leaked not in json_output
    assert "***" in json_output

    text_stream = io.StringIO()
    text_settings = Settings(
        data_mode="fixture",
        db_path=tmp_path / "llm_redaction_text.db",
        llm_api_key=settings_only_key,
        log_level="INFO",
        log_format="text",
    )
    configure_logging(text_settings, stream=text_stream)
    logger.warning("Authorization: Bearer %s raw=%s", bearer_token, settings_only_key)
    text_output = text_stream.getvalue()
    assert bearer_token not in text_output
    assert settings_only_key not in text_output
    assert "***" in text_output

    # Helper preserves hyphenated UUID request IDs while redacting inline Bearer headers.
    sample_uuid = "123e4567-e89b-12d3-a456-426614174000"
    cleaned = redact_log_text(
        f"request_id={sample_uuid} Authorization: Bearer {bearer_token}"
    )
    assert sample_uuid in cleaned
    assert bearer_token not in cleaned
    assert "Bearer ***" in cleaned

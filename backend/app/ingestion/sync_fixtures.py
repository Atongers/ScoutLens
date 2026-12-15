"""Opt-in offline CLI utility to export validated API-Football-compatible fixtures via soccerdata."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app.config import (
    BACKEND_DIR,
    DEFAULT_LEAGUE_ID,
    DEFAULT_SEASONS,
    DEFAULT_SOCCERDATA_CACHE_DIR,
    DEFAULT_SOCCERDATA_LEAGUE,
)
from app.ingestion.base import utc_now_iso
from app.ingestion.exceptions import IngestionError, OptionalDependencyError
from app.ingestion.soccerdata_provider import SoccerDataProvider, format_soccerdata_season
from app.schemas.provider import DataSourceLiteral
from app.validation.pipeline import ValidationResult, validate_and_normalize_response

DEFAULT_SYNC_OUTPUT_DIR = BACKEND_DIR / "data" / "synced_fixtures"

_BLOCKING_WARNING_PREFIXES: tuple[str, ...] = (
    "duplicate_grain:",
    "inconsistent_",
    "negative_value:",
    "invalid_payload:",
    "rejected_",
)


class SyncValidationError(ValueError):
    """Raised when a synced fixture payload fails schema, grain, or invariant checks."""


class SyncFixtureReport(BaseModel):
    """Structured outcome emitted by CLI fixture synchronization."""

    league_id: int
    seasons: list[int]
    output_dir: str
    dry_run: bool
    files_written: list[str] = Field(default_factory=list)
    records_by_season: dict[str, int] = Field(default_factory=dict)
    warnings_by_season: dict[str, list[str]] = Field(default_factory=dict)


def validate_fixture_payload(
    payload: dict[str, Any],
    *,
    source: DataSourceLiteral = "soccerdata",
    fetched_at: str | None = None,
    allow_warnings: bool = False,
) -> ValidationResult:
    """Validate normalized records, grain uniqueness, and consistency invariants."""
    validation = validate_and_normalize_response(
        payload,
        source=source,
        fetched_at=fetched_at or utc_now_iso(),
    )
    if validation.rejected_count > 0:
        raise SyncValidationError(
            f"Fixture sync blocked: {validation.rejected_count} rejected player record(s) found."
        )
    if not validation.records:
        raise SyncValidationError("Fixture sync blocked: zero valid player records extracted.")

    seen_grains: set[tuple[int, int, int, int]] = set()
    for rec in validation.records:
        grain = (rec.player_id, rec.team_id, rec.league_id, rec.season)
        if grain in seen_grains:
            raise SyncValidationError(f"Fixture sync blocked: duplicate grain detected {grain}.")
        seen_grains.add(grain)

    if not allow_warnings:
        blocking = [
            warn
            for warn in validation.warnings
            if warn.startswith(_BLOCKING_WARNING_PREFIXES)
        ]
        if blocking:
            raise SyncValidationError(
                f"Fixture sync blocked by consistency/validation warnings: {', '.join(blocking)}"
            )

    return validation


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    """Write JSON atomically via a same-directory temp file so partial files never leak."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".{target.name}.{os.getpid()}.tmp"
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    try:
        tmp_path.write_text(serialized, encoding="utf-8")
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def sync_soccerdata_fixtures(
    *,
    league_id: int = DEFAULT_LEAGUE_ID,
    seasons: Sequence[int] = DEFAULT_SEASONS,
    output_dir: Path = DEFAULT_SYNC_OUTPUT_DIR,
    provider: SoccerDataProvider | None = None,
    soccerdata_league: str = DEFAULT_SOCCERDATA_LEAGUE,
    cache_dir: Path = DEFAULT_SOCCERDATA_CACHE_DIR,
    no_store: bool = False,
    enable_understat: bool = True,
    dry_run: bool = False,
    allow_warnings: bool = False,
) -> SyncFixtureReport:
    """Fetch via SoccerDataProvider, validate every season first, then write JSON fixtures."""
    normalized_seasons = tuple(sorted(set(int(s) for s in seasons)))
    if not normalized_seasons:
        raise ValueError("At least one season year must be specified.")
    for season in normalized_seasons:
        format_soccerdata_season(season)

    resolved_provider = provider or SoccerDataProvider(
        league=soccerdata_league,
        seasons=normalized_seasons,
        cache_dir=cache_dir,
        no_store=no_store,
        enable_understat=enable_understat,
        default_league_id=league_id,
    )

    leagues_resp = resolved_provider.fetch_leagues(league_id=league_id)
    leagues_payload = {
        **leagues_resp.payload,
        "parameters": {"id": str(league_id)},
    }
    if not leagues_payload.get("response"):
        raise SyncValidationError(
            f"Fixture sync blocked: league metadata missing for league_id={league_id}."
        )

    seasons_resp = resolved_provider.fetch_player_seasons()
    seasons_payload = {
        **seasons_resp.payload,
        "results": len(normalized_seasons),
        "response": list(normalized_seasons),
    }

    season_payloads: dict[int, dict[str, Any]] = {}
    records_by_season: dict[str, int] = {}
    warnings_by_season: dict[str, list[str]] = {}

    # Validate all requested seasons before touching disk so multi-season sync stays all-or-nothing.
    for season in normalized_seasons:
        players_resp = resolved_provider.fetch_players(league_id=league_id, season=season)
        validation = validate_fixture_payload(
            players_resp.payload,
            source="soccerdata",
            fetched_at=players_resp.fetched_at,
            allow_warnings=allow_warnings,
        )
        season_payloads[season] = players_resp.payload
        records_by_season[str(season)] = len(validation.records)
        warnings_by_season[str(season)] = list(validation.warnings)

    files_written: list[str] = []
    if not dry_run:
        output_dir.mkdir(parents=True, exist_ok=True)
        leagues_path = output_dir / f"leagues_{league_id}.json"
        seasons_path = output_dir / "players_seasons.json"
        _atomic_write_json(leagues_path, leagues_payload)
        files_written.append(str(leagues_path))
        _atomic_write_json(seasons_path, seasons_payload)
        files_written.append(str(seasons_path))
        for season in normalized_seasons:
            players_path = output_dir / f"players_{league_id}_{season}.json"
            _atomic_write_json(players_path, season_payloads[season])
            files_written.append(str(players_path))

    return SyncFixtureReport(
        league_id=league_id,
        seasons=list(normalized_seasons),
        output_dir=str(output_dir),
        dry_run=dry_run,
        files_written=files_written,
        records_by_season=records_by_season,
        warnings_by_season=warnings_by_season,
    )


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for opt-in soccerdata fixture synchronization."""
    parser = argparse.ArgumentParser(
        prog="python -m app.ingestion.sync_fixtures",
        description=(
            "Export validated API-Football-compatible JSON fixtures from soccerdata "
            "(FBref primary + optional Understat). Defaults output to a gitignored staging "
            "directory unless --output backend/fixtures is passed explicitly."
        ),
    )
    parser.add_argument(
        "--league",
        type=int,
        default=DEFAULT_LEAGUE_ID,
        help=f"Competition league ID (default: {DEFAULT_LEAGUE_ID}).",
    )
    parser.add_argument(
        "--seasons",
        type=int,
        nargs="+",
        default=list(DEFAULT_SEASONS),
        help="Season starting years to sync (default: 2025 2026).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_SYNC_OUTPUT_DIR,
        help=f"Output directory for JSON fixtures (default: {DEFAULT_SYNC_OUTPUT_DIR}).",
    )
    parser.add_argument(
        "--soccerdata-league",
        type=str,
        default=DEFAULT_SOCCERDATA_LEAGUE,
        help=f"soccerdata league key (default: {DEFAULT_SOCCERDATA_LEAGUE!r}).",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_SOCCERDATA_CACHE_DIR,
        help=f"soccerdata local cache directory (default: {DEFAULT_SOCCERDATA_CACHE_DIR}).",
    )
    parser.add_argument(
        "--no-store",
        action="store_true",
        help="Disable soccerdata local HTML/JSON caching on disk.",
    )
    parser.add_argument(
        "--no-understat",
        action="store_true",
        help="Disable Understat supplement/fallback during fixture sync.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate payloads without writing JSON files.",
    )
    parser.add_argument(
        "--allow-warnings",
        action="store_true",
        help="Allow writing fixtures even when non-rejected consistency warnings appear.",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    provider: SoccerDataProvider | None = None,
) -> int:
    """CLI entrypoint returning 0 on success, 1 on ingestion error, 2 on validation error."""
    parser = build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    try:
        report = sync_soccerdata_fixtures(
            league_id=args.league,
            seasons=args.seasons,
            output_dir=args.output,
            provider=provider,
            soccerdata_league=args.soccerdata_league,
            cache_dir=args.cache_dir,
            no_store=args.no_store,
            enable_understat=not args.no_understat,
            dry_run=args.dry_run,
            allow_warnings=args.allow_warnings,
        )
    except (OptionalDependencyError, IngestionError) as exc:
        print(f"Ingestion failed: {exc}", file=sys.stderr)
        return 1
    except (SyncValidationError, ValueError) as exc:
        print(f"Validation failed: {exc}", file=sys.stderr)
        return 2

    print(report.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

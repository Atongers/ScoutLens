"""Offline local JSON fixture provider mirroring API-Football v3 contracts."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from app.config import DEFAULT_FIXTURES_DIR
from app.ingestion.base import ProviderResponse, utc_now_iso
from app.ingestion.exceptions import FixtureNotFoundError

_SEASON_FILE_RE = re.compile(r"^players_(\d+)_(\d{4})\.json$")


def _fold_text(value: str | None) -> str:
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", value)
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return without_marks.casefold()


class LocalFixtureProvider:
    """Offline provider reading curated JSON fixtures from backend/fixtures/."""

    def __init__(self, fixtures_dir: Path | None = None) -> None:
        self.fixtures_dir = Path(fixtures_dir) if fixtures_dir is not None else DEFAULT_FIXTURES_DIR

    def _ensure_dir(self, endpoint: str) -> None:
        if not self.fixtures_dir.is_dir():
            raise FixtureNotFoundError(
                f"Fixtures directory does not exist: {self.fixtures_dir}",
                source="local-fixture",
                endpoint=endpoint,
            )

    def _load_json(self, path: Path, endpoint: str) -> dict[str, Any]:
        try:
            raw = path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except OSError as exc:
            raise FixtureNotFoundError(
                f"Unable to read fixture file {path}: {exc}",
                source="local-fixture",
                endpoint=endpoint,
            ) from exc
        except ValueError as exc:
            raise FixtureNotFoundError(
                f"Invalid JSON in fixture file {path}: {exc}",
                source="local-fixture",
                endpoint=endpoint,
            ) from exc

        if not isinstance(data, dict):
            raise FixtureNotFoundError(
                f"Fixture file {path} must contain a JSON object",
                source="local-fixture",
                endpoint=endpoint,
            )
        return data

    def fetch_leagues(
        self,
        league_id: int = 140,
        season: int | None = None,
    ) -> ProviderResponse:
        """Load competition and season metadata from local fixtures."""
        endpoint = "/leagues"
        self._ensure_dir(endpoint)
        target = self.fixtures_dir / f"leagues_{league_id}.json"
        params: dict[str, Any] = {"id": league_id}
        if season is not None:
            params["season"] = season

        if not target.is_file():
            payload: dict[str, Any] = {
                "get": "leagues",
                "parameters": params,
                "errors": [],
                "results": 0,
                "paging": {"current": 1, "total": 1},
                "response": [],
            }
            return ProviderResponse(
                payload=payload,
                source="local-fixture",
                fetched_at=utc_now_iso(),
                endpoint=endpoint,
                params=params,
            )

        payload = self._load_json(target, endpoint)
        if season is not None and isinstance(payload.get("response"), list):
            filtered_resp: list[dict[str, Any]] = []
            for item in payload["response"]:
                if not isinstance(item, dict):
                    continue
                seasons = [
                    s
                    for s in (item.get("seasons") or [])
                    if isinstance(s, dict) and s.get("year") == season
                ]
                copied = dict(item)
                copied["seasons"] = seasons
                filtered_resp.append(copied)
            payload = {
                **payload,
                "parameters": params,
                "results": len(filtered_resp),
                "response": filtered_resp,
            }

        return ProviderResponse(
            payload=payload,
            source="local-fixture",
            fetched_at=utc_now_iso(),
            endpoint=endpoint,
            params=params,
        )

    def fetch_player_seasons(
        self,
        player_id: int | None = None,
    ) -> ProviderResponse:
        """Load available seasons from players_seasons.json or fixture filenames."""
        endpoint = "/players/seasons"
        self._ensure_dir(endpoint)
        params: dict[str, Any] = {}
        if player_id is not None:
            params["player"] = player_id

        seasons_file = self.fixtures_dir / "players_seasons.json"
        if seasons_file.is_file():
            payload = self._load_json(seasons_file, endpoint)
            seasons = [int(y) for y in (payload.get("response") or [])]
        else:
            discovered: set[int] = set()
            for path in self.fixtures_dir.iterdir():
                match = _SEASON_FILE_RE.match(path.name)
                if match:
                    discovered.add(int(match.group(2)))
            seasons = sorted(discovered)
            payload = {
                "get": "players/seasons",
                "parameters": params,
                "errors": [],
                "results": len(seasons),
                "paging": {"current": 1, "total": 1},
                "response": seasons,
            }

        if player_id is not None:
            matching_seasons: set[int] = set()
            for path in sorted(self.fixtures_dir.glob("players_*_*.json")):
                match = _SEASON_FILE_RE.match(path.name)
                if not match:
                    continue
                season_year = int(match.group(2))
                if season_year not in seasons:
                    continue
                data = self._load_json(path, endpoint)
                for item in data.get("response") or []:
                    if isinstance(item, dict) and (item.get("player") or {}).get("id") == player_id:
                        matching_seasons.add(season_year)
                        break
            seasons = sorted(matching_seasons)

        out_payload = {
            **payload,
            "parameters": params,
            "results": len(seasons),
            "response": seasons,
        }
        return ProviderResponse(
            payload=out_payload,
            source="local-fixture",
            fetched_at=utc_now_iso(),
            endpoint=endpoint,
            params=params,
        )

    def fetch_players(
        self,
        league_id: int,
        season: int,
        search: str | None = None,
        player_id: int | None = None,
    ) -> ProviderResponse:
        """Load player-season fixtures with accent-folded substring search (supports <4 chars)."""
        endpoint = "/players"
        self._ensure_dir(endpoint)
        params: dict[str, Any] = {"league": league_id, "season": season}
        cleaned_search = search.strip() if search is not None else None
        if cleaned_search:
            params["search"] = cleaned_search
        if player_id is not None:
            params["id"] = player_id

        target = self.fixtures_dir / f"players_{league_id}_{season}.json"
        if not target.is_file():
            return ProviderResponse(
                payload={
                    "get": "players",
                    "parameters": params,
                    "errors": [],
                    "results": 0,
                    "paging": {"current": 1, "total": 1},
                    "response": [],
                },
                source="local-fixture",
                fetched_at=utc_now_iso(),
                endpoint=endpoint,
                params=params,
            )

        raw_payload = self._load_json(target, endpoint)
        items = list(raw_payload.get("response") or [])

        if player_id is not None:
            items = [
                item
                for item in items
                if isinstance(item, dict) and (item.get("player") or {}).get("id") == player_id
            ]

        if cleaned_search:
            folded_query = _fold_text(cleaned_search)
            matched: list[dict[str, Any]] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                player = item.get("player") or {}
                candidates = [
                    str(player.get("name") or ""),
                    str(player.get("firstname") or ""),
                    str(player.get("lastname") or ""),
                    f"{player.get('firstname') or ''} {player.get('lastname') or ''}".strip(),
                ]
                if any(folded_query in _fold_text(candidate) for candidate in candidates):
                    matched.append(item)
            items = matched

        filtered_payload = {
            "get": raw_payload.get("get", "players"),
            "parameters": params,
            "errors": [],
            "results": len(items),
            "paging": {"current": 1, "total": 1},
            "response": items,
        }
        return ProviderResponse(
            payload=filtered_payload,
            source="local-fixture",
            fetched_at=utc_now_iso(),
            endpoint=endpoint,
            params=params,
        )

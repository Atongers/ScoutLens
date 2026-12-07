"""Pytest configuration, strict milestone readiness gates, and hermetic offline fixtures."""

from __future__ import annotations

import importlib
import importlib.util
import os
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.e2e.helpers import find_free_port, resolve_node_tool

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"

REQUIRED_BACKEND_PACKAGES = ("fastapi", "pandas", "numpy", "mplsoccer", "httpx")
ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--allow-unbuilt",
        action="store_true",
        default=False,
        help="Skip (instead of fail) API/frontend tests when M2-M4 entrypoints or dependencies are not yet built.",
    )


def pytest_configure(config: pytest.Config) -> None:
    markers = (
        "tier1: Tier 1 feature coverage tests",
        "tier2: Tier 2 boundary and corner case tests",
        "tier3: Tier 3 cross-feature pairwise combination tests",
        "tier4: Tier 4 real-world scouting and smoke scenarios",
        "repo: Open-source repository structure, templates, and governance checks",
        "agents: .agents/ rules and gh-CLI skills checks",
        "api: FastAPI HTTP endpoint contract tests",
        "analytics: Per-90, peer-group percentile, and reliability tests",
        "viz: mplsoccer PNG visualization tests",
        "frontend: TypeScript typecheck, Vite build, and UI contract tests",
        "smoke: Subprocess uvicorn startup and full-stack build smoke tests",
        "offline: Hermetic offline fixture-mode isolation tests",
    )
    for marker in markers:
        config.addinivalue_line("markers", marker)


def _handle_readiness_gap(request: pytest.FixtureRequest, message: str) -> None:
    """Fail strictly by default; skip only when --allow-unbuilt is explicitly passed."""
    if request.config.getoption("--allow-unbuilt"):
        pytest.skip(f"[--allow-unbuilt] {message}")
    pytest.fail(f"READINESS GATE FAILED: {message}")


def _check_backend_readiness(request: pytest.FixtureRequest) -> None:
    main_file = BACKEND_DIR / "app" / "main.py"
    if not main_file.is_file():
        _handle_readiness_gap(
            request,
            f"Backend entrypoint missing: {main_file}. Complete M2/M3 (backend/app/main.py) before running API/viz E2E tests.",
        )
    missing_pkgs = [pkg for pkg in REQUIRED_BACKEND_PACKAGES if importlib.util.find_spec(pkg) is None]
    if missing_pkgs:
        _handle_readiness_gap(
            request,
            f"Missing required backend Python packages in {sys.executable}: {', '.join(missing_pkgs)}. "
            "Run using backend/.venv or install backend dependencies.",
        )


def _check_frontend_readiness(request: pytest.FixtureRequest) -> None:
    pkg_json = FRONTEND_DIR / "package.json"
    node_modules = FRONTEND_DIR / "node_modules"
    if not pkg_json.is_file():
        _handle_readiness_gap(
            request,
            f"Frontend project missing: {pkg_json}. Complete M4 (frontend/) before running frontend E2E tests.",
        )
    if not node_modules.is_dir():
        _handle_readiness_gap(
            request,
            f"Frontend dependencies not installed: {node_modules} missing. Run 'npm install' in frontend/.",
        )
    if shutil.which("node") is None:
        _handle_readiness_gap(request, "Node.js executable ('node') not found on PATH.")
    npx_cmd = resolve_node_tool("npx")
    if npx_cmd[0] != "cmd" and shutil.which(npx_cmd[0]) is None:
        _handle_readiness_gap(request, "npx executable not found on PATH.")


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def backend_dir() -> Path:
    return BACKEND_DIR


@pytest.fixture(scope="session")
def frontend_dir() -> Path:
    return FRONTEND_DIR


@pytest.fixture()
def ensure_backend_ready(request: pytest.FixtureRequest) -> None:
    _check_backend_readiness(request)


@pytest.fixture()
def ensure_frontend_ready(request: pytest.FixtureRequest) -> None:
    _check_frontend_readiness(request)


@pytest.fixture()
def network_guard(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    """Block all outbound non-localhost TCP connections during offline tests."""
    blocked_attempts: list[tuple[str, int]] = []
    orig_connect = socket.socket.connect
    orig_create_conn = socket.create_connection

    def _extract_host_port(address: Any) -> tuple[str | None, int]:
        if isinstance(address, tuple) and len(address) >= 2:
            return str(address[0]), int(address[1])
        return None, 0

    def _guarded_connect(self: socket.socket, address: Any) -> Any:
        if self.family in (socket.AF_INET, socket.AF_INET6):
            host, port = _extract_host_port(address)
            if host and host not in ALLOWED_LOCAL_HOSTS:
                blocked_attempts.append((host, port))
                raise RuntimeError(f"Offline E2E network guard blocked outbound connect to {host}:{port}")
        return orig_connect(self, address)

    def _guarded_create_connection(address: tuple[str, int], *args: Any, **kwargs: Any) -> socket.socket:
        host, port = _extract_host_port(address)
        if host and host not in ALLOWED_LOCAL_HOSTS:
            blocked_attempts.append((host, port))
            raise RuntimeError(f"Offline E2E network guard blocked create_connection to {host}:{port}")
        return orig_create_conn(address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", _guarded_connect)
    monkeypatch.setattr(socket, "create_connection", _guarded_create_connection)
    return blocked_attempts


@pytest.fixture()
def offline_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Configure isolated temp SQLite DB and offline fixture mode without touching .env."""
    db_path = tmp_path / "scoutlens_e2e.db"
    env_vars = {
        "SCOUTLENS_ENV_FILE": str(tmp_path / "nonexistent.env"),
        "DATA_MODE": "fixture",
        "SCOUTLENS_DATA_MODE": "fixture",
        "DB_PATH": str(db_path),
        "DATABASE_PATH": str(db_path),
        "SCOUTLENS_DB_PATH": str(db_path),
        "SQLITE_DB_PATH": str(db_path),
        "SCOUTLENS_DEFAULT_LEAGUE_ID": "140",
        "SCOUTLENS_DEFAULT_SEASONS": "2025,2026",
        "API_KEY": "dummy-e2e-test-key",
        "API_FOOTBALL_KEY": "dummy-e2e-test-key",
        "MPLBACKEND": "Agg",
    }
    for key, value in env_vars.items():
        monkeypatch.setenv(key, value)
    return env_vars


def _load_fresh_asgi_app() -> Any:
    """Import ONLY the ASGI entrypoint app.main (never internal backend modules)."""
    backend_str = str(BACKEND_DIR)
    if backend_str not in sys.path:
        sys.path.insert(0, backend_str)

    # Clear all app.* modules (including app.config lru_cache) so each test gets isolated env/DB settings
    for mod_name in list(sys.modules):
        if mod_name == "app" or mod_name.startswith("app."):
            del sys.modules[mod_name]

    main_mod = importlib.import_module("app.main")

    create_app_fn = getattr(main_mod, "create_app", None)
    if callable(create_app_fn):
        return create_app_fn()
    asgi_app = getattr(main_mod, "app", None)
    assert asgi_app is not None, "backend/app/main.py must expose 'app' or 'create_app()'"
    return asgi_app


@pytest.fixture()
def api_client(
    ensure_backend_ready: None,
    network_guard: list[tuple[str, int]],
    offline_env: dict[str, str],
) -> Iterator[TestClient]:
    """Yield an opaque-box FastAPI TestClient wired to an isolated temp SQLite DB."""
    asgi_app = _load_fresh_asgi_app()
    with TestClient(asgi_app) as client:
        yield client
    assert not network_guard, f"Unexpected outbound network calls attempted: {network_guard}"


@pytest.fixture()
def make_api_client(
    ensure_backend_ready: None,
    network_guard: list[tuple[str, int]],
    monkeypatch: pytest.MonkeyPatch,
) -> Any:
    """Factory fixture to boot isolated TestClients with custom env/DB configurations."""
    clients: list[TestClient] = []

    def _factory(db_path: Path, extra_env: dict[str, str | None] | None = None) -> TestClient:
        base_env: dict[str, str | None] = {
            "SCOUTLENS_ENV_FILE": str(db_path.parent / "nonexistent.env"),
            "DATA_MODE": "fixture",
            "SCOUTLENS_DATA_MODE": "fixture",
            "DB_PATH": str(db_path),
            "DATABASE_PATH": str(db_path),
            "SCOUTLENS_DB_PATH": str(db_path),
            "SQLITE_DB_PATH": str(db_path),
            "SCOUTLENS_DEFAULT_LEAGUE_ID": "140",
            "SCOUTLENS_DEFAULT_SEASONS": "2025,2026",
            "API_KEY": "dummy-e2e-test-key",
            "API_FOOTBALL_KEY": "dummy-e2e-test-key",
            "MPLBACKEND": "Agg",
        }
        if extra_env:
            base_env.update(extra_env)
        for key, value in base_env.items():
            if value is None:
                monkeypatch.delenv(key, raising=False)
            else:
                monkeypatch.setenv(key, value)
        asgi_app = _load_fresh_asgi_app()
        client = TestClient(asgi_app)
        client.__enter__()
        clients.append(client)
        return client

    yield _factory

    for client in reversed(clients):
        client.__exit__(None, None, None)
    assert not network_guard, f"Unexpected outbound network calls attempted: {network_guard}"


@pytest.fixture()
def live_server_url(ensure_backend_ready: None, tmp_path: Path) -> Iterator[str]:
    """Launch a real uvicorn subprocess on localhost in isolated offline fixture mode."""
    port = find_free_port()
    db_path = tmp_path / "uvicorn_smoke.db"
    run_cwd = tmp_path / "uvicorn_cwd"
    run_cwd.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{BACKEND_DIR}{os.pathsep}{existing_pp}" if existing_pp else str(BACKEND_DIR)
    env.update(
        {
            "SCOUTLENS_ENV_FILE": str(tmp_path / "nonexistent.env"),
            "DATA_MODE": "fixture",
            "SCOUTLENS_DATA_MODE": "fixture",
            "DB_PATH": str(db_path),
            "DATABASE_PATH": str(db_path),
            "SCOUTLENS_DB_PATH": str(db_path),
            "SQLITE_DB_PATH": str(db_path),
            "SCOUTLENS_DEFAULT_LEAGUE_ID": "140",
            "SCOUTLENS_DEFAULT_SEASONS": "2025,2026",
            "API_KEY": "dummy-e2e-test-key",
            "API_FOOTBALL_KEY": "dummy-e2e-test-key",
            "MPLBACKEND": "Agg",
        }
    )

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(run_cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 20.0
    ready = False
    last_error = ""
    try:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                stdout, stderr = proc.communicate(timeout=5)
                pytest.fail(f"uvicorn exited prematurely ({proc.returncode}).\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}")
            try:
                resp = httpx.get(f"{base_url}/api/health", timeout=1.0)
                if resp.status_code == 200:
                    ready = True
                    break
                last_error = f"HTTP {resp.status_code}: {resp.text}"
            except Exception as exc:  # noqa: BLE001
                last_error = str(exc)
            time.sleep(0.25)

        if not ready:
            pytest.fail(f"uvicorn failed to become healthy at {base_url}/api/health within 20s. Last error: {last_error}")

        yield base_url
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

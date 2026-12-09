"""Single-source-of-truth runtime version resolution for ScoutLens."""

from __future__ import annotations

import tomllib
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as distribution_version
from pathlib import Path

FALLBACK_APP_VERSION = "0.4.0"
PACKAGE_NAME = "scoutlens-backend"
_DEFAULT_PYPROJECT_PATH = Path(__file__).resolve().parent.parent / "pyproject.toml"


def get_app_version(pyproject_path: Path | None = None) -> str:
    """Resolve application version from pyproject.toml, installed metadata, or fallback."""
    target_path = pyproject_path if pyproject_path is not None else _DEFAULT_PYPROJECT_PATH
    if target_path.is_file():
        try:
            with target_path.open("rb") as handle:
                data = tomllib.load(handle)
            project = data.get("project")
            if isinstance(project, dict):
                raw_version = project.get("version")
                if isinstance(raw_version, str) and raw_version.strip():
                    return raw_version.strip()
        except (OSError, tomllib.TOMLDecodeError):
            pass

    if pyproject_path is None:
        try:
            installed = distribution_version(PACKAGE_NAME).strip()
            if installed:
                return installed
        except PackageNotFoundError:
            pass

    return FALLBACK_APP_VERSION

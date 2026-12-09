"""Tier 1 and Tier 2 E2E tests for open-source repository structure, templates, and .agents/ governance."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml

from tests.e2e.helpers import assert_no_secrets_leaked, is_ignored_by_gitignore_rules

pytestmark = [pytest.mark.repo]


def _scan_text_files(root: Path, skip_dirs: set[str]) -> list[Path]:
    """Collect readable text/code files under root without ever reading .env."""
    results: list[Path] = []
    if not root.exists():
        return results
    for path in root.rglob("*"):
        if any(part in skip_dirs for part in path.parts):
            continue
        if path.is_file() and path.name != ".env" and not path.name.startswith(".env."):
            if path.suffix.lower() in {".py", ".ts", ".tsx", ".js", ".json", ".md", ".yml", ".yaml", ".toml", ".html", ".css", ".txt"}:
                results.append(path)
    return results


# ---------------------------------------------------------------------------
# Tier 1: Area 1 — Repo & OSS Docs / Templates (6 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier1
def test_t1_repo_01_root_oss_files_exist_and_valid(repo_root: Path) -> None:
    required_files = ("README.md", "LICENSE", "CONTRIBUTING.md", ".env.example", ".gitignore")
    for rel in required_files:
        target = repo_root / rel
        assert target.is_file(), f"Missing required OSS root file: {target}"
        assert target.read_text(encoding="utf-8").strip(), f"OSS root file is empty: {target}"

    license_text = (repo_root / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text or "Permission is hereby granted, free of charge" in license_text, (
        "LICENSE must contain standard MIT License grant text"
    )


@pytest.mark.tier1
def test_t1_repo_02_monorepo_directory_layout(repo_root: Path) -> None:
    required_dirs = (
        "backend/app",
        "backend/fixtures",
        "backend/tests",
        "frontend/src",
        "tests/e2e",
        ".github",
    )
    missing = [d for d in required_dirs if not (repo_root / d).is_dir()]
    assert not missing, f"Missing required monorepo directories per PROJECT.md Code Layout: {missing}"


@pytest.mark.tier1
def test_t1_repo_03_github_issue_and_pr_templates_valid(repo_root: Path) -> None:
    issue_dir = repo_root / ".github" / "ISSUE_TEMPLATE"
    bug_md = issue_dir / "bug_report.md"
    feat_md = issue_dir / "feature_request.md"
    cfg_yml = issue_dir / "config.yml"
    pr_tpl = repo_root / ".github" / "PULL_REQUEST_TEMPLATE.md"

    for path in (bug_md, feat_md, cfg_yml, pr_tpl):
        assert path.is_file(), f"Missing GitHub community template: {path}"

    for tpl_path in (bug_md, feat_md):
        content = tpl_path.read_text(encoding="utf-8")
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, flags=re.DOTALL)
        assert match is not None, f"{tpl_path.name} must start with YAML frontmatter"
        parsed = yaml.safe_load(match.group(1))
        assert isinstance(parsed, dict), f"Frontmatter must parse to YAML mapping: {tpl_path}"
        for key in ("name", "about"):
            assert parsed.get(key), f"{tpl_path.name} missing required frontmatter key {key!r}"

    cfg_parsed = yaml.safe_load(cfg_yml.read_text(encoding="utf-8"))
    assert isinstance(cfg_parsed, dict) and cfg_parsed, "config.yml must be a non-empty YAML mapping"

    pr_text = pr_tpl.read_text(encoding="utf-8").strip()
    assert len(pr_text) >= 40 and ("- [" in pr_text or "##" in pr_text), (
        "PULL_REQUEST_TEMPLATE.md must provide structured PR sections/checklist"
    )


@pytest.mark.tier1
def test_t1_repo_04_gitignore_protects_secrets_and_runtime_artifacts(repo_root: Path) -> None:
    gitignore_path = repo_root / ".gitignore"
    assert gitignore_path.is_file(), "Missing root .gitignore"
    lines = gitignore_path.read_text(encoding="utf-8").splitlines()

    assert is_ignored_by_gitignore_rules(".env", lines), ".gitignore must ignore .env"
    assert not is_ignored_by_gitignore_rules(".env.example", lines), ".gitignore must not ignore .env.example"
    assert is_ignored_by_gitignore_rules("backend/data/scoutlens.db", lines), ".gitignore must ignore SQLite *.db files"
    assert is_ignored_by_gitignore_rules("scoutlens.sqlite3", lines), ".gitignore must ignore *.sqlite3 files"
    assert is_ignored_by_gitignore_rules("frontend/node_modules/react/index.js", lines), ".gitignore must ignore node_modules/"
    assert is_ignored_by_gitignore_rules("backend/app/__pycache__/main.cpython-312.pyc", lines), ".gitignore must ignore __pycache__/"
    assert is_ignored_by_gitignore_rules("frontend/dist/index.html", lines), ".gitignore must ignore dist/ or frontend/dist/"

    if (repo_root / ".git").exists():
        proc = subprocess.run(
            ["git", "check-ignore", "-v", ".env"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"git check-ignore failed to confirm .env is ignored: {proc.stderr}"


@pytest.mark.tier1
def test_t1_repo_05_env_example_documents_config_without_secrets(repo_root: Path) -> None:
    env_example = repo_root / ".env.example"
    assert env_example.is_file(), "Missing .env.example"
    content = env_example.read_text(encoding="utf-8")
    assert "API_KEY" in content or "API_FOOTBALL_KEY" in content, ".env.example must document API key env variable"
    assert "DATA_MODE" in content, ".env.example must document data mode (fixture/live/auto)"
    assert "DB_PATH" in content, ".env.example must document SQLite DB path"
    assert_no_secrets_leaked(content)


@pytest.mark.tier1
def test_t1_repo_06_readme_and_contributing_document_mvp_and_setup(repo_root: Path) -> None:
    readme = (repo_root / "README.md").read_text(encoding="utf-8")
    contributing = (repo_root / "CONTRIBUTING.md").read_text(encoding="utf-8")

    readme_lower = readme.lower()
    assert "scoutlens" in readme_lower
    assert "la liga" in readme_lower
    assert "fixture" in readme_lower or "offline" in readme_lower
    assert "api-football" in readme_lower or "api_football" in readme_lower

    contrib_lower = contributing.lower()
    assert "pull request" in contrib_lower or "pr" in contrib_lower
    assert "pytest" in contrib_lower or "test" in contrib_lower


# ---------------------------------------------------------------------------
# Tier 1: Area 2 — .agents/ Rules & Skills (5 tests)
# ---------------------------------------------------------------------------


def _require_local_agents_dir(repo_root: Path) -> Path:
    """Skip local-only .agents/ governance checks on clean clones where .agents/ is gitignored."""
    agents_dir = repo_root / ".agents"
    if not agents_dir.is_dir():
        pytest.skip(".agents/ is gitignored and only present in local maintainer workspaces")
    return agents_dir


@pytest.mark.tier1
@pytest.mark.agents
def test_t1_agents_01_directory_and_core_files_exist(repo_root: Path) -> None:
    agents_dir = _require_local_agents_dir(repo_root)
    required = (
        agents_dir / "rules" / "scoutlens-core.md",
        agents_dir / "rules" / "analytics-integrity.md",
        agents_dir / "skills" / "github-workflow" / "SKILL.md",
        agents_dir / "skills" / "scoutlens-dev" / "SKILL.md",
    )
    for path in required:
        assert path.is_file(), f"Missing required .agents/ artifact: {path}"
        assert path.read_text(encoding="utf-8").strip(), f".agents/ artifact is empty: {path}"


@pytest.mark.tier1
@pytest.mark.agents
def test_t1_agents_02_github_workflow_skill_enforces_gh_cli_only(repo_root: Path) -> None:
    agents_dir = _require_local_agents_dir(repo_root)
    skill_path = agents_dir / "skills" / "github-workflow" / "SKILL.md"
    assert skill_path.is_file(), f"Missing {skill_path}"
    text = skill_path.read_text(encoding="utf-8")
    lower = text.lower()
    assert "gh " in lower or "`gh`" in lower, "github-workflow skill must reference gh CLI"
    assert "only" in lower or "exclusively" in lower or "must use gh" in lower, (
        "github-workflow skill must specify gh CLI-only policy"
    )


@pytest.mark.tier1
@pytest.mark.agents
def test_t1_agents_03_analytics_integrity_rule_enforces_custom_core_math(repo_root: Path) -> None:
    agents_dir = _require_local_agents_dir(repo_root)
    rule_path = agents_dir / "rules" / "analytics-integrity.md"
    assert rule_path.is_file(), f"Missing {rule_path}"
    lower = rule_path.read_text(encoding="utf-8").lower()
    assert "per-90" in lower or "per 90" in lower
    assert "percentile" in lower
    assert "none" in lower or "null" in lower
    assert "copy" in lower or "custom" in lower or "directly" in lower
    assert "player" in lower and "team" in lower and "league" in lower and "season" in lower


@pytest.mark.tier1
@pytest.mark.agents
def test_t1_agents_04_core_rule_enforces_secret_protection_and_mvp_scope(repo_root: Path) -> None:
    agents_dir = _require_local_agents_dir(repo_root)
    rule_path = agents_dir / "rules" / "scoutlens-core.md"
    assert rule_path.is_file(), f"Missing {rule_path}"
    lower = rule_path.read_text(encoding="utf-8").lower()
    assert ".env" in lower and ("secret" in lower or "api key" in lower or "api_key" in lower)
    assert "phase" in lower or "mvp" in lower


@pytest.mark.tier1
@pytest.mark.agents
def test_t1_agents_05_scoutlens_dev_skill_documents_offline_fixture_workflow(repo_root: Path) -> None:
    agents_dir = _require_local_agents_dir(repo_root)
    skill_path = agents_dir / "skills" / "scoutlens-dev" / "SKILL.md"
    assert skill_path.is_file(), f"Missing {skill_path}"
    lower = skill_path.read_text(encoding="utf-8").lower()
    assert "fixture" in lower or "offline" in lower
    assert "pytest" in lower


# ---------------------------------------------------------------------------
# Tier 2: Area 1 — Repo & OSS Boundary Cases (5 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier2
def test_t2_repo_01_no_env_or_secrets_tracked_or_embedded(repo_root: Path) -> None:
    if (repo_root / ".git").exists():
        proc = subprocess.run(
            ["git", "ls-files"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
        )
        tracked = proc.stdout.splitlines()
        assert ".env" not in tracked, ".env must never be tracked by git"
        for rel in tracked:
            candidate = repo_root / rel
            if candidate.is_file() and candidate.suffix.lower() in {".py", ".ts", ".tsx", ".md", ".yml", ".yaml", ".json", ".toml"}:
                assert_no_secrets_leaked(candidate.read_text(encoding="utf-8", errors="ignore"), dummy_keys=())
    else:
        # Even before git init, verify no non-.env source/config file embeds API key tokens
        skip = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", ".pytest_cache"}
        for path in _scan_text_files(repo_root, skip):
            assert_no_secrets_leaked(path.read_text(encoding="utf-8", errors="ignore"), dummy_keys=())


@pytest.mark.tier2
def test_t2_repo_02_no_sqlite_db_or_node_modules_tracked(repo_root: Path) -> None:
    gitignore_lines = (repo_root / ".gitignore").read_text(encoding="utf-8").splitlines()
    for sample in ("foo.db", "cache.sqlite", "cache.sqlite3", "node_modules/pkg/index.js"):
        assert is_ignored_by_gitignore_rules(sample, gitignore_lines), f"{sample} must be ignored by .gitignore"

    if (repo_root / ".git").exists():
        proc = subprocess.run(
            ["git", "ls-files"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
        )
        for rel in proc.stdout.splitlines():
            norm = rel.replace("\\", "/")
            assert not norm.endswith((".db", ".sqlite", ".sqlite3")), f"SQLite artifact tracked in git: {norm}"
            assert "node_modules/" not in norm and not norm.startswith("node_modules"), f"node_modules tracked in git: {norm}"


@pytest.mark.tier2
def test_t2_repo_03_env_example_keys_are_safe_placeholders(repo_root: Path) -> None:
    env_example = repo_root / ".env.example"
    assert env_example.is_file(), "Missing .env.example"
    for raw in env_example.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        if "KEY" in key.upper() or "SECRET" in key.upper() or "TOKEN" in key.upper():
            cleaned = val.strip().strip("'\"")
            assert cleaned == "" or "your_" in cleaned.lower() or "placeholder" in cleaned.lower() or "changeme" in cleaned.lower(), (
                f"{key} in .env.example must be blank or obvious placeholder, got {cleaned!r}"
            )
            assert not re.fullmatch(r"[a-fA-F0-9]{24,}", cleaned), f"{key} looks like a real API key!"


@pytest.mark.tier2
def test_t2_repo_04_issue_template_config_yml_valid(repo_root: Path) -> None:
    cfg_path = repo_root / ".github" / "ISSUE_TEMPLATE" / "config.yml"
    assert cfg_path.is_file(), f"Missing {cfg_path}"
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert "blank_issues_enabled" in data or "contact_links" in data, (
        "config.yml must define blank_issues_enabled or contact_links"
    )
    if "blank_issues_enabled" in data:
        assert isinstance(data["blank_issues_enabled"], bool)


@pytest.mark.tier2
def test_t2_repo_05_no_stray_teamwork_metadata_or_agents_md_in_code_dirs(repo_root: Path) -> None:
    for code_dir in ("backend", "frontend", "tests"):
        base = repo_root / code_dir
        if not base.exists():
            continue
        for hit in base.rglob("*"):
            if "node_modules" in hit.parts or ".venv" in hit.parts:
                continue
            assert hit.name not in {"AGENTS.md", "GEMINI.md"}, f"Forbidden instruction filename in {hit}"
    assert not (repo_root / ".agents" / "teamwork").exists(), (
        "Teamwork metadata must never be written inside workspace .agents/teamwork/"
    )


# ---------------------------------------------------------------------------
# Tier 2: Area 2 — .agents/ Governance Boundary Cases (5 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier2
@pytest.mark.agents
def test_t2_agents_01_github_workflow_prohibits_non_gh_shortcuts(repo_root: Path) -> None:
    agents_dir = _require_local_agents_dir(repo_root)
    skill_path = agents_dir / "skills" / "github-workflow" / "SKILL.md"
    assert skill_path.is_file(), f"Missing {skill_path}"
    text = skill_path.read_text(encoding="utf-8")
    assert "gh pr" in text or "gh issue" in text, "github-workflow skill should provide concrete gh CLI commands"
    lower = text.lower()
    assert "gh" in lower and ("only" in lower or "never" in lower or "do not" in lower)


@pytest.mark.tier2
@pytest.mark.agents
def test_t2_agents_02_analytics_integrity_covers_zero_minute_and_sample_thresholds(repo_root: Path) -> None:
    agents_dir = _require_local_agents_dir(repo_root)
    rule_path = agents_dir / "rules" / "analytics-integrity.md"
    assert rule_path.is_file(), f"Missing {rule_path}"
    text = rule_path.read_text(encoding="utf-8")
    assert "0" in text
    assert "450" in text or "900" in text or "small-sample" in text.lower() or "small sample" in text.lower()


@pytest.mark.tier2
@pytest.mark.agents
def test_t2_agents_03_agents_files_have_no_secrets_or_tmp_hardcodes(repo_root: Path) -> None:
    agents_dir = _require_local_agents_dir(repo_root)
    assert agents_dir.is_dir(), "Missing .agents/"
    md_files = list(agents_dir.rglob("*.md"))
    assert md_files, "Expected markdown files inside .agents/"
    for path in md_files:
        text = path.read_text(encoding="utf-8")
        assert_no_secrets_leaked(text)
        assert "/tmp/" not in text, f"Hardcoded /tmp/ path found in {path}"


@pytest.mark.tier2
@pytest.mark.agents
def test_t2_agents_04_all_skills_have_valid_yaml_frontmatter(repo_root: Path) -> None:
    skills_dir = _require_local_agents_dir(repo_root) / "skills"
    assert skills_dir.is_dir(), "Missing .agents/skills/"
    skill_files = list(skills_dir.glob("*/SKILL.md"))
    assert len(skill_files) >= 2, f"Expected >=2 SKILL.md files under {skills_dir}"
    for skill_file in skill_files:
        content = skill_file.read_text(encoding="utf-8")
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, flags=re.DOTALL)
        assert match is not None, f"{skill_file} must start with YAML frontmatter (--- ... ---)"
        meta = yaml.safe_load(match.group(1))
        assert isinstance(meta, dict)
        assert isinstance(meta.get("name"), str) and meta["name"].strip(), f"{skill_file} frontmatter missing 'name'"
        assert isinstance(meta.get("description"), str) and meta["description"].strip(), (
            f"{skill_file} frontmatter missing 'description'"
        )


@pytest.mark.tier2
@pytest.mark.agents
def test_t2_agents_05_rules_files_are_substantial_utf8_markdown(repo_root: Path) -> None:
    rules_dir = _require_local_agents_dir(repo_root) / "rules"
    assert rules_dir.is_dir(), "Missing .agents/rules/"
    rule_files = list(rules_dir.glob("*.md"))
    assert len(rule_files) >= 2, f"Expected >=2 rule markdown files under {rules_dir}"
    for rule_file in rule_files:
        lines = [ln for ln in rule_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert len(lines) >= 5, f"Rule file {rule_file} has too few non-empty lines ({len(lines)})"

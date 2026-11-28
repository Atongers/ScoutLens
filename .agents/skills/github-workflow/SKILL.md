---
name: github-workflow
description: Use the GitHub CLI (gh) exclusively for ScoutLens issues, pull requests, repository checks, and release workflows, with strict user-confirmation and Windows sandbox safeguards.
---

# ScoutLens GitHub Workflow (`gh` CLI Only)

## 1. Mandatory `gh` CLI Rule
- **MUST use `gh` CLI only** (`gh issue`, `gh pr`, `gh repo`, `gh run`, `gh release`, `gh auth`) for all GitHub interactions.
- **NEVER** craft raw `curl` / HTTP calls to `api.github.com` or pass GitHub tokens in command-line arguments or scripts.

## 2. Windows Sandbox `GH_CONFIG_DIR` Workaround
- In Windows sandboxed environments, running `gh` directly may fail with:
  `open C:\Users\<user>\AppData\Roaming\GitHub CLI\config.yml: Access is denied.`
- For **read-only / unauthenticated** `gh` commands inside a sandbox (e.g., `gh --version`, `gh help`), point `GH_CONFIG_DIR` to a temporary writable scratch directory and remove it afterward:
  ```powershell
  $tmpGh = Join-Path $env:TEMP "gh_cfg_tmp"
  New-Item -ItemType Directory -Force -Path $tmpGh | Out-Null
  $env:GH_CONFIG_DIR = $tmpGh
  gh --version
  Remove-Item Env:GH_CONFIG_DIR -ErrorAction SilentlyContinue
  Remove-Item -Recurse -Force $tmpGh -ErrorAction SilentlyContinue
  ```
- For **authenticated** GitHub operations (`gh auth status`, `gh pr create`, `gh issue list/create`), ask for explicit user confirmation to run outside the sandbox (or per user instruction). **NEVER** read, print, or copy `hosts.yml` or stored OAuth tokens.

## 3. Read-Only vs. Explicit Confirmation Guard
- **Allowed read-only checks** (no mutation):
  - `git status`, `git diff`, `git log`, `git branch`
  - `gh --version`, `gh repo view`, `gh issue list`, `gh issue view`, `gh pr list`, `gh pr view`, `gh pr checks`, `gh pr diff`
- **MUST ask for explicit user confirmation BEFORE**:
  - `git commit`, `git push`, force-push, tag creation, or branch deletion
  - `gh pr create`, `gh pr merge`, `gh pr close`, `gh pr edit`, `gh pr comment`, `gh pr review`
  - `gh issue create`, `gh issue close`, `gh issue edit`, `gh issue comment`
  - `gh release create` or any remote repository state mutation

## 4. Pre-Commit & PR Hygiene
Before proposing any commit or PR:
1. Run `git status` and confirm `.env`, `.env.*` (except `.env.example`), `*.pem`, `*.key`, and SQLite database files (`*.db`, `*.sqlite*`, `backend/data/`) are **not** staged or tracked.
2. Confirm offline `pytest` passes in `backend/` (`SCOUTLENS_DATA_MODE=fixture`) and `npx tsc --noEmit` + `npm run build` pass in `frontend/`.
3. Structure PR descriptions to match `.github/PULL_REQUEST_TEMPLATE.md` and pass the body via `gh pr create --title "..." --body-file <file>`.
4. Reference issue templates (`.github/ISSUE_TEMPLATE/bug_report.yml`, `feature_request.yml`) when triaging or filing issues with `gh issue create`.

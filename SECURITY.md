# Security Policy

## Supported Versions

Security fixes are provided for the latest minor release of **ScoutLens**:

| Version | Supported | Notes |
| :--- | :---: | :--- |
| `0.2.x` | Yes | Current active release line |
| `< 0.2.0` | No | Please upgrade to the latest `0.2.x` release |

---

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues, pull requests, or discussions.**

Use one of the following private channels instead:

1. **Primary — GitHub Private Vulnerability Reporting**:
   Submit an advisory privately via [GitHub Security Advisories](https://github.com/Atongers/ScoutLens/security/advisories/new).
2. **Fallback — Direct Email**:
   Send an email to `fathan2804@gmail.com` with the subject `[ScoutLens Security] <short summary>`.

To help triage the issue quickly, please include:
- Affected version or commit SHA
- Clear steps to reproduce or a minimal proof of concept
- Potential impact (e.g., secret exposure, injection, XSS, denial of service)
- Suggested remediation, if you have one

---

## Response & Disclosure Timeline

- **Acknowledgment**: Within **72 hours** (3 business days).
- **Triage & Patching**: Maintainers will confirm reproducibility, assess severity, and provide status updates until a fix is prepared.
- **Coordinated Disclosure**: Please allow time for a fix and release to be published before sharing vulnerability details publicly.

---

## ScoutLens Security Practices & Scope

### Secret & Credential Hygiene
- **API-Football Keys**: Live ingestion reads `API_KEY` (or `API_FOOTBALL_KEY`) from `.env` and sends it only via the `x-apisports-key` header. ScoutLens redacts configured keys from error messages and excludes `.env` / `.env.*` (except `.env.example`) in `.gitignore`.
- **Never commit or paste credentials**: Do not include real `.env` values in bug reports, screenshots, logs, or pull requests. If an API key is accidentally exposed, rotate it immediately in your API-Football dashboard.

### Local SQLite Cache & Runtime Data
- Cached SQLite databases (`backend/data/*.db`, `*.db`, `*.sqlite*`) are local runtime artifacts ignored by Git. Do not expose local cache files publicly or redistribute third-party provider payloads in violation of API-Football terms.

### Scope
- **In Scope**: FastAPI backend (`backend/`), SQLite query parameterization, secret redaction, CORS/input validation, and the React/TypeScript frontend (`frontend/`).
- **Out of Scope**: Vulnerabilities in third-party upstream services (e.g., API-Football infrastructure) or user-inflicted exposure of local `.env` credentials.

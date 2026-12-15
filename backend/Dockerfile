FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    VIRTUAL_ENV=/opt/venv
ENV PATH="$VIRTUAL_ENV/bin:$PATH"

WORKDIR /build

COPY backend/pyproject.toml ./

ARG INSTALL_EXTRAS=""

RUN python -m venv "$VIRTUAL_ENV" \
    && pip install --upgrade pip \
    && python -c "import os, subprocess, sys, tomllib; proj = tomllib.load(open('pyproject.toml', 'rb'))['project']; deps = list(proj['dependencies']); opt = proj.get('optional-dependencies', {}); extras = [e.strip() for e in os.environ.get('INSTALL_EXTRAS', '').split(',') if e.strip()]; missing = [e for e in extras if e not in opt]; assert not missing, f'Unknown extras: {missing}'; deps.extend(d for e in extras for d in opt[e]); subprocess.check_call([sys.executable, '-m', 'pip', 'install', *deps])"

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    MPLCONFIGDIR=/tmp/matplotlib \
    XDG_CACHE_HOME=/tmp \
    SCOUTLENS_DATA_MODE=fixture

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY backend/pyproject.toml ./pyproject.toml
COPY backend/app ./app
COPY backend/fixtures ./fixtures

RUN adduser --disabled-password --gecos "" appuser \
    && mkdir -p /app/backend/data/soccerdata /tmp/matplotlib \
    && chown -R appuser:appuser /app /tmp/matplotlib

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; opener = urllib.request.build_opener(urllib.request.ProxyHandler({})); opener.open('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
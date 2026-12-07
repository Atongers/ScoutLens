FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    VIRTUAL_ENV=/opt/venv
ENV PATH="$VIRTUAL_ENV/bin:$PATH"

WORKDIR /build

COPY backend/pyproject.toml ./
COPY backend/app ./app

RUN python -m venv "$VIRTUAL_ENV" \
    && pip install --upgrade pip \
    && pip install --no-deps -e . --no-build-isolation 2>/dev/null || true

# Install full runtime dependencies cleanly into /opt/venv
COPY backend/pyproject.toml /tmp/pyproject.toml
RUN python -c "import tomllib, subprocess, sys; data = tomllib.load(open('/tmp/pyproject.toml', 'rb')); deps = data['project']['dependencies']; subprocess.check_call([sys.executable, '-m', 'pip', 'install', *deps])" \
    && pip install --no-deps .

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
COPY backend/app ./app
COPY backend/fixtures ./fixtures

RUN adduser --disabled-password --gecos "" appuser \
    && mkdir -p /app/backend/data /tmp/matplotlib \
    && chown -R appuser:appuser /app /tmp/matplotlib

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
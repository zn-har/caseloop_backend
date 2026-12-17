# FastAPI product API. Build from the backend root:
#   docker build -f infra/api.Dockerfile .
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends socat \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir uv==0.13.9 \
 && useradd --create-home --uid 10001 caseloop

WORKDIR /srv/apps
ENV UV_PROJECT_ENVIRONMENT=/srv/venv \
    UV_LINK_MODE=copy \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Dependencies first, so code edits do not reinstall them.
COPY apps/pyproject.toml apps/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY apps/caseloop_api ./caseloop_api
COPY infra/loopback-relay.sh /usr/local/bin/loopback-relay
RUN sed -i 's/\r$//' /usr/local/bin/loopback-relay && chmod +x /usr/local/bin/loopback-relay

USER caseloop
EXPOSE 4000
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
  CMD ["/srv/venv/bin/python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:4000/healthz', timeout=2)"]

ENTRYPOINT ["loopback-relay"]
CMD ["/srv/venv/bin/uvicorn", "caseloop_api.main:app", "--host", "0.0.0.0", "--port", "4000", "--no-access-log"]

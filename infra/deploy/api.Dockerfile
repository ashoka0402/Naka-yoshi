FROM python:3.11-slim AS build
ARG INSTALL_LOCAL=0
WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml ./
COPY services ./services
RUN python -m venv /opt/venv && if [ "$INSTALL_LOCAL" = "1" ]; then /opt/venv/bin/pip install --no-cache-dir '.[local]'; else /opt/venv/bin/pip install --no-cache-dir .; fi

FROM python:3.11-slim
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libstdc++6 && rm -rf /var/lib/apt/lists/* && useradd --system --uid 10001 --create-home app
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY services ./services
COPY eval/fixtures/speech ./eval/fixtures/speech
USER 10001
EXPOSE 8000
CMD ["python","-m","uvicorn","services.api.app:app","--host","0.0.0.0","--port","8000","--workers","1","--no-access-log","--no-proxy-headers","--ws-max-size","8192","--ws-max-queue","16","--limit-concurrency","32"]

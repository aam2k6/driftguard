# DriftGuard scoring API. The model files are copied in at build time, so every image tag
# serves exactly one MLflow model version.
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
# upgrade: pick up Debian security fixes newer than the base image (the Trivy stage checks this)
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.14 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
# The test suites shipped inside numpy, pandas and scipy are not needed to serve the model.
RUN uv sync --frozen --no-default-groups --no-install-project && rm /bin/uv \
    && find /app/.venv/lib/python3.12/site-packages -depth -type d \
         \( -name tests -o -name testing -o -name test \) \
         -path '*/site-packages/*/*' -not -path '*/numpy/testing' -not -path '*/pandas/_testing*' \
         -exec rm -rf {} +

FROM base AS runtime
ARG RELEASE=dev
ENV DG_RELEASE=${RELEASE} DG_MODEL_DIR=/app/model PATH="/app/.venv/bin:${PATH}"
COPY pipeline/__init__.py pipeline/features.py ./pipeline/
COPY api ./api
COPY model ./model
RUN useradd --uid 10001 --no-create-home app && chown -R app /app/model
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--no-access-log"]

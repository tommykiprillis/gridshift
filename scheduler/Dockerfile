# GridShift scheduler — serve/metrics mode.
# Builds a small image that exposes Prometheus metrics on port 7860.
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install dependencies first for better layer caching.
COPY pyproject.toml README.md ./
COPY gridshift ./gridshift
RUN pip install --no-cache-dir .

# DevSecOps: run as an unprivileged user, never root (Trivy AVD-DS-0002).
RUN useradd --create-home --uid 10001 appuser
USER appuser

# By default run offline with the synthetic provider (no token needed).
# Provide CARBON_API_TOKEN / CARBON_REGION to use live ElectricityMaps data.
EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:7860/healthz').status==200 else 1)"

ENTRYPOINT ["gridshift"]
CMD ["serve", "--host", "0.0.0.0", "--port", "7860", "--synthetic"]

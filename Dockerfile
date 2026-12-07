FROM python:3.12-slim

# WeasyPrint needs pango (with cairo and harfbuzz pulled in) and a font.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libffi8 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 10001 app
WORKDIR /app

COPY pyproject.toml ./
COPY audit ./audit
RUN pip install --no-cache-dir .

USER app
ENV PORT=8000
EXPOSE 8000

# No access log: private report links carry their token in the URL path.
CMD ["sh", "-c", "exec uvicorn audit.api:create_app --factory --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*' --no-access-log"]

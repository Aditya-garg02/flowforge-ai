FROM python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 FLOWFORGE_RUNTIME_DIR=/run/flowforge
WORKDIR /srv/flowforge
RUN apk upgrade --no-cache \
    && addgroup -g 10001 flowforge && adduser -D -H -u 10001 -G flowforge flowforge \
    && install -d -m 0700 -o flowforge -g flowforge /run/flowforge
FROM base AS test
COPY requirements-dev.txt pyproject.toml ./
RUN pip install --disable-pip-version-check --no-cache-dir -r requirements-dev.txt
RUN pip install --disable-pip-version-check --no-cache-dir --upgrade pip==26.3.1 setuptools==84.1.0 && pip check
COPY alembic.ini ./
COPY app ./app
COPY migrations ./migrations
COPY tests ./tests
USER flowforge
CMD ["pytest", "-p", "no:cacheprovider"]

FROM base AS runtime
COPY requirements.txt ./
RUN pip install --disable-pip-version-check --no-cache-dir -r requirements.txt
RUN pip check && pip uninstall --yes setuptools pip
COPY alembic.ini ./
COPY app ./app
COPY migrations ./migrations
USER flowforge
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--ws-max-size", "4096"]

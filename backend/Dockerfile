FROM python:3.11.18-slim-trixie

ENV PYTHONUNBUFFERED=1

# Build metadata — passed at ``docker build --build-arg`` time by
# scripts/deploy_server.sh. Baked into the image as env vars that
# /health surfaces so an operator can confirm what's actually live.
# Defaults to "unknown" when the build wasn't fed the args (dev, ad-hoc
# rebuilds). See backend/main.py::_resolve_build_info for the read path
# and the dev-only ``git rev-parse`` fallback.
ARG GIT_COMMIT=""
ARG BUILD_TIME=""
ENV GIT_COMMIT=$GIT_COMMIT
ENV BUILD_TIME=$BUILD_TIME

WORKDIR /app

# Install system dependencies. Pango, its FreeType backend and HarfBuzz's
# subsetter are what WeasyPrint (the paged PDF engine) needs with the wheels;
# they bring fontconfig but neither cairo nor gdk-pixbuf.
RUN apt-get update && apt-get install -y \
    gcc \
    postgresql-client \
    curl \
    libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for better caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Run as an unprivileged user (fixed UID so host bind mounts can be chowned
# to it — deploy_server.sh does `chown 10001 backend/uploads`). Everything is
# root-owned and read-only to it except uploads/, the only directory the app
# writes (temp files go to /tmp). Dev overrides this with `user: root` because
# it bind-mounts the source tree.
RUN groupadd --system --gid 10001 redwire \
    && useradd --system --uid 10001 --gid redwire --home-dir /app --no-create-home redwire \
    && mkdir -p /app/uploads \
    && chown redwire:redwire /app/uploads
USER redwire

EXPOSE 8000

# Default: migrate, then serve without --reload (it watched the image's
# own files for changes, a dev-only cost). Both compose files override
# this — prod with its worker count and proxy flags, dev with --reload —
# so it only applies to a bare `docker run`; it matches prod's form.
CMD ["sh", "-c", "python migrate.py upgrade heads && exec uvicorn main:app --host 0.0.0.0 --port 8000 --proxy-headers"]

FROM debian:bookworm-slim AS build

WORKDIR /app/frontend
ARG FLUTTER_VERSION=3.50.1
ARG FLUTTER_ARCHIVE_SHA256=4ad17fc8462fbcef2ba19ff4a78c0a16b7147fde1add8578e267ea62cdb92678
ARG SUPABASE_URL
ARG SUPABASE_ANON_KEY

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        libglu1-mesa \
        unzip \
        xz-utils \
        zip \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL \
      "https://storage.googleapis.com/flutter_infra_release/releases/stable/linux/flutter_linux_${FLUTTER_VERSION}-stable.tar.xz" \
      -o /tmp/flutter.tar.xz \
    && echo "${FLUTTER_ARCHIVE_SHA256}  /tmp/flutter.tar.xz" | sha256sum --check \
    && tar -xf /tmp/flutter.tar.xz -C /opt \
    && rm /tmp/flutter.tar.xz

ENV PATH="/opt/flutter/bin:${PATH}"

RUN git config --global --add safe.directory /opt/flutter \
    && flutter --version
COPY frontend/pubspec.yaml frontend/pubspec.lock ./
RUN flutter pub get
COPY frontend/ ./
RUN flutter build web --release \
    --dart-define=SUPABASE_URL="${SUPABASE_URL}" \
    --dart-define=SUPABASE_ANON_KEY="${SUPABASE_ANON_KEY}"

FROM python:3.12-slim AS runtime

WORKDIR /app
ENV PYTHONPATH=/app/backend \
    ASTRO_FRONTEND_DIR=/app/frontend

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt
COPY backend/astro /app/backend/astro
COPY --from=build /app/frontend/build/web /app/frontend

EXPOSE 10000
CMD ["sh", "-c", "uvicorn astro.app:app --host 0.0.0.0 --port ${PORT:-10000}"]

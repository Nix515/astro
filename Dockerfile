FROM ghcr.io/cirruslabs/flutter:stable AS build

WORKDIR /app
ARG SUPABASE_URL
ARG SUPABASE_ANON_KEY
COPY pubspec.yaml pubspec.lock ./
RUN flutter pub get
COPY . .
RUN flutter build web --release \
    --dart-define=SUPABASE_URL="${SUPABASE_URL}" \
    --dart-define=SUPABASE_ANON_KEY="${SUPABASE_ANON_KEY}"

FROM nginx:1.27-alpine
RUN apk add --no-cache gettext
COPY docker/nginx.conf.template /etc/nginx/astro.conf.template
COPY docker/entrypoint.sh /usr/local/bin/astro-entrypoint
COPY --from=build /app/build/web /usr/share/nginx/html
RUN chmod +x /usr/local/bin/astro-entrypoint
ENV PORT=10000
EXPOSE 10000
ENTRYPOINT ["/usr/local/bin/astro-entrypoint"]
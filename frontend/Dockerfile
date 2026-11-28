FROM ghcr.io/cirruslabs/flutter:stable AS build

WORKDIR /app
COPY pubspec.yaml pubspec.lock ./
RUN flutter pub get
COPY . .
RUN flutter build web --release

FROM nginx:1.27-alpine
RUN apk add --no-cache gettext
COPY docker/nginx.conf.template /etc/nginx/astro.conf.template
COPY docker/entrypoint.sh /usr/local/bin/astro-entrypoint
COPY --from=build /app/build/web /usr/share/nginx/html
RUN chmod +x /usr/local/bin/astro-entrypoint
ENV PORT=10000
EXPOSE 10000
ENTRYPOINT ["/usr/local/bin/astro-entrypoint"]
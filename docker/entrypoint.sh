#!/bin/sh
set -eu

: "${ASTRO_API_ORIGIN:?ASTRO_API_ORIGIN must be set to the Render API host}"
envsubst '${PORT} ${ASTRO_API_ORIGIN}' \
  < /etc/nginx/astro.conf.template \
  > /etc/nginx/conf.d/default.conf
exec nginx -g 'daemon off;'

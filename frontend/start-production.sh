#!/bin/sh
set -eu

: "${FLOWFORGE_DOMAIN:?Set the HTTPS hostname}"
: "${FLOWFORGE_HTTPS_PORT:=443}"
case "$FLOWFORGE_DOMAIN" in
    *[!A-Za-z0-9.-]*|.*|*.) echo "Invalid HTTPS hostname" >&2; exit 1 ;;
esac
case "$FLOWFORGE_HTTPS_PORT" in
    *[!0-9]*|''|??????*) echo "Invalid HTTPS port" >&2; exit 1 ;;
esac
if [ "$FLOWFORGE_HTTPS_PORT" -lt 1 ] || [ "$FLOWFORGE_HTTPS_PORT" -gt 65535 ]; then
    echo "Invalid HTTPS port" >&2
    exit 1
fi

for file in fullchain.pem privkey.pem; do
    if [ ! -r "/run/flowforge-tls/$file" ]; then
        echo "A readable TLS $file is required in the certificate mount" >&2
        exit 1
    fi
done

FLOWFORGE_REDIRECT_AUTHORITY="$FLOWFORGE_DOMAIN"
if [ "$FLOWFORGE_HTTPS_PORT" != 443 ]; then
    FLOWFORGE_REDIRECT_AUTHORITY="$FLOWFORGE_DOMAIN:$FLOWFORGE_HTTPS_PORT"
fi
export FLOWFORGE_REDIRECT_AUTHORITY
envsubst '${FLOWFORGE_DOMAIN} ${FLOWFORGE_REDIRECT_AUTHORITY}' \
    < /etc/nginx/flowforge-production.conf.template > /tmp/flowforge-site.conf
exec nginx -e /dev/stderr -c /etc/nginx/flowforge-nginx.conf "$@"

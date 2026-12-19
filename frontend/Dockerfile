FROM node:24-alpine@sha256:0b019592717d952c939500c73f855a8441f7b6d0b9ad4b4cdcaf086c7de477c4 AS build
WORKDIR /app
COPY package.json package-lock.json .npmrc ./
RUN npm ci --no-audit --no-fund
COPY . ./
RUN npm run build

FROM alpine:3.25.1@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e AS nginx-runtime
RUN apk upgrade --no-cache \
    && apk add --no-cache nginx=1.30.9-r0 nginx-mod-http-headers-more=1.30.9-r0 gettext-envsubst=1.0-r0 ca-certificates \
    && addgroup -g 10001 flowforge && adduser -D -H -u 10001 -G flowforge flowforge
COPY nginx-main.conf /etc/nginx/flowforge-nginx.conf
COPY --from=build /app/dist /usr/share/nginx/html
USER flowforge

FROM nginx-runtime AS production
COPY nginx-production.conf.template /etc/nginx/flowforge-production.conf.template
COPY --chmod=755 start-production.sh /usr/local/bin/flowforge-edge
ENTRYPOINT ["/usr/local/bin/flowforge-edge"]
CMD ["-g", "daemon off;"]

FROM nginx-runtime AS development
COPY nginx.conf /tmp/flowforge-site.conf
CMD ["nginx", "-e", "/dev/stderr", "-c", "/etc/nginx/flowforge-nginx.conf", "-g", "daemon off;"]

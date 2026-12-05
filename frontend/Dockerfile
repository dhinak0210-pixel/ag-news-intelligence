# Stage 1: Build the React + Vite + TypeScript SPA bundle
FROM node:22-slim AS builder

WORKDIR /app

COPY package*.json ./
RUN npm ci

COPY . ./
RUN npm run build

# Stage 2: Serve static SPA and proxy /api/ via unprivileged Nginx on port 8080
FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime

USER root
RUN apk update && apk upgrade --no-cache && rm -rf /var/cache/apk/*

ENV API_UPSTREAM=http://api:8000 \
    NGINX_ENVSUBST_FILTER="^API_UPSTREAM$"

COPY --from=builder --chown=nginx:nginx /app/dist /usr/share/nginx/html
COPY --chown=nginx:nginx nginx.conf.template /etc/nginx/templates/default.conf.template

USER nginx

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1

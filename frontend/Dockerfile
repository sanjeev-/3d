# The browser app for production: built with Vite, served by nginx, which proxies /api to the backend service.
# Build context: repo root.   docker build -f frontend/Dockerfile -t dolly-web .
FROM node:20.18-slim AS build
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
RUN npx tsc -b --noEmit && npx vite build

FROM nginx:1.27-alpine
COPY frontend/deploy/default.conf.template /etc/nginx/templates/default.conf.template
ENV DOLLY_BACKEND=backend:8000
COPY --from=build /app/frontend/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1

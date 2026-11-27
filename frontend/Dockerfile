# syntax=docker/dockerfile:1
# Образ UI: сборка Vite и nginx. Контекст сборки — каталог frontend/.
# Копируем только перечисленное: локальные node_modules и dist в образ попасть не должны.
# Новый файл или каталог, нужный сборке (например, public/), надо добавить в COPY.

FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY tsconfig.json vite.config.ts components.json index.html ./
COPY src ./src
# Vite вшивает VITE_*-переменные в бандл при сборке; пустое значение выключает Sentry.
ARG VITE_SENTRY_DSN=""
ENV VITE_SENTRY_DSN=$VITE_SENTRY_DSN
# Только сборка: проверка типов (включая тесты, читающие файлы бэкенда) выполняется в CI.
RUN npm exec --no -- vite build

FROM nginx:1.30-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80

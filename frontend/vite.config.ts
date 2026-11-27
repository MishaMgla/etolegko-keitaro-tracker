import { fileURLToPath, URL } from 'node:url';

import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // .env общий для всего проекта и лежит в корне; в код фронта попадают только переменные VITE_*.
  envDir: '..',
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    port: 5173,
    strictPort: true,
    // Только в тестах: countries.test.ts сверяет список стран с бэкендом. Dev-сервер за frontend/ не выходит.
    fs: process.env.VITEST ? { allow: ['.', '../backend/app'] } : undefined,
    // Бэкенд из `make dev`. Заголовок Origin прокси не меняет — бэкенд проверяет его на изменяющих методах.
    proxy: {
      '/api': 'http://localhost:8000',
      '/health': 'http://localhost:8000',
    },
  },
});

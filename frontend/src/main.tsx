import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { App } from '@/App';
import { initLogger } from '@/lib/logger';
import { initSentry } from '@/lib/sentry';

import './index.css';

// До рендера, чтобы поймать и ошибки первого кадра.
initLogger();
initSentry();

const root = document.getElementById('root');
if (!root) {
  throw new Error('Не найден элемент #root');
}

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

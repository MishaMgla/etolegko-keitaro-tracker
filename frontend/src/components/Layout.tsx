import { NavLink, Outlet, useLocation } from 'react-router';

import { useSystemStatus } from '@/api/hooks';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { Badge } from '@/components/ui/badge';
import { Toaster } from '@/components/ui/sonner';
import { cn } from '@/lib/utils';

const NAV_ITEMS = [
  { to: '/', label: 'Кампании', end: true },
  { to: '/create', label: 'Создать', end: false },
  { to: '/system', label: 'Система', end: false },
];

/** Профиль бэкенда: `emulator` или `fake`. Берётся из `/api/system/status` — Keitaro не вызывается. */
function ProfileIndicator() {
  const { data, isError } = useSystemStatus();
  const profile = data?.profile ?? (isError ? 'недоступен' : '…');
  return (
    <Badge variant={data ? 'secondary' : 'outline'} role="status">
      Профиль: {profile}
    </Badge>
  );
}

export function Layout() {
  const { pathname } = useLocation();
  return (
    <div className="flex min-h-svh flex-col">
      <header className="border-b">
        <div className="mx-auto flex w-full max-w-5xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
          <nav aria-label="Основная навигация" className="flex gap-1">
            {NAV_ITEMS.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  cn(
                    'rounded-md px-3 py-1.5 text-sm font-medium transition-colors hover:bg-muted',
                    isActive ? 'bg-muted text-foreground' : 'text-muted-foreground',
                  )
                }
              >
                {item.label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto">
            <ProfileIndicator />
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-6">
        {/* Ключ сбрасывает состояние ошибки при переходе на другую страницу. */}
        <ErrorBoundary key={pathname}>
          <Outlet />
        </ErrorBoundary>
      </main>
      <Toaster theme="light" richColors closeButton />
    </div>
  );
}

// Заглушка с итоговой сигнатурой: экран ошибки и отправку в логгер реализует W1-11.
import type { ReactNode } from 'react';

export interface ErrorBoundaryProps {
  children: ReactNode;
}

export function ErrorBoundary({ children }: ErrorBoundaryProps) {
  return <>{children}</>;
}

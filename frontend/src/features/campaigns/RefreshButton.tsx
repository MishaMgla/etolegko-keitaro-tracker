import { Loader2Icon, RefreshCwIcon } from 'lucide-react';

import { Button } from '@/components/ui/button';

export interface RefreshButtonProps {
  label: string;
  pending: boolean;
  onClick: () => void;
}

/**
 * Кнопка запроса в Keitaro. Во время запроса повторные нажатия игнорируются;
 * `aria-disabled`, а не `disabled`: кнопка не теряет фокус.
 */
export function RefreshButton({ label, pending, onClick }: RefreshButtonProps) {
  return (
    <Button
      type="button"
      variant="outline"
      className="aria-disabled:opacity-50"
      aria-disabled={pending}
      aria-busy={pending}
      onClick={() => {
        if (!pending) {
          onClick();
        }
      }}
    >
      {pending ? <Loader2Icon aria-hidden className="animate-spin" /> : <RefreshCwIcon aria-hidden />}
      {label}
    </Button>
  );
}

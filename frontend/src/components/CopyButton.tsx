import { CheckIcon, CopyIcon } from 'lucide-react';
import { useEffect, useState } from 'react';
import { toast } from 'sonner';

import { Button } from '@/components/ui/button';

const COPIED_FEEDBACK_MS = 2000;

export interface CopyButtonProps {
  /** Что попадёт в буфер обмена. */
  value: string;
  /** Подпись кнопки для экранного диктора. */
  label?: string;
  className?: string;
}

export function CopyButton({ value, label = 'Скопировать', className }: CopyButtonProps) {
  // Храним скопированное значение: после смены `value` отметка «скопировано» не остаётся.
  const [copiedValue, setCopiedValue] = useState<string | null>(null);
  const copied = copiedValue === value;

  useEffect(() => {
    if (copiedValue === null) {
      return;
    }
    const timer = setTimeout(() => setCopiedValue(null), COPIED_FEEDBACK_MS);
    return () => clearTimeout(timer);
  }, [copiedValue]);

  async function copy() {
    try {
      // Вне защищённого контекста (обычный http) `navigator.clipboard` отсутствует — это тоже сюда.
      await navigator.clipboard.writeText(value);
      setCopiedValue(value);
    } catch {
      toast.error('Не удалось скопировать. Выделите текст и скопируйте вручную.');
    }
  }

  return (
    <Button
      type="button"
      variant="ghost"
      size="icon-sm"
      className={className}
      aria-label={copied ? 'Скопировано' : label}
      title={copied ? 'Скопировано' : label}
      onClick={() => void copy()}
    >
      {copied ? <CheckIcon /> : <CopyIcon />}
    </Button>
  );
}

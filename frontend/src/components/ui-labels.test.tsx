// Компоненты shadcn приходят с английскими подписями; после `shadcn add --overwrite` их надо перевести снова.
import { screen } from '@testing-library/react';
import { toast } from 'sonner';
import { describe, expect, it } from 'vitest';

import { Dialog, DialogContent, DialogFooter, DialogTitle } from '@/components/ui/dialog';
import { Sheet, SheetContent, SheetTitle } from '@/components/ui/sheet';
import { renderWithProviders } from '@/test/render';

describe('подписи компонентов shadcn', () => {
  it('кнопки закрытия диалога названы по-русски', () => {
    renderWithProviders(
      <Dialog open>
        <DialogContent aria-describedby={undefined}>
          <DialogTitle>Диалог</DialogTitle>
          <DialogFooter showCloseButton />
        </DialogContent>
      </Dialog>,
    );

    expect(screen.getAllByRole('button', { name: 'Закрыть' })).toHaveLength(2);
  });

  it('крестик боковой панели назван по-русски', () => {
    renderWithProviders(
      <Sheet open>
        <SheetContent aria-describedby={undefined}>
          <SheetTitle>Панель</SheetTitle>
        </SheetContent>
      </Sheet>,
    );

    expect(screen.getByRole('button', { name: 'Закрыть' })).toBeInTheDocument();
  });

  it('крестик уведомления назван по-русски', async () => {
    renderWithProviders(<p />);

    toast.info('Проверка');

    expect(await screen.findByRole('button', { name: 'Закрыть уведомление' })).toBeInTheDocument();
  });
});

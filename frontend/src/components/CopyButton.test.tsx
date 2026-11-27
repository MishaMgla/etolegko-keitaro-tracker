import { screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { renderWithProviders } from '@/test/render';

import { CopyButton } from './CopyButton';

describe('CopyButton', () => {
  it('копирует значение и отмечает это', async () => {
    const { user } = renderWithProviders(
      <CopyButton value="https://keitaro.test/a" label="Скопировать URL" />,
    );

    await user.click(screen.getByRole('button', { name: 'Скопировать URL' }));

    expect(await screen.findByRole('button', { name: 'Скопировано' })).toBeInTheDocument();
    await expect(navigator.clipboard.readText()).resolves.toBe('https://keitaro.test/a');
  });

  it('сообщает, если скопировать не удалось', async () => {
    const { user } = renderWithProviders(<CopyButton value="x" />);
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('запрещено'));

    await user.click(screen.getByRole('button', { name: 'Скопировать' }));

    expect(await screen.findByText(/Не удалось скопировать/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Скопировано' })).not.toBeInTheDocument();
  });
});

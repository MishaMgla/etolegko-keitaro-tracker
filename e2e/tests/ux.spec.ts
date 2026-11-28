import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '../fixtures';

test('axe: основные страницы не имеют серьёзных нарушений доступности', async ({ page }) => {
  async function scan() {
    const { violations } = await new AxeBuilder({ page }).analyze();
    expect(violations.filter(({ impact }) => impact === 'critical' || impact === 'serious')).toEqual([]);
  }

  await page.goto('/');
  await expect(page.getByRole('status').filter({ hasText: 'Профиль: fake' })).toBeVisible();
  await scan();
  await page.goto('/create');
  await expect(page.getByRole('textbox', { name: 'Имя' })).toBeVisible();
  await scan();

  await page.getByRole('textbox', { name: 'Имя' }).fill('E2E доступность');
  await page.getByRole('button', { name: 'Гео' }).click();
  await page.getByRole('option', { name: /Австралия/ }).click();
  await page.keyboard.press('Escape');
  // Закрываясь, список стран возвращает фокус; клик раньше этого закрыл бы список офферов.
  await expect(page.getByRole('button', { name: 'Гео' })).toBeFocused();
  await page.getByRole('button', { name: 'Оффер' }).click();
  await page.getByRole('combobox', { name: 'Поиск оффера' }).fill('18001');
  await page.getByRole('option', { name: /18001/ }).click();
  await page.getByRole('button', { name: 'Создать', exact: true }).click();
  await page.getByRole('link', { name: 'Открыть в редакторе' }).click();
  await expect(page.getByRole('region', { name: 'Flow 2' })).toBeVisible();
  await scan();

  await page.goto('/system');
  await expect(page.getByRole('heading', { name: 'Система' })).toBeVisible();
  await scan();
});

test('мобильный редактор: добавление, архив и пустой Push', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const noOverflow = async () => expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  await page.goto('/create');
  await page.getByRole('textbox', { name: 'Имя' }).fill('E2E мобильный');
  await page.getByRole('button', { name: 'Гео' }).click();
  await page.getByRole('option', { name: /Австралия/ }).click();
  await page.keyboard.press('Escape');
  // Закрываясь, список стран возвращает фокус; клик раньше этого закрыл бы список офферов.
  await expect(page.getByRole('button', { name: 'Гео' })).toBeFocused();
  await page.getByRole('button', { name: 'Оффер' }).click();
  await page.getByRole('combobox', { name: 'Поиск оффера' }).fill('18001');
  await page.getByRole('option', { name: /18001/ }).click();
  await noOverflow();
  await page.getByRole('button', { name: 'Создать', exact: true }).click();
  await page.getByRole('link', { name: 'Открыть в редакторе' }).click();
  const stream = page.getByRole('region', { name: 'Flow 2' });
  const row = (id: number) => stream.locator(`[data-offer-id="${id}"]`);
  const action = async (id: number, name: string) => {
    await row(id).getByRole('button', { name: 'Действия оффера' }).click();
    await page.getByRole('menuitem', { name }).click();
  };
  await stream.getByRole('button', { name: 'Оффер', exact: true }).click();
  await page.getByRole('combobox', { name: 'Поиск оффера' }).fill('18002');
  await page.getByRole('option', { name: /18002/ }).click();
  await stream.getByRole('button', { name: 'Добавить' }).click();
  await expect(row(18002)).toBeVisible();
  await action(18001, 'Удалить');
  await expect(row(18001)).toHaveAttribute('data-status', 'removed');
  await action(18001, 'Вернуть');
  await expect(row(18001)).toHaveAttribute('data-status', 'active');
  await action(18001, 'Удалить');
  await action(18002, 'Удалить');
  await noOverflow();
  await stream.getByRole('button', { name: 'Push' }).click();
  const dialog = page.getByRole('alertdialog');
  await expect(dialog).toBeVisible();
  await noOverflow();
  await dialog.getByRole('button', { name: 'Опубликовать' }).click();
  await expect(dialog).toBeHidden();
  await expect(stream.getByRole('button', { name: 'Push' })).toBeDisabled();
  await noOverflow();
});

test('создание и редактирование кампании с клавиатуры', async ({ page }) => {
  const tabTo = async (target: import('@playwright/test').Locator) => {
    await expect(target).toBeVisible();
    for (let i = 0; i < 60; i++) {
      if (await target.evaluate((element) => element === document.activeElement)) return;
      await page.keyboard.press('Tab');
    }
    await expect(target).toBeFocused();
  };
  const activate = async (target: import('@playwright/test').Locator) => {
    await tabTo(target);
    await page.keyboard.press('Enter');
  };
  await page.goto('/create');
  await tabTo(page.getByRole('textbox', { name: 'Имя' }));
  await page.keyboard.type('E2E keyboard');
  await activate(page.getByRole('button', { name: 'Гео' }));
  await page.keyboard.type('AU');
  await expect(page.getByRole('option', { name: /Австралия/ })).toBeVisible();
  await page.keyboard.press('Enter');
  await page.keyboard.press('Escape');
  // Закрываясь, список стран возвращает фокус; клик раньше этого закрыл бы список офферов.
  await expect(page.getByRole('button', { name: 'Гео' })).toBeFocused();
  await activate(page.getByRole('button', { name: 'Оффер' }));
  await page.keyboard.type('18001');
  await expect(page.getByRole('option', { name: /18001/ })).toBeVisible();
  await page.keyboard.press('Enter');
  await activate(page.getByRole('button', { name: 'Создать', exact: true }));
  await activate(page.getByRole('link', { name: 'Открыть в редакторе' }));
  const stream = page.getByRole('region', { name: 'Flow 2' });
  const row = (id: number) => stream.locator(`[data-offer-id="${id}"]`);
  await activate(stream.getByRole('button', { name: 'Оффер' }));
  await page.keyboard.type('18002');
  await expect(page.getByRole('option', { name: /18002/ })).toBeVisible();
  await page.keyboard.press('Enter');
  await activate(stream.getByRole('button', { name: 'Добавить' }));
  await expect(row(18002)).toBeVisible();
  await activate(row(18001).getByRole('button', { name: 'Удалить' }));
  await expect(row(18001)).toHaveAttribute('data-status', 'removed');
  await activate(row(18001).getByRole('button', { name: 'Вернуть' }));
  await expect(row(18001)).toHaveAttribute('data-status', 'active');
  await activate(stream.getByRole('button', { name: 'Push' }));
  await expect(stream.getByRole('button', { name: 'Push' })).toBeDisabled();
  await activate(row(18001).getByRole('button', { name: 'Удалить' }));
  await expect(row(18001)).toHaveAttribute('data-status', 'removed');
  await activate(row(18002).getByRole('button', { name: 'Удалить' }));
  await expect(row(18002)).toHaveAttribute('data-status', 'removed');
  const push = stream.getByRole('button', { name: 'Push' });
  await activate(push);
  await expect(page.getByRole('alertdialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('alertdialog')).toBeHidden();
  await expect(push).toBeFocused();
});

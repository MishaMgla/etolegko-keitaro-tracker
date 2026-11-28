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

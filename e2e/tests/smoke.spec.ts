import { expect, test } from '../fixtures';

test('главная открывается с профилем fake и журнал fake доступен', async ({ page, fake }) => {
  await page.goto('/');
  await expect(page.locator('#root')).toBeVisible();
  await expect(page.getByRole('status').filter({ hasText: 'Профиль: fake' })).toBeVisible();
  expect(Array.isArray(await fake.calls())).toBe(true);
});

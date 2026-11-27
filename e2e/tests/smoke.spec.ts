import { expect, test } from '@playwright/test';

// Пропущен до появления стека: включит W3-06 (инфраструктура e2e, карточка W3-07).
test.skip('главная страница открывается', async ({ page }) => {
  await page.goto('/');

  await expect(page.locator('#root')).toBeVisible();
});

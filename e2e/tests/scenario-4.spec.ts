import { expect, test } from '../fixtures';

test('scenario-4: ошибка создания находится в журнале по коду запроса', async ({ page, context, fake }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await fake.faults.add({ method: 'POST', path: '/campaigns', mode: 'status_502', times: 1 });

  await page.goto('/create');
  await page.getByRole('textbox', { name: 'Имя' }).fill('E2E ошибка создания');
  await page.getByRole('button', { name: 'Гео' }).click();
  await page.getByRole('option', { name: /Австралия/ }).click();
  await page.keyboard.press('Escape');
  // Закрываясь, список стран возвращает фокус; клик раньше этого закрыл бы список офферов.
  await expect(page.getByRole('button', { name: 'Гео' })).toBeFocused();
  await page.getByRole('button', { name: 'Оффер' }).click();
  await page.getByRole('combobox', { name: 'Поиск оффера' }).fill('18001');
  await page.getByRole('option', { name: /18001/ }).click();

  const responsePromise = page.waitForResponse((response) =>
    new URL(response.url()).pathname === '/api/campaigns' && response.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Создать', exact: true }).click();
  const response = await responsePromise;
  expect(response.status()).toBe(502);
  const requestId = response.headers()['x-request-id'];
  expect(requestId).toMatch(/^[0-9a-f-]{36}$/);
  const error = await response.json();
  expect(error.request_id).toBe(requestId);
  expect(error.detail).toBeTruthy();

  const alert = page.getByRole('alert');
  await expect(alert).toContainText(error.detail);
  await expect(alert).toContainText(`Код: ${requestId.slice(0, 8)}`);
  await alert.getByRole('button', { name: 'Скопировать код запроса' }).click();
  await expect(alert.getByRole('button', { name: 'Скопировано' })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(requestId);

  await page.getByRole('link', { name: 'Система' }).click();
  const search = page.getByRole('searchbox', { name: 'Код запроса' });
  await search.click();
  await page.keyboard.press('Control+V');
  await expect(search).toHaveValue(requestId);
  const row = page.getByRole('row').filter({ has: page.locator(`code[title="${requestId}"]`) });
  await expect(row).toBeVisible();
  await expect(row).toContainText('Бэкенд');
  await row.getByRole('button', { name: 'Показать подробности' }).click();
  await expect(page.getByText('/api/campaigns', { exact: true })).toBeVisible();
  await expect(page.getByText(requestId, { exact: true })).toBeVisible();
});

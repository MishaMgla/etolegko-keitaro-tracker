import { expect, test } from '../fixtures';

test('scenario-1: создание кампании и переход в редактор', async ({ page, fake }) => {
  await page.goto('/create');
  await page.getByRole('textbox', { name: 'Имя' }).fill('E2E создание');
  await page.getByRole('button', { name: 'Гео' }).click();
  await page.getByRole('option', { name: /Австралия/ }).click();
  await page.keyboard.press('Escape');
  // Закрываясь, список стран возвращает фокус; клик раньше этого закрыл бы список офферов.
  await expect(page.getByRole('button', { name: 'Гео' })).toBeFocused();
  await page.getByRole('button', { name: 'Оффер' }).click();
  await page.getByRole('combobox', { name: 'Поиск оффера' }).fill('18001');
  await page.getByRole('option', { name: /18001/ }).click();
  await page.getByRole('button', { name: 'Создать', exact: true }).dblclick();

  await expect(page.getByRole('heading', { name: 'Кампания создана' })).toBeVisible();
  const state = await fake.state();
  expect(state.campaigns).toHaveLength(1);
  const campaign = state.campaigns[0];
  expect(campaign).toMatchObject({ name: 'E2E создание', domain_id: 1813, group_id: 10332, traffic_source_id: 836 });
  expect(state.streams).toHaveLength(2);
  expect(state.streams).toEqual(expect.arrayContaining([
    expect.objectContaining({
      campaign_id: campaign.id, position: 1, schema: 'redirect', action_payload: 'https://google.com',
      filters: [expect.objectContaining({ name: 'country', mode: 'accept', payload: ['AU'] })],
    }),
    expect.objectContaining({
      campaign_id: campaign.id, position: 2, schema: 'landings', filters: [],
      offers: [expect.objectContaining({ offer_id: 18001, share: 100 })],
    }),
  ]));
  await expect(page.locator('code')).toHaveText(`https://kt-emulator.test/${campaign.alias}`);
  const editor = page.getByRole('link', { name: 'Открыть в редакторе' });
  await expect(editor).toBeVisible();
  const calls = await fake.calls();
  expect(calls.filter((call: { method: string; path: string }) => call.method === 'POST' && call.path === '/campaigns')).toHaveLength(1);
  const streamPath = `/campaigns/${campaign.id}/streams`;
  const streamCalls = calls.filter((call: { method: string; path: string }) => call.method === 'GET' && call.path === streamPath).length;
  await editor.click();
  await expect(page.getByRole('heading', { name: 'E2E создание' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Flow 2' })).toBeVisible();
  expect((await fake.calls()).filter((call: { method: string; path: string }) => call.method === 'GET' && call.path === streamPath)).toHaveLength(streamCalls);
});

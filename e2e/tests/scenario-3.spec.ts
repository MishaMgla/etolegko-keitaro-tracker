import { expect, test } from '../fixtures';

test('scenario-3: конфликт, слияние и успешная публикация', async ({ page, fake }) => {
  const { campaign, streams } = await fake.seed('video');
  const streamId = streams[1].id;
  await page.goto(`/campaigns/${campaign.id}`);
  const stream = page.getByRole('region', { name: 'Flow 2' });
  await expect(stream.getByText('18003', { exact: true })).toBeVisible();
  await stream.getByRole('button', { name: 'Оффер', exact: true }).click();
  await page.getByRole('combobox', { name: 'Поиск оффера' }).fill('18004');
  await page.getByRole('option', { name: /18004/ }).click();
  await stream.getByRole('button', { name: 'Добавить' }).click();
  await expect(stream.locator('[data-offer-id="18004"]')).toContainText('Не опубликован');
  await fake.putStreamOffers(streamId, [
    { offer_id: 18001, share: 40 }, { offer_id: 18002, share: 30 }, { offer_id: 18003, share: 30 },
  ]);
  const conflict = page.waitForResponse((response) => response.url().endsWith(`/api/streams/${streamId}/push`) && response.request().method() === 'POST');
  await stream.getByRole('button', { name: 'Push' }).click();
  expect((await conflict).status()).toBe(409);
  await expect(stream.getByText('Поток изменён в Keitaro')).toBeVisible();
  await expect(stream.locator('[data-offer-id="18004"]')).toContainText('Не опубликован');
  await stream.getByRole('button', { name: 'Получить потоки' }).click();
  await expect(stream.getByText('Поток изменён в Keitaro')).toBeHidden();
  for (const id of [18001, 18002, 18003, 18004]) {
    await expect(stream.locator(`[data-offer-id="${id}"]`).getByRole('cell').nth(3)).toContainText('25');
  }
  await stream.getByRole('button', { name: 'Push' }).click();
  await expect(stream).not.toHaveClass(/bg-yellow-50/);
  await expect(stream.getByRole('button', { name: 'Push' })).toBeDisabled();
  const remote = (await fake.state()).streams.find((item: { id: number }) => item.id === streamId);
  expect(remote.offers.map(({ offer_id, share }: { offer_id: number; share: number }) => ({ offer_id, share }))).toEqual([
    { offer_id: 18001, share: 25 }, { offer_id: 18002, share: 25 },
    { offer_id: 18003, share: 25 }, { offer_id: 18004, share: 25 },
  ]);
});

import { expect, test } from '../fixtures';

test('scenario-6: архив и черновик переживают публикацию и рестарт', async ({ page, fake, restartBackend }) => {
  test.setTimeout(120_000);
  const { campaign, streams } = await fake.seed('video');
  const streamId = streams[1].id;
  await fake.putStreamOffers(streamId, [{ offer_id: 18001, share: 50 }, { offer_id: 18002, share: 50 }]);
  await page.goto(`/campaigns/${campaign.id}`);
  const stream = page.getByRole('region', { name: 'Flow 2' });
  const row = (id: number) => stream.locator(`[data-offer-id="${id}"]`);
  const add = async (id: number) => {
    await stream.getByRole('button', { name: 'Оффер', exact: true }).click();
    await page.getByRole('combobox', { name: 'Поиск оффера' }).fill(String(id));
    await page.getByRole('option', { name: new RegExp(String(id)) }).click();
    await stream.getByRole('button', { name: 'Добавить' }).click();
    await expect(row(id)).toContainText('Не опубликован');
  };
  await expect(row(18002)).toBeVisible();
  await add(18003);
  await fake.putStreamOffers(streamId, [{ offer_id: 18002, share: 100 }]);
  await page.getByRole('button', { name: 'Получить потоки' }).click();
  await expect(row(18001)).toHaveAttribute('data-status', 'removed');
  await expect(row(18001)).toHaveClass(/bg-neutral-100/);
  for (const id of [18002, 18003]) await expect(row(id).getByRole('cell').nth(3)).toContainText('50');
  await stream.getByRole('button', { name: 'Push' }).click();
  await expect(stream).not.toHaveClass(/bg-yellow-50/);
  await expect(stream.getByRole('button', { name: 'Push' })).toBeDisabled();
  const remote = (await fake.state()).streams.find((item: { id: number }) => item.id === streamId);
  expect(remote.offers.map(({ offer_id, share }: { offer_id: number; share: number }) => ({ offer_id, share }))).toEqual([
    { offer_id: 18002, share: 50 }, { offer_id: 18003, share: 50 },
  ]);
  await add(18005);
  await restartBackend();
  expect((await fake.state()).streams.find((item: { id: number }) => item.id === streamId).offers).toEqual(remote.offers);
  await page.reload();
  await expect(row(18005)).toContainText('Не опубликован');
  await expect(stream).toHaveClass(/bg-yellow-50/);
  await row(18002).getByRole('button', { name: 'Закрепить' }).click();
  await expect(row(18002).getByRole('button', { name: 'Открепить' })).toBeVisible();
  await add(18004);
  await stream.getByRole('button', { name: 'Отменить' }).click();
  await expect(stream.getByRole('button', { name: 'Push' })).toBeDisabled();
  await expect(row(18004)).toHaveCount(0);
  await expect(row(18005)).toHaveCount(0);
  await expect(row(18002).getByRole('button', { name: 'Закрепить' })).toBeVisible();
  for (const id of [18002, 18003]) await expect(row(id).getByRole('cell').nth(3)).toHaveText(/50$/);
  await expect(row(18001)).toHaveAttribute('data-status', 'removed');
  await stream.getByRole('button', { name: 'История' }).click();
  const history = page.getByRole('dialog', { name: 'История' });
  await expect(history.getByText('Внешнее изменение', { exact: false })).toBeVisible();
  await expect(history.locator('p').filter({ hasText: /^Опубликовано ·/ })).toHaveCount(1);
});

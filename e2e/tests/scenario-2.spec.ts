import { expect, test } from '../fixtures';

test('scenario-2: редактирование потока как в видео', async ({ page, fake }) => {
  test.setTimeout(120_000);
  const seeded = await fake.seed('video');
  const streamId = seeded.streams[1].id;
  const card = page.getByRole('region', { name: 'Flow 2' });
  const row = (id: number) => card.locator(`tr[data-offer-id="${id}"]`);
  const share = async (id: number, value: string) => {
    // В ячейке есть подпись для мобильной вёрстки (на широком экране скрыта) и значок закрепления.
    await expect(row(id).getByRole('cell').nth(3)).toHaveText(new RegExp(`^(Доля, %)?\\s*${value}(\\s*Закреплён)?$`));
  };
  const remote = async (offers: [number, number][]) => {
    const state = await fake.state();
    const stream = state.streams.find((item: { id: number }) => item.id === streamId);
    expect(stream.offers.map((offer: { offer_id: number; share: number }) => [offer.offer_id, offer.share]))
      .toEqual(offers);
  };
  const add = async (id: number) => {
    await card.getByRole('button', { name: 'Оффер', exact: true }).click();
    await page.getByRole('combobox', { name: 'Поиск оффера' }).fill(String(id));
    await page.getByRole('option', { name: new RegExp(String(id)) }).click();
    await card.getByRole('button', { name: 'Добавить' }).click();
    await expect(row(id)).toBeVisible();
  };
  const push = async (offers: [number, number][]) => {
    await card.getByRole('button', { name: 'Push' }).click();
    await expect(card).not.toHaveClass(/bg-yellow-50/);
    await remote(offers);
  };

  await page.goto('/');
  await page.getByRole('link', { name: seeded.campaign.name, exact: true }).click();
  await expect(card).toBeVisible();
  await share(18001, '34');
  await share(18002, '33');
  await share(18003, '33');
  await add(18004);
  await expect(card).toHaveClass(/bg-yellow-50/);
  await expect(card.getByText('Есть изменения: 1')).toBeVisible();
  await share(18001, '34 → 25');
  await share(18002, '33 → 25');
  await share(18003, '33 → 25');
  await share(18004, '0 → 25');

  await page.reload();
  await expect(card).toHaveClass(/bg-yellow-50/);
  await share(18004, '0 → 25');
  await remote([[18001, 34], [18002, 33], [18003, 33]]);
  const four: [number, number][] = [[18001, 25], [18002, 25], [18003, 25], [18004, 25]];
  await push(four);

  await row(18004).getByRole('button', { name: 'Удалить' }).click();
  await share(18001, '25 → 34');
  await share(18002, '25 → 33');
  await share(18003, '25 → 33');
  await expect(row(18004)).toHaveClass(/bg-neutral-100/);
  await expect(row(18004).getByText('Удалён')).toBeVisible();
  await push([[18001, 34], [18002, 33], [18003, 33]]);
  await expect(row(18004).getByRole('button', { name: 'Вернуть' })).toBeVisible();
  await row(18004).getByRole('button', { name: 'Вернуть' }).click();
  await push(four);

  await fake.putStreamOffers(streamId, [{ offer_id: 18001, share: 25 }, { offer_id: 18002, share: 25 }]);
  await page.getByRole('button', { name: 'Получить потоки' }).click();
  await expect(card.getByText('Неверная сумма долей: 50%')).toBeVisible();
  for (const id of [18003, 18004]) {
    await expect(row(id)).toHaveClass(/bg-neutral-100/);
    await expect(row(id).getByText('Удалён')).toBeVisible();
  }
  await row(18001).getByRole('button', { name: 'Закрепить' }).click();
  await expect(row(18001).getByRole('img', { name: 'Закреплён' })).toBeVisible();
  await row(18003).getByRole('button', { name: 'Вернуть' }).click();
  await share(18001, '25');
  await share(18002, '25 → 38');
  await share(18003, '0 → 37');
  const final: [number, number][] = [[18001, 25], [18002, 38], [18003, 37]];
  await push(final);

  await add(18005);
  await row(18002).getByRole('button', { name: 'Удалить' }).click();
  await expect(row(18002).getByText('Удалён')).toBeVisible();
  await card.getByRole('button', { name: 'Отменить' }).click();
  await expect(card).not.toHaveClass(/bg-yellow-50/);
  await expect(row(18005)).toHaveCount(0);
  await share(18001, '25');
  await share(18002, '38');
  await share(18003, '37');
  await expect(row(18004).getByText('Удалён')).toBeVisible();
  await remote(final);
});

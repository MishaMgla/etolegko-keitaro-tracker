import { execFile } from 'node:child_process';
import { resolve } from 'node:path';
import { promisify } from 'node:util';
import { expect, test } from '../fixtures';

test('zero-calls: карточка, фокус, поиск и система не обращаются к Keitaro', async ({ page, fake }) => {
  const { campaign } = await fake.seed('video');
  await page.goto('/');
  await expect(page.getByRole('link', { name: 'Video demo' })).toBeVisible();
  await page.goto(`/campaigns/${campaign.id}`);
  await expect(page.getByRole('region', { name: 'Flow 2' })).toBeVisible();

  // Истекают серверные TTL каталога и списка кампаний, а не только часы браузера.
  await promisify(execFile)('docker', [
    'compose', '--env-file', '/dev/null', '-p', process.env.COMPOSE_PROJECT_NAME || 'ktt-e2e',
    '-f', 'docker-compose.yml', '-f', 'docker-compose.e2e.yml', '--profile', 'fake',
    'exec', '-T', 'backend', 'python', '-c',
    "import sqlite3; c=sqlite3.connect('/app/data/fake/app.db'); cur=c.execute(\"UPDATE meta SET value='2000-01-01T00:00:00+00:00' WHERE key IN ('offers_synced_at', 'campaigns_listed_at')\"); assert cur.rowcount == 2; c.commit()",
  ], { cwd: resolve(__dirname, '../..'), timeout: 30_000 });

  const calls = await fake.calls();
  await page.reload();
  await expect(page.getByRole('region', { name: 'Flow 2' })).toBeVisible();
  expect(await fake.calls()).toEqual(calls);

  await page.evaluate(() => {
    window.dispatchEvent(new Event('focus'));
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await page.waitForTimeout(500);
  expect(await fake.calls()).toEqual(calls);

  await page.getByRole('region', { name: 'Flow 2' }).getByRole('button', { name: 'Оффер' }).click();
  const search = page.getByRole('combobox', { name: 'Поиск оффера' });
  for (const query of ['1', '18', '180']) {
    const response = page.waitForResponse((r) => r.url().includes(`/api/offers?q=${query}`) && r.ok());
    await search.fill(query);
    await response;
  }
  expect(await fake.calls()).toEqual(calls);

  const errors = page.waitForResponse((r) => r.url().includes('/api/system/errors') && r.ok());
  await page.getByRole('link', { name: 'Система' }).click();
  await errors;
  await expect(page.getByRole('heading', { name: 'Система' })).toBeVisible();
  expect(await fake.calls()).toEqual(calls);
});

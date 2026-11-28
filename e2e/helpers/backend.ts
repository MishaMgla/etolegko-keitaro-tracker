import { execFile } from 'node:child_process';
import { resolve } from 'node:path';
import { promisify } from 'node:util';
import { expect, type APIRequestContext } from '@playwright/test';

const appURL = process.env.E2E_BASE_URL || 'http://127.0.0.1:18080';
const root = resolve(__dirname, '../..');

export async function waitForReady(request: APIRequestContext) {
  await expect.poll(async () => {
    try {
      const ready = await request.get(`${appURL}/health/ready`);
      if (!ready.ok()) return false;
      const status = await request.get(`${appURL}/api/offers/status`);
      return status.ok() && (await status.json()).count > 0;
    } catch {
      return false;
    }
  }, { timeout: 60_000 }).toBe(true);
}

export async function restartBackend(request: APIRequestContext) {
  await promisify(execFile)('docker', [
    'compose', '--env-file', '/dev/null', '-p', process.env.COMPOSE_PROJECT_NAME || 'ktt-e2e',
    '-f', 'docker-compose.yml', '-f', 'docker-compose.e2e.yml', '--profile', 'fake', 'restart', 'backend',
  ], { cwd: root });
  await waitForReady(request);
}

// Upload to finished, downloadable result in a real browser. See smoke.config.js. No sound is checked: TTS is off.
import { test, expect } from '@playwright/test';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { FAKE_LLM_PORT } from './fake-llm.js';
import { downloadExport, quipRows, upload } from './helpers.js';
import { E2E_DIR, PYTHON, startBackend, stopBackend } from './stack.js';

const CLIP_SECONDS = 14.5; // two analysis windows: 0-10 s and 10-14.5 s
// Set here so backend/.env on a developer's PC cannot change what the check expects.
const BACKEND_ENV = {
  LLM_BASE_URL: `http://127.0.0.1:${FAKE_LLM_PORT}/v1`,
  TTS_ENABLED: 'false',
  WINDOW_SECONDS: '10',
  FRAMES_PER_WINDOW: '6',
  MIN_QUIP_GAP_SEC: '4.5',
};
const CLOSED_PORT_URL = 'http://127.0.0.1:9/v1';
const line = (t, frames) => `${t}s: Test line from the fake model: ${frames} frames received. (no audio)`;
const ROWS = [line(1, 6), line(6, 6), line(11, 5)]; // the last window is 4.5 s long, so it sends 5 frames

let ffmpeg;
let clip;
let page;

// What `ffmpeg -i` prints about a file (CI may have no ffprobe). It exits non-zero without an output file.
const describeMedia = (file) => spawnSync(ffmpeg, ['-hide_banner', '-i', file], { encoding: 'utf8' }).stderr;
const seconds = (info) => {
  const [, h, m, s] = info.match(/Duration: (\d+):(\d+):([\d.]+)/);
  return Number(h) * 3600 + Number(m) * 60 + Number(s);
};

// A VP9 picture and AAC sound in an .mp4: the bundled Chromium can play it, and the backend has to convert it.
const makeClip = () => {
  const dir = path.join(E2E_DIR, 'data', 'media');
  fs.mkdirSync(dir, { recursive: true });
  const out = path.join(dir, 'smoke.mp4');
  execFileSync(ffmpeg, ['-v', 'error', '-y',
    '-f', 'lavfi', '-i', `testsrc2=size=640x360:rate=30:duration=${CLIP_SECONDS}`,
    '-f', 'lavfi', '-i', `sine=frequency=440:duration=${CLIP_SECONDS}`,
    '-c:v', 'libvpx-vp9', '-deadline', 'realtime', '-cpu-used', '8', '-pix_fmt', 'yuv420p', '-c:a', 'aac', out]);
  return out;
};

const expectFinishedJob = async () => {
  await expect(page.locator('strong', { hasText: /^Done$/ })).toBeVisible({ timeout: 90 * 1000 });
  await expect(quipRows(page)).toHaveText(ROWS);
  await expect(page.getByRole('status').filter({ hasText: 'Audio is unavailable for this clip' })).toBeVisible();
};

// serial with one shared page: the reload and the download belong to the job the first test uploaded
test.describe.configure({ mode: 'serial' });

test.beforeAll(async ({ browser }) => {
  ffmpeg = execFileSync(PYTHON, ['-c', 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())'], { encoding: 'utf8' }).trim();
  clip = makeClip();
  await startBackend(BACKEND_ENV);
  page = await browser.newPage();
});
test.afterAll(async () => {
  await page?.close();
  await stopBackend();
});

test('an uploaded clip ends as three commentary lines and a no-audio notice', async () => {
  await upload(page, clip);
  await expectFinishedJob();
});

test('a reload brings the finished job back', async () => {
  await page.reload();
  await expectFinishedJob();
});

test('Download video saves an H.264 mp4 with sound, as long as the clip', async () => {
  const { file } = await downloadExport(page, 'smoke-download.mp4');
  const info = describeMedia(file);
  expect(info).toMatch(/Input #0, mov,mp4/);
  expect(info).toMatch(/Stream #0.*Video: h264/);
  expect(info).toMatch(/Stream #0.*Audio: /);
  expect(Math.abs(seconds(info) - seconds(describeMedia(clip)))).toBeLessThan(0.5);
});

test('with the model down, the page says so and takes another upload', async () => {
  await stopBackend();
  await startBackend({ ...BACKEND_ENV, LLM_BASE_URL: CLOSED_PORT_URL });
  await upload(page, clip);
  // the alert in the page header; the toast repeats the same text
  await expect(page.getByRole('banner').getByRole('alert'))
    .toHaveText('The AI model is not reachable or timed out. Is llama-server running?', { timeout: 60 * 1000 });
  await expect(page.locator('input[type=file]')).toBeEnabled();
});

test('Cancel stops a clip the model is working on and takes another upload', async () => {
  // a model that accepts requests and never answers, so the job is still running when Cancel is clicked
  const silent = http.createServer(() => {});
  await new Promise((resolve) => { silent.listen(0, '127.0.0.1', resolve); });
  try {
    await stopBackend();
    await startBackend({ ...BACKEND_ENV, LLM_BASE_URL: `http://127.0.0.1:${silent.address().port}/v1` });
    await upload(page, clip);
    await expect(page.locator('strong', { hasText: /^Analyzing video$/ })).toBeVisible({ timeout: 60 * 1000 });
    page.once('dialog', (dialog) => dialog.accept());
    const clicked = Date.now();
    await page.getByRole('button', { name: 'Cancel' }).click();
    await expect(page.locator('input[type=file]')).toBeEnabled();
    console.log(`Cancel: file button enabled ${Date.now() - clicked} ms after the click`);
    await expect(page.getByRole('status').filter({ hasText: 'Cancelled. You can choose another clip.' })).toBeVisible();
  } finally {
    silent.closeAllConnections();
    silent.close();
  }
});

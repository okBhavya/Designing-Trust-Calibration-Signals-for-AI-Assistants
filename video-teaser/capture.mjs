// Captures real UI from the current development build (.output/chrome-mv3-dev) at 2x:
// overlay states from the overlay preview page, and the Research Participation settings tab.
// Run `npx wxt build --mode development` first. Nothing in the extension source is changed.
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { launch } from './lib/cdp.mjs';
import { serve } from './lib/serve.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const build = resolve(here, '../.output/chrome-mv3-dev');
const out = join(here, 'assets/raw');
mkdirSync(out, { recursive: true });

const CARD = '#0f1724';
const PORT = 8766;
const server = await serve(build, PORT);
const page = await launch({ width: 1500, height: 1200, scale: 2, port: 9334 });

async function shot(name, rect, pad = 0) {
  const png = await page.screenshot({
    clip: { x: rect.x - pad, y: rect.y - pad, width: rect.width + pad * 2, height: rect.height + pad * 2, scale: 1 },
    captureBeyondViewport: true,
  });
  writeFileSync(join(out, `${name}.png`), png);
  console.log('captured', name, Math.round(rect.width), 'x', Math.round(rect.height));
}

try {
  // ---- Overlay states -------------------------------------------------------
  // Every cell gets the video's card colour before React renders, so the overlay
  // detects a dark host on its own, exactly as it does on a dark ChatGPT page.
  await page.addInitScript(`
    document.addEventListener('DOMContentLoaded', () => {
      const s = document.createElement('style');
      // Only the colour changes: the overlay lays itself out against the answer
      // paragraph, so the page structure is left exactly as built.
      s.textContent = '.cell{background:${CARD} !important;color:#e8edf3 !important}';
      document.head.appendChild(s);
    });
  `);
  await page.goto(`http://127.0.0.1:${PORT}/overlay-preview.html`);
  await page.eval('new Promise(r => setTimeout(r, 1200))');

  const states = {
    checking: ['Checking', 0],
    high: ['High', 0],
    'high-expanded': ['High', 1],
    partial: ['High, 4 of 5', 0],
    medium: ['Medium', 0],
    capped: ['Medium (high agreement', 0],
    low: ['Low', 0],
    'low-expanded': ['Low', 1],
    unable: ['Unable to assess', 0],
    failed: ['Verification failed', 0],
  };
  for (const [name, [title, variant]] of Object.entries(states)) {
    const rect = await page.eval(`(() => {
      const state = [...document.querySelectorAll('.state')].find(el => el.textContent.trim().startsWith(${JSON.stringify(title)}) &&
        (${JSON.stringify(title)} !== 'High' || el.textContent.trim().startsWith('Highhigh')) &&
        (${JSON.stringify(title)} !== 'Medium' || el.textContent.trim().startsWith('Mediummedium')) &&
        (${JSON.stringify(title)} !== 'Low' || el.textContent.trim().startsWith('Lowlow')));
      if (!state) return null;
      const dark = state.nextElementSibling.nextElementSibling;
      const host = dark.querySelectorAll('[data-calibrai-overlay]')[${variant}];
      host.scrollIntoView({ block: 'center' });
      const r = host.getBoundingClientRect();
      return { x: r.x + window.scrollX, y: r.y + window.scrollY, width: r.width, height: r.height };
    })()`);
    if (!rect) { console.warn('missing state', name); continue; }
    await page.eval('new Promise(r => setTimeout(r, 150))');
    await shot(name, rect, 14);
  }

  // ---- Research Participation tab ------------------------------------------
  // The options page expects the extension APIs; a capture-time stub provides
  // in-memory storage so the real page renders outside the extension.
  await page.addInitScript(`
    (() => {
      const store = { mode: 'api', apiBaseUrl: 'http://127.0.0.1:8010', participantId: '00000000-0000-4000-8000-000000000000', sessionToken: 'demo' };
      const listeners = [];
      const area = {
        get: async (keys) => {
          if (keys == null) return { ...store };
          const list = typeof keys === 'string' ? [keys] : Array.isArray(keys) ? keys : Object.keys(keys);
          const res = {};
          for (const k of list) if (k in store) res[k] = store[k]; else if (keys && typeof keys === 'object' && !Array.isArray(keys)) res[k] = keys[k];
          return res;
        },
        set: async (items) => { Object.assign(store, items); },
        remove: async (keys) => { for (const k of [].concat(keys)) delete store[k]; },
        clear: async () => { for (const k of Object.keys(store)) delete store[k]; },
        onChanged: { addListener: (fn) => listeners.push(fn), removeListener() {} },
      };
      const api = {
        runtime: { id: 'teaser', getURL: (p) => p, sendMessage: async () => ({}), onMessage: { addListener() {}, removeListener() {} } },
        storage: { local: area, sync: area, session: area, onChanged: { addListener: (fn) => listeners.push(fn), removeListener() {} } },
        tabs: { query: async () => [], create: async () => ({}) },
      };
      globalThis.chrome = api;
      globalThis.browser = api;
    })();
  `);
  await page.send('Emulation.setDeviceMetricsOverride', { width: 1100, height: 1500, deviceScaleFactor: 2, mobile: false });
  await page.goto(`http://127.0.0.1:${PORT}/options.html#research`);
  await page.eval('new Promise(r => setTimeout(r, 1200))');
  const info = await page.eval(`(() => ({ text: document.body.innerText.slice(0, 400), h: document.documentElement.scrollHeight }))()`);
  console.log('options page text:', JSON.stringify(info.text));
  // Tick the opt-in box so the frame shows the choice being made.
  await page.eval(`(() => { const box = [...document.querySelectorAll('input[type=checkbox]')][0]; if (box && !box.checked) box.click(); })()`);
  await page.eval('new Promise(r => setTimeout(r, 300))');
  await shot('options-research', { x: 0, y: 0, width: 1100, height: Math.min(info.h, 1500) });
} finally {
  await page.close();
  server.close();
}

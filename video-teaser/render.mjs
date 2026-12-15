// Renders teaser.html frame by frame in headless Chrome.
//   node render.mjs --stills 0.5,1.8,...   -> build/stills/t-<time>.png for review
//   node render.mjs                        -> build/video-only.mp4 (1920x1080, 30 fps, H.264)
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { launch } from './lib/cdp.mjs';
import { serve } from './lib/serve.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const FPS = 30;
const DURATION = 34;
const args = process.argv.slice(2);
const stillsArg = args.includes('--stills') ? args[args.indexOf('--stills') + 1] : null;

mkdirSync(join(here, 'build', 'stills'), { recursive: true });
const server = await serve(here, 8768);
const page = await launch({ width: 1920, height: 1080, scale: 1, port: 9336 });

try {
  await page.goto('http://127.0.0.1:8768/teaser.html');
  await page.eval('window.ready');

  const frame = async (t) => {
    await page.eval(`window.renderFrame(${t})`);
    return page.screenshot({ optimizeForSpeed: true, clip: { x: 0, y: 0, width: 1920, height: 1080, scale: 1 } });
  };

  if (stillsArg) {
    for (const t of stillsArg.split(',').map(Number)) {
      writeFileSync(join(here, 'build', 'stills', `t-${t.toFixed(2)}.png`), await frame(t));
      console.log('still', t);
    }
  } else {
    const out = join(here, 'build', 'video-only.mp4');
    const ff = spawn('ffmpeg', [
      '-y', '-loglevel', 'error',
      '-f', 'image2pipe', '-framerate', String(FPS), '-c:v', 'png', '-i', '-',
      '-c:v', 'libx264', '-preset', 'slow', '-crf', '16', '-pix_fmt', 'yuv420p',
      '-profile:v', 'high', '-r', String(FPS), '-movflags', '+faststart', out,
    ], { stdio: ['pipe', 'inherit', 'inherit'] });
    const total = FPS * DURATION;
    const started = Date.now();
    for (let i = 0; i < total; i++) {
      const png = await frame(i / FPS);
      if (!ff.stdin.write(png)) await new Promise((r) => ff.stdin.once('drain', r));
      if (i % 60 === 0) console.log(`frame ${i}/${total}  ${((Date.now() - started) / 1000).toFixed(0)}s`);
    }
    ff.stdin.end();
    await new Promise((r, j) => ff.on('close', (code) => (code === 0 ? r() : j(new Error(`ffmpeg exited ${code}`)))));
    console.log('wrote', out);
  }
} finally {
  await page.close();
  server.close();
}

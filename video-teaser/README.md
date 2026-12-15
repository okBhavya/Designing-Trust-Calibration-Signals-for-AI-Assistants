# CalibrAI teaser video

This folder makes a 34-second teaser: 1920×1080, 30 fps, H.264 video with AAC audio. It lives apart from the extension and the API, and it needs no npm packages. It uses:

- **Node 22+**, for its built-in `WebSocket` and `fetch`;
- **Google Chrome**, run headless;
- **ffmpeg**;
- **Python 3** with numpy, scipy and Pillow.

Scene timings and sources are in [STORYBOARD.md](STORYBOARD.md).

## Rebuild

From the repository root:

```bash
npx wxt build --mode development        # the overlay UI comes from this build
node video-teaser/capture.mjs           # real overlay states and the settings tab, at 2x
python video-teaser/prepare_assets.py   # trims captures, crops the platform shots
python video-teaser/music.py            # synthesises build/soundtrack.wav
node video-teaser/render.mjs            # renders build/video-only.mp4 frame by frame
```

Then mux the video and audio:

```bash
ffmpeg -i video-teaser/build/video-only.mp4 -i video-teaser/build/soundtrack.wav \
  -map 0:v -map 1:a -c:v copy -c:a aac -b:a 256k -af "volume=-2dB" -shortest \
  -movflags +faststart video-teaser/CalibrAI-teaser.mp4
```

`node video-teaser/render.mjs --stills 1.9,11.6` renders single frames to `build/stills/` for review.

## How it works

- `teaser.html` is the whole edit. `renderFrame(t)` sets every element's style from the time `t` alone, so any frame renders identically, on its own and in any order.
- `render.mjs` drives Chrome through the DevTools protocol (`lib/cdp.mjs`). It captures each frame and pipes it to ffmpeg.
- `capture.mjs` loads the built `overlay-preview.html` and `options.html`. It changes only the preview cells' background colour, and stubs extension storage for the settings page. The extension source is not changed.
- `music.py` writes original music from oscillators and noise: no samples and no third-party audio. The soundtrack can be used freely with the project.

The CalibrAI wordmark is typeset in Segoe UI Variable, a Windows system font. The repository has no logo file, so the lockup pairs the name with the overlay's five agreement dots.

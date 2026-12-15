# CalibrAI teaser: storyboard

34 seconds, 1920×1080, 30 fps. Music: 120 BPM in A minor, with a bar every 2 s from 1 s, so every cut lands on a downbeat.

Every claim on screen comes from the repository:
- **Overlay states:** captured from the current development build's overlay preview.
- **Settings tab:** the real Research Participation page.
- **Platform shots:** the signed-in captures in `docs/blog/screenshots`.
- **Numbers:** the engine's configuration (5 samples, quorum of 3, a 15 s limit per check and retries with backoff).
- **The Eiffel Tower answer:** the one checked end to end against the local API, where 5 of 5 checks agreed.

| Time | Segment | On screen | Sound |
|---|---|---|---|
| 0–1 s | Hook | Five dots pop in one by one, hollow then filled. These are the overlay's own agreement marks. | One rising tick per dot, under a riser |
| 1–3 s | Identity | The dots glide into the **CalibrAI** wordmark, and the letters sharpen into place. "Trust calibration signals for AI assistants" appears below. | Impact and flash on 1.0 s, then a pad swells |
| 3–7 s | Problem | Two quotes fade in: the platforms' own notices, "ChatGPT can make mistakes. Check important info." and "Claude is AI and can make mistakes." They dim, and the headline **"But *which* answers should you check?"** takes over. | Dark bass pulse and sparse hats, with the glow turning amber |
| 7–11 s | Solution | "A confidence signal under the AI's answer." A chat card rises in, and the Eiffel Tower answer types out. Below it sits the real "Checking response…" pill. | Kick and arpeggio enter, with a breath before 11 s |
| 11–13 s | Result | The pill flips to **HIGH CONFIDENCE · Verified: 5/5 checks** with a green glow, and the camera pushes in. | Second impact on 11.0 s; full groove |
| 13–15 s | Reach | "Works where you already ask." The real ChatGPT, Claude and Gemini captures (question and answer) rise in 3D. | Whoosh on the cut |
| 15–17 s | Feature 1 | **Five independent checks.** The answer fans out to Check 1–5. Four complete and one is rate-limited, and the real "Partially verified: 4/5 checks" pill appears. | Whoosh and groove |
| 17–19 s | Feature 2 | **High. Medium. Low.** The three real level pills land on three beats. | Three tom hits, synced to the pills |
| 19–21 s | Feature 3 | **Why this confidence?** The camera travels down the real expanded panel: summary, agreement, findings, issues, uncertainty and each check's status. | Groove |
| 21–23 s | Feature 4 | **Honest when it can't tell.** The real "Unable to assess · 2/5 checks completed" pill appears, with a pulse on its retry button. "Verification failed" sits below. | Groove |
| 23–27 s | Architecture | **Built end to end.** Four nodes: Browser extension (WXT · React · Shadow DOM), FastAPI backend (SQLAlchemy · Alembic), Consistency engine (Claims → verdicts → level) and 5 independent samples (Claude API · Haiku). Requests travel right and results come back. Chips: 5 independent checks · Quorum of 3 · 15 s limit per check · Retries with backoff. | The filter opens on the arpeggio |
| 27–29 s | Privacy | **Research only with your consent.** The camera pans the real settings tab to the ticked opt-in box, and the Save button is clicked. | Snare roll accelerating with a riser, then near silence |
| 29–34 s | Reveal | A flash and a shockwave ring. The **CalibrAI** lockup resolves and its dots fill. "Know when to rely on AI, and when to check." Then "Chrome extension for ChatGPT · Claude · Gemini". The final frame holds the name. | Big impact and sub drop, a held A minor (add 9) chord, and a fade |

## Notes on accuracy

- **Platform captures.** They predate the current wording, since they show the earlier "Likely reliable" label. The teaser crops them to the question and answer only, so every label on screen is the current one.
- **Problem quotes.** These are typeset from the platforms' own on-screen notices, which are visible in those captures.
- **The "rate-limited" check in Feature 1.** It matches the overlay preview's "High, 4 of 5 checks (one rate-limited)" state that the pill comes from.

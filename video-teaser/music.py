"""Original soundtrack for the CalibrAI teaser, synthesised from scratch (no samples).

120 BPM, A minor, 34 s. Bars are 2 s long and start on odd seconds, so every scene cut
in teaser.html (1, 3, 7, 11, 15, 17, 19, 21, 23, 27, 29 s) lands on a downbeat.
Writes build/soundtrack.wav (48 kHz, 16-bit stereo).
"""

from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, fftconvolve, sawtooth, sosfilt, square

SR = 48000
DUR = 34.0
N = int(SR * DUR)
BEAT = 0.5
rng = np.random.default_rng(7)
t_all = np.arange(N) / SR

OUT = Path(__file__).resolve().parent / "build"
OUT.mkdir(exist_ok=True)


def s(sec):
    return int(round(sec * SR))


def lp(x, hz, order=2):
    return sosfilt(butter(order, min(hz, SR / 2 - 100), "low", fs=SR, output="sos"), x)


def hp(x, hz, order=2):
    return sosfilt(butter(order, hz, "high", fs=SR, output="sos"), x)


def bp(x, lo, hi, order=2):
    return sosfilt(butter(order, [lo, hi], "band", fs=SR, output="sos"), x)


def sweep_lp(x, start_hz, end_hz, block=1024):
    """Low-pass whose cutoff glides exponentially from start_hz to end_hz."""
    y = np.zeros_like(x)
    zi = None
    n_blocks = int(np.ceil(len(x) / block))
    for b in range(n_blocks):
        frac = b / max(1, n_blocks - 1)
        hz = start_hz * (end_hz / start_hz) ** frac
        sos = butter(2, min(hz, SR / 2 - 200), "low", fs=SR, output="sos")
        if zi is None:
            zi = np.zeros((sos.shape[0], 2))
        seg = x[b * block:(b + 1) * block]
        y[b * block:b * block + len(seg)], zi = sosfilt(sos, seg, zi=zi)
    return y


def env_adsr(n, a, d, sus, r, total):
    """Attack/decay/sustain/release envelope over `total` seconds (n samples)."""
    tt = np.arange(n) / SR
    e = np.where(tt < a, tt / max(a, 1e-4), sus + (1 - sus) * np.exp(-(tt - a) / max(d, 1e-4)))
    rel_start = total - r
    e = np.where(tt > rel_start, e * np.clip(1 - (tt - rel_start) / max(r, 1e-4), 0, 1), e)
    return e


def place(bus, start, sig, gain=1.0):
    i = s(start)
    if i >= len(bus):
        return
    j = min(len(bus), i + len(sig))
    bus[i:j] += sig[: j - i] * gain


def note(name):
    names = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}
    pitch, octave = name[:-1], int(name[-1])
    midi = 12 * (octave + 1) + names[pitch]
    return 440.0 * 2 ** ((midi - 69) / 12)


# ---------------------------------------------------------------- harmony
CHORDS = {
    "Am": ["A3", "C4", "E4", "B4"],
    "F": ["F3", "A3", "C4", "E4"],
    "C": ["C4", "E4", "G4", "D5"],
    "G": ["G3", "B3", "D4", "A4"],
}
ROOT = {"Am": "A1", "F": "F1", "C": "C2", "G": "G1"}
# One chord per 2 s bar; bar k starts at 1 + 2k seconds.
PROG = ["Am", "Am", "F", "Am", "F", "C", "G", "Am", "F", "C", "G", "Am", "F", "C", "Am"]


def chord_at(sec):
    k = int((sec - 1) // 2)
    return PROG[max(0, min(k, len(PROG) - 1))]


L = np.zeros(N)
R = np.zeros(N)
send = np.zeros((2, N))  # reverb send


def add(sig, start=0.0, gain=1.0, pan=0.0, rev=0.0):
    gl = gain * np.cos((pan + 1) * np.pi / 4)
    gr = gain * np.sin((pan + 1) * np.pi / 4)
    place(L, start, sig, gl)
    place(R, start, sig, gr)
    if rev:
        place(send[0], start, sig, gl * rev)
        place(send[1], start, sig, gr * rev)


# ---------------------------------------------------------------- drum voices
def kick(gain=1.0):
    n = s(0.5)
    tt = np.arange(n) / SR
    f = 46 + 110 * np.exp(-tt * 28)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt * 7.5)
    click = hp(rng.standard_normal(n), 3000) * np.exp(-tt * 260) * 0.25
    return np.tanh((body + click) * 1.6) * gain


def clap():
    n = s(0.35)
    tt = np.arange(n) / SR
    noise = bp(rng.standard_normal(n), 900, 3800)
    e = np.zeros(n)
    for off in (0.0, 0.011, 0.023):
        e += (tt >= off) * np.exp(-np.clip(tt - off, 0, None) * (120 if off < 0.02 else 18))
    return noise * e * 0.55


def hat(open_=False):
    n = s(0.3 if open_ else 0.06)
    tt = np.arange(n) / SR
    return hp(rng.standard_normal(n), 7500, 4) * np.exp(-tt * (14 if open_ else 90)) * 0.35


def tom(freq):
    n = s(0.8)
    tt = np.arange(n) / SR
    f = freq * (1 + 0.6 * np.exp(-tt * 30))
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt * 5) * 0.9


def impact(size=1.0):
    n = s(7.0)
    tt = np.arange(n) / SR
    tail = np.clip((7.0 - tt) / 2.5, 0, 1)  # release, so the boom never stops abruptly
    f = 30 + 60 * np.exp(-tt * 9)
    boom = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt * (1.2 / size))
    crash = lp(hp(rng.standard_normal(n), 1800), 12000) * np.exp(-tt * (2.4 / size)) * 0.35
    thump = lp(rng.standard_normal(n), 400) * np.exp(-tt * 18) * 0.9
    return np.tanh((boom * 1.3 + crash + thump) * 1.2) * tail


def whoosh(length=0.7, up=True):
    n = s(length)
    noise = rng.standard_normal(n)
    y = sweep_lp(noise, 400 if up else 9000, 9000 if up else 400)
    tt = np.linspace(0, 1, n)
    return hp(y, 250) * np.sin(np.pi * tt) ** 2 * 0.5


def riser(length):
    n = s(length)
    tt = np.arange(n) / SR
    noise = hp(sweep_lp(rng.standard_normal(n), 300, 14000), 200)
    f = 220 * 2 ** (2.5 * tt / length)
    tone = sawtooth(2 * np.pi * np.cumsum(f) / SR) * 0.08
    shape = (tt / length) ** 2.2
    return (noise * 0.45 + lp(tone, 4000)) * shape


def blip(freq):
    n = s(0.35)
    tt = np.arange(n) / SR
    tone = np.sin(2 * np.pi * freq * tt) + 0.3 * np.sin(2 * np.pi * freq * 2 * tt)
    return tone * np.exp(-tt * 14) * 0.35


# ---------------------------------------------------------------- tonal voices
def pad_bar(chord, start, length, cutoff, gain):
    n = s(length + 0.8)
    tt = np.arange(n) / SR
    left = np.zeros(n)
    right = np.zeros(n)
    for name in CHORDS[chord]:
        f = note(name)
        for det, side in ((-0.09, 0), (0.0, 2), (0.09, 1)):
            ff = f * 2 ** (det / 12)
            v = sawtooth(2 * np.pi * ff * tt + rng.uniform(0, 6.28))
            if side in (0, 2):
                left += v
            if side in (1, 2):
                right += v
    e = env_adsr(n, 0.5, 1.5, 0.85, 0.9, length + 0.8)
    left = lp(left, cutoff) * e * gain / 10
    right = lp(right, cutoff) * e * gain / 10
    place(L, start, left)
    place(R, start, right)
    place(send[0], start, left, 0.5)
    place(send[1], start, right, 0.5)


def bass_note(freq, length, cutoff):
    n = s(length)
    tt = np.arange(n) / SR
    v = sawtooth(2 * np.pi * freq * tt) * 0.6 + square(2 * np.pi * freq / 2 * tt) * 0.4
    e = np.exp(-tt * 3.5) * 0.85 + 0.15
    e *= np.clip((length - tt) / 0.02, 0, 1) * np.clip(tt / 0.004, 0, 1)
    return lp(v, cutoff) * e


def pluck(freq, cutoff):
    n = s(0.4)
    tt = np.arange(n) / SR
    v = sawtooth(2 * np.pi * freq * tt) * 0.5 + square(2 * np.pi * freq * 1.003 * tt) * 0.5
    return lp(v, cutoff) * np.exp(-tt * 11) * np.clip(tt / 0.003, 0, 1)


# ---------------------------------------------------------------- arrangement
# Hook: dot ticks (rising A minor pentatonic) and the first impact.
for i, f in enumerate([note("A5"), note("C6"), note("D6"), note("E6"), note("G6")]):
    add(blip(f), 0.22 + i * 0.16, 0.55, pan=-0.4 + i * 0.2, rev=0.5)
add(riser(0.95), 0.05, 0.6, rev=0.3)
add(impact(1.0), 1.0, 0.9, rev=0.6)

# Pads through the whole piece, brighter as the story resolves.
for k in range(15):
    start = 1 + 2 * k
    if start >= 29:
        break
    chord = PROG[k]
    cutoff = 700 if start < 7 else 1300 if start < 15 else 2000 if start < 27 else 2600
    gain = 0.55 if start < 3 else 0.7
    pad_bar(chord, start, 2.0, cutoff, gain)

# Final chord: a wide, bright A minor (add 9) held to the end.
pad_bar("Am", 29.0, 4.4, 3200, 1.1)
for name, delay in (("A5", 0.0), ("E5", 0.12), ("B5", 0.24), ("C6", 0.36)):
    add(pluck(note(name), 5000), 29.1 + delay, 0.25, pan=0.3, rev=0.9)

# Bass: dark pulse in the problem section, full 8ths from 7 s, stops for the final breath.
for b in np.arange(3.0, 28.75, BEAT / 2):
    if b < 7 and (b * 2) % 1:
        continue  # quarter notes only while the problem is stated
    chord = chord_at(b)
    cutoff = 260 if b < 7 else 420 if b < 15 else 560
    add(bass_note(note(ROOT[chord]) * (2 if (b * 4) % 2 else 1), BEAT / 2 * 0.95, cutoff), b, 0.55 if b >= 7 else 0.4)

# Drums.
kick_env = np.zeros(N)
for b in np.arange(7.0, 28.75, BEAT):
    if 10.75 <= b < 11.0:
        continue  # a breath before the result lands
    k = kick(1.0)
    add(k, b, 0.9)
    tt = np.arange(s(0.3)) / SR
    place(kick_env, b, np.exp(-tt * 10))
for b in np.arange(11.0, 28.75, 2 * BEAT):
    add(clap(), b + BEAT, 0.6, rev=0.35)
for b in np.arange(5.0, 28.75, BEAT / 2):
    if b < 11 and (b * 4) % 2:
        continue
    add(hat(open_=(b * 4) % 4 == 2 and b >= 15), b, 0.5 if b >= 15 else 0.3, pan=0.35)

# Arp: 16ths of chord tones, from the solution onwards, ping-pong panned.
for idx, b in enumerate(np.arange(7.0, 28.75, BEAT / 4)):
    chord = chord_at(b)
    tones = CHORDS[chord] + [n[:-1] + str(int(n[-1]) + 1) for n in CHORDS[chord][:2]]
    f = note(tones[[0, 2, 1, 3, 4, 2, 5, 3][idx % 8]])
    cutoff = 1400 if b < 15 else 2800 if b < 23 else 2800 + 3000 * (b - 23) / 6
    add(pluck(f, cutoff), b, 0.11 if b < 11 else 0.15, pan=-0.5 if idx % 2 else 0.5, rev=0.45)

# Moments synced to picture.
add(impact(0.6), 11.0, 0.55, rev=0.5)               # HIGH CONFIDENCE lands
for i, b in enumerate((17.15, 17.5, 17.85)):          # three levels slam in
    add(tom([98, 82, 65][i]), b, 0.7, rev=0.3)
for cut in (3.0, 7.0, 12.9, 15.0, 17.0, 19.0, 21.0, 23.0, 27.0):
    add(whoosh(0.6), cut - 0.36, 0.5 if cut in (3.0, 7.0, 23.0) else 0.32, rev=0.25)
add(whoosh(1.2, up=False), 2.4, 0.35, rev=0.3)        # hook dissolves

# Build into the reveal: snare roll speeding up, riser, then a beat of near silence.
t_roll = 27.0
step = 0.25
while t_roll < 28.7:
    add(clap() * 0.7, t_roll, 0.25 + 0.4 * (t_roll - 27) / 1.7, rev=0.2)
    step = max(0.0625, step * 0.86)
    t_roll += step
add(riser(1.95), 26.8, 0.75, rev=0.3)
add(impact(1.25), 29.0, 1.0, rev=0.8)
add(whoosh(1.6, up=False), 29.0, 0.4, rev=0.5)

# ---------------------------------------------------------------- mix
# Sidechain the sustained parts to the kick for pump.
duck = 1 - 0.45 * np.clip(kick_env, 0, 1)
L *= duck
R *= duck

# Reverb: synthetic stereo hall impulse.
ir_n = s(2.8)
tt = np.arange(ir_n) / SR
irL = rng.standard_normal(ir_n) * np.exp(-tt * 2.3)
irR = rng.standard_normal(ir_n) * np.exp(-tt * 2.3)
irL, irR = lp(irL, 7000), lp(irR, 7000)
wetL = fftconvolve(send[0], irL)[:N]
wetR = fftconvolve(send[1], irR)[:N]
wet_norm = max(np.max(np.abs(wetL)), np.max(np.abs(wetR)), 1e-9)
L += wetL / wet_norm * 0.35
R += wetR / wet_norm * 0.35

mix = np.stack([L, R], axis=1)
mix = hp(mix.T, 28).T
# Fade the very end so the last frame closes cleanly.
fade = np.clip((DUR - t_all) / 1.4, 0, 1) ** 1.5
mix *= fade[:, None]
mix = np.tanh(mix / np.max(np.abs(mix)) * 1.6) / np.tanh(1.6)
mix *= 0.89
wavfile.write(OUT / "soundtrack.wav", SR, (mix * 32767).astype(np.int16))
print("wrote", OUT / "soundtrack.wav", f"{len(mix) / SR:.2f}s")

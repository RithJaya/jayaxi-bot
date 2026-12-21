"""
Jaya XI - sound for the weekly Short, made from scratch in pure Python.

Nothing is downloaded, so there is no copyright problem and nothing to pay for:
  * music_wav()  an upbeat background loop (drums, bass, soft chords)
  * sfx_wav()    a whoosh at every scene change, a punchy hit for the
                 opening score, and a small pop as each result card appears

If you put your own track in shorts/ as music.mp3 (or .wav/.m4a), for example
one from the free YouTube Audio Library, make_short.py uses it instead of the
generated music. The sound effects are still added on top.
"""

import array
import math
import random
import wave

RATE = 44100
TWO_PI = 2 * math.pi


def _buf(seconds):
    return [0.0] * int(seconds * RATE)


def _add(buf, start_s, samples, gain=1.0):
    i0 = int(start_s * RATE)
    n = len(buf)
    for k, v in enumerate(samples):
        i = i0 + k
        if i >= n:
            break
        if i >= 0:
            buf[i] += v * gain


def _write(path, buf, peak=0.89):
    top = max(1e-9, max(abs(v) for v in buf))
    k = peak / top * 32767
    data = array.array("h", (int(max(-32767, min(32767, v * k))) for v in buf))
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(data.tobytes())
    return path


# ---------- instruments ----------
def _kick():
    n = int(0.28 * RATE)
    out, ph = [], 0.0
    for i in range(n):
        t = i / RATE
        f = 45 + 95 * math.exp(-t * 28)          # fast pitch drop = punchy kick
        ph += TWO_PI * f / RATE
        out.append(math.sin(ph) * math.exp(-t * 11))
    return out


def _noise_hit(seconds, decay, hp, rng, tone=0.0, tone_f=190):
    """Filtered noise burst: hp = high-pass amount (0..1), tone = body sine mix."""
    n = int(seconds * RATE)
    out, prev_x, prev_y = [], 0.0, 0.0
    for i in range(n):
        t = i / RATE
        x = rng.uniform(-1, 1)
        y = hp * (prev_y + x - prev_x)             # one-pole high-pass
        prev_x, prev_y = x, y
        body = tone * math.sin(TWO_PI * tone_f * t)
        out.append((y + body) * math.exp(-t * decay))
    return out


def _pluck(freq, seconds, harmonics=(1.0, 0.45, 0.2)):
    n = int(seconds * RATE)
    out = []
    for i in range(n):
        t = i / RATE
        v = sum(a * math.sin(TWO_PI * freq * (h + 1) * t) for h, a in enumerate(harmonics))
        env = min(1.0, t / 0.004) * math.exp(-t * 7)
        out.append(v * env)
    return out


def _pad(freqs, seconds):
    n = int(seconds * RATE)
    out = []
    for i in range(n):
        t = i / RATE
        env = min(1.0, t / 0.35, (seconds - t) / 0.35)
        v = sum(math.sin(TWO_PI * f * t) + 0.3 * math.sin(TWO_PI * f * 2.003 * t) for f in freqs)
        out.append(v * max(0.0, env) / len(freqs))
    return out


def _note(semitones_from_a4):
    return 440.0 * 2 ** (semitones_from_a4 / 12)


# ---------- public ----------
def music_wav(path, seconds, bpm=118, seed=7):
    """Upbeat 4/4 loop: Am - F - C - G, kick on every beat, clap on 2 and 4."""
    rng = random.Random(seed)
    buf = _buf(seconds + 0.5)
    beat = 60.0 / bpm
    kick = _kick()
    clap = _noise_hit(0.18, 22, 0.85, rng, tone=0.25)
    hat = _noise_hit(0.05, 70, 0.98, rng)
    # bass roots (A2 F2 C3 G2) and chord tones for the pad
    roots = [_note(-24), _note(-28), _note(-21), _note(-26)]
    chords = [[_note(-12), _note(-9), _note(-5)],      # A C E
              [_note(-16), _note(-12), _note(-9)],     # F A C
              [_note(-9), _note(-5), _note(-2)],       # C E G
              [_note(-14), _note(-10), _note(-7)]]     # G B D
    bar = 4 * beat
    n_beats = int(seconds / beat) + 1
    for b in range(n_beats):
        t = b * beat
        _add(buf, t, kick, 0.9)
        if b % 4 in (1, 3):
            _add(buf, t, clap, 0.45)
        _add(buf, t + beat / 2, hat, 0.22)
        _add(buf, t, hat, 0.12)
        chord_i = int(t // bar) % 4
        for half in (0, 1):                             # 8th-note bass
            _add(buf, t + half * beat / 2, _pluck(roots[chord_i], beat / 2 * 0.95), 0.34)
    for c in range(int(seconds / bar) + 1):
        _add(buf, c * bar, _pad(chords[c % 4], bar), 0.16)
    # fade in / out
    n = len(buf)
    for i in range(n):
        t = i / RATE
        buf[i] *= min(1.0, t / 0.4, max(0.0, (seconds - t) / 1.5))
    return _write(path, buf, peak=0.8)


def sfx_wav(path, seconds, whooshes=(), hits=(), pops=(), seed=11):
    """whooshes/hits/pops: lists of times in seconds."""
    rng = random.Random(seed)
    buf = _buf(seconds + 0.5)
    # whoosh: noise that swells and fades, with a rising then falling brightness
    n = int(0.55 * RATE)
    whoosh, prev = [], 0.0
    for i in range(n):
        t = i / RATE
        x = rng.uniform(-1, 1)
        bright = 0.15 + 0.7 * math.sin(math.pi * t / 0.55)
        prev = prev + bright * (x - prev)               # one-pole low-pass, sweeping
        env = math.sin(math.pi * t / 0.55) ** 2
        whoosh.append(prev * env)
    # hit: deep boom + crack
    boom = [v * 1.0 for v in _kick()]
    crack = _noise_hit(0.25, 14, 0.9, rng)
    pop = _pluck(_note(15), 0.09, harmonics=(1.0, 0.3))
    for t in whooshes:
        _add(buf, t - 0.3, whoosh, 0.55)
    for t in hits:
        _add(buf, t, boom, 1.0)
        _add(buf, t, crack, 0.5)
    for t in pops:
        _add(buf, t, pop, 0.25)
    return _write(path, buf, peak=0.7)

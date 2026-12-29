"""テスト用の簡単なピアノ風シンセ。"""
import io
import wave
from pathlib import Path

import numpy as np

from app import score as sc

SR = 22050
SAMPLES = Path(__file__).resolve().parent.parent / "app" / "samples"


def load(name):
    return sc.parse((SAMPLES / f"{name}.musicxml").read_bytes())


def to_wav(x, sr=SR):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def play(events, bpm, lead=.5, noise=.002, seed=0):
    """events: (拍, 長さ, midi) の列。"""
    rng = np.random.default_rng(seed)
    end = max(b + d for b, d, _ in events) * 60 / bpm + lead + 1
    x = rng.normal(size=int(end * SR)) * noise
    for b, d, p in events:
        i = int((lead + b * 60 / bpm + rng.normal() * .005) * SR)
        t = np.arange(int((d * 60 / bpm * .95 + .1) * SR)) / SR
        f = 440 * 2 ** ((p - 69) / 12)
        tone = sum(np.sin(2 * np.pi * f * h * t + h) * h ** -1.5 * np.exp(-t * (1.5 + .5 * h))
                   for h in range(1, 9) if f * h < SR / 2)
        env = np.minimum(t / .004, 1) * np.minimum((t[-1] - t) / .05, 1)
        seg = tone * env * .12
        x[i:i + len(seg)] += seg[:len(x) - i]
    return to_wav(x)


def notes_of(events, drop=(), shift=0.0):
    return [(e.beat + shift, n.dur, n.midi) for i, e in enumerate(events) if i not in drop
            for n in e.notes]

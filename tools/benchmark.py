"""採点エンジンを、サンプリングピアノの演奏（fluidsynth）で検証する。

ミスの場所が分かっている演奏を合成し、どれだけ正しく見つけるかを測る。
使い方: python tools/benchmark.py   （要 fluidsynth と GM サウンドフォント）
"""
import io
import subprocess
import sys
import tempfile
import wave
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import analysis, score as sc  # noqa: E402

SF2 = "/usr/share/sounds/sf2/FluidR3_GM.sf2"


def vlq(n):
    out = [n & 127]
    while n := n >> 7:
        out.insert(0, n & 127 | 128)
    return bytes(out)


def render(notes, noise=0.0, room=False, cents=0, seed=0):
    """notes: (開始秒, 長さ秒, midi, 強さ)。22.05kHz の WAV を返す。"""
    ev = [(0, 0, bytes([0xE0, (b := 8192 + int(cents / 200 * 8192)) & 127, b >> 7]))]
    for t, d, p, v in notes:
        ev += [(int(t * 1000), 1, bytes([0x90, p, v])), (int((t + d) * 1000), 0, bytes([0x80, p, 0]))]
    ev.sort()
    trk, last = b"\x00\xff\x51\x03" + (500000).to_bytes(3, "big"), 0
    for t, _, m in ev:
        trk += vlq(t - last) + m
        last = t
    trk += b"\x00\xff\x2f\x00"
    mid = b"MThd" + (6).to_bytes(4, "big") + b"\0\0\0\1" + (500).to_bytes(2, "big") + \
        b"MTrk" + len(trk).to_bytes(4, "big") + trk
    with tempfile.TemporaryDirectory() as d:
        Path(d, "a.mid").write_bytes(mid)
        subprocess.run(["fluidsynth", "-ni", "-q", "-g", "0.6", "-r", "22050", "-F", f"{d}/a.wav",
                        SF2, f"{d}/a.mid"], check=True, capture_output=True)
        with wave.open(f"{d}/a.wav") as w:
            x = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2).mean(1) / 32768
    rng = np.random.default_rng(seed)
    if room:  # 残響とスマホマイク風の低音カット
        n = 11025
        ir = rng.normal(size=n) * np.exp(-np.arange(n) / 2200) * .04
        ir[0] = 1
        x = np.convolve(x, ir)[:len(x)]
        spec = np.fft.rfft(x)
        f = np.fft.rfftfreq(len(x), 1 / 22050)
        x = np.fft.irfft(spec * (f / 150) ** 2 / (1 + (f / 150) ** 2), len(x))
    x = x + rng.normal(size=len(x)) * noise * np.sqrt(np.mean(x ** 2))
    x = x / np.abs(x).max() * .6
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, 22050, 0, "NONE", ""))
        w.writeframes((x * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def perform(events, bpm, seed=0, jitter=.012, wrong=0.0, miss=0.0, sway=.03, lead=.7):
    """人間らしい揺れとミスを加えた演奏。戻り値: 音のリストと、ミスの正解。"""
    rng = np.random.default_rng(seed)
    out, truth, t, prev = [], [], lead, None
    for i, e in enumerate(events):
        if prev is not None:
            t += (e.beat - prev) * 60 / bpm * (1 + sway * np.sin(i / 5))
        prev = e.beat
        for n in e.notes:
            r = rng.random()
            p = n.midi
            if r < wrong:
                p += int(rng.choice([-2, -1, 1, 2]))
            truth.append((i, n.midi, r >= wrong + miss))
            if wrong <= r < wrong + miss:
                continue
            out.append((max(0, t + rng.normal() * jitter), n.dur * 60 / bpm * .92, p,
                        int(np.clip(rng.normal(76 if n.staff == 1 else 64, 8), 35, 110))))
    return out, truth


def run(case):
    song, name, perf, rend = case
    s = sc.parse((ROOT / f"app/samples/{song}.musicxml").read_bytes())
    ev = s.events()
    notes, truth = perform(ev, s.tempo * perf.pop("speed", .85), **perf)
    wav = render(notes, **rend)
    x = analysis.load_wav(wav)
    H, _ = analysis.pitch_map(x)
    vis, _ = analysis.align(H, ev, analysis.strikes(x))
    fin = {v.event: j for j, v in enumerate(vis)}
    pres, *_ = analysis._detect_notes(H, ev, vis, fin)
    got = [(pres.get(i, {}).get(p, False), ok) for i, p, ok in truth]
    bad = sum(not o for _, o in got)
    return dict(song=song, name=name, bad=bad, found=sum(not g and not o for g, o in got),
                false=sum(not g and o for g, o in got), good=len(got) - bad,
                res=analysis.analyze(wav, s))


def main():
    cases = []
    for song in ("twinkle", "ode", "minuet"):
        for name, perf, rend in [
            ("正確", {}, {}),
            ("正確+残響+雑音", {}, dict(noise=.05, room=True)),
            ("調律-30c+残響", {}, dict(cents=-30, room=True)),
            ("遅い(0.5倍)", dict(speed=.5), dict(room=True)),
            ("誤打10%", dict(wrong=.10), dict(noise=.03, room=True)),
            ("抜け10%", dict(miss=.10), dict(noise=.03, room=True)),
            ("リズム乱れ", dict(jitter=.09), dict(room=True)),
            ("別人seed", dict(wrong=.05, miss=.05), dict(room=True)),
        ]:
            for seed in (1, 2):
                cases.append((song, name, dict(perf, seed=seed), dict(rend, seed=seed)))
    with ProcessPoolExecutor(4) as pool:
        rows = list(pool.map(run, cases))
    print(f"{'曲':8} {'条件':14} ミス検出  誤検出   総合 音 リズム メロ 和音 流れ  BPM 余分 直し 止")
    for r in rows:
        a = r["res"]
        s = a.get("scores") or {}
        print(f"{r['song']:8} {r['name']:12} {r['found']:3}/{r['bad']:<3} {r['false']:3}/{r['good']:<4}",
              *(f"{s.get(k) if s.get(k) is not None else '-':>5}" for k in
                ("total", "pitch", "rhythm", "melody", "chord", "flow")),
              a.get("bpm"), a.get("notes_extra"), a.get("restarts"), a.get("stops"), a.get("reason") or "")
    bad, good = sum(r["bad"] for r in rows), sum(r["good"] for r in rows)
    print(f"\nミスの検出率 {sum(r['found'] for r in rows) / bad:.1%} ({bad} 音中) / "
          f"正しい音をミスと誤判定 {sum(r['false'] for r in rows) / good:.1%} ({good} 音中)")


if __name__ == "__main__":
    main()

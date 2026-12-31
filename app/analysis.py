"""録音と楽譜を突き合わせて採点する。

1. 録音のスペクトルを、ピアノ 88 鍵の倍音の型に分解する（どの鍵がいつ鳴ったか）
2. 楽譜のイベント列に沿って録音を対応づける（速さの揺れ・止まり・弾き直し・飛ばしを許す）
3. 対応づいた位置で、音・リズム・メロディ・和音・流れを小節ごとに採点する
"""
from __future__ import annotations

import io
import wave
from dataclasses import dataclass

import numpy as np
from scipy.ndimage import maximum_filter1d
from scipy.signal import resample_poly

from .score import Event, Score

SR = 22050
WIN, HOP, FINE = 4096, 512, 128
FPS = SR / HOP
LOW, KEYS = 21, 88
HARMONICS = 12
MAX_SECONDS = 15 * 60
WEIGHTS = {"pitch": .35, "rhythm": .25, "melody": .15, "chord": .10, "flow": .15}
NAMES = ["ド", "ド♯", "レ", "ミ♭", "ミ", "ファ", "ファ♯", "ソ", "ソ♯", "ラ", "シ♭", "シ"]


class AudioError(ValueError):
    """利用者にそのまま見せられる録音エラー。"""


def note_name(midi: int) -> str:
    return NAMES[midi % 12]


def load_wav(data: bytes) -> np.ndarray:
    try:
        with wave.open(io.BytesIO(data)) as w:
            rate, ch, width, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
            if width != 2 or not 8000 <= rate <= 96000 or not 1 <= ch <= 2:
                raise AudioError("対応していない録音形式です（16bit の WAV が必要です）。")
            if n / rate > MAX_SECONDS:
                raise AudioError(f"録音は {MAX_SECONDS // 60} 分以内にしてください。")
            raw = w.readframes(n)
    except (wave.Error, EOFError) as e:
        raise AudioError("録音ファイルを読み込めません。") from e
    x = np.frombuffer(raw[: len(raw) // (2 * ch) * 2 * ch], dtype="<i2").astype(np.float32) / 32768
    x = x.reshape(-1, ch).mean(axis=1)
    if len(x) < rate:
        raise AudioError("録音が短すぎます。1 秒以上録音してください。")
    if rate != SR:
        g = np.gcd(rate, SR)
        x = resample_poly(x, SR // g, rate // g).astype(np.float32)
    return x


def peaks(data: bytes, n: int = 240) -> list[int]:
    """波形を描くための、区間ごとの音の大きさ（いちばん大きい所が 100）。"""
    with wave.open(io.BytesIO(data)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")[::w.getnchannels()].astype(np.float32)
    top = np.array([np.abs(p).max() if len(p) else 0 for p in np.array_split(x, n)])
    return [round(float(v)) for v in top / max(top.max(), 1) * 100]


# ---------- 1. 鍵ごとの鳴り方 ----------

def _stft(x: np.ndarray, win: int, hop: int) -> np.ndarray:
    x = np.pad(x, win // 2)
    frames = np.lib.stride_tricks.sliding_window_view(x, win)[::hop]
    w = np.hanning(win).astype(np.float32)
    out = np.empty((len(frames), win // 2 + 1), np.float32)
    for i in range(0, len(frames), 1024):
        out[i:i + 1024] = np.abs(np.fft.rfft(frames[i:i + 1024] * w, axis=1))
    return out.T


def _tuning(spec: np.ndarray) -> float:
    """平均律からのずれ（半音単位, -0.5〜0.5）。"""
    lo, hi = int(200 * WIN / SR), int(2000 * WIN / SR)
    s = spec[:, :: max(1, spec.shape[1] // 600)]
    a, b, c = s[lo - 1:hi - 1], s[lo:hi], s[lo + 1:hi + 1]
    peak = (b > a) & (b >= c) & (b > 0.1 * s.max(axis=0, keepdims=True))
    k, t = np.nonzero(peak)
    if len(k) < 20:
        return 0.0
    la, lb, lc = (np.log(v[k, t] + 1e-9) for v in (a, b, c))
    shift = 0.5 * (la - lc) / np.minimum(la - 2 * lb + lc, -1e-6)
    midi = 69 + 12 * np.log2((k + lo + shift) * SR / WIN / 440)
    z = np.sum(b[k, t] * np.exp(2j * np.pi * midi))
    return float(np.angle(z) / (2 * np.pi))


def _templates(tuning: float, bins: int, decay: np.ndarray) -> np.ndarray:
    """各鍵の倍音列を、窓関数の広がりを含めて並べた型。decay は鍵 × 倍音の強さ。"""
    k = np.arange(bins)[:, None]
    W = np.zeros((bins, KEYS), np.float32)
    f0 = 440 * 2 ** ((np.arange(KEYS) + LOW + tuning - 69) / 12)
    stiff = 1e-4 * 2 ** (np.abs(np.arange(KEYS) + LOW - 50) / 14)  # 弦の硬さによる倍音のずれ
    for h in range(1, HARMONICS + 1):
        d = k - h * f0 * np.sqrt(1 + stiff * h * h) * WIN / SR
        with np.errstate(divide="ignore", invalid="ignore"):
            lobe = np.abs(np.sinc(d) / (1 - d * d))
        lobe = np.where(np.abs(np.abs(d) - 1) < 1e-3, .5, lobe)
        lobe[np.abs(d) > 2] = 0
        W += (lobe * decay[:, h - 1]).astype(np.float32)
    W = np.sqrt(W)
    return W / (np.linalg.norm(W, axis=0) + 1e-9)


def _activations(V: np.ndarray, W: np.ndarray, iters: int = 80) -> np.ndarray:
    WV, WW = W.T @ V, W.T @ W
    H = np.maximum(WV, 1e-6)
    for _ in range(iters):
        H *= WV / (WW @ H + 0.02 * WV.max() + 1e-9)
    return H


def pitch_map(x: np.ndarray) -> tuple[np.ndarray, float]:
    spec = _stft(x, WIN, HOP)
    tuning = _tuning(spec)
    bins = int(5500 * WIN / SR)
    V = np.sqrt(spec[:bins])
    # 床（定常ノイズ）を引く
    V = np.maximum(V - 1.2 * np.percentile(V, 10, axis=1, keepdims=True), 0)
    V /= np.percentile(V.max(axis=0), 95) + 1e-9
    h = np.arange(1, HARMONICS + 1)
    slope = np.interp(np.arange(KEYS) + LOW, [21, 60, 108], [.8, 1.6, 2.6])[:, None]
    decay = h[None, :] ** -slope
    decay[:, 0] *= np.interp(np.arange(KEYS) + LOW, [21, 45], [.15, 1])  # 低音は基音が弱い
    return _activations(V, _templates(tuning, bins, decay)), tuning


# ---------- 2. 楽譜との対応づけ ----------

@dataclass
class Visit:
    event: int
    frame: int


def align(H: np.ndarray, events: list[Event], flux: np.ndarray) -> tuple[list[Visit], np.ndarray]:
    """録音の各時刻が楽譜のどこかを推定する。

    戻り値は、イベントに入った時刻の列と、コマごとの楽譜との一致度（0〜1。静かな所は NaN）。
    """
    n, T = len(events), H.shape[1]
    G = np.log1p(20 * H)
    loud = H.max(axis=0)
    active = loud > .1 * np.percentile(loud, 90)
    Gn = G / (np.linalg.norm(G, axis=0) + 1e-6)
    rise = np.maximum(G[:, 2:] - G[:, :-2], 0)
    rise = np.pad(rise, ((0, 0), (1, 1)))
    rise /= np.percentile(rise.max(axis=0), 95) + 1e-6

    E = np.zeros((n, KEYS), np.float32)
    N = np.zeros((n, KEYS), np.float32)
    ends: list[tuple[float, int]] = []
    for i, ev in enumerate(events):
        ends = [(e, p) for e, p in ends if e > ev.beat + 1e-3]
        for _, p in ends:
            E[i, p] = .7
        for note in ev.notes:
            E[i, note.midi - LOW] = N[i, note.midi - LOW] = 1
            ends.append((ev.beat + note.dur, note.midi - LOW))
    E /= np.linalg.norm(E, axis=1, keepdims=True)
    N /= N.sum(axis=1, keepdims=True)
    # 静かな所はどの位置とも言えない。楽譜のどこにも合わない音（違う音を探っている、
    # 話し声など）も、たまたま少し似ている遠くの小節へ引き寄せられないよう、底をそろえる
    sim = E @ Gn
    obs = np.where(active, np.maximum(sim, FLOOR), FLOOR)
    # 新しい音が立ち上がった瞬間だけ進みやすくする。山の頂点だけを数え、
    # 同じ音の連打で 1 回の打鍵を 2 音分と数えないようにする
    # 余韻の上に重なる同音連打は音量の増え方では見えにくいので、打鍵そのものの
    # 立ち上がり（flux）も、その音が鳴っている間に限って手がかりにする
    hit = np.pad(flux, (0, max(0, T * HOP // FINE - len(flux))))[:T * HOP // FINE]
    hit = hit.reshape(T, -1).max(axis=1)
    tops = np.sort(hit[(hit >= maximum_filter1d(hit, 9)) & active])[::-1][:n]
    usual = float(np.median(tops)) if len(tops) else 1.0
    hit = np.clip((hit / (usual + 1e-6) - .35) / .4, 0, 1)
    ringing = np.minimum(N @ (G / (G.max(axis=0) + 1e-6)) * 1.5, 1)
    strike = np.minimum(np.maximum(N @ rise, .9 * hit * ringing), 1.0)
    peak = strike >= maximum_filter1d(strike, 7, axis=1)
    on = np.where(peak, strike, 0) * active * 3.0 - 1.0

    DWELL = 3
    SKIP1, SKIP, BACK = 2.0, 5.0, 8.0
    score = obs[:, 0] - np.minimum(np.arange(n) * .5, START)
    # 1 つのイベントには最低 DWELL コマとどまる。entering[k] は入ってから k コマ目の得点
    source = np.zeros((T, n), np.int32)  # その時刻に入ったとしたら、どこから来たか
    stayed = np.ones((T, n), bool)
    entering = np.full((DWELL - 1, n), -1e9)
    idx = np.arange(n)
    for t in range(1, T):
        gain, seen = on[:, t], obs[:, t]
        enter = np.full(n, -1e9)
        came = np.zeros(n, np.int32)

        def offer(val, src):
            better = val > enter
            enter[better] = val[better]
            came[better] = src[better]

        offer(np.concatenate([[-1e9], score[:-1]]), idx - 1)
        offer(np.concatenate([[-1e9] * 2, score[:-2] - SKIP1])[:n], idx - 2)
        far = score + FAR * idx  # 遠くへ飛ぶほど不利にする
        top = np.maximum.accumulate(far)
        at = np.maximum.accumulate(np.where(far == top, idx, 0))
        offer(np.concatenate([[-1e9], top[:-1] - SKIP - FAR * idx[1:]]), np.concatenate([[0], at[:-1]]))
        top = np.maximum.accumulate(score[::-1])[::-1]
        at = np.minimum.accumulate(np.where(score == top, idx, n)[::-1])[::-1]
        offer(top - BACK, at)
        near = score - FAR_BACK * idx  # 引っかかった所のすぐ前から弾き直すのは、よくある
        top = np.maximum.accumulate(near[::-1])[::-1]
        at = np.minimum.accumulate(np.where(near == top, idx, n)[::-1])[::-1]
        offer(top + FAR_BACK * idx - RETRY, at)
        source[t] = came

        arrive = entering[-1] + seen
        stay = score + seen
        stayed[t] = stay >= arrive
        score = np.maximum(stay, arrive)
        entering[1:] = entering[:-1] + seen
        entering[0] = enter + gain + seen

    path = np.empty(T, np.int32)
    s, t = int(np.argmax(score)), T - 1
    visits = []
    while t > 0:
        path[t] = s
        if stayed[t, s]:
            t -= 1
            continue
        t0 = t - (DWELL - 1)
        path[max(t0, 0):t] = s
        visits.append(Visit(s, t0))
        s, t = int(source[t0, s]), t0 - 1
    path[0] = s
    visits.append(Visit(s, 0))
    visits.reverse()
    # 最初のイベントは、対応する音が最初に立ち上がった所
    first_end = visits[1].frame if len(visits) > 1 else T
    seg = (N[visits[0].event] @ rise)[:first_end]
    strong = np.nonzero(seg > .6 * max(seg.max(), 1e-6))[0]
    visits[0].frame = int(strong[0]) if len(strong) else 0
    return visits, np.where(active, sim[path, np.arange(T)], np.nan)


def _solid(present, events, final) -> tuple[int, int]:
    """弾けていた範囲（最初と最後のイベント）。

    途中で止めた演奏の終わりには、違う音を探ったり、話したりした音が残り、先の小節に
    対応づくことがある。前後から見て、弾けた音より外れのほうが多く続く所を切り落とす。
    """
    lo, hi = min(final), max(final)

    def cut(order):
        v = [np.mean(list(present[i].values())) - .5 if i in present else -.5 for i in order]
        k = int(np.argmax(np.cumsum(v)))
        rest = order[k + 1:]
        # 1、2 音の弾き間違いは、切らずにミスとして数える
        return order[-1] if len(rest) <= 2 and all(i in final for i in rest) else order[k]

    hi = cut(list(range(lo, hi + 1)))
    return cut(list(range(hi, lo - 1, -1))), hi


def strikes(x: np.ndarray) -> np.ndarray:
    """FINE サンプル刻みの、打鍵らしさ（短い窓で見た音の立ち上がり）。"""
    S = np.log1p(30 * _stft(x, 1024, FINE)[3:260])
    return np.pad(np.maximum(S[:, 2:] - S[:, :-2], 0).sum(axis=0), 1)


def _refine(flux: np.ndarray, frames: np.ndarray) -> np.ndarray:
    """粗い位置（約 23ms 刻み）を、最寄りの打鍵の瞬間に合わせて秒に直す。"""
    hop = FINE
    out = np.empty(len(frames))
    half = int(.075 * SR / hop)
    taper = 1 - .5 * np.abs(np.arange(-half, half + 1)) / half
    padded = np.pad(flux, half)
    for i, f in enumerate(frames):
        c = min(int(f * HOP / hop), len(flux) - 1)
        w = padded[c:c + 2 * half + 1]
        out[i] = (c - half + int(np.argmax(w * taper[:len(w)]))) * hop / SR
    return np.maximum(out, 0)


# ---------- 3. 採点 ----------

def _ramp(v: float, good: float, bad: float) -> float:
    return float(np.clip((bad - v) / (bad - good), 0, 1) * 100)


def _mean(v, default=None):
    v = [a for a in v if a is not None]
    return float(np.mean(v)) if v else default


def analyze(wav: bytes, score: Score, first: int = 0, last: int | None = None,
            hand: str = "both", repeats: bool = False,
            skip: frozenset[int] = frozenset()) -> dict:
    """skip は採点から外す小節（読み取り違いのある所など）。対応づけには使う。"""
    x = load_wav(wav)
    events = score.events(first, last, hand, repeats)
    base = {"duration": round(len(x) / SR, 1), "target_bpm": round(score.tempo)}
    if len(events) < 2:
        return {**base, "ok": False, "reason": "選んだ範囲に音符がほとんどないため、採点できませんでした。"}
    if float(np.sqrt(np.mean(x ** 2))) < 1e-4 or np.abs(x).max() < 2e-3:
        return {**base, "ok": False,
                "reason": "音がほとんど録れていません。マイクをピアノに近づけて録り直してください。"}
    H, tuning = pitch_map(x)
    flux = strikes(x)
    visits, sim = align(H, events, flux)

    # 弾き直した所は最後の 1 回を採点する
    final = {v.event: j for j, v in enumerate(visits)}
    onset = _refine(flux, np.array([v.frame for v in visits]))
    present, level, attack = _detect_notes(H, events, visits, final)
    lo_ev, hi_ev = _solid(present, events, final)
    final = {e: j for e, j in final.items() if lo_ev <= e <= hi_ev}
    kept = [j for j in range(min(final.values()), max(final.values()) + 1) if lo_ev <= visits[j].event <= hi_ev]
    restarts = sum(visits[b].event <= visits[a].event for a, b in zip(kept, kept[1:]))
    extras = _detect_extras(H, events, visits, final, attack, level)
    rhythm, spb, stops = _rhythm(events, [visits[j] for j in kept], onset[kept])
    heard = sim[visits[kept[0]].frame:visits[kept[-1]].frame + int(FPS)]
    match = float(np.nanmean(heard)) if np.isfinite(heard).any() else 0.0
    per: dict[int, dict] = {}
    chords, melody = [], []
    for i in range(lo_ev, hi_ev + 1):
        ev = events[i]
        if ev.measure in skip:
            continue
        m = per.setdefault(ev.measure, {"hit": 0, "n": 0, "missed": [], "extra": [],
                                        "rh": [], "time": None})
        hits = present.get(i, {})
        got = [hits.get(n.midi, False) for n in ev.notes]
        m["n"] += len(got)
        m["hit"] += sum(got)
        m["missed"] += [note_name(n.midi) for n, g in zip(ev.notes, got) if not g]
        m["extra"] += [note_name(p) for p in extras.get(i, [])]
        if i in rhythm:
            m["rh"].append(rhythm[i])
        if i in final:
            t = round(float(onset[final[i]]), 2)
            if m["time"] is None or t < m["time"]:
                m["time"] = t
        if len(got) >= 2:
            chords.append(sum(got) / len(got) if sum(got) < len(got) else 1.0)
        top_staff = min(n.staff for n in ev.notes)
        if top_staff == 1 or hand == "left":
            top = max((n for n in ev.notes if n.staff == top_staff), key=lambda n: n.midi)
            melody.append(hits.get(top.midi, False))

    if not per:
        return {**base, "ok": False, "reason": "弾いた所は、すべて採点から外した小節でした。"}
    rhythm = {i: v for i, v in rhythm.items() if events[i].measure not in skip}
    n = sum(m["n"] for m in per.values())
    hit = sum(m["hit"] for m in per.values())
    extra = sum(len(m["extra"]) for m in per.values())
    if match < MATCH_MIN or hit / n < .35 or len(final) < 2:
        return {**base, "ok": False,
                "reason": "録音と楽譜がうまく対応しませんでした。曲・小節の範囲・手の選択が"
                          "合っているか、雑音が大きくないかを確認してください。"}
    # 弾いた所が短いときは、偶然似ただけの録音を採点しないよう、はっきり合うことを求める
    short = len(final) < .1 * len(events) or len(final) < 8
    if short and (len(final) < 4 or hit < 5 or hit / n < .6 or match < SHORT_MIN):
        return {**base, "ok": False,
                "reason": "楽譜と合う所が短く、採点できませんでした。途中で止めても採点できますが、"
                          "2 小節くらいは続けて弾いてください。"}

    measures = []
    for i, m in sorted(per.items()):
        pitch = 100 * m["hit"] / (m["n"] + .5 * len(m["extra"]))
        rh = _mean(m["rh"])
        total = pitch if rh is None else .6 * pitch + .4 * rh
        measures.append({"i": i, "score": round(total), "pitch": round(pitch),
                         "rhythm": None if rh is None else round(rh), "time": m["time"],
                         "missed": m["missed"][:8], "extra": m["extra"][:8]})

    # 流れ: 速さの揺れ・止まり・弾き直し
    spread = float(np.median(np.abs(np.log2(spb / np.median(spb))))) if len(spb) else 0.0
    beats = max(events[hi_ev].beat - events[lo_ev].beat, 1)
    breaks = (stops + restarts) / max(beats / 16, 1)  # 4 小節あたりの中断
    flow = max(0.0, _ramp(spread, .04, .35) - 15 * breaks)
    scores = {
        "pitch": 100 * hit / (n + .5 * extra),
        "rhythm": _mean(rhythm.values()),
        "melody": _mean([100.0 * g for g in melody]),
        "chord": _mean([100.0 * c for c in chords]) if len(chords) >= 2 else None,
        "flow": flow,
    }
    used = {k: w for k, w in WEIGHTS.items() if scores[k] is not None}
    total = sum(scores[k] * w for k, w in used.items()) / sum(used.values())
    return {
        **base, "ok": True, "reason": None,
        "scores": {"total": round(total), **{k: None if v is None else round(v)
                                             for k, v in scores.items()}},
        "bpm": round(60 / float(np.median(spb))) if len(spb) else None,
        "restarts": restarts, "stops": stops,
        # 選んだ範囲の終わりまで弾かずに止めたとき、最後に弾いた小節
        "stopped": events[hi_ev].measure if events[hi_ev].measure != events[-1].measure else None,
        "tuning_cents": round(tuning * 100),
        "notes_total": n, "notes_hit": hit, "notes_extra": extra,
        "measures": measures,
    }


def _detect_notes(H, events, visits, final):
    """各イベントの各音について、鳴り始めの強さから弾けたかどうかを決める。"""
    T = H.shape[1]
    raw: dict[int, dict[int, float]] = {}
    windows: dict[int, tuple[int, int]] = {}
    for e, j in final.items():
        f = visits[j].frame
        nxt = visits[j + 1].frame if j + 1 < len(visits) else T
        a, b = max(f - 3, 0), min(max(f + 5, min(f + 9, nxt)), T)
        windows[e] = (a, b)
        raw[e] = {}
        for n in events[e].notes:
            row = H[n.midi - LOW]
            before = row[max(a - 4, 0):max(a, 1)].min()
            raw[e][n.midi] = float(row[a:b].max() - .8 * before)
    allv = [v for d in raw.values() for v in d.values()]
    ref = float(np.percentile(allv, 70)) if allv else 1.0
    present, level = {}, {}
    order = sorted(raw)
    for k, e in enumerate(order):
        near = [v for q in order[max(0, k - 4):k + 5] for v in raw[q].values()]
        lv = max(float(np.median(near)), .4 * ref)
        level[e] = lv
        present[e] = {p: v > NOTE_ON * lv for p, v in raw[e].items()}
    return present, level, raw


NOTE_ON = .38  # 上げるとミスを多く見つけ、正しい音の誤判定も増える（tools/benchmark.py で確認）
EXTRA_ON = .55
MATCH_MIN = .45
SHORT_MIN = .6
# 対応づけの、合わない音の底・途中から弾き始める不利・遠くへ飛ぶ不利・すぐ前へ戻る不利
FLOOR, START, FAR, RETRY, FAR_BACK = .55, 12.0, .15, 5.0, .3


def _detect_extras(H, events, visits, final, attack, level):
    """楽譜にない鍵が、周りの音と同じくらい強く鳴り始めた所。"""
    up = np.zeros_like(H)
    up[:, 3:] = H[:, 3:] - H[:, :-3]
    out: dict[int, list[int]] = {}
    for e, j in final.items():
        near = events[max(0, e - 1):e + 2]
        if any(ev.ornament for ev in near):
            continue
        f = visits[j].frame
        nxt = visits[j + 1].frame if j + 1 < len(visits) else min(f + 40, H.shape[1])
        a, b = max(f - 2, 0), max(nxt - 2, f + 2)
        seg = up[:, a:b]
        if seg.shape[1] == 0:
            continue
        expected = {n.midi for ev in near for n in ev.notes}
        strongest = max([level[e], *attack[e].values()])
        cand = np.nonzero(seg.max(axis=1) > EXTRA_ON * strongest)[0]
        for k in sorted(cand, key=lambda k: -seg[k].max()):
            p = int(k) + LOW
            # 期待音そのもの・倍音・オクターブ下への漏れは誤検出とみなす
            if p in expected or any(p - q in (12, 19, 24, 28, 31, 34, 36, -12, -19) for q in expected):
                continue
            if any(abs(p - q) == 1 for q in out.get(e, [])):
                continue
            out.setdefault(e, []).append(p)
    return out


def _rhythm(events, visits, onset):
    """隣り合う音の間隔を、その周辺の速さから期待される間隔と比べる。"""
    idx, ratio, gaps = [], [], []
    for j in range(1, len(visits)):
        a, b = visits[j - 1].event, visits[j].event
        db = events[b].beat - events[a].beat
        dt = onset[j] - onset[j - 1]
        if b > a and db > 0 and dt > .02:
            idx.append(b)
            gaps.append((db, dt))
            ratio.append(dt / db)
    ratio = np.array(ratio)
    out: dict[int, float] = {}
    stops = 0
    local = np.empty(len(ratio))
    for k in range(len(ratio)):
        s = slice(max(0, k - 5), k + 6)
        # 長い音ほど速さの手がかりとして確か
        w = np.array([g[0] for g in gaps[s]])
        r = ratio[s]
        o = np.argsort(r)
        c = np.cumsum(w[o])
        local[k] = r[o][np.searchsorted(c, c[-1] / 2)]
        db, dt = gaps[k]
        want = db * local[k]
        err = max(0.0, abs(dt - want) - .02) / max(want, .25)
        out[idx[k]] = _ramp(err, .06, .5)
        if dt - want > max(local[k], .5):
            stops += 1
    return out, local, stops

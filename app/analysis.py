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

from . import strict
from .score import Event, Score

SR = 22050
WIN, HOP, FINE = 4096, 512, 128
FPS = SR / HOP
LOW, KEYS = 21, 88
HARMONICS = 12
MAX_SECONDS = 15 * 60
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
    present, level, attack = _detect_notes(H, events, visits, final, flux)
    lo_ev, hi_ev = _solid(present, events, final)
    final = {e: j for e, j in final.items() if lo_ev <= e <= hi_ev}
    kept = [j for j in range(min(final.values()), max(final.values()) + 1) if lo_ev <= visits[j].event <= hi_ev]
    restarts = sum(visits[b].event <= visits[a].event for a, b in zip(kept, kept[1:]))
    extras = _place(_detect_extras(H, events, visits, final, attack, level), events, visits, final)
    instead = _instead(H, events, visits, final, present, attack, level)
    rhythm, spb, stops = _rhythm(events, [visits[j] for j in kept], onset[kept])
    heard = sim[visits[kept[0]].frame:visits[kept[-1]].frame + int(FPS)]
    match = float(np.nanmean(heard)) if np.isfinite(heard).any() else 0.0
    per: dict[int, dict] = {}
    chords, melody = [], []
    marks: dict[tuple, bool] = {}
    wrong: set[tuple] = set()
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
        for note, g in zip(ev.notes, got):
            # くり返しで 2 回弾いた音は、1 回でも外していれば、外した音として残す
            at = (ev.measure, ev.pos, note.staff, note.midi)
            marks[at] = marks.get(at, True) and bool(g)
        for p in {*extras.get(i, []), *instead.get(i, [])}:
            wrong.add((ev.measure, ev.pos, _staff_of(p, ev, hits), p))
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

    # 点数の材料。流れは、速さの揺れ・止まり・弾き直しから決める
    beats = max(events[hi_ev].beat - events[lo_ev].beat, 1)
    order = sorted(per.items())
    raw = {
        "measures": [[m["hit"], m["n"], len(m["extra"]), [round(e, 3) for e in m["rh"]]] for _, m in order],
        "melody": [sum(map(bool, melody)), len(melody)],
        "chord": [round(float(sum(chords)), 3), len(chords)] if len(chords) >= 2 else [0, 0],
        "spread": round(float(np.median(np.abs(np.log2(spb / np.median(spb))))), 4) if len(spb) else 0.0,
        "breaks": round((stops + restarts) / max(beats / 16, 1), 3),  # 4 小節あたりの中断
    }
    return strict.grade({
        **base, "ok": True, "reason": None, "raw": raw,
        "bpm": round(60 / float(np.median(spb))) if len(spb) else None,
        "restarts": restarts, "stops": stops,
        # 選んだ範囲の終わりまで弾かずに止めたとき、最後に弾いた小節
        "stopped": events[hi_ev].measure if events[hi_ev].measure != events[-1].measure else None,
        "tuning_cents": round(tuning * 100),
        "notes_total": n, "notes_hit": hit, "notes_extra": extra,
        "measures": [{"i": i, "time": m["time"], "missed": m["missed"][:8], "extra": m["extra"][:8]}
                     for i, m in order],
        # 楽譜に印をつけるための、音ごとの結果。小節、小節の頭からの拍、段、鍵、（弾けたか）
        "marks": {"notes": [[*k, int(g)] for k, g in sorted(marks.items())], "wrong": [list(k) for k in sorted(wrong)]},
    }, strict.NORMAL)


def _detect_notes(H, events, visits, final, flux):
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
    knocks = [flux[a * HOP // FINE:b * HOP // FINE].max(initial=0) for a, b in windows.values()]
    usual = float(np.median(knocks)) if knocks else 1.0
    present, level = {}, {}
    order = sorted(raw)
    for k, e in enumerate(order):
        near = [v for q in order[max(0, k - 4):k + 5] for v in raw[q].values()]
        lv = max(float(np.median(near)), .4 * ref)
        level[e] = lv
        present[e] = {p: bool(v > NOTE_ON * lv) for p, v in raw[e].items()}
        # 余韻の残る同じ鍵の弾き直しは、音量がほとんど増えない。ほかに打鍵を説明する音がなければ、
        # 打鍵の立ち上がりがあり、その音が鳴り続けていることで、弾けたとみなす
        if k and not any(present[e].values()) and not events[e].ornament:
            a, b = windows[e]
            before = {n.midi for n in events[order[k - 1]].notes}
            knock = flux[a * HOP // FINE:b * HOP // FINE]
            up = H[:, a:b].max(axis=1) - H[:, max(a - 4, 0):max(a, 1)].min(axis=1)
            up[[n - LOW + d for n in raw[e] for d in (0, 12, 19, 24, 28, 31) if n - LOW + d < KEYS]] = 0
            if len(knock) and knock.max() > KNOCK * usual and up.max() < EXTRA_ON * lv:
                for p in raw[e]:
                    present[e][p] = p in before and bool(H[p - LOW, a:b].max() > .6 * lv)
    return present, level, raw


NOTE_ON = .38  # 上げるとミスを多く見つけ、正しい音の誤判定も増える（tools/benchmark.py で確認）
EXTRA_ON = .55
KNOCK = .4
MATCH_MIN = .45
SHORT_MIN = .6
# 対応づけの、合わない音の底・途中から弾き始める不利・遠くへ飛ぶ不利・すぐ前へ戻る不利
FLOOR, START, FAR, RETRY, FAR_BACK = .55, 12.0, .15, 5.0, .3


def _pace(events, visits) -> float:
    """1 拍あたりのコマ数。"""
    gaps = [(q.frame - p.frame) / (events[q.event].beat - events[p.event].beat)
            for p, q in zip(visits, visits[1:]) if q.event == p.event + 1]
    return float(np.median(gaps)) if gaps else 0.0


def _place(extras, events, visits, final) -> dict[int, list[int]]:
    """楽譜にない音を、弾くはずだった音の所へ寄せる。

    違う鍵を弾くと、その位置は「弾いていない」と見なされ、音は 1 つ前の位置の続きに入る。
    次に合った所までの時間の中で、いつ鳴ったかから、どの位置のつもりだったかを決める。
    """
    out: dict[int, list[int]] = {}
    pace = _pace(events, visits)
    for e, found in extras.items():
        j = final[e]
        a, nxt = visits[j].frame, visits[j + 1] if j + 1 < len(visits) else None
        # 弾き直して次の音に合うまでの間に鳴った音は、次の音の間違いとみなす
        step = pace * (events[e + 1].beat - events[e].beat) if e + 1 in final else 0
        for frame, p in found:
            to = e
            if nxt and nxt.event > e + 1 and nxt.frame > a:
                b0, b1 = events[e].beat, events[nxt.event].beat
                beat = b0 + (b1 - b0) * (frame - a) / (nxt.frame - a)
                to = min(range(e, nxt.event), key=lambda k: abs(events[k].beat - beat))
            elif nxt and nxt.event == e + 1 and step and frame - a > .6 * step:
                to = e + 1
            out.setdefault(to, []).append(p)
    return out


def _instead(H, events, visits, final, present, attack, level) -> dict[int, list[int]]:
    """外した音の代わりに、どの鍵が鳴ったか。

    前後の音と同じ鍵を弾いた間違いは、時刻を絞らないと見分けられないので、弾くはずだった
    瞬間の近くだけを見る。点数には使わず、楽譜の印だけに使う。
    """
    out: dict[int, list[int]] = {}
    order, pace = sorted(final), _pace(events, visits)
    for e, c in zip(order, order[1:] + [None]):
        a = visits[final[e]].frame
        z = visits[final[c]].frame if c is not None else H.shape[1]
        spots = [(e, a)]
        if c is not None and z > a:
            b0, b1 = events[e].beat, events[c].beat
            spots += [(k, round(a + (z - a) * (events[k].beat - b0) / max(b1 - b0, 1e-6))) for k in range(e + 1, c)]
            # 次の音に合うまでに間があるときは、弾くはずだった頃に、違う音を弾いて直したのかもしれない
            due = a + pace * (b1 - b0)
            if c == e + 1 and pace and z - due > max(.5 * (due - a), 8):
                spots.append((c, round(due)))
        for k, f in spots:
            ev, hits = events[k], present.get(k, {}) if k != c else {}
            lost = [n.midi for n in ev.notes if not hits.get(n.midi, False)]
            if not lost or ev.ornament:
                continue
            lo, hi = max(f - 4, a + 4 if k != e else 0), min(f + 7, z - 3)
            if hi <= lo:
                continue
            seg = H[:, lo:hi].max(axis=1) - H[:, max(lo - 4, 0):lo + 1].min(axis=1)
            need = EXTRA_ON * max([level[e], *attack[e].values()])
            struck = [n.midi for n in ev.notes if hits.get(n.midi, False)]
            found: list[int] = []
            for q in np.argsort(-seg):
                p = int(q) + LOW
                if seg[q] < need or len(found) >= len(lost):
                    break
                if p in lost or p in struck or any(abs(p - x) in (1, 12, 19, 24, 28, 31, 34, 36) for x in struck + found):
                    continue
                found.append(p)
            if found:
                out[k] = [*out.get(k, []), *found]
    return out


def _staff_of(p: int, ev: Event, hits: dict[int, bool]) -> int:
    """楽譜にない音を書く段。同じ時に外した音があれば、その代わりに弾いたとみなす。"""
    missed = [n for n in ev.notes if not hits.get(n.midi, False)] or ev.notes
    return min(missed, key=lambda n: abs(n.midi - p)).staff


def _detect_extras(H, events, visits, final, attack, level):
    """楽譜にない鍵が、周りの音と同じくらい強く鳴り始めた所。位置ごとの (コマ, 鍵)。"""
    up = np.zeros_like(H)
    up[:, 3:] = H[:, 3:] - H[:, :-3]
    out: dict[int, list[tuple[int, int]]] = {}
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
            if any(abs(p - q) == 1 for _, q in out.get(e, [])):
                continue
            out.setdefault(e, []).append((a + int(seg[k].argmax()), p))
    return out


def _rhythm(events, visits, onset):
    """隣り合う音の間隔を、その周辺の速さから期待される間隔と比べる。戻り値は、ずれの割合。"""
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
        out[idx[k]] = err
        if dt - want > max(local[k], .5):
            stops += 1
    return out, local, stops

"""採点のきびしさ（5 段階）。録音から取り出した材料（raw）を、段階ごとの物差しで点数にする。

どの音が弾けたかの聞き取りは、どの段階でも同じ。聞き取りまで厳しくすると、正しく弾いた音も
間違いにしてしまうため、間違いの重さと、リズムや速さのずれを許す幅だけを変える。
"""
from __future__ import annotations

NORMAL = 3
WEIGHTS = {"pitch": .35, "rhythm": .25, "melody": .15, "chord": .10, "flow": .15}
# 段階: (間違いの重さ, リズムのずれが満点/0点になる幅, 速さの揺れが満点/0点になる幅, 中断 1 回の減点)
LEVELS = {1: (.5, (.12, .90), (.08, .60), 7.5), 2: (.75, (.09, .70), (.06, .47), 11),
          3: (1.0, (.06, .50), (.04, .35), 15), 4: (1.5, (.045, .38), (.03, .27), 20),
          5: (2.0, (.03, .28), (.02, .20), 25)}


def _ramp(v: float, good: float, bad: float) -> float:
    return min(1.0, max(0.0, (bad - v) / (bad - good))) * 100


def _round(v):
    return None if v is None else round(v)


def grade(result: dict | None, level: int) -> dict | None:
    """result の点数を、その段階のものにする。材料のない古い採点は「ふつう」のまま返す。"""
    if not result or not result["ok"]:
        return result
    raw = result.get("raw")
    if not raw:
        return {**result, "level": NORMAL}
    weight, beat, sway, stop = LEVELS[level]

    def right(good, total):  # 正しく弾けた割合 → 点
        return max(0.0, 100 - weight * 100 * (1 - good / total)) if total else None

    rows, every = [], []
    for m, (hit, n, extra, errs) in zip(result["measures"], raw["measures"]):
        pitch, each = right(hit, n + .5 * extra), [_ramp(e, *beat) for e in errs]
        rh = sum(each) / len(each) if each else None
        every += each
        rows.append({**m, "score": round(pitch if rh is None else .6 * pitch + .4 * rh),
                     "pitch": round(pitch), "rhythm": _round(rh)})
    hit, n, extra = (sum(m[k] for m in raw["measures"]) for k in range(3))
    scores = {"pitch": right(hit, n + .5 * extra), "rhythm": sum(every) / len(every) if every else None,
              "melody": right(*raw["melody"]), "chord": right(*raw["chord"]),
              "flow": max(0.0, _ramp(raw["spread"], *sway) - stop * raw["breaks"])}
    used = {k: w for k, w in WEIGHTS.items() if scores[k] is not None}
    total = sum(scores[k] * w for k, w in used.items()) / sum(used.values())
    return {**result, "level": level, "measures": rows,
            "scores": {"total": round(total), **{k: _round(v) for k, v in scores.items()}}}

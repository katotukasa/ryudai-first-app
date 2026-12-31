"""採点結果の積み重ねから、進み具合・成長・練習頻度・助言をまとめる。"""
from __future__ import annotations

from datetime import date, timedelta

from . import strict

LABELS = {"pitch": "音の正確さ", "rhythm": "リズム", "melody": "メロディ",
          "chord": "和音", "flow": "流れ・テンポ"}
MASTERED, LEARNING = 85, 60
ONE_HAND_CAP = 84  # 片手練習だけでは「仕上がり」にしない


def progress(measures: int, staves: int, takes: list[dict], skip=()) -> dict:
    """小節ごとの最新の出来と、曲全体の進み具合。takes は古い順。"""
    latest: list[int | None] = [None] * measures
    both: set[int] = set()
    for t in takes:
        r = t["result"]
        if not r or not r["ok"]:
            continue
        partial = staves > 1 and t["hand"] != "both"
        for m in r["measures"]:
            i = m["i"]
            if i >= measures or i in skip or (partial and i in both):
                continue
            if partial:
                latest[i] = min(m["score"], ONE_HAND_CAP)
            else:
                latest[i] = m["score"]
                both.add(i)
    done = sum(1 for s in latest if s is not None and s >= MASTERED)
    tried = sum(1 for s in latest if s is not None)
    total = measures - len(skip)
    return {"measures": latest, "mastered": done, "tried": tried, "total": total,
            "percent": round(100 * done / total) if total else 0}


def bar_times(result: dict | None, seconds: float) -> dict[int, tuple[float, float]]:
    """小節 → 録音の中の（始まり, 終わり）秒。弾き直した小節は、最後に弾いた所。"""
    if not result or not result["ok"]:
        return {}
    rows = sorted((m["time"], m["i"]) for m in result["measures"] if m["time"] is not None)
    ends = [t for t, _ in rows[1:]] + [seconds]
    usual = sorted(e - t for (t, _), e in zip(rows, ends))[len(rows) // 2] if rows else 0
    # 次の小節まで間が空いたとき（止まった、弾き終えた後の無音など）は、ふだんの長さの 1.5 倍で切る
    return {i: (t, round(min(e, t + 1.5 * usual, seconds), 2)) for (t, i), e in zip(rows, ends)}


def _shared(a: dict, b: dict) -> list[tuple[int, int]]:
    """2 回の録音に共通する小節の (小節, 点差 b-a)。"""
    old = {m["i"]: m["score"] for m in a["measures"]}
    return [(m["i"], m["score"] - old[m["i"]]) for m in b["measures"] if m["i"] in old]


def _level(result: dict) -> int:
    return result.get("level", strict.NORMAL)


def compare(take: dict, earlier: list[dict]) -> dict | None:
    """同じ手・重なる小節を弾いた直前の録音と比べる。"""
    r = take["result"]
    if not r or not r["ok"]:
        return None
    for p in reversed(earlier):
        q = p["result"]
        if q and q["ok"] and p["hand"] == take["hand"] and _level(q) == _level(r):
            diff = _shared(q, r)
            if len(diff) >= max(1, min(len(q["measures"]), len(r["measures"])) // 2):
                return {"practice_id": p["id"], "day": p["day"],
                        "delta": round(sum(d for _, d in diff) / len(diff)),
                        "better": [i for i, d in diff if d >= 10],
                        "worse": [i for i, d in diff if d <= -10],
                        "scores": {k: r["scores"][k] - q["scores"][k] for k in ("total", *LABELS)
                                   if r["scores"][k] is not None and q["scores"][k] is not None}}
    return None


def trend(takes: list[dict]) -> dict | None:
    """弾き始めの頃（最初の 3 回まで）と最近（最後の 3 回まで）を比べた成長度。

    もっとも回数の多い弾き方（両手・右手・左手）だけで比べる。
    """
    groups: dict[str, list[dict]] = {}
    for t in takes:
        if t["result"] and t["result"]["ok"]:
            groups.setdefault(t["hand"], []).append(t)
    if not groups:
        return None
    hand, g = max(groups.items(), key=lambda kv: len(kv[1]))
    g = [t for t in g if _level(t["result"]) == _level(g[-1]["result"])]  # きびしさの違う点は比べない
    if len(g) < 2:
        return None
    k = min(3, len(g) // 2)

    def avg(part, key):
        v = [t["result"]["scores"][key] for t in part if t["result"]["scores"][key] is not None]
        return sum(v) / len(v) if v else None

    rows = {}
    for key in ("total", *LABELS):
        a, b = avg(g[:k], key), avg(g[-k:], key)
        if a is not None and b is not None:
            rows[key] = {"before": round(a), "now": round(b), "delta": round(b) - round(a)}
    d = rows["total"]["delta"]
    level = ("大きく伸びています" if d >= 10 else "伸びています" if d >= 3 else
             "安定しています" if d > -3 else "少し下がり気味です")
    gains = [(v["delta"], k2) for k2, v in rows.items() if k2 != "total"]
    text = f"{len(g)} 回の録音で、総合点は {rows['total']['before']} 点から {rows['total']['now']} 点になりました。"
    best = max(gains, default=(0, ""))
    if best[0] >= 3:
        text += f"いちばん伸びたのは「{LABELS[best[1]]}」（+{best[0]}）です。"
    low = min(((v["now"], k2) for k2, v in rows.items() if k2 != "total"), default=None)
    if low and low[0] < 85:
        text += f"次の伸びしろは「{LABELS[low[1]]}」（今 {low[0]} 点）です。"
    return {"hand": hand, "count": len(g), "level": level, "text": text, "rows": rows}


def spans(idx: list[int], numbers: list[str]) -> str:
    """[3,4,5,8] → 「4〜6、9 小節」"""
    out, idx = [], sorted(idx)
    while idx:
        n = 1
        while n < len(idx) and idx[n] == idx[0] + n:
            n += 1
        a, b = numbers[idx[0]], numbers[idx[n - 1]]
        out.append(a if n == 1 else f"{a}〜{b}")
        idx = idx[n:]
    return "、".join(out) + " 小節"


def advice(take: dict, comp: dict | None, numbers: list[str], staves: int) -> dict:
    """よかった点・気になる点・次の練習。"""
    r = take["result"]
    if not r or not r["ok"]:
        return {"good": [], "care": [], "next": []}
    s, good, care, nxt = r["scores"], [], [], []
    top = [k for k in LABELS if s[k] is not None and s[k] >= 90]
    if len(top) == sum(s[k] is not None for k in LABELS):
        good.append("どの項目もよくできています。")
    elif top:
        good.append("、".join(f"「{LABELS[k]}」" for k in top) + "がよくできています。")
    if comp:
        if comp["delta"] >= 3:
            good.append(f"同じ小節で比べて、前回より平均 {comp['delta']} 点上がりました。")
        if comp["better"]:
            good.append(f"{spans(comp['better'], numbers)}が前回よりよくなりました。")
        if comp["worse"]:
            care.append(f"{spans(comp['worse'], numbers)}は前回より点が下がりました。")
    if not good:
        k = max((k for k in LABELS if s[k] is not None), key=lambda k: s[k])
        good.append(f"今回いちばんよかったのは「{LABELS[k]}」（{s[k]} 点）です。")

    weak = sorted((m for m in r["measures"] if m["score"] < MASTERED), key=lambda m: m["score"])[:3]
    if weak:
        care.append(f"{spans([m['i'] for m in weak], numbers)}に、音の抜けやリズムのずれが多めです。")
    if s["chord"] is not None and s["chord"] < 80:
        care.append("和音の中で、鳴っていない音があります。")
    if r["restarts"]:
        care.append(f"弾き直しが {r['restarts']} 回ありました。")
    if r["stops"]:
        care.append(f"音の間が空いた所が {r['stops']} か所ありました。")

    if weak:
        w = weak[0]
        slow = max(40, round((r["bpm"] or r["target_bpm"]) * .7 / 4) * 4)
        way = "片手ずつ、" if staves > 1 and take["hand"] == "both" and w["pitch"] < 85 else ""
        nxt.append(f"{spans([w['i']], numbers)}だけを取り出して、{way}♩={slow} くらいのゆっくりした速さで 3 回続けて弾けるか試しましょう。")
    if r.get("stopped") is not None:
        nxt.append(f"{spans([r['stopped']], numbers)}のあたりで止まりました。その 1、2 小節前から弾き始めて、先へつなげてみましょう。")
    elif (r["restarts"] or r["stops"]) and s["flow"] < 85:
        nxt.append("間違えても止まらず、最後まで通して弾く練習を 1 回入れましょう。")
    if not weak and r["bpm"]:
        if r["bpm"] < r["target_bpm"] * .9:
            nxt.append(f"今は ♩={r['bpm']} です。楽譜の速さ ♩={r['target_bpm']} に少しずつ近づけましょう。")
        elif take["hand"] != "both" and staves > 1:
            nxt.append("片手はよく弾けています。両手で合わせてみましょう。")
        else:
            nxt.append("よく仕上がっています。強弱や歌い方に気持ちを向けてみましょう。")
    return {"good": good, "care": care, "next": nxt}


def habit(days: dict[str, float], today: date) -> dict:
    """days: 日付 → 練習秒数。連続日数と、直近 12 週間の記録。"""
    def on(d):
        return days.get(d.isoformat(), 0) > 0

    d = today if on(today) else today - timedelta(days=1)
    streak = 0
    while on(d):
        streak += 1
        d -= timedelta(days=1)
    monday = today - timedelta(days=today.weekday())
    start = monday - timedelta(weeks=11)
    cells = [{"day": (c := start + timedelta(days=i)).isoformat(),
              "minutes": round(days.get(c.isoformat(), 0) / 60, 1)}
             for i in range((today - start).days + 1)]
    week = [c for c in cells if c["day"] >= monday.isoformat()]
    prev = [c for c in cells if (monday - timedelta(days=7)).isoformat() <= c["day"] < monday.isoformat()]
    return {"streak": streak, "calendar": cells,
            "week_days": sum(c["minutes"] > 0 for c in week),
            "week_minutes": round(sum(c["minutes"] for c in week)),
            "last_week_days": sum(c["minutes"] > 0 for c in prev),
            "last_week_minutes": round(sum(c["minutes"] for c in prev))}

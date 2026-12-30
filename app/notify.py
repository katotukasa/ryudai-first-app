"""先生のコメントを生徒と保護者に、新しい録音を先生に、メールで知らせる。

送るものは outbox にためておき、少し待ってから送る。続けて書いたコメントは 1 通にまとまり、
待っている間にアプリで読まれたものは送らない。サーバーが止まっても、次に動いたときに続きを送る。
実際の送信は cloudflare/worker.js に頼む（MAIL=1 のときだけ働く）。
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time

from . import db, remote

WAIT, TRIES = 120, 5
GATHER = 1800   # 新しい録音は、最初の 1 件からこれだけ待って 1 通にまとめる
# 先生が押せるスタンプ。絵は static/stamps.js
STAMPS = {"hanamaru": "はなまる", "great": "よくできました", "sound": "いい音", "rhythm": "リズムばっちり",
          "tried": "がんばったね", "grow": "上手になったね", "slow": "ゆっくりね", "again": "もう一回"}


def on() -> bool:
    return os.environ.get("MAIL") == "1" and remote.on()


def one_line(text: str) -> str:
    return " ".join(text.split())


def place(c, meta: str | None) -> str:
    """コメントがどこについてのものか。例: 3〜4小節（0:12〜0:18）"""
    def clock(t):
        return f"{int(t) // 60}:{int(t) % 60:02}"

    bars = ""
    if c["measure"] is not None and meta:
        n = json.loads(meta)["numbers"]
        last = c["measure"] if c["last"] is None else c["last"]
        if last < len(n):
            bars = f"{n[c['measure']]}小節" if last == c["measure"] else f"{n[c['measure']]}〜{n[last]}小節"
    time_ = f"{clock(c['t0'])}〜{clock(c['t1'])}" if c["t0"] is not None else ""
    return f"{bars}（{time_}）" if bars and time_ else bars or time_ or "演奏全体"


def send(to: str, subject: str, text: str) -> None:
    """失敗したら OSError。二重に届かないよう、ここではやり直さない。"""
    status = remote._call("POST", "/mail", json.dumps({"to": to, "subject": one_line(subject), "text": text}).encode(), tries=1)[0]
    if status != 200:
        raise OSError("メールを送れませんでした。")


def queue(con, practice_id: int, author, comment_id: int, origin: str) -> None:
    """先生が書いたコメントを、生徒本人と保護者あての送信待ちに入れる。"""
    if author["role"] != "teacher" or not on():
        return
    con.execute(
        "INSERT INTO outbox(user_id,practice_id,since,due,origin) "
        "SELECT u.id,p.id,:c,:due,:origin FROM practices p JOIN users u ON u.email IS NOT NULL AND "
        "(u.id=p.student_id OR u.id IN (SELECT viewer_id FROM links WHERE student_id=p.student_id AND kind='parent')) "
        "WHERE p.id=:p AND NOT (u.id=p.student_id AND EXISTS(SELECT 1 FROM links l JOIN users g ON g.id=l.viewer_id "
        "WHERE l.student_id=u.id AND l.kind='parent' AND lower(g.email)=lower(u.email))) "  # 同じアドレスには 1 通だけ
        "ON CONFLICT DO UPDATE SET due=excluded.due,tries=0",
        {"p": practice_id, "c": comment_id, "due": time.time() + WAIT, "origin": origin})


def compose(con, job) -> tuple[str, str, str] | None:
    """送る時点の内容で本文を作る。読み終わっている、見る権利がなくなった、などのときは None。"""
    u = con.execute("SELECT * FROM users WHERE id=?", (job["user_id"],)).fetchone()
    p = con.execute("SELECT p.student_id,p.day,s.name student,pc.title,pc.meta FROM practices p JOIN users s ON s.id=p.student_id "
                    "LEFT JOIN pieces pc ON pc.id=p.piece_id WHERE p.id=?", (job["practice_id"],)).fetchone()
    if not u["email"] or u["id"] != p["student_id"] and not con.execute(
            "SELECT 1 FROM viewers WHERE student_id=? AND viewer_id=?", (p["student_id"], u["id"])).fetchone():
        return None
    rows = con.execute(
        "SELECT c.measure,c.last,c.t0,c.t1,c.stamp,c.body,a.name FROM comments c JOIN users a ON a.id=c.user_id WHERE c.practice_id=:p AND c.id>=:since "
        "AND a.role='teacher' AND c.id>COALESCE((SELECT comment_id FROM seen WHERE user_id=:u AND practice_id=:p),0) ORDER BY c.id",
        {"p": job["practice_id"], "since": job["since"], "u": u["id"]}).fetchall()
    if not rows:
        return None
    names = "、".join(dict.fromkeys(f"{one_line(r['name'])}先生" for r in rows))
    lines = [f"{u['name']}さんの保護者さま" if u["email_parent"] else f"{u['name']}さん", "", f"{names}から、{p['student']}さんの「{p['title'] or '練習の記録'}」（{int(p['day'][5:7])}月{int(p['day'][8:])}日の練習）にコメントが届きました。", ""]
    for r in rows:
        lines += [place(r, p["meta"]), *([f"［スタンプ］{STAMPS[r['stamp']]}"] if r["stamp"] else []), *([r["body"]] if r["body"] else []), ""]
    lines += ["楽譜と録音はこちらで見られます。", f"{job['origin']}/#/t/{job['practice_id']}", "",
              "―", "このメールは、ピアノートに通知先として登録されたアドレスにお送りしています。",
              ("通知を止めるには、お子さまのアカウントで次の画面を開き、アドレスを外してください。" if u["email_parent"]
               else "通知を止めるには、次の画面でアドレスを外してください。") + f" {job['origin']}/#/me"]
    return u["email"], f"{names}からコメントが届きました（ピアノート）", "\n".join(lines)


def arrived(con, practice_id: int, student_id: int, author_id: int, origin: str) -> None:
    """新しい録音を、いま担当している先生のお知らせに入れる。"""
    con.execute(
        "INSERT INTO arrivals(user_id,practice_id,due,origin) SELECT u.id,:p,CASE WHEN u.email IS NOT NULL AND :on THEN :due END,:origin "
        "FROM (SELECT DISTINCT viewer_id FROM viewers WHERE student_id=:s AND kind='teacher') v JOIN users u ON u.id=v.viewer_id "
        "WHERE u.id<>:a", {"p": practice_id, "s": student_id, "a": author_id, "on": on(), "due": time.time() + GATHER, "origin": origin})


def digest(con, user_id: int, upto: int) -> tuple[str, str, str] | None:
    """先生 1 人分の、まだ開いていない録音の一覧。"""
    u = con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    rows = con.execute(
        "SELECT a.origin,p.id,p.day,p.seconds,p.memo,s.name student,pc.title,json_extract(p.result,'$.scores.total') total "
        "FROM arrivals a JOIN practices p ON p.id=a.practice_id JOIN users s ON s.id=p.student_id LEFT JOIN pieces pc ON pc.id=p.piece_id "
        "WHERE a.user_id=? AND a.practice_id<=? AND a.due IS NOT NULL AND EXISTS(SELECT 1 FROM viewers v WHERE v.student_id=p.student_id AND v.viewer_id=a.user_id) "
        "ORDER BY s.name,s.id,p.id", (user_id, upto)).fetchall()
    if not u["email"] or not rows:
        return None
    names = list(dict.fromkeys(one_line(r["student"]) for r in rows))
    lines = [f"{u['name']}先生", "", f"新しい録音が {len(rows)} 件届きました。", ""]
    for r in rows[:30]:
        lines += [f"{one_line(r['student'])}さん「{one_line(r['title'] or '練習の記録')}」 {int(r['day'][5:7])}月{int(r['day'][8:])}日の練習"
                  + (f" {r['total']}点" if r["total"] is not None else ""),
                  *([f"メモ: {one_line(r['memo'])[:100]}"] if r["memo"] else []), f"{r['origin']}/#/t/{r['id']}", ""]
    if len(rows) > 30:
        lines += [f"ほかに {len(rows) - 30} 件あります。アプリのお知らせで確かめられます。", ""]
    lines += ["―", "このメールは、ピアノートに通知先として登録されたアドレスにお送りしています。",
              f"通知を止めるには、次の画面でアドレスを外してください。 {rows[-1]['origin']}/#/me"]
    who = f"{names[0]}さん" + (f"ほか {len(names) - 1} 人" if len(names) > 1 else "")
    return u["email"], f"{who}の新しい録音（ピアノート）", "\n".join(lines)


def run_digests(con, now: float) -> None:
    for r in con.execute("SELECT user_id,MAX(practice_id) upto,MAX(tries) tries FROM arrivals WHERE due IS NOT NULL "
                         "GROUP BY user_id HAVING MIN(due)<=?", (now,)).fetchall():
        mail = digest(con, r["user_id"], r["upto"])
        try:
            if mail:
                send(*mail)
        except OSError as e:
            print(e, file=sys.stderr, flush=True)
            if r["tries"] + 1 < TRIES:
                con.execute("UPDATE arrivals SET tries=tries+1,due=? WHERE user_id=? AND due IS NOT NULL AND practice_id<=?",
                            (now + 60 * 4 ** r["tries"], r["user_id"], r["upto"]))
                con.commit()
                continue
        con.execute("UPDATE arrivals SET due=NULL WHERE user_id=? AND practice_id<=?", (r["user_id"], r["upto"]))
        con.commit()


def run_due(now: float | None = None) -> None:
    now = time.time() if now is None else now
    con = db.connect()
    try:
        for job in con.execute("SELECT * FROM outbox WHERE due<=? ORDER BY due LIMIT 50", (now,)).fetchall():
            key = (job["user_id"], job["practice_id"], job["due"])
            upto = con.execute("SELECT COALESCE(MAX(id),0) n FROM comments WHERE practice_id=?", (job["practice_id"],)).fetchone()["n"]
            mail = compose(con, job)
            try:
                if mail:
                    send(*mail)
            except OSError as e:
                print(e, file=sys.stderr, flush=True)
                if job["tries"] + 1 < TRIES:
                    con.execute("UPDATE outbox SET tries=tries+1,due=? WHERE user_id=? AND practice_id=? AND due=?",
                                (now + 60 * 4 ** job["tries"], *key))
                    con.commit()
                    continue
            # 送っている間に新しいコメントが来ていたら（due が変わる）、それは残す
            con.execute("DELETE FROM outbox WHERE user_id=? AND practice_id=? AND due=?", key)
            if mail:
                con.execute("UPDATE outbox SET since=? WHERE user_id=? AND practice_id=?", (upto + 1, *key[:2]))
            con.commit()
        run_digests(con, now)
    finally:
        con.close()


def start() -> None:
    def loop():
        while True:
            time.sleep(10)
            try:
                run_due()
            except Exception as e:  # 通知の失敗でアプリを止めない
                print("通知:", repr(e), file=sys.stderr, flush=True)

    if on():
        threading.Thread(target=loop, daemon=True).start()

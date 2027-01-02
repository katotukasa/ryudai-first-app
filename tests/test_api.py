import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import db, growth
from tests.synth import load, notes_of, play

SAMPLES = Path(__file__).parent.parent / "app" / "samples"

TODAY = datetime.now(timezone.utc).date().isoformat()


def add_piece(c, sid, sample="twinkle"):
    r = c.post(f"/api/students/{sid}/pieces", data={"sample": sample})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def record(c, pid, wav, **data):
    return c.post(f"/api/pieces/{pid}/practices", data={"day": TODAY, **data},
                  files={"audio": ("a.wav", wav, "audio/wav")})


@pytest.fixture(scope="module")
def wav():
    return play(notes_of(load("twinkle").events()), 90)


def share(owner, sid, viewer, kind):
    code = owner.post(f"/api/students/{sid}/invites", json={"kind": kind}).json()["code"]
    return viewer.post("/api/redeem", json={"code": code[:4].lower() + "-" + code[4:]})


def test_login(make):
    make("hana")
    c = make()
    assert c.get("/api/me").status_code == 401
    assert c.post("/api/login", json={"login": "hana", "password": "wrong"}).status_code == 401
    assert c.post("/api/login", json={"login": "HANA", "password": "password1"}).status_code == 200
    assert c.get("/api/me").json()["name"] == "hana"
    c.post("/api/logout")
    assert c.get("/api/me").status_code == 401
    r = c.post("/api/register", json={"login": "hana", "name": "x", "password": "password1", "role": "student"})
    assert r.status_code == 409


def test_login_is_throttled(make):
    make("hana")
    c = make()
    codes = [c.post("/api/login", json={"login": "hana", "password": "no"}).status_code for _ in range(11)]
    assert codes[-1] == 429


def test_record_share_and_feedback(make, wav):
    s, t, other = make("stu1"), make("tea1", "teacher"), make("tea2", "teacher")
    pid = add_piece(s, s.uid)
    rid = record(s, pid, wav, memo="がんばった").json()["id"]
    d = s.get(f"/api/practices/{rid}").json()
    assert d["result"]["ok"] and d["result"]["scores"]["total"] > 90 and d["advice"]["good"]
    p = s.get(f"/api/pieces/{pid}").json()
    assert p["progress"]["tried"] == 12 and p["progress"]["percent"] > 80

    urls = [f"/api/students/{s.uid}?today={TODAY}", f"/api/pieces/{pid}", f"/api/pieces/{pid}/score",
            f"/api/practices/{rid}", f"/api/practices/{rid}/audio"]
    assert all(t.get(u).status_code == 404 for u in urls)
    assert share(s, s.uid, t, "teacher").status_code == 200
    assert all(t.get(u).status_code == 200 for u in urls)
    assert all(other.get(u).status_code == 404 for u in urls)
    assert t.get("/api/me").json()["students"][0]["waiting"] == 1

    r = t.post(f"/api/practices/{rid}/comments", json={"body": "<b>よい音</b>", "measure": 3})
    assert r.status_code == 200
    assert other.post(f"/api/practices/{rid}/comments", json={"body": "x"}).status_code == 404
    assert t.post(f"/api/practices/{rid}/comments", json={"body": "x", "measure": 99}).status_code == 422
    home = f"/api/students/{s.uid}?today={TODAY}"
    assert s.get(home).json()["recent"][0]["unread"]
    assert s.get(f"/api/practices/{rid}").json()["comments"][0]["measure"] == 3
    assert not s.get(home).json()["recent"][0]["unread"]

    # 先生は録音も削除も共有相手の追加もできない
    assert record(t, pid, wav).status_code == 403
    assert t.delete(f"/api/practices/{rid}").status_code == 403
    assert t.delete(f"/api/pieces/{pid}").status_code == 403
    assert t.post(f"/api/students/{s.uid}/invites", json={"kind": "teacher"}).status_code == 403

    link = s.get(home).json()["links"][0]["id"]
    assert other.delete(f"/api/links/{link}").status_code == 403
    assert s.delete(f"/api/links/{link}").status_code == 200
    assert all(t.get(u).status_code == 404 for u in urls)

    files = list((db.data_dir() / "files").iterdir())
    assert len(files) == 2
    assert s.delete(f"/api/pieces/{pid}").status_code == 200
    assert not list((db.data_dir() / "files").iterdir())


def test_child_account_is_managed_by_parent(make):
    p, t = make("mama", "parent"), make("tea1", "teacher")
    kid = p.post("/api/children", json={"login": "kid", "name": "たろう", "password": "password1"}).json()["id"]
    k = make()
    k.post("/api/login", json={"login": "kid", "password": "password1"})
    # 共有相手は保護者だけが決める
    assert k.post(f"/api/students/{kid}/invites", json={"kind": "teacher"}).status_code == 403
    link = k.get(f"/api/students/{kid}?today={TODAY}").json()["links"][0]
    assert link["fixed"] and k.delete(f"/api/links/{link['id']}").status_code == 403
    assert p.delete(f"/api/links/{link['id']}").status_code == 400
    assert share(p, kid, t, "teacher").status_code == 200
    assert t.get(f"/api/students/{kid}?today={TODAY}").json()["name"] == "たろう"
    assert t.post("/api/children", json={"login": "kid2", "name": "x", "password": "password1"}).status_code == 403


def test_invites_are_single_use_and_role_bound(make):
    s, t, p = make("stu1"), make("tea1", "teacher"), make("par1", "parent")
    code = s.post(f"/api/students/{s.uid}/invites", json={"kind": "teacher"}).json()["code"]
    assert p.post("/api/redeem", json={"code": code}).status_code == 400
    assert t.post("/api/redeem", json={"code": code}).status_code == 200
    assert t.post("/api/redeem", json={"code": code}).status_code == 404


def test_bad_uploads(make, wav):
    s = make("stu1")
    up = lambda name, data: s.post(f"/api/students/{s.uid}/pieces", files={"file": (name, data)})
    assert up("x.html", b"<html><script>alert(1)</script></html>").status_code == 422
    assert up("x.xml", b"").status_code == 422
    assert up("x.png", b"\x89PNG\r\n\x1a\nbroken").status_code == 422
    assert up("x.pdf", b"%PDF-broken").status_code == 422
    assert "HEIC" in up("x.heic", b"\0\0\0\x18ftypheic....").json()["detail"]
    pid = add_piece(s, s.uid)
    assert record(s, pid, b"not audio").status_code == 422
    assert record(s, pid, wav, first=5, last=2).status_code == 422
    assert record(s, pid, wav, last=99).status_code == 422


def test_manual_log_and_habit(make):
    s = make("stu1")
    day = lambda n: (date.fromisoformat(TODAY) - timedelta(days=n)).isoformat()
    for n in (0, 1, 2, 5):
        assert s.post(f"/api/students/{s.uid}/log", json={"day": day(n), "minutes": 20}).status_code == 200
    h = s.get(f"/api/students/{s.uid}?today={TODAY}").json()["habit"]
    assert h["streak"] == 3 and sum(c["minutes"] for c in h["calendar"]) == 80
    assert s.post(f"/api/students/{s.uid}/log", json={"day": day(-9), "minutes": 20}).status_code == 422
    assert s.post(f"/api/students/{s.uid}/log", json={"day": TODAY, "minutes": 0}).status_code == 422


def take(i, scores, hand="both", total=None):
    total = total if total is not None else round(sum(scores) / len(scores))
    return {"id": i, "day": f"2026-01-{i:02}", "hand": hand, "result": {
        "ok": True, "bpm": 80, "target_bpm": 100, "restarts": 0, "stops": 0,
        "scores": dict(total=total, pitch=total, rhythm=total, melody=total, chord=None, flow=total),
        "measures": [{"i": k, "score": v, "pitch": v} for k, v in enumerate(scores) if v is not None]}}


def test_growth():
    takes = [take(1, [50, 60, 70]), take(2, [55, 90, 72]), take(3, [99, 99, 99], "right"), take(4, [88, 91, 75])]
    p = growth.progress(4, 2, takes)
    assert p["measures"] == [88, 91, 75, None] and p["mastered"] == 2 and p["percent"] == 50
    # 片手だけでは仕上がりにならない
    assert growth.progress(3, 2, [takes[2]])["mastered"] == 0
    assert growth.progress(3, 1, [takes[2]])["mastered"] == 3
    c = growth.compare(takes[3], takes[:3])
    assert c["practice_id"] == 2 and c["better"] == [0] and c["worse"] == []
    t = growth.trend(takes)
    assert t["count"] == 3 and t["rows"]["total"]["delta"] == 25 and t["level"] == "大きく伸びています"
    assert growth.trend(takes[:1]) is None
    assert growth.spans([3, 4, 5, 8], [str(i + 1) for i in range(10)]) == "4〜6、9 小節"
    a = growth.advice(takes[3], c, ["1", "2", "3", "4"], 2)
    assert "3 小節" in a["next"][0]


def wait_for(c, pid):
    import time
    for _ in range(600):
        d = c.get(f"/api/pieces/{pid}").json()
        if d["status"] != "reading":
            return d
        time.sleep(.1)
    raise AssertionError("読み取りが終わらない")


def picture(size=(300, 400), fmt="PNG"):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, fmt)
    return buf.getvalue()


def test_photo_is_read_reviewed_and_graded(make, wav, monkeypatch):
    from app import omr
    from tests.synth import SAMPLES
    seen = []
    monkeypatch.setattr(omr, "recognize", lambda images: seen.append(len(images)) or (SAMPLES / "twinkle.musicxml").read_bytes())
    s, other = make("stu1"), make("stu2")
    r = s.post(f"/api/students/{s.uid}/pieces", data={"title": "写真の曲"},
               files=[("file", ("1.png", picture())), ("file", ("2.pdf", picture(fmt="PDF")))])
    pid = r.json()["id"]
    d = wait_for(s, pid)
    assert seen == [2] and d["status"] == "review" and d["kind"] == "xml" and d["pages"] == 2
    assert s.get(f"/api/pieces/{pid}/pages/1").content[:2] == b"\xff\xd8"
    assert other.get(f"/api/pieces/{pid}/pages/1").status_code == 404
    assert other.put(f"/api/pieces/{pid}", json={"title": "x", "tempo": 90, "skip": []}).status_code == 404
    assert record(s, pid, wav).status_code == 409  # 確認が先
    assert s.put(f"/api/pieces/{pid}", json={"title": "星", "tempo": 90, "skip": [99]}).status_code == 422
    assert s.put(f"/api/pieces/{pid}", json={"title": "星", "tempo": 90, "skip": [2, 5]}).status_code == 200
    t = s.get(f"/api/practices/{record(s, pid, wav).json()['id']}").json()["result"]
    assert t["target_bpm"] == 90 and {2, 5}.isdisjoint(m["i"] for m in t["measures"]) and len(t["measures"]) == 10
    p = s.get(f"/api/pieces/{pid}").json()["progress"]
    assert p["total"] == 10 and p["percent"] >= 90
    up = lambda name: s.post(f"/api/pieces/{pid}/score", files={"file": ("a.musicxml", (SAMPLES / f"{name}.musicxml").read_bytes())})
    assert up("ode").status_code == 409 and up("twinkle").status_code == 200
    s.delete(f"/api/pieces/{pid}")
    assert not list((db.data_dir() / "files").iterdir())


def test_failed_reading_keeps_the_photo_usable(make, wav, monkeypatch):
    from app import omr

    def fail(_):
        raise omr.ReadError("五線が見つかりませんでした。")
    monkeypatch.setattr(omr, "recognize", fail)
    s = make("stu1")
    pid = s.post(f"/api/students/{s.uid}/pieces", files={"file": ("a.jpg", picture(fmt="JPEG"))}).json()["id"]
    d = wait_for(s, pid)
    assert d["status"] == "failed" and "五線" in d["error"]
    assert record(s, pid, wav).status_code == 200
    assert s.post(f"/api/pieces/{pid}/read").status_code == 200
    wait_for(s, pid)


def test_password_reset_and_account_deletion(make, wav):
    c = make()
    code = c.post("/api/register", json={"login": "hana", "name": "花", "password": "password1", "role": "parent"}).json()["recovery"]
    n = make()
    bad = {"login": "hana", "code": "AAAA-BBBB", "password": "newpassword"}
    assert n.post("/api/reset", json=bad).status_code == 401
    r = n.post("/api/reset", json={**bad, "code": code.lower()})
    assert r.status_code == 200 and r.json()["recovery"] != code
    assert c.get("/api/me").status_code == 401 and n.get("/api/me").status_code == 200  # 以前のログインは切れる
    assert make().post("/api/reset", json={**bad, "code": code}).status_code == 401  # 使い回せない

    kid = n.post("/api/children", json={"login": "kid", "name": "子", "password": "password1"}).json()["id"]
    record(n, add_piece(n, kid), wav)
    k = make()
    assert n.post(f"/api/children/{kid}/password", json={"password": "password2"}).status_code == 200
    assert k.post("/api/login", json={"login": "kid", "password": "password2"}).status_code == 200
    assert k.post("/api/me/delete", json={"password": "password2"}).status_code == 403
    assert make("tea1", "teacher").post(f"/api/children/{kid}/delete", json={"password": "password1"}).status_code == 404
    assert n.post("/api/me/delete", json={"password": "newpassword"}).status_code == 400
    assert n.post(f"/api/children/{kid}/delete", json={"password": "wrong"}).status_code == 403
    assert n.post(f"/api/children/{kid}/delete", json={"password": "newpassword"}).status_code == 200
    assert not list((db.data_dir() / "files").iterdir())
    assert n.post("/api/me/delete", json={"password": "newpassword"}).status_code == 200
    assert n.get("/api/me").status_code == 401


def test_signup_code(make, monkeypatch):
    c = make()
    monkeypatch.setenv("SIGNUP_CODE", "lesson-2027")
    body = {"login": "hana", "name": "花", "password": "password1", "role": "student"}
    assert c.get("/api/config").json()["signup_code"]
    for role in ("teacher", "parent"):
        assert c.post("/api/register", json={**body, "role": role}).status_code == 403
    assert c.post("/api/register", json={**body, "signup_code": "wrong"}).status_code == 403
    assert c.post("/api/register", json={**body, "signup_code": "lesson-2027"}).status_code == 200
    assert not c.get("/api/me").json()["pending"]


def test_student_enters_the_code_later(make, monkeypatch):
    sensei = make("sensei", "teacher")
    school = sensei.post("/api/schools", json={"name": "教室"}).json()["id"]
    cls = sensei.post(f"/api/schools/{school}/classes", json={"name": "水曜"}).json()["id"]
    monkeypatch.setenv("SIGNUP_CODE", "lesson-2027")

    def blocked(s):
        return [s.post(f"/api/students/{s.uid}/pieces", data={"sample": "ode"}).status_code,
                s.post(f"/api/students/{s.uid}/log", json={"day": TODAY, "minutes": 5}).status_code]
    a, b, c = make("stu-a"), make("stu-b"), make("stu-c")
    for s in (a, b, c):
        assert s.get("/api/me").json()["pending"] and blocked(s) == [403, 403]
    assert a.post("/api/redeem", json={"code": "nope"}).status_code == 404
    # 先生のクラスコード。確かめるだけでは使えるようにならない
    code = sensei.get(f"/api/classes/{cls}").json()["code"]
    assert a.post("/api/redeem", json={"code": code}).json()["class"]
    assert blocked(a) == [403, 403]
    assert a.post("/api/redeem", json={"code": code, "students": [a.uid]}).status_code == 200
    # 登録コード
    assert b.post("/api/redeem", json={"code": "Lesson 2027"}).json() == {"approved": True}
    # 生徒の招待コードを先生が入れる
    assert share(c, c.uid, sensei, "teacher").status_code == 200
    for s in (a, b, c):
        assert not s.get("/api/me").json()["pending"] and blocked(s) == [200, 200]


def test_interrupted_reading_is_resumed_once(make, monkeypatch):
    from app import omr
    from tests.synth import SAMPLES
    s = make("stu1")
    monkeypatch.setattr(omr, "enqueue", lambda _: None)  # 読み取り中にサーバーが止まった状態
    pid = s.post(f"/api/students/{s.uid}/pieces", files={"file": ("a.jpg", picture(fmt="JPEG"))}).json()["id"]
    omr.resume()
    assert s.get(f"/api/pieces/{pid}").json()["status"] == "reading"
    omr.resume()
    assert s.get(f"/api/pieces/{pid}").json()["status"] == "failed"


def test_bars_are_read_from_a_picture(make, monkeypatch):
    from app import omr
    xml, seen = (SAMPLES / "ode.musicxml").read_bytes(), []
    monkeypatch.setattr(omr, "recognize", lambda images: seen.append(len(images)) or xml)
    s, other = make("stu1"), make("stu2")
    pid = add_piece(s, s.uid)
    before, files = s.get(f"/api/pieces/{pid}/score").content, len(list((db.data_dir() / "files").iterdir()))

    def read(who=s, *up):
        return who.post(f"/api/pieces/{pid}/clips", files=up or [("file", ("1.png", picture())), ("file", ("2.pdf", picture(fmt="PDF")))])

    def result(key):
        for _ in range(100):
            d = s.get(f"/api/pieces/{pid}/clips/{key}").json()
            if d["status"] != "reading":
                return d
            time.sleep(.05)

    key = read().json()["id"]
    assert result(key)["xml"] == xml.decode() and seen == [2]
    # 曲は変わらず、写真も残らない。ほかの人や、ほかの曲からは見えない
    assert s.get(f"/api/pieces/{pid}/score").content == before
    assert len(list((db.data_dir() / "files").iterdir())) == files
    assert read(other).status_code == 404 and other.get(f"/api/pieces/{pid}/clips/{key}").status_code == 404
    assert s.get(f"/api/pieces/{add_piece(s, s.uid)}/clips/{key}").status_code == 404
    assert read(s, ("file", ("a.musicxml", xml))).status_code == 422

    def fail(_):
        raise omr.NoStaff("五線がない")
    monkeypatch.setattr(omr, "recognize", fail)
    d = result(read().json()["id"])
    assert d["status"] == "failed" and "左はし" in d["error"]
    assert s.get(f"/api/pieces/{pid}/clips/{key}").status_code == 404  # 次を読んだら、前の結果は消える


def test_edited_score(make):
    kid, xml = make("arranger"), (SAMPLES / "twinkle.musicxml").read_bytes()
    sid = kid.get("/api/me").json()["id"]
    pid = kid.post(f"/api/students/{sid}/pieces", data={"sample": "twinkle"}).json()["id"]
    n = kid.get(f"/api/pieces/{pid}").json()["meta"]["measures"]
    assert kid.put(f"/api/pieces/{pid}", json={"title": "星", "tempo": 72, "skip": [1]}).status_code == 200
    # 編集画面からの保存は、速さ・外した小節・状態を保つ
    assert kid.post(f"/api/pieces/{pid}/score", data={"keep": "true"}, files={"file": ("s.musicxml", xml)}).status_code == 200
    p = kid.get(f"/api/pieces/{pid}").json()
    assert (p["status"], p["meta"]["tempo"], p["meta"]["skip"], p["meta"]["measures"]) == ("ready", 72, [1], n)
    # ファイルの差し替えは、これまでどおり確認からやり直す
    assert kid.post(f"/api/pieces/{pid}/score", files={"file": ("s.musicxml", xml)}).status_code == 200
    assert kid.get(f"/api/pieces/{pid}").json()["status"] == "review"
    other = make("stranger")
    assert other.post(f"/api/pieces/{pid}/score", data={"keep": "true"}, files={"file": ("s.musicxml", xml)}).status_code == 404


def test_failed_take_can_be_graded_again(make, wav):
    s, t = make("stu1"), make("sensei", "teacher")
    share(s, s.uid, t, "teacher")
    pid = add_piece(s, s.uid)
    good = record(s, pid, wav).json()["id"]
    assert s.post(f"/api/practices/{good}/grade").status_code == 409
    with db.connect() as con:
        con.execute("UPDATE practices SET result=? WHERE id=?", ('{"ok": false, "reason": "x", "duration": 3}', good))
        con.commit()
    assert t.post(f"/api/practices/{good}/grade").status_code == 403
    assert s.post(f"/api/practices/{good}/grade").json() == {"ok": True}
    assert s.get(f"/api/practices/{good}").json()["result"]["scores"]["total"] > 60


def test_bar_is_found_in_each_recording(make, wav):
    s = make("stu1")
    pid = add_piece(s, s.uid)
    a, b = (record(s, pid, wav).json()["id"] for _ in range(2))
    rows = s.get(f"/api/pieces/{pid}/bars/4").json()
    assert [r["id"] for r in rows] == [b, a]
    # 4/4 拍子を ♩=90 で弾いた録音。5 小節目は .5 + 16 拍のところ
    assert abs(rows[0]["start"] - (.5 + 16 * 60 / 90)) < .1 and abs(rows[0]["end"] - rows[0]["start"] - 4 * 60 / 90) < .15
    m = s.get(f"/api/practices/{a}").json()["result"]["measures"]
    assert m[4]["end"] == rows[0]["end"] and m[4]["end"] == m[5]["time"]
    assert s.get(f"/api/pieces/{pid}/bars/99").json() == []
    assert make("other").get(f"/api/pieces/{pid}/bars/4").status_code in (403, 404)


def test_strictness_is_set_by_the_teacher_and_applies_to_all_takes(make):
    import sqlite3
    s, t, other = make("stu1"), make("tea1", "teacher"), make("tea2", "teacher")
    pid = add_piece(s, s.uid)
    ev = load("twinkle").events(0, None, "both", False)
    wav = play(notes_of(ev, drop=(3, 9, 15, 20)), 90)
    old = record(s, pid, wav).json()["id"]
    total = lambda i: s.get(f"/api/practices/{i}").json()["result"]["scores"]["total"]  # noqa: E731
    normal, url = total(old), f"/api/students/{s.uid}/strict"
    assert s.put(url, json={"level": 1}).status_code == 200  # 先生がいない間は本人が決められる
    easy = total(old)
    code = s.post(f"/api/students/{s.uid}/invites", json={"kind": "teacher"}).json()["code"]
    assert t.post("/api/redeem", json={"code": code}).status_code == 200
    assert s.put(url, json={"level": 1}).status_code == 403
    assert other.put(url, json={"level": 5}).status_code == 404
    assert t.put(url, json={"level": 6}).status_code == 422
    assert t.put(url, json={"level": 5}).json() == {"left": 0}
    assert easy > normal > total(old)
    new = record(s, pid, wav).json()["id"]
    assert total(new) == total(old) and s.get(f"/api/practices/{new}").json()["compare"]["delta"] == 0
    assert s.get(f"/api/practices/{new}").json()["result"]["level"] == 5
    # 材料のない古い採点は、録音から調べ直す
    con = sqlite3.connect(db.data_dir() / "app.db")
    con.execute("UPDATE practices SET result=json_remove(result,'$.raw','$.level') WHERE id=?", (old,))
    con.commit()
    con.close()
    assert t.put(url, json={"level": 4}).json() == {"left": 1}
    assert s.get(f"/api/practices/{new}").json()["compare"] is None  # そろうまでは比べない
    assert t.post(f"/api/students/{s.uid}/regrade").json() == {"left": 0}
    assert total(old) == total(new)
    t.put(url, json={"level": 3})
    assert total(old) == normal


def test_events_and_marks_for_the_score(make, wav):
    s, other = make("stu-marks"), make("stu-marks-other")
    pid = add_piece(s, s.uid)
    ev = s.get(f"/api/pieces/{pid}/events").json()
    assert ev[0][:3] == [0, 0, 0] and {n[0] for n in ev[0][4]} == {48, 60}
    assert {n[1] for e in s.get(f"/api/pieces/{pid}/events?last=1&hand=right").json() for n in e[4]} == {1}
    assert other.get(f"/api/pieces/{pid}/events").status_code == 404

    rid = record(s, pid, wav).json()["id"]
    d = s.get(f"/api/practices/{rid}").json()
    marks = d["result"]["marks"]
    assert sum(len(e[4]) for e in ev) == len(marks["notes"])
    assert sum(n[4] for n in marks["notes"]) > .9 * len(marks["notes"])

    # 印のない昔の録音にも、点数を変えずに後から付けられる
    with db.connect() as con:
        old = json.loads(con.execute("SELECT result FROM practices WHERE id=?", (rid,)).fetchone()["result"])
        old.pop("marks")
        con.execute("UPDATE practices SET result=? WHERE id=?", (json.dumps(old), rid))
    assert "marks" not in s.get(f"/api/practices/{rid}").json()["result"]
    assert other.post(f"/api/practices/{rid}/marks").status_code == 404
    assert s.post(f"/api/practices/{rid}/marks").status_code == 200
    new = s.get(f"/api/practices/{rid}").json()["result"]
    assert new["marks"] == marks and new["scores"] == d["result"]["scores"]


def test_score_is_hidden_from_teachers_until_shared(make, wav):
    s, t, mama = make("stu1"), make("sensei", "teacher"), make("mama", "parent")
    share(s, s.uid, t, "teacher")
    share(s, s.uid, mama, "parent")
    xml = (SAMPLES / "twinkle.musicxml").read_bytes()

    def add(c, data=xml, **form):
        r = c.post(f"/api/students/{s.uid}/pieces", data=form, files={"file": ("a.musicxml", data, "application/xml")})
        assert r.status_code == 200, r.text
        return r.json()["id"]

    def codes(c, pid):
        return [c.get(f"/api/pieces/{pid}/{x}").status_code for x in ("score", "events", "pages/0", "clips/x")] + [
            c.post(f"/api/pieces/{pid}/score", files={"file": ("a.musicxml", xml, "application/xml")}).status_code,
            c.post(f"/api/pieces/{pid}/clips", files={"file": ("a.png", b"", "image/png")}).status_code,
            c.put(f"/api/pieces/{pid}", json={"title": "x", "tempo": 80, "skip": []}).status_code]

    pid = add(s)
    rid = record(s, pid, wav).json()["id"]
    assert codes(t, pid) == [403] * 7
    assert mama.get(f"/api/pieces/{pid}/score").status_code == 200 and s.get(f"/api/pieces/{pid}").json()["visible"]
    # 楽譜は見えなくても、点数、録音、小節の場所は分かり、コメントできる
    p = t.get(f"/api/pieces/{pid}").json()
    assert not p["shared"] and not p["visible"] and p["progress"]["percent"] > 50
    d = t.get(f"/api/practices/{rid}").json()
    assert "marks" not in d["result"] and d["result"]["measures"] and not d["piece"]["visible"]
    assert "marks" in s.get(f"/api/practices/{rid}").json()["result"]
    assert t.get(f"/api/practices/{rid}/audio").status_code == 200 and t.get(f"/api/pieces/{pid}/bars/4").json()
    assert t.post(f"/api/practices/{rid}/comments", json={"body": "ここ", "measure": 4}).status_code == 200

    # 決められるのは、生徒と保護者だけ
    assert t.put(f"/api/pieces/{pid}/share", json={"shared": True}).status_code == 403
    assert mama.put(f"/api/pieces/{pid}/share", json={"shared": True}).status_code == 200
    assert t.get(f"/api/pieces/{pid}/score").status_code == 200 and "marks" in t.get(f"/api/practices/{rid}").json()["result"]
    assert s.put(f"/api/pieces/{pid}/share", json={"shared": False}).status_code == 200
    assert t.get(f"/api/pieces/{pid}/score").status_code == 403

    # 追加のときに選べる。付属の曲と、先生が足した曲は、はじめから見える
    assert t.get(f"/api/pieces/{add(s, shared='true')}/score").status_code == 200
    assert t.get(f"/api/pieces/{add(t)}/score").status_code == 200
    sample = add_piece(s, s.uid)
    assert t.get(f"/api/pieces/{sample}/score").status_code == 200
    # 付属の曲を別の楽譜に替えたら、また見せない設定に戻る
    other = (SAMPLES / "ode.musicxml").read_bytes()
    assert s.post(f"/api/pieces/{sample}/score", files={"file": ("a.musicxml", other, "application/xml")}).status_code == 200
    assert t.get(f"/api/pieces/{sample}/score").status_code == 403


def test_old_pieces_become_hidden_except_samples(make):
    s = make("stu1")
    sample = add_piece(s, s.uid)
    xml = (SAMPLES / "ode.musicxml").read_bytes().replace("よろこびの歌".encode(), "別の曲".encode())
    mine = s.post(f"/api/students/{s.uid}/pieces", files={"file": ("a.musicxml", xml, "application/xml")}).json()["id"]
    with db.connect() as con:
        con.execute("ALTER TABLE pieces DROP COLUMN shared")
        con.commit()
    db.init()
    assert [s.get(f"/api/pieces/{i}").json()["shared"] for i in (sample, mine)] == [True, False]

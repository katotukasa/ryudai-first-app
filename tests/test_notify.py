import re
import time

import pytest

from app import db, notify
from tests.test_api import TODAY, add_piece, record, share, wav  # noqa: F401


@pytest.fixture
def box(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "on", lambda: True)
    monkeypatch.setattr(notify, "send", lambda *m: sent.append(m))
    return sent


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def register(c, box, address):
    ok(c.post("/api/me/email", json={"email": address}))
    assert box[-1][0] == address and ok(c.get("/api/me"))["email"] is None
    code = re.search(r"\d{6}", box[-1][2])[0]
    ok(c.post("/api/me/email/verify", json={"code": "000000" if code != "000000" else "1"}), 400)
    ok(c.post("/api/me/email/verify", json={"code": code}))
    assert ok(c.get("/api/me"))["email"] == address
    box.clear()


def later():
    notify.run_due(time.time() + notify.WAIT + 1)


@pytest.fixture
def lesson(make, box, wav):  # noqa: F811
    mama, sensei, other = make("mama", "parent"), make("sensei", "teacher"), make("papa", "parent")
    kid = ok(mama.post("/api/children", json={"login": "kid1", "name": "さくら", "password": "password1"}))["id"]
    assert share(mama, kid, sensei, "teacher").status_code == 200
    register(mama, box, "mama@example.com")
    register(other, box, "papa@example.com")
    pid = add_piece(mama, kid)
    take = ok(record(mama, pid, wav))["id"]
    child = make()
    ok(child.post("/api/login", json={"login": "kid1", "password": "password1"}))
    return mama, sensei, child, take, kid


def say(c, take, body, measure=None):
    ok(c.post(f"/api/practices/{take}/comments", json={"body": body, "measure": measure}))


def test_teacher_comment_is_mailed_once(lesson, box):
    mama, sensei, child, take, _ = lesson
    say(sensei, take, "よくできました")
    say(sensei, take, "ここはゆっくり", 2)
    notify.run_due()
    assert box == []  # まとめるために待つ
    later()
    assert [m[0] for m in box] == ["mama@example.com"]  # 関係のない保護者には送らない
    assert "sensei先生" in box[0][1] and "さくら" in box[0][2] and f"/#/t/{take}" in box[0][2]
    assert "よくできました" in box[0][2] and "3小節\nここはゆっくり" in box[0][2]
    later()
    assert len(box) == 1
    say(sensei, take, "もう一つ")
    later()
    assert len(box) == 2 and "もう一つ" in box[1][2] and "よくできました" not in box[1][2]
    say(mama, take, "ありがとうございます")  # 先生以外のコメントはメールにしない
    later()
    assert len(box) == 2


def test_not_mailed_when_read_deleted_or_stopped(lesson, box):
    mama, sensei, child, take, kid = lesson
    say(sensei, take, "a")
    ok(mama.get(f"/api/practices/{take}"))
    later()
    say(sensei, take, "b")
    cid = ok(sensei.get(f"/api/practices/{take}"))["comments"][-1]["id"]
    ok(sensei.delete(f"/api/comments/{cid}"))
    later()
    say(sensei, take, "c")
    ok(mama.delete("/api/me/email"))
    later()
    assert box == [] and ok(mama.get("/api/me"))["email"] is None
    ok(child.post("/api/me/email", json={"email": "kid@example.com"}), 403)
    ok(mama.post("/api/me/email", json={"email": "a@b.com\nBcc: x@y.com"}), 422)


def test_failed_mail_is_retried_then_dropped(lesson, box, monkeypatch):
    mama, sensei, child, take, _ = lesson
    tries = []

    def fail(*m):
        tries.append(m)
        raise OSError("x")
    monkeypatch.setattr(notify, "send", fail)
    say(sensei, take, "a")
    now = time.time() + 200
    for _ in range(10):
        notify.run_due(now)
        now += 100000
    assert len(tries) == notify.TRIES
    con = db.connect()
    assert con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0
    con.close()


def test_news(lesson):
    mama, sensei, child, take, _ = lesson
    say(sensei, take, "ゆっくり", 2)
    for c in (mama, child):
        n = ok(c.get("/api/news"))
        assert n["count"] == 1 and [n["items"][0][k] for k in ("name", "place", "body")] == ["sensei", "3小節", "ゆっくり"]
    assert [x["kind"] for x in ok(sensei.get("/api/news"))["items"]] == ["take"]  # 自分のコメントは出ない
    ok(child.get(f"/api/practices/{take}"))
    assert ok(child.get("/api/news"))["count"] == 0 and ok(mama.get("/api/news"))["count"] == 1
    ok(mama.post("/api/news/read"))
    assert ok(mama.get("/api/news"))["count"] == 0


def test_mail_is_off_by_default(make):
    c = make("solo")
    assert ok(c.get("/api/me"))["mail"] is False
    ok(c.post("/api/me/email", json={"email": "a@example.com"}), 400)


def test_comment_on_part_of_the_recording(lesson, box):
    mama, sensei, child, take, kid = lesson
    url = f"/api/practices/{take}/comments"
    ok(sensei.post(url, json={"body": "ここ", "measure": 2, "last": 3, "t0": 5.7, "t1": 11.1}))
    ok(sensei.post(url, json={"body": "この音", "t0": 5, "t1": 7}))
    ok(sensei.post(url, json={"body": "全体"}))
    c = ok(child.get(f"/api/practices/{take}"))["comments"]
    assert [(x["measure"], x["last"], x["t0"], x["t1"]) for x in c] == [(2, 3, 5.7, 11.1), (None, None, 5, 7), (None,) * 4]
    assert [x["place"] for x in ok(mama.get("/api/news"))["items"]] == ["演奏全体", "0:05〜0:07", "3〜4小節（0:05〜0:11）"]
    later()
    assert "3〜4小節（0:05〜0:11）\nここ" in box[0][2] and "演奏全体\n全体" in box[0][2]
    for bad in ({"t0": 1}, {"t1": 1}, {"t0": 3, "t1": 3}, {"t0": 5, "t1": 9999}, {"t0": -1, "t1": 2}, {"last": 2}, {"measure": 3, "last": 2}, {"measure": 0, "last": 99}):
        ok(sensei.post(url, json={"body": "x", **bad}), 422)
    log = ok(mama.post(f"/api/students/{kid}/log", json={"day": TODAY, "minutes": 5}))
    assert log["ok"]
    p = ok(child.get(f"/api/practices/{take}/peaks"))["peaks"]
    assert len(p) == 240 and max(p) == 100 and min(p) >= 0
    pid = db.connect().execute("SELECT id FROM practices WHERE audio IS NULL").fetchone()[0]
    ok(sensei.get(f"/api/practices/{pid}/peaks"), 404)
    ok(sensei.post(f"/api/practices/{pid}/comments", json={"body": "x", "t0": 1, "t1": 2}), 422)


def test_student_can_use_a_parents_address(lesson, make, box, wav):  # noqa: F811
    mama, sensei, *_ = lesson
    teen = make("aoi", "student")
    sid = ok(teen.get("/api/me"))["id"]
    assert share(teen, sid, sensei, "teacher").status_code == 200
    ok(teen.post("/api/me/email", json={"email": "Mama@example.com", "parent": True}))
    assert "お子さまが" in box[-1][2]
    ok(teen.post("/api/me/email/verify", json={"code": re.search(r"\d{6}", box.pop()[2])[0]}))
    assert ok(teen.get("/api/me"))["email_parent"]
    take = ok(record(teen, add_piece(teen, sid), wav))["id"]
    say(sensei, take, "a")
    later()
    assert [m[0] for m in box] == ["Mama@example.com"] and box[0][2].startswith("aoiさんの保護者さま")
    # 保護者のアカウントに同じアドレスがあれば、1 通だけ
    assert share(teen, sid, mama, "parent").status_code == 200
    assert ok(teen.get("/api/me"))["parent_mail"]
    say(sensei, take, "b")
    later()
    assert len(box) == 2 and box[1][2].startswith("mamaさん")
    # 自分のアドレスに変えたら、保護者あての書き方をやめて、それぞれに届く
    register_own(teen, box)
    box.clear()
    say(sensei, take, "c")
    later()
    assert sorted(m[0] for m in box) == ["aoi@example.com", "mama@example.com"]
    assert not any("の保護者さま" in m[2] for m in box)


def register_own(c, box):
    ok(c.post("/api/me/email", json={"email": "aoi@example.com"}))
    ok(c.post("/api/me/email/verify", json={"code": re.search(r"\d{6}", box[-1][2])[0]}))
    me = ok(c.get("/api/me"))
    assert me["email"] == "aoi@example.com" and not me["email_parent"]


def test_stamps(lesson, box):
    mama, sensei, child, take, _ = lesson
    url = f"/api/practices/{take}/comments"
    ok(sensei.post(url, json={"stamp": "hanamaru", "measure": 2}))
    ok(sensei.post(url, json={"stamp": "slow", "body": "左手"}))
    c = ok(child.get(f"/api/practices/{take}"))["comments"]
    assert [(x["stamp"], x["body"], x["measure"]) for x in c] == [("hanamaru", "", 2), ("slow", "左手", None)]
    assert ok(mama.get("/api/news"))["items"][1]["stamp"] == "hanamaru"
    later()
    assert "3小節\n［スタンプ］はなまる\n\n演奏全体\n［スタンプ］ゆっくりね\n左手" in box[0][2]
    ok(mama.post(url, json={"stamp": "great"}), 403)
    ok(sensei.post(url, json={"stamp": "x"}), 422)
    ok(sensei.post(url, json={"body": "  "}), 422)
    from pathlib import Path
    js = Path("app/static/stamps.js").read_text()
    assert all(f'  {k}: ["{v}"' in js for k, v in notify.STAMPS.items())


def test_teacher_hears_about_new_recordings(lesson, make, box, wav):  # noqa: F811
    mama, sensei, child, take, kid = lesson
    news = lambda c: ok(c.get("/api/news"))  # noqa: E731
    assert news(sensei)["count"] == 1  # lesson の録音
    register(sensei, box, "sensei@example.com")
    pid = db.connect().execute("SELECT piece_id FROM practices").fetchone()[0]
    a, b = (ok(record(c, pid, wav))["id"] for c in (child, mama))
    ok(mama.post(f"/api/students/{kid}/log", json={"day": TODAY, "minutes": 5}))  # 録音のない記録は知らせない
    n = news(sensei)
    assert n["count"] == 3 and [(x["practice_id"], x["kind"], x["student"]) for x in n["items"]][0] == (b, "take", "さくら")
    assert news(mama)["count"] == news(child)["count"] == 0
    later()
    assert box == []  # まとめるために待つ
    ok(sensei.get(f"/api/practices/{b}"))  # 先に開いたものは送らない
    now = time.time() + notify.GATHER + 1
    notify.run_due(now)
    notify.run_due(now)
    assert len(box) == 1 and box[0][0] == "sensei@example.com" and "さくらさんの新しい録音" in box[0][1]
    assert f"/#/t/{a}\n" in box[0][2] and f"/#/t/{b}\n" not in box[0][2] and f"/#/t/{take}\n" not in box[0][2]
    assert news(sensei)["count"] == 2
    ok(sensei.post("/api/news/read"))
    assert news(sensei)["count"] == 0
    # 担当を外れたら、見せも送りもしない
    ok(record(child, pid, wav))
    con = db.connect()
    con.execute("DELETE FROM links WHERE kind='teacher'")
    con.commit()
    assert news(sensei)["count"] == 0
    notify.run_due(now + 9999)
    assert len(box) == 1
    ok(record(child, pid, wav))
    assert con.execute("SELECT COUNT(*) FROM arrivals").fetchone()[0] == 1
    con.close()


def test_failed_digest_is_retried_then_dropped(lesson, box, wav, monkeypatch):  # noqa: F811
    _, sensei, child, take, _ = lesson
    register(sensei, box, "sensei@example.com")
    ok(record(child, db.connect().execute("SELECT piece_id FROM practices").fetchone()[0], wav))
    tries = []

    def fail(*m):
        tries.append(m)
        raise OSError("x")
    monkeypatch.setattr(notify, "send", fail)
    now = time.time() + notify.GATHER + 1
    for _ in range(10):
        notify.run_due(now)
        now += 100000
    assert len(tries) == notify.TRIES


def test_address_is_required_to_register(make, box, monkeypatch):
    c, body = make(), {"login": "aoi", "name": "葵", "password": "password1", "role": "student"}
    ok(c.post("/api/register", json=body), 422)
    ok(c.post("/api/register", json={**body, "email": "ちがう"}), 422)
    monkeypatch.setenv("SIGNUP_CODE", "x-1")
    ok(c.post("/api/register", json={**body, "email": "mama@example.com", "email_parent": True}))
    me = ok(c.get("/api/me"))
    # コードなしの生徒が入れたアドレスには、まだ何も送らない
    assert me["pending"] and me["email_draft"] == "mama@example.com" and me["email_new_parent"] and me["email"] is None and me["email_new"] is None
    ok(c.post("/api/me/email", json={"email": "mama@example.com"}), 403)
    assert box == []
    ok(c.post("/api/redeem", json={"code": "x-1"}))
    ok(c.post("/api/me/email", json={"email": "mama@example.com", "parent": True}))
    assert "お子さまが" in box[-1][2]
    # 先生が parent と送っても、保護者のアドレスとは扱わない
    t = make()
    ok(t.post("/api/register", json={**body, "login": "teach1", "role": "teacher", "signup_code": "x-1", "email": "t@example.com", "email_parent": True}))
    assert not ok(t.get("/api/me"))["email_new_parent"]


def test_giving_up_a_change_keeps_the_old_address(make, box):
    c = make("mama", "parent")
    register(c, box, "old@example.com")
    ok(c.post("/api/me/email", json={"email": "new@example.com"}))
    ok(c.delete("/api/me/email"))
    me = ok(c.get("/api/me"))
    assert me["email"] == "old@example.com" and me["email_draft"] is None
    ok(c.delete("/api/me/email"))
    assert ok(c.get("/api/me"))["email"] is None

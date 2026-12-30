import re
import time

import pytest

from app import db, notify
from tests.test_api import add_piece, record, share, wav  # noqa: F401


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
        assert n["count"] == 1 and (n["items"][0]["name"], n["items"][0]["measure"], n["items"][0]["body"]) == ("sensei", n["items"][0]["measure"], "ゆっくり")
        assert str(n["items"][0]["measure"]) == "3"
    assert ok(sensei.get("/api/news"))["count"] == 0
    ok(child.get(f"/api/practices/{take}"))
    assert ok(child.get("/api/news"))["count"] == 0 and ok(mama.get("/api/news"))["count"] == 1
    ok(mama.post("/api/news/read"))
    assert ok(mama.get("/api/news"))["count"] == 0


def test_mail_is_off_by_default(make):
    c = make("solo")
    assert ok(c.get("/api/me"))["mail"] is False
    ok(c.post("/api/me/email", json={"email": "a@example.com"}), 400)

from types import SimpleNamespace

import pytest

from tests.test_api import TODAY, add_piece


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


@pytest.fixture
def room(make):
    """代表の先生 boss、先生 aide、保護者 mama と子ども kid、自分で登録した生徒 teen。"""
    r = SimpleNamespace()
    r.boss, r.aide, r.mama, r.teen, r.out = make("boss", "teacher"), make("aide", "teacher"), make("mama", "parent"), make("teen"), make("out", "teacher")
    r.kid = ok(r.mama.post("/api/children", json={"login": "kid1", "name": "こども", "password": "password1"}))["id"]
    r.kidc = make()
    ok(r.kidc.post("/api/login", json={"login": "kid1", "password": "password1"}))
    r.school = ok(r.boss.post("/api/schools", json={"name": "ひだまり"}))["id"]
    r.cls = ok(r.boss.post(f"/api/schools/{r.school}/classes", json={"name": "水曜", "note": "16時"}))["id"]
    r.code = ok(r.boss.get(f"/api/classes/{r.cls}"))["code"]
    staff = ok(r.boss.post(f"/api/schools/{r.school}/invites"))["code"]
    ok(r.mama.post("/api/redeem", json={"code": staff}), 400)
    assert ok(r.aide.post("/api/redeem", json={"code": staff}))["school_id"] == r.school
    ok(r.out.post("/api/redeem", json={"code": staff}), 404)  # 1 回だけ
    return r


def sees(c, sid):
    return c.get(f"/api/students/{sid}", params={"today": TODAY}).status_code == 200


def test_join_needs_consent_of_the_right_person(room):
    r = room
    pre = ok(r.mama.post("/api/redeem", json={"code": r.code.lower()}))
    assert pre["class"] == {"name": "水曜", "note": "16時", "school": "ひだまり", "teachers": ["boss"]}
    assert pre["students"] == [{"id": r.kid, "name": "こども", "joined": False}]
    assert not sees(r.boss, r.kid)  # 確かめただけでは共有しない
    ok(r.kidc.post("/api/redeem", json={"code": r.code}), 403)
    ok(r.mama.post("/api/redeem", json={"code": r.code, "students": [r.teen.uid]}), 422)
    ok(r.mama.post("/api/redeem", json={"code": r.code, "students": []}), 422)
    ok(r.teen.post("/api/redeem", json={"code": r.code, "students": [r.kid]}), 422)
    ok(r.out.post("/api/redeem", json={"code": r.code}), 400)
    ok(r.mama.post("/api/redeem", json={"code": r.code, "students": [r.kid]}))
    ok(r.teen.post("/api/redeem", json={"code": r.code, "students": [r.teen.uid]}))
    assert sees(r.boss, r.kid) and sees(r.boss, r.teen.uid)
    roster = ok(r.boss.get(f"/api/classes/{r.cls}"))["students"]
    assert {s["name"]: s["parents"] for s in roster} == {"こども": ["mama"], "teen": []}
    assert {s["name"] for s in ok(r.boss.get("/api/me"))["students"]} == {"こども", "teen"}
    # 生徒どうし、保護者とほかの生徒、担当でない先生、よその先生には見えない
    assert not any([sees(r.teen, r.kid), sees(r.mama, r.teen.uid), sees(r.aide, r.kid), sees(r.out, r.kid)])
    for c in (r.teen, r.mama, r.kidc, r.out):
        ok(c.get(f"/api/classes/{r.cls}"), 404)
        ok(c.get(f"/api/schools/{r.school}"), 404)
    ok(r.aide.get(f"/api/classes/{r.cls}"), 403)


def test_access_follows_membership(room):
    r = room
    ok(r.mama.post("/api/redeem", json={"code": r.code, "students": [r.kid]}))
    pid = add_piece(r.mama, r.kid)
    ok(r.aide.get(f"/api/pieces/{pid}"), 404)
    ok(r.aide.put(f"/api/classes/{r.cls}/teachers", json={"users": [r.aide.uid]}), 403)
    ok(r.boss.put(f"/api/classes/{r.cls}/teachers", json={"users": [r.out.uid]}), 422)
    ok(r.boss.put(f"/api/classes/{r.cls}/teachers", json={"users": [r.aide.uid]}))
    assert ok(r.aide.get(f"/api/pieces/{pid}"))["relation"] == "teacher"
    # 担当を外れた代表は、名簿だけ
    ok(r.boss.get(f"/api/pieces/{pid}"), 404)
    s = ok(r.boss.get(f"/api/classes/{r.cls}"))["students"][0]
    assert s == {"id": r.kid, "name": "こども", "parents": ["mama"]}
    ok(r.aide.delete(f"/api/pieces/{pid}"), 403)
    # 教室から外すと、担当も外れる
    ok(r.aide.delete(f"/api/schools/{r.school}/staff/{r.boss.uid}"), 403)
    ok(r.boss.delete(f"/api/schools/{r.school}/staff/{r.aide.uid}"))
    ok(r.aide.get(f"/api/pieces/{pid}"), 404)
    ok(r.boss.put(f"/api/classes/{r.cls}/teachers", json={"users": [r.boss.uid]}))
    # やめられるのは保護者。子どもだけではやめられない
    ok(r.kidc.delete(f"/api/classes/{r.cls}/students/{r.kid}"), 404)
    ok(r.teen.delete(f"/api/classes/{r.cls}/students/{r.kid}"), 404)
    ok(r.mama.delete(f"/api/classes/{r.cls}/students/{r.kid}"))
    ok(r.boss.get(f"/api/pieces/{pid}"), 404)
    assert ok(r.mama.get(f"/api/pieces/{pid}"))["title"]


def test_direct_link_and_class_together(room):
    r = room
    code = ok(r.teen.post(f"/api/students/{r.teen.uid}/invites", json={"kind": "teacher"}))["code"]
    ok(r.boss.post("/api/redeem", json={"code": code}))
    ok(r.teen.post("/api/redeem", json={"code": r.code, "students": [r.teen.uid]}))
    assert len(ok(r.boss.get("/api/me"))["students"]) == 1
    ok(r.boss.delete(f"/api/classes/{r.cls}/students/{r.teen.uid}"))
    assert sees(r.boss, r.teen.uid)  # 直接のつながりは残る


def test_codes_owner_and_removal(room):
    r = room
    new = ok(r.boss.post(f"/api/classes/{r.cls}/code"))["code"]
    ok(r.teen.post("/api/redeem", json={"code": r.code}), 404)
    ok(r.boss.delete(f"/api/classes/{r.cls}/code"))
    ok(r.teen.post("/api/redeem", json={"code": new}), 404)
    ok(r.teen.post("/api/schools", json={"name": "x"}), 403)
    ok(r.boss.delete(f"/api/schools/{r.school}/staff/{r.boss.uid}"), 400)
    ok(r.boss.post("/api/me/delete", json={"password": "password1"}), 400)
    ok(r.boss.post(f"/api/schools/{r.school}/owner", json={"user_id": r.out.uid}), 404)
    ok(r.boss.post(f"/api/schools/{r.school}/owner", json={"user_id": r.aide.uid}))
    ok(r.boss.put(f"/api/schools/{r.school}", json={"name": "x"}), 403)
    ok(r.boss.post("/api/me/delete", json={"password": "password1"}))
    assert ok(r.aide.get(f"/api/schools/{r.school}"))["classes"][0]["teachers"] == []
    ok(r.aide.delete(f"/api/schools/{r.school}"))
    assert ok(r.aide.get("/api/me"))["schools"] == []


def test_teacher_adds_a_student_by_id(room, monkeypatch):
    r = room
    ask, own = f"/api/classes/{r.cls}/requests", lambda c: ok(c.get("/api/me"))["requests"]  # noqa: E731
    ok(r.boss.post(ask, json={"login": "nobody"}), 404)
    ok(r.boss.post(ask, json={"login": "mama"}), 404)
    for c, code in ((r.aide, 403), (r.out, 404), (r.teen, 404)):
        ok(c.post(ask, json={"login": "teen"}), code)
    ok(r.boss.post(ask, json={"login": "TEEN"}))
    ok(r.boss.post(ask, json={"login": "kid1"}))
    # 承認までは、何も見えず、名前も出ない
    assert not sees(r.boss, r.teen.uid) and not sees(r.boss, r.kid)
    page = ok(r.boss.get(f"/api/classes/{r.cls}"))
    assert page["students"] == [] and {x["login"] for x in page["requests"]} == {"teen", "kid1"} and all(set(x) == {"id", "login"} for x in page["requests"])
    # 答えるのは本人か、アカウントを作った保護者だけ
    assert [x["student"] for x in own(r.mama)] == ["こども"] and own(r.kidc) == [] and own(r.teen)[0]["teachers"] == ["boss"]
    n = ok(r.teen.get("/api/news"))
    assert n["count"] == 1 and n["items"][0]["kind"] == "request" and n["items"][0]["school"] == "ひだまり"
    for c in (r.kidc, r.boss, r.teen):
        ok(c.post(f"/api/requests/{r.cls}/{r.kid}", json={"accept": True}), 403)
    ok(r.mama.post(f"/api/requests/{r.cls}/{r.kid}", json={"accept": True}))
    ok(r.teen.post(f"/api/requests/{r.cls}/{r.teen.uid}", json={"accept": False}))
    assert sees(r.boss, r.kid) and not sees(r.boss, r.teen.uid)
    ok(r.teen.post(f"/api/requests/{r.cls}/{r.teen.uid}", json={"accept": True}), 404)
    ok(r.boss.post(ask, json={"login": "kid1"}), 400)
    # 取り消し
    ok(r.boss.post(ask, json={"login": "teen"}))
    ok(r.boss.delete(f"{ask}/{r.teen.uid}"))
    assert own(r.teen) == [] and ok(r.teen.get("/api/news"))["count"] == 0
    # クラスコードで先に入ったら、申し込みは片付く
    ok(r.boss.post(ask, json={"login": "teen"}))
    ok(r.teen.post("/api/redeem", json={"code": r.code, "students": [r.teen.uid]}))
    assert own(r.teen) == [] and ok(r.boss.get(f"/api/classes/{r.cls}"))["requests"] == []


def test_accepting_starts_a_student_without_a_code(room, make, monkeypatch):
    monkeypatch.setenv("SIGNUP_CODE", "x-1")
    s = make("newbie")
    assert ok(s.get("/api/me"))["pending"]
    ok(room.boss.post(f"/api/classes/{room.cls}/requests", json={"login": "newbie"}))
    assert ok(s.get("/api/me"))["pending"]
    ok(s.post(f"/api/requests/{room.cls}/{s.uid}", json={"accept": True}))
    assert not ok(s.get("/api/me"))["pending"] and add_piece(s, s.uid)

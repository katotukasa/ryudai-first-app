from datetime import date, timedelta

import pytest

from tests.test_api import TODAY
from tests.test_schools import ok, room  # noqa: F401

T = date.fromisoformat(TODAY)
D = [(T + timedelta(days=7 * i)).isoformat() for i in range(4)]


@pytest.fixture
def cls(room):  # noqa: F811
    r = room
    ok(r.mama.post("/api/redeem", json={"code": r.code, "students": [r.kid]}))
    ok(r.teen.post("/api/redeem", json={"code": r.code, "students": [r.teen.uid]}))
    ok(r.boss.post("/api/plans", json={"students": [r.kid, r.teen.uid], "days": D, "minutes": 20, "note": "左手"}))
    return r


def plans(c, sid):
    out = []
    for m in sorted({d[:7] for d in [TODAY, *D, (T + timedelta(days=40)).isoformat()]}):
        out += ok(c.get(f"/api/students/{sid}/calendar", params={"month": m}))["plans"]
    return out


def test_each_student_gets_their_own_copy(cls):
    r = cls
    for c, sid in ((r.mama, r.kid), (r.kidc, r.kid), (r.teen, r.teen.uid), (r.boss, r.kid)):
        assert [(p["day"], p["minutes"], p["note"]) for p in plans(c, sid)] == [(d, 20, "左手") for d in D]
    ok(r.teen.get(f"/api/students/{r.kid}/calendar", params={"month": TODAY[:7]}), 404)
    ok(r.aide.get(f"/api/students/{r.kid}/calendar", params={"month": TODAY[:7]}), 404)
    ok(r.aide.get(f"/api/classes/{r.cls}/calendar", params={"month": TODAY[:7]}), 403)
    # 1 人の 1 日だけ直す
    p = plans(r.boss, r.kid)[1]
    assert ok(r.boss.put(f"/api/plans/{p['id']}", json={"day": p["day"], "note": "右手"}))["count"] == 1
    assert [x["note"] for x in plans(r.mama, r.kid)] == ["左手", "右手", "左手", "左手"]
    assert {x["note"] for x in plans(r.teen, r.teen.uid)} == {"左手"}
    # クラス全員の分を直しても、個別に変えた分は残る
    p = plans(r.boss, r.teen.uid)[1]
    assert ok(r.boss.put(f"/api/plans/{p['id']}", json={"day": p["day"], "note": "両手", "everyone": True}))["count"] == 1
    assert plans(r.mama, r.kid)[1]["note"] == "右手"


def test_later_and_everyone(cls):
    r = cls
    p = plans(r.boss, r.kid)[2]
    moved = (date.fromisoformat(p["day"]) + timedelta(days=1)).isoformat()
    assert ok(r.boss.put(f"/api/plans/{p['id']}", json={"day": moved, "note": "x", "later": True}))["count"] == 2
    assert [x["day"] for x in plans(r.mama, r.kid)] == [D[0], D[1], *[(date.fromisoformat(d) + timedelta(days=1)).isoformat() for d in D[2:]]]
    p = plans(r.boss, r.kid)[1]
    assert ok(r.boss.delete(f"/api/plans/{p['id']}", params={"everyone": True}))["count"] == 2
    assert len(plans(r.teen, r.teen.uid)) == 3
    # クラスをやめた生徒の分には、まとめて直しても及ばない
    ok(r.teen.delete(f"/api/classes/{r.cls}/students/{r.teen.uid}"))
    p = plans(r.boss, r.kid)[0]
    assert ok(r.boss.delete(f"/api/plans/{p['id']}", params={"everyone": True, "later": True}))["count"] == 3
    assert len(plans(r.teen, r.teen.uid)) == 3


def test_only_teachers_in_charge_can_set(cls):
    r = cls
    pid = plans(r.boss, r.kid)[0]["id"]
    for c, code in ((r.mama, 403), (r.kidc, 403), (r.teen, 404), (r.aide, 404), (r.out, 404)):
        ok(c.post("/api/plans", json={"students": [r.kid], "days": [TODAY]}), code)
        ok(c.put(f"/api/plans/{pid}", json={"day": TODAY}), code)
        ok(c.delete(f"/api/plans/{pid}"), code)
    ok(r.boss.post("/api/plans", json={"students": [r.kid, r.out.uid], "days": [TODAY]}), 404)
    for bad in ({"days": ["2020-01-01"]}, {"days": ["x"]}, {"days": []}, {"days": [TODAY], "minutes": 0}):
        ok(r.boss.post("/api/plans", json={"students": [r.kid], **bad}), 422)


def test_calendar_shows_practice(cls):
    r = cls
    ok(r.mama.post(f"/api/students/{r.kid}/log", json={"day": TODAY, "minutes": 25}))
    c = ok(r.boss.get(f"/api/classes/{r.cls}/calendar", params={"month": TODAY[:7]}))
    assert c["days"] == [{"student_id": r.kid, "day": TODAY, "seconds": 1500}]
    assert ok(r.kidc.get(f"/api/students/{r.kid}/calendar", params={"month": TODAY[:7]}))["takes"][0]["seconds"] == 1500
    assert [p["day"] for p in ok(r.mama.get(f"/api/students/{r.kid}", params={"today": TODAY}))["plans"]] == D[:3]

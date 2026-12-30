import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def make(tmp_path, monkeypatch):
    """make("alice", "student") で、登録済みのクライアントを返す。"""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    main._tries.clear()
    main.db.init()

    def _make(login=None, role="student"):
        c = TestClient(main.app)
        if login:
            r = c.post("/api/register", json={"login": login, "name": login, "password": "password1", "role": role,
                                                "email": f"{login}@example.com"})
            assert r.status_code == 200, r.text
            c.uid = c.get("/api/me").json()["id"]
        return c
    return _make

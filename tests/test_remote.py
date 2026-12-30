"""保存領域との同期。R2 の代わりに、手元の小さな HTTP サーバーを使う。"""
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from app import db, main, remote


@pytest.fixture
def store(monkeypatch):
    data = {}

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, body=b"", etag=""):
            self.send_response(status)
            for k, v in (("X-Store", "1"), ("X-Etag", etag), ("Content-Length", str(len(body)))):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/files":
                return self.reply(200, json.dumps({k[7:]: len(v) for k, v in data.items() if k != "/db"}).encode())
            v = data.get(self.path)
            self.reply(404) if v is None else self.reply(200, v, hashlib.md5(v).hexdigest())

        def do_PUT(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            now = hashlib.md5(data[self.path]).hexdigest() if self.path in data else "none"
            if self.path == "/db" and self.headers["X-If-Etag"] != now:
                return self.reply(412, etag=now)
            data[self.path] = body
            self.reply(200, etag=hashlib.md5(body).hexdigest())

        def do_DELETE(self):
            data.pop(self.path, None)
            self.reply(200)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("STORE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(remote.time, "sleep", lambda _: None)
    yield data
    server.shutdown()
    server.server_close()


def new_disk(monkeypatch, path):
    path.mkdir()
    monkeypatch.setenv("DATA_DIR", str(path))
    db.init()


def test_everything_survives_a_new_disk(store, tmp_path, monkeypatch, make):
    s = make("stu1")
    pid = s.post(f"/api/students/{s.uid}/pieces", data={"sample": "ode"}).json()["id"]
    before = s.get(f"/api/pieces/{pid}/score").content
    new_disk(monkeypatch, tmp_path / "b")
    c = TestClient(main.app, cookies=s.cookies)
    assert c.get("/api/me").json()["login"] == "stu1"
    used = db.connect().execute("SELECT file FROM pieces").fetchone()["file"]
    assert db.file_size(used) == len(before)
    assert c.get(f"/api/pieces/{pid}/score").content == before
    assert c.delete(f"/api/pieces/{pid}").status_code == 200
    assert set(store) == {"/db"}


def test_does_not_start_empty_when_the_store_is_broken(store, tmp_path, monkeypatch, make):
    make("stu1")
    store["/files/" + "a" * 32 + ".wav"] = b"x"
    del store["/db"]
    with pytest.raises(RuntimeError):
        new_disk(monkeypatch, tmp_path / "b")
    monkeypatch.setenv("STORE_URL", "http://127.0.0.1:1")
    with pytest.raises(OSError):
        new_disk(monkeypatch, tmp_path / "c")


def test_an_old_server_cannot_overwrite_newer_data(store, make):
    make("stu1")
    store["/db"] = b"written by another server"
    with pytest.raises(remote.Conflict):
        remote._send(db.data_dir() / "app.db")
    assert store["/db"] == b"written by another server"


def test_unsent_changes_go_out_at_shutdown(store, monkeypatch, make):
    s = make("stu1")
    old, url = store["/db"], main.os.environ["STORE_URL"]
    monkeypatch.setattr(remote.threading, "Timer", lambda *a: type("T", (), {"start": lambda self: None})())
    monkeypatch.setenv("STORE_URL", "http://127.0.0.1:1")
    assert s.post(f"/api/students/{s.uid}/invites", json={"kind": "teacher"}).status_code == 200
    monkeypatch.setenv("STORE_URL", url)
    assert store["/db"] == old
    remote.flush(db.data_dir() / "app.db")
    assert store["/db"] != old

"""ディスクが消えるサーバー（Cloudflare Containers）で使う、外の保存領域との同期。

STORE_URL があるときだけ働く。正本は保存領域の側で、手元のディスクは写しとして扱う。
相手は cloudflare/worker.js で、R2 に読み書きする。
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
_lock = threading.Lock()
_count = threading.Lock()
_wanted = _pushed = 0
_etag = ""                    # 保存領域にあるデータベースの版。空ならまだない
sizes: dict[str, int] = {}    # 保存領域にあるファイルと大きさ


class Conflict(RuntimeError):
    pass


def on() -> bool:
    return bool(os.environ.get("STORE_URL"))


def _call(method: str, path: str, data: bytes | None = None, headers: dict | None = None, tries: int = 5):
    """(状態, 本文, etag) を返す。404 と 412 は呼び出し側で判断し、ほかの失敗は間を置いてやり直す。"""
    headers = {"Content-Type": "application/octet-stream", **(headers or {})}
    if data is not None:
        headers["X-Size"] = str(len(data))
    for n in range(tries):
        try:
            req = urllib.request.Request(os.environ["STORE_URL"] + path, data, headers, method=method)
            with _open(req, timeout=60) as r:
                return r.status, r.read(), r.headers.get("X-Etag", "")
        except urllib.error.HTTPError as e:
            if e.code in (404, 412):
                # この印がない 404 は、保存領域ではない相手からの返事
                if e.headers.get("X-Store") == "1":
                    return e.code, b"", e.headers.get("X-Etag", "")
            error: Exception = e
        except OSError as e:
            error = e
        if n < tries - 1:
            time.sleep(.3 * 2 ** n)
    raise OSError(f"保存領域に接続できません: {method} {path}") from error


def restore(target: Path) -> None:
    """起動時に、保存領域のデータベースを手元に置く。読めないときは空のまま始めず、起動を止める。"""
    global _etag, _wanted, _pushed
    _wanted = _pushed = 0
    sizes.clear()
    sizes.update(json.loads(_call("GET", "/files")[1]))
    status, body, _etag = _call("GET", "/db")
    if status == 404 and sizes:
        raise RuntimeError("録音はあるのにデータベースがありません。バックアップから戻してください。")
    for end in ("", "-wal", "-shm"):
        Path(f"{target}{end}").unlink(missing_ok=True)
    if status != 404:
        target.write_bytes(gzip.decompress(body))


def push(source: Path) -> None:
    """データベース全体を保存領域に送る。続けて呼ばれたら、まとめて 1 回で済ませる。"""
    global _wanted, _pushed
    with _count:
        _wanted += 1
        mine = _wanted
    with _lock:
        if _pushed >= mine:
            return
        goal = _wanted
        try:
            _send(source)
        except Conflict:
            # 別のサーバーが先に書いた。古い写しで上書きしないよう、止まって読み直す
            print("データベースが別のサーバーで更新されたため、停止します。", file=sys.stderr, flush=True)
            os._exit(1)
        except OSError as e:
            print(e, file=sys.stderr, flush=True)
            t = threading.Timer(15, push, (source,))
            t.daemon = True
            t.start()
            return
        _pushed = goal


def flush(source: Path) -> None:
    """終了時に、送り残しがあれば送る。"""
    if _wanted > _pushed:
        push(source)


def _send(source: Path) -> None:
    global _etag
    with tempfile.TemporaryDirectory() as d:
        copy = Path(d, "app.db")
        con = sqlite3.connect(source, timeout=15)
        try:
            con.execute("VACUUM INTO ?", (str(copy),))
        finally:
            con.close()
        data = gzip.compress(copy.read_bytes(), 3)
    status, _, etag = _call("PUT", "/db", data, {"X-If-Etag": _etag or "none"})
    if status == 412 and etag != hashlib.md5(data).hexdigest():  # 同じなら、前の送信が届いていただけ
        raise Conflict
    _etag = etag


def put_file(name: str, data: bytes) -> None:
    if _call("PUT", f"/files/{name}", data)[0] != 200:
        raise OSError("ファイルを保存できませんでした。")
    sizes[name] = len(data)


def get_file(name: str, target: Path) -> None:
    status, body, _ = _call("GET", f"/files/{name}")
    if status == 200:
        part = target.with_name(f"{target.name}.{threading.get_ident()}.part")
        part.write_bytes(body)
        part.replace(target)


def drop_file(name: str) -> None:
    try:
        _call("DELETE", f"/files/{name}")
        sizes.pop(name, None)
    except OSError as e:
        print(e, file=sys.stderr, flush=True)

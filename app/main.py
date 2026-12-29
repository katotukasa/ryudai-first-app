"""ピアノ練習アプリの Web サーバー。"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints

from . import analysis, db, growth, score as sc

HERE = Path(__file__).resolve().parent
COOKIE, SESSION_DAYS, INVITE_DAYS = "session", 60, 7
MAX_BODY = 90 * 1024 * 1024
CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
SAMPLES = ("twinkle", "ode", "minuet")


@asynccontextmanager
async def lifespan(_):
    db.init()
    yield


app = FastAPI(title="ピアノ練習ノート", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        length = request.headers.get("content-length")
        if length is None and "transfer-encoding" in request.headers:
            return JSONResponse({"detail": "送信形式が正しくありません。"}, 411)
        if length and (not length.isdigit() or int(length) > MAX_BODY):
            return JSONResponse({"detail": "ファイルが大きすぎます。"}, 413)
    res = await call_next(request)
    res.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
        "media-src 'self' blob:; font-src 'self' data:; object-src 'none'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'self'")
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["Referrer-Policy"] = "same-origin"
    if request.url.path.startswith("/api/"):
        res.headers["Cache-Control"] = "private, no-store"
    else:
        res.headers["Cache-Control"] = "no-cache"
    return res


@app.exception_handler(RequestValidationError)
async def invalid(_, __):
    return JSONResponse({"detail": "入力内容を確認してください。"}, 422)


# ---------- 認証 ----------

def get_db():
    con = db.connect()
    try:
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


# 応答を返す前に確定させる（直後の読み込みに反映するため）
DB = Annotated[sqlite3.Connection, Depends(get_db, scope="function")]


def hash_pw(pw: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + "$" + hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1).hex()


def check_pw(pw: str, stored: str) -> bool:
    return hmac.compare_digest(hash_pw(pw, bytes.fromhex(stored.split("$")[0])), stored)


DUMMY_PW = hash_pw("dummy")
_tries: dict[str, list[float]] = {}
_tries_lock = threading.Lock()


def throttle(key: str, limit: int = 10, window: int = 600) -> None:
    now = time.time()
    with _tries_lock:
        if len(_tries) > 10000:
            _tries.clear()
        hits = _tries[key] = [t for t in _tries.get(key, []) if t > now - window]
        if len(hits) >= limit:
            raise HTTPException(429, "試行回数が多すぎます。10 分ほど待ってからお試しください。")
        hits.append(now)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(request: Request, con: DB) -> sqlite3.Row:
    row = con.execute(
        "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>?",
        (token_hash(request.cookies.get(COOKIE, "")), time.time())).fetchone()
    if not row:
        raise HTTPException(401, "ログインしてください。")
    return row


User = Annotated[sqlite3.Row, Depends(current_user)]
Login = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.\-]{3,30}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Password = Annotated[str, StringConstraints(min_length=8, max_length=200)]


class NewChild(BaseModel):
    login: Login
    name: Name
    password: Password


class NewUser(NewChild):
    role: Literal["student", "teacher", "parent"]


class Credentials(BaseModel):
    login: Annotated[str, StringConstraints(max_length=100)]
    password: Annotated[str, StringConstraints(max_length=200)]


def add_user(con, u: NewChild, role: str, managed_by=None) -> int:
    try:
        return con.execute("INSERT INTO users(login,name,role,pw,managed_by) VALUES(?,?,?,?,?)",
                           (u.login, u.name, role, hash_pw(u.password), managed_by)).lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409, "このログイン ID はすでに使われています。") from None


def start_session(con, request: Request, response: Response, user_id: int) -> None:
    token = secrets.token_urlsafe(32)
    con.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
    con.execute("INSERT INTO sessions VALUES(?,?,?)",
                (token_hash(token), user_id, time.time() + SESSION_DAYS * 86400))
    secure = request.url.scheme == "https" or os.environ.get("SECURE_COOKIES") == "1"
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True,
                        samesite="lax", secure=secure)


@app.post("/api/register")
def register(body: NewUser, request: Request, response: Response, con: DB):
    throttle(f"reg:{request.client.host if request.client else ''}", 30, 3600)
    start_session(con, request, response, add_user(con, body, body.role))
    return {"ok": True}


@app.post("/api/login")
def login(body: Credentials, request: Request, response: Response, con: DB):
    throttle(f"login:{body.login.lower()}")
    row = con.execute("SELECT * FROM users WHERE login=?", (body.login,)).fetchone()
    if not check_pw(body.password, row["pw"] if row else DUMMY_PW) or not row:
        raise HTTPException(401, "ログイン ID かパスワードが違います。")
    with _tries_lock:
        _tries.pop(f"login:{body.login.lower()}", None)
    start_session(con, request, response, row["id"])
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response, con: DB):
    con.execute("DELETE FROM sessions WHERE token=?", (token_hash(request.cookies.get(COOKIE, "")),))
    response.delete_cookie(COOKIE)
    return {"ok": True}


# ---------- 権限 ----------

def access(con, user, student_id: int) -> str:
    """student_id の記録に対する立場。見る権利がなければ 404。"""
    if user["id"] == student_id and user["role"] == "student":
        return "self"
    row = con.execute("SELECT kind FROM links WHERE student_id=? AND viewer_id=?",
                      (student_id, user["id"])).fetchone()
    if not row:
        raise HTTPException(404, "見つかりません。")
    return row["kind"]


def is_manager(con, user, student_id: int) -> bool:
    """共有相手を決められる人。保護者が作った子どものアカウントでは保護者、それ以外は本人。"""
    owner = con.execute("SELECT managed_by FROM users WHERE id=?", (student_id,)).fetchone()
    return owner is not None and user["id"] == (owner["managed_by"] or student_id)


def need(ok: bool) -> None:
    if not ok:
        raise HTTPException(403, "この操作をする権限がありません。")


def piece_of(con, user, piece_id: int):
    p = con.execute("SELECT * FROM pieces WHERE id=?", (piece_id,)).fetchone()
    if not p:
        raise HTTPException(404, "見つかりません。")
    return p, access(con, user, p["student_id"])


def practice_of(con, user, practice_id: int):
    p = con.execute("SELECT * FROM practices WHERE id=?", (practice_id,)).fetchone()
    if not p:
        raise HTTPException(404, "見つかりません。")
    return p, access(con, user, p["student_id"])


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def local_day(day: str, back: int = 0) -> str:
    """端末の現地日付。サーバーの UTC 日付との差は前後 1 日まで（back で過去を許す）。"""
    try:
        d = date.fromisoformat(day)
    except ValueError:
        raise HTTPException(422, "日付が正しくありません。") from None
    today = datetime.now(timezone.utc).date()
    if not today - timedelta(days=1 + back) <= d <= today + timedelta(days=1):
        raise HTTPException(422, "日付が正しくありません。")
    return d.isoformat()


def as_take(row) -> dict:
    d = dict(row)
    d["result"] = json.loads(d["result"]) if d["result"] else None
    return d


def unread_sql() -> str:
    return ("EXISTS(SELECT 1 FROM comments c WHERE c.practice_id=p.id AND c.user_id<>:me AND c.id>"
            "COALESCE((SELECT comment_id FROM seen WHERE user_id=:me AND practice_id=p.id),0))")


# ---------- 自分・共有 ----------

@app.get("/api/me")
def me(user: User, con: DB):
    students = []
    for s in con.execute("SELECT u.id,u.name,l.kind,u.managed_by FROM links l JOIN users u ON u.id=l.student_id "
                         "WHERE l.viewer_id=? ORDER BY u.name", (user["id"],)):
        q = con.execute(
            f"SELECT MAX(day) last, SUM(day>=:w) n, SUM({unread_sql()}) unread, "
            "SUM(p.audio IS NOT NULL AND NOT EXISTS(SELECT 1 FROM comments c WHERE c.practice_id=p.id"
            " AND c.user_id=:me)) waiting FROM practices p WHERE student_id=:s",
            {"me": user["id"], "s": s["id"],
             "w": (datetime.now(timezone.utc).date() - timedelta(days=6)).isoformat()}).fetchone()
        students.append({"id": s["id"], "name": s["name"], "kind": s["kind"], "last_day": q["last"],
                         "week_count": q["n"] or 0, "unread": q["unread"] or 0,
                         "waiting": q["waiting"] or 0})
    return {"id": user["id"], "name": user["name"], "role": user["role"], "login": user["login"],
            "students": students}


@app.post("/api/children")
def add_child(body: NewChild, user: User, con: DB):
    need(user["role"] == "parent")
    throttle(f"child:{user['id']}", 20, 3600)
    cid = add_user(con, body, "student", user["id"])
    con.execute("INSERT INTO links(student_id,viewer_id,kind) VALUES(?,?,'parent')", (cid, user["id"]))
    return {"id": cid}


class InviteBody(BaseModel):
    kind: Literal["teacher", "parent"]


@app.post("/api/students/{student_id}/invites")
def invite(student_id: int, body: InviteBody, user: User, con: DB):
    access(con, user, student_id)
    need(is_manager(con, user, student_id))
    code = "".join(secrets.choice(CODE_CHARS) for _ in range(8))
    con.execute("DELETE FROM invites WHERE expires<? OR (student_id=? AND kind=?)",
                (time.time(), student_id, body.kind))
    con.execute("INSERT INTO invites VALUES(?,?,?,?)",
                (code, student_id, body.kind, time.time() + INVITE_DAYS * 86400))
    return {"code": code, "days": INVITE_DAYS}


class CodeBody(BaseModel):
    code: Annotated[str, StringConstraints(max_length=40)]


@app.post("/api/redeem")
def redeem(body: CodeBody, user: User, con: DB):
    throttle(f"redeem:{user['id']}")
    code = "".join(c for c in body.code.upper() if c.isalnum())
    row = con.execute("SELECT * FROM invites WHERE code=? AND expires>?", (code, time.time())).fetchone()
    if not row:
        raise HTTPException(404, "招待コードが違うか、期限が切れています。")
    if row["kind"] != user["role"]:
        who = "先生" if row["kind"] == "teacher" else "保護者"
        raise HTTPException(400, f"これは{who}用の招待コードです。{who}として登録したアカウントで使ってください。")
    con.execute("INSERT OR IGNORE INTO links(student_id,viewer_id,kind) VALUES(?,?,?)",
                (row["student_id"], user["id"], row["kind"]))
    con.execute("DELETE FROM invites WHERE code=?", (code,))
    return {"student_id": row["student_id"]}


@app.delete("/api/links/{link_id}")
def unlink(link_id: int, user: User, con: DB):
    row = con.execute("SELECT l.*,u.managed_by FROM links l JOIN users u ON u.id=l.student_id "
                      "WHERE l.id=?", (link_id,)).fetchone()
    if not row:
        raise HTTPException(404, "見つかりません。")
    need(user["id"] == row["viewer_id"] or is_manager(con, user, row["student_id"]))
    if row["viewer_id"] == row["managed_by"]:
        raise HTTPException(400, "お子さまのアカウントを管理している保護者は外せません。")
    con.execute("DELETE FROM links WHERE id=?", (link_id,))
    return {"ok": True}


# ---------- 生徒のページ ----------

def takes_of(con, piece_id: int) -> list[dict]:
    return [as_take(r) for r in con.execute(
        "SELECT * FROM practices WHERE piece_id=? ORDER BY id", (piece_id,))]


@app.get("/api/students/{student_id}")
def student(student_id: int, today: str, user: User, con: DB):
    rel = access(con, user, student_id)
    today = local_day(today)
    s = con.execute("SELECT * FROM users WHERE id=?", (student_id,)).fetchone()
    pieces = []
    for p in con.execute("SELECT * FROM pieces WHERE student_id=? ORDER BY id DESC", (student_id,)):
        meta, takes = json.loads(p["meta"]), takes_of(con, p["id"])
        pieces.append({
            "id": p["id"], "title": p["title"], "composer": p["composer"], "kind": p["kind"],
            "count": len(takes), "last_day": max((t["day"] for t in takes), default=None),
            "progress": growth.progress(meta["measures"], meta["staves"], takes) if p["kind"] == "xml" else None})
    pieces.sort(key=lambda p: p["last_day"] or "9999", reverse=True)
    days = {r["day"]: r["s"] for r in con.execute(
        "SELECT day,SUM(seconds) s FROM practices WHERE student_id=? GROUP BY day", (student_id,))}
    recent = [{**{k: r[k] for k in ("id", "day", "title", "seconds", "hand", "memo", "comments")},
               "unread": bool(r["unread"]), "audio": bool(r["audio"]),
               "total": (json.loads(r["result"]).get("scores") or {}).get("total") if r["result"] else None}
              for r in con.execute(
                  f"SELECT p.*, pc.title, {unread_sql()} unread, "
                  "(SELECT COUNT(*) FROM comments c WHERE c.practice_id=p.id) comments "
                  "FROM practices p LEFT JOIN pieces pc ON pc.id=p.piece_id WHERE p.student_id=:s "
                  "ORDER BY unread DESC, p.day DESC, p.id DESC LIMIT 8",
                  {"me": user["id"], "s": student_id})]
    links = [dict(r) for r in con.execute(
        "SELECT l.id,l.kind,u.name,l.viewer_id=s.managed_by fixed FROM links l JOIN users u ON u.id=l.viewer_id "
        "JOIN users s ON s.id=l.student_id WHERE l.student_id=? ORDER BY l.kind,u.name", (student_id,))]
    return {"id": s["id"], "name": s["name"], "relation": rel, "manager": is_manager(con, user, student_id),
            "managed": s["managed_by"] is not None, "pieces": pieces, "recent": recent, "links": links,
            "habit": growth.habit(days, date.fromisoformat(today))}


class LogBody(BaseModel):
    day: str
    minutes: int
    piece_id: int | None = None
    memo: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""


@app.post("/api/students/{student_id}/log")
def log_practice(student_id: int, body: LogBody, user: User, con: DB):
    need(access(con, user, student_id) != "teacher")
    if not 1 <= body.minutes <= 600:
        raise HTTPException(422, "練習時間は 1〜600 分で入力してください。")
    if body.piece_id and piece_of(con, user, body.piece_id)[0]["student_id"] != student_id:
        raise HTTPException(404, "見つかりません。")
    con.execute("INSERT INTO practices(student_id,piece_id,day,created,seconds,memo) VALUES(?,?,?,?,?,?)",
                (student_id, body.piece_id, local_day(body.day, 60), now_iso(), body.minutes * 60, body.memo))
    return {"ok": True}


# ---------- 曲 ----------

def sniff(data: bytes) -> tuple[str, str] | None:
    for magic, mime, ext in ((b"%PDF-", "application/pdf", ".pdf"), (b"\x89PNG\r\n", "image/png", ".png"),
                             (b"\xff\xd8\xff", "image/jpeg", ".jpg")):
        if data.startswith(magic):
            return mime, ext
    return None


@app.post("/api/students/{student_id}/pieces")
def add_piece(student_id: int, user: User, con: DB, title: Annotated[str, Form(max_length=100)] = "",
              sample: Annotated[str, Form()] = "", file: Annotated[UploadFile | None, File()] = None):
    access(con, user, student_id)
    if sample:
        if sample not in SAMPLES:
            raise HTTPException(422, "サンプルが見つかりません。")
        data = (HERE / "samples" / f"{sample}.musicxml").read_bytes()
    elif file:
        data = file.file.read(sc.MAX_XML_BYTES + 1)
        if len(data) > sc.MAX_XML_BYTES:
            raise HTTPException(413, "楽譜ファイルは 20MB までです。")
    else:
        raise HTTPException(422, "楽譜ファイルを選んでください。")
    title = title.strip()
    if kind := sniff(data):
        mime, ext = kind
        meta, composer = {"measures": 0, "staves": 0}, ""
        title = title or Path(file.filename or "").stem or "無題の曲"
        name = db.save_file(data, ext)
        kind = "file"
    else:
        try:
            xml = sc.read_xml(data)
            s = sc.parse(xml)
        except sc.ScoreError as e:
            raise HTTPException(422, str(e)) from None
        meta = {"measures": len(s.measures), "staves": len(s.staves), "tempo": round(s.tempo),
                "repeats": s.has_repeats, "numbers": [m.number for m in s.measures]}
        composer = s.composer[:100]
        title = title or s.title or (Path(file.filename or "").stem if file else "")
        name, mime, kind = db.save_file(xml, ".musicxml"), "application/xml", "xml"
    pid = con.execute("INSERT INTO pieces(student_id,title,composer,kind,file,mime,meta,created) "
                      "VALUES(?,?,?,?,?,?,?,?)",
                      (student_id, title[:100] or "無題の曲", composer, kind, name, mime,
                       json.dumps(meta), now_iso())).lastrowid
    return {"id": pid}


@app.get("/api/pieces/{piece_id}")
def piece(piece_id: int, user: User, con: DB):
    p, rel = piece_of(con, user, piece_id)
    meta, takes = json.loads(p["meta"]), takes_of(con, piece_id)
    rows = [{"id": t["id"], "day": t["day"], "seconds": t["seconds"], "hand": t["hand"],
             "first": t["first"], "last": t["last"], "memo": t["memo"], "audio": bool(t["audio"]),
             "scores": (t["result"] or {}).get("scores"), "bpm": (t["result"] or {}).get("bpm")}
            for t in takes]
    return {"id": p["id"], "student_id": p["student_id"], "title": p["title"], "composer": p["composer"],
            "kind": p["kind"], "mime": p["mime"], "meta": meta, "relation": rel, "takes": rows,
            "progress": growth.progress(meta["measures"], meta["staves"], takes) if p["kind"] == "xml" else None,
            "trend": growth.trend(takes)}


@app.get("/api/pieces/{piece_id}/score")
def piece_score(piece_id: int, user: User, con: DB):
    p, _ = piece_of(con, user, piece_id)
    return FileResponse(db.file_path(p["file"]), media_type=p["mime"], content_disposition_type="inline")


@app.delete("/api/pieces/{piece_id}")
def delete_piece(piece_id: int, user: User, con: DB):
    p, rel = piece_of(con, user, piece_id)
    need(rel == "self" or is_manager(con, user, p["student_id"]))
    files = [p["file"], *(r["audio"] for r in con.execute(
        "SELECT audio FROM practices WHERE piece_id=?", (piece_id,)))]
    con.execute("DELETE FROM pieces WHERE id=?", (piece_id,))
    con.commit()
    db.drop_files(files)
    return {"ok": True}


# ---------- 練習 ----------

_grading = threading.Semaphore(2)  # 採点は重いので同時に 2 件まで


@app.post("/api/pieces/{piece_id}/practices")
def add_practice(piece_id: int, user: User, con: DB, day: Annotated[str, Form()],
                 audio: Annotated[UploadFile, File()], first: Annotated[int, Form()] = 0,
                 last: Annotated[int | None, Form()] = None,
                 hand: Annotated[Literal["both", "right", "left"], Form()] = "both",
                 repeats: Annotated[bool, Form()] = False,
                 memo: Annotated[str, Form(max_length=1000)] = ""):
    p, rel = piece_of(con, user, piece_id)
    need(rel != "teacher")
    day = local_day(day)
    meta = json.loads(p["meta"])
    end = meta["measures"] - 1
    last = end if last is None else last
    if p["kind"] == "xml" and not 0 <= first <= last <= end:
        raise HTTPException(422, "小節の範囲を確認してください。")
    data = audio.file.read()
    try:
        if p["kind"] == "xml":
            with _grading:
                result = analysis.analyze(data, sc.parse(db.file_path(p["file"]).read_bytes()),
                                          first, last, hand, repeats)
            seconds = result["duration"]
        else:
            result, seconds = None, len(analysis.load_wav(data)) / analysis.SR
    except analysis.AudioError as e:
        raise HTTPException(422, str(e)) from None
    name = db.save_file(data, ".wav")
    pid = con.execute(
        "INSERT INTO practices(student_id,piece_id,day,created,seconds,hand,first,last,repeats,audio,memo,result)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (p["student_id"], piece_id, day, now_iso(), seconds, hand, first, last, repeats, name, memo.strip(),
         json.dumps(result, ensure_ascii=False) if result else None)).lastrowid
    return {"id": pid}


@app.get("/api/practices/{practice_id}")
def practice(practice_id: int, user: User, con: DB):
    row, rel = practice_of(con, user, practice_id)
    take = as_take(row)
    p = con.execute("SELECT * FROM pieces WHERE id=?", (row["piece_id"],)).fetchone()
    meta = json.loads(p["meta"]) if p else {}
    comp, tips = None, None
    if take["result"]:
        comp = growth.compare(take, [t for t in takes_of(con, p["id"]) if t["id"] < practice_id])
        tips = growth.advice(take, comp, meta["numbers"], meta["staves"])
    comments = [dict(r) for r in con.execute(
        "SELECT c.id,c.measure,c.body,c.created,c.user_id=:me mine,u.name,u.role FROM comments c "
        "JOIN users u ON u.id=c.user_id WHERE practice_id=:p ORDER BY c.id",
        {"me": user["id"], "p": practice_id})]
    if comments:
        con.execute("INSERT INTO seen VALUES(?,?,?) ON CONFLICT DO UPDATE SET comment_id=excluded.comment_id",
                    (user["id"], practice_id, comments[-1]["id"]))
    return {**{k: take[k] for k in ("id", "student_id", "day", "seconds", "hand", "first", "last",
                                    "memo", "result")},
            "audio": bool(take["audio"]), "relation": rel, "compare": comp, "advice": tips,
            "comments": comments,
            "piece": {"id": p["id"], "title": p["title"], "kind": p["kind"], "mime": p["mime"],
                      "meta": meta} if p else None,
            "can_delete": rel == "self" or is_manager(con, user, row["student_id"])}


@app.get("/api/practices/{practice_id}/audio")
def practice_audio(practice_id: int, user: User, con: DB):
    row, _ = practice_of(con, user, practice_id)
    if not row["audio"]:
        raise HTTPException(404, "録音がありません。")
    return FileResponse(db.file_path(row["audio"]), media_type="audio/wav")


@app.delete("/api/practices/{practice_id}")
def delete_practice(practice_id: int, user: User, con: DB):
    row, rel = practice_of(con, user, practice_id)
    need(rel == "self" or is_manager(con, user, row["student_id"]))
    con.execute("DELETE FROM practices WHERE id=?", (practice_id,))
    con.commit()
    db.drop_files([row["audio"]])
    return {"ok": True}


class CommentBody(BaseModel):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    measure: int | None = None


@app.post("/api/practices/{practice_id}/comments")
def comment(practice_id: int, body: CommentBody, user: User, con: DB):
    row, _ = practice_of(con, user, practice_id)
    if body.measure is not None:
        p = con.execute("SELECT meta FROM pieces WHERE id=?", (row["piece_id"],)).fetchone()
        if not p or not 0 <= body.measure < json.loads(p["meta"])["measures"]:
            raise HTTPException(422, "小節を確認してください。")
    con.execute("INSERT INTO comments(practice_id,user_id,measure,body,created) VALUES(?,?,?,?,?)",
                (practice_id, user["id"], body.measure, body.body, now_iso()))
    return {"ok": True}


@app.delete("/api/comments/{comment_id}")
def delete_comment(comment_id: int, user: User, con: DB):
    if not con.execute("DELETE FROM comments WHERE id=? AND user_id=?", (comment_id, user["id"])).rowcount:
        raise HTTPException(404, "見つかりません。")
    return {"ok": True}


app.mount("/", StaticFiles(directory=HERE / "static", html=True), name="static")

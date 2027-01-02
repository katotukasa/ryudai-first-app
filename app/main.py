"""ピアノ練習アプリの Web サーバー。"""
from __future__ import annotations

import asyncio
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
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints

from . import analysis, db, growth, notify, omr, remote, score as sc, strict

HERE = Path(__file__).resolve().parent
COOKIE, SESSION_DAYS, INVITE_DAYS = "session", 60, 7
MAX_BODY = 90 * 1024 * 1024
QUOTA = int(os.environ.get("QUOTA_MB", "3000")) * 1024 * 1024  # 生徒 1 人が使える容量
CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
SAMPLES = ("twinkle", "ode", "minuet")


@asynccontextmanager
async def lifespan(_):
    db.init()
    omr.resume()
    notify.start()
    yield
    if remote.on():
        remote.flush(db.data_dir() / "app.db")


app = FastAPI(title="ピアノート", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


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


Email = Annotated[str, StringConstraints(strip_whitespace=True, max_length=254,
                                         pattern=r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+$")]


class NewUser(NewChild):
    email: Email | None = None      # メールを送れるときは必須
    email_parent: bool = False      # 生徒が、保護者のアドレスを入れた
    signup_code: Annotated[str, StringConstraints(max_length=100)] = ""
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


def make_code(n: int) -> str:
    return "".join(secrets.choice(CODE_CHARS) for _ in range(n))


def clean_code(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum())


def new_recovery(con, user_id: int) -> str:
    code = make_code(16)
    con.execute("UPDATE users SET recovery=? WHERE id=?", (token_hash(code), user_id))
    return "-".join(code[i:i + 4] for i in range(0, 16, 4))


@app.get("/api/health")
def health(con: DB):
    con.execute("SELECT 1 FROM users LIMIT 1").fetchone()
    return {"ok": True}


@app.get("/api/config")
def config():
    return {"signup_code": bool(os.environ.get("SIGNUP_CODE")), "mail": notify.on()}


def signup_ok(code: str) -> bool:
    wanted = os.environ.get("SIGNUP_CODE")
    return not wanted or hmac.compare_digest(clean_code(code).encode(), clean_code(wanted).encode())


def approve(con, student_ids) -> None:
    """先生か保護者とつながった生徒は、使い始められる。"""
    con.executemany("UPDATE users SET pending=0 WHERE id=? AND pending", [(s,) for s in student_ids])


def check_approved(con, student_id: int) -> None:
    if con.execute("SELECT pending FROM users WHERE id=?", (student_id,)).fetchone()["pending"]:
        raise HTTPException(403, "先生のコードか登録コードを入力すると、使い始められます。最初の画面で入力してください。")


@app.post("/api/register")
def register(body: NewUser, request: Request, response: Response, con: DB):
    throttle(f"reg:{request.client.host if request.client else ''}", 30, 3600)
    # 生徒はコードなしでも登録できる。先生のコードを入れるまでは、何も保存できない
    pending = bool(os.environ.get("SIGNUP_CODE")) and body.role == "student" and not body.signup_code.strip()
    if not pending and not signup_ok(body.signup_code):
        raise HTTPException(403, "登録コードが違います。試験公開中のため、登録には運営者から受け取ったコードが必要です。")
    if notify.on() and not body.email:
        raise HTTPException(422, "お知らせを受け取るメールアドレスを入力してください。")
    uid = add_user(con, body, body.role)
    # アドレスは控えるだけ。確認コードは、使い始められるようになってから /api/me/email で送る
    con.execute("UPDATE users SET pending=?,email_new=?,email_new_parent=? WHERE id=?",
                (pending, body.email, body.email_parent and body.role == "student", uid))
    start_session(con, request, response, uid)
    return {"recovery": new_recovery(con, uid)}


class ResetBody(BaseModel):
    login: Annotated[str, StringConstraints(max_length=100)]
    code: Annotated[str, StringConstraints(max_length=60)]
    password: Password


def set_password(con, user_id: int, password: str) -> None:
    con.execute("UPDATE users SET pw=? WHERE id=?", (hash_pw(password), user_id))
    con.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))


@app.post("/api/reset")
def reset(body: ResetBody, request: Request, response: Response, con: DB):
    """登録時に渡した再設定コードで、パスワードを決め直す。コードは新しいものに替わる。"""
    throttle(f"reset:{body.login.lower()}")
    row = con.execute("SELECT id FROM users WHERE login=? AND recovery=?",
                      (body.login, token_hash(clean_code(body.code)))).fetchone()
    if not row:
        raise HTTPException(401, "ログイン ID か再設定コードが違います。")
    set_password(con, row["id"], body.password)
    start_session(con, request, response, row["id"])
    return {"recovery": new_recovery(con, row["id"])}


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


class ChildPassword(BaseModel):
    password: Password


class PasswordBody(BaseModel):
    password: Annotated[str, StringConstraints(max_length=200)]


def erase_user(con, user_id: int) -> None:
    files = student_files(con, user_id)
    con.execute("DELETE FROM users WHERE id=?", (user_id,))
    con.commit()
    db.drop_files(files)


def confirm_password(user, password: str) -> None:
    throttle(f"confirm:{user['id']}")
    if not check_pw(password, user["pw"]):
        raise HTTPException(403, "パスワードが違います。")


@app.post("/api/me/recovery")
def renew_recovery(body: PasswordBody, user: User, con: DB):
    confirm_password(user, body.password)
    return {"recovery": new_recovery(con, user["id"])}


@app.post("/api/me/delete")
def delete_me(body: PasswordBody, user: User, response: Response, con: DB):
    confirm_password(user, body.password)
    if user["managed_by"]:
        raise HTTPException(403, "このアカウントは、作った保護者だけが削除できます。")
    if con.execute("SELECT 1 FROM users WHERE managed_by=?", (user["id"],)).fetchone():
        raise HTTPException(400, "先に、お子さまのアカウントを削除してください。")
    if con.execute("SELECT 1 FROM schools s JOIN staff t ON t.school_id=s.id WHERE s.owner_id=? AND t.user_id<>?",
                   (user["id"], user["id"])).fetchone():
        raise HTTPException(400, "ほかの先生がいる教室の代表です。先に、代表を交代するか、教室を削除してください。")
    erase_user(con, user["id"])
    response.delete_cookie(COOKIE)
    return {"ok": True}


def child_of(con, user, student_id: int) -> None:
    if not con.execute("SELECT 1 FROM users WHERE id=? AND managed_by=?", (student_id, user["id"])).fetchone():
        raise HTTPException(404, "見つかりません。")


@app.post("/api/children/{student_id}/password")
def child_password(student_id: int, body: ChildPassword, user: User, con: DB):
    child_of(con, user, student_id)
    set_password(con, student_id, body.password)
    return {"ok": True}


@app.post("/api/children/{student_id}/delete")
def delete_child(student_id: int, body: PasswordBody, user: User, con: DB):
    child_of(con, user, student_id)
    confirm_password(user, body.password)
    erase_user(con, student_id)
    return {"ok": True}


# ---------- 権限 ----------

def access(con, user, student_id: int) -> str:
    """student_id の記録に対する立場。見る権利がなければ 404。"""
    if user["id"] == student_id and user["role"] == "student":
        return "self"
    row = con.execute("SELECT kind FROM viewers WHERE student_id=? AND viewer_id=?",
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


def can_see(p, rel: str) -> bool:
    """楽譜そのものを見られるか。先生には、生徒か保護者が「見せる」と決めた曲だけ。"""
    return rel != "teacher" or bool(p["shared"])


def score_of(con, user, piece_id: int):
    """楽譜の中身に触れるときの piece_of。"""
    p, rel = piece_of(con, user, piece_id)
    if not can_see(p, rel):
        raise HTTPException(403, "この曲の楽譜は、先生には見せない設定です。")
    return p, rel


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

def activity(con, user, student_id: int) -> dict:
    """一覧に出す、最近の練習のようす。"""
    q = con.execute(
        f"SELECT MAX(day) last, SUM(day>=:w) n, SUM({unread_sql()}) unread, "
        "SUM(p.audio IS NOT NULL AND NOT EXISTS(SELECT 1 FROM comments c WHERE c.practice_id=p.id"
        " AND c.user_id=:me)) waiting FROM practices p WHERE student_id=:s",
        {"me": user["id"], "s": student_id,
         "w": (datetime.now(timezone.utc).date() - timedelta(days=6)).isoformat()}).fetchone()
    return {"last_day": q["last"], "week_count": q["n"] or 0, "unread": q["unread"] or 0, "waiting": q["waiting"] or 0}


def classes_of(con, student_id: int) -> list[dict]:
    """生徒が入っているクラスと、担当の先生の名前。"""
    return [{**dict(r), "teachers": teachers_of(con, r["id"])} for r in con.execute(
        "SELECT c.id,c.name,c.note,s.name school FROM class_students m JOIN classes c ON c.id=m.class_id "
        "JOIN schools s ON s.id=c.school_id WHERE m.student_id=? ORDER BY s.name,c.name", (student_id,))]


def teachers_of(con, class_id: int) -> list[str]:
    return [r["name"] for r in con.execute(
        "SELECT u.name FROM class_teachers t JOIN users u ON u.id=t.user_id WHERE t.class_id=? ORDER BY u.name", (class_id,))]


@app.get("/api/me")
def me(user: User, con: DB):
    students = [{"id": s["id"], "name": s["name"], "kind": s["kind"], "manager": s["managed_by"] == user["id"],
                 **activity(con, user, s["id"]), "classes": classes_of(con, s["id"])}
                for s in con.execute("SELECT u.id,u.name,l.kind,u.managed_by FROM viewers l JOIN users u "
                                     "ON u.id=l.student_id WHERE l.viewer_id=? ORDER BY u.name", (user["id"],))]
    if user["role"] == "teacher":  # ほかの先生のクラスのことは、担当でない先生には見せない
        mine = {r["class_id"] for r in con.execute("SELECT class_id FROM class_teachers WHERE user_id=?", (user["id"],))}
        for s in students:
            s["classes"] = [c for c in s["classes"] if c["id"] in mine]
    schools = [dict(r) for r in con.execute(
        "SELECT s.id,s.name,s.owner_id=t.user_id owner,(SELECT COUNT(*) FROM classes WHERE school_id=s.id) classes "
        "FROM staff t JOIN schools s ON s.id=t.school_id WHERE t.user_id=? ORDER BY s.name", (user["id"],))]
    return {"id": user["id"], "name": user["name"], "role": user["role"], "login": user["login"],
            "managed": user["managed_by"] is not None, "pending": bool(user["pending"]), "mail": notify.on(), "email": user["email"],
            "email_new": user["email_new"] if (user["email_expires"] or 0) > time.time() else None,
            "email_draft": user["email_new"],  # 入力したまま、まだ確認の済んでいないアドレス
            "email_parent": bool(user["email_parent"]), "email_new_parent": bool(user["email_new_parent"]),
            # 保護者のアカウントに通知先があるか（アドレスそのものは見せない）
            "parent_mail": user["role"] == "student" and con.execute(
                "SELECT 1 FROM links l JOIN users u ON u.id=l.viewer_id WHERE l.student_id=? AND l.kind='parent' AND u.email IS NOT NULL",
                (user["id"],)).fetchone() is not None,
            "students": students, "schools": schools, "requests": asked(con, user)}


class EmailBody(BaseModel):
    email: Email
    parent: bool = False   # 自分のアドレスを持たない生徒が、保護者のアドレスを入れた


class EmailCode(BaseModel):
    code: Annotated[str, StringConstraints(max_length=20)]


@app.post("/api/me/email")
def set_email(body: EmailBody, user: User, con: DB):
    """通知先の候補に確認コードを送る。コードを入力するまでは、通知先にしない。"""
    if not notify.on():
        raise HTTPException(400, "メールの通知は、まだ使えません。")
    check_approved(con, user["id"])
    if user["managed_by"]:
        raise HTTPException(403, "このアカウントへのコメントは、保護者のメールアドレスに届きます。")
    throttle(f"mail:{user['id']}", 5, 3600)
    throttle(f"mailto:{body.email.lower()}", 3, 3600)
    throttle("mail-all", 600, 86400)
    parent = body.parent and user["role"] == "student"
    code = "".join(secrets.choice("0123456789") for _ in range(6))
    try:
        notify.send(body.email, "確認コード（ピアノート）",
                    ("お子さまが、ピアノの先生からのコメントのお知らせ先として、このアドレスを入力しました。\n"
                     "お知らせを受け取ってよければ、次の確認コードをお子さまに伝えてください。\n\n" if parent else "")
                    + f"確認コード: {code}\n\nピアノートの画面に、30 分以内に入力してください。\n"
                    "心当たりがないときは、このメールを捨ててください。入力しなければ、何も届きません。")
    except OSError:
        raise HTTPException(502, "確認のメールを送れませんでした。アドレスを確かめて、少し待ってからもう一度お試しください。") from None
    con.execute("UPDATE users SET email_new=?,email_new_parent=?,email_code=?,email_expires=? WHERE id=?",
                (body.email, parent, token_hash(f"{user['id']}:{code}"), time.time() + 1800, user["id"]))
    return {"ok": True}


@app.post("/api/me/email/verify")
def verify_email(body: EmailCode, user: User, con: DB):
    throttle(f"mailcode:{user['id']}", 8, 1800)
    code = token_hash(f"{user['id']}:{''.join(c for c in body.code if c.isdigit())}")
    if not user["email_code"] or user["email_expires"] < time.time() or not hmac.compare_digest(code, user["email_code"]):
        raise HTTPException(400, "確認コードが違うか、期限が切れています。")
    con.execute("UPDATE users SET email=email_new,email_parent=email_new_parent,email_new=NULL,email_code=NULL,email_expires=NULL WHERE id=?", (user["id"],))
    return {"ok": True}


@app.delete("/api/me/email")
def drop_email(user: User, con: DB):
    if user["email"] and user["email_new"]:  # 変更の途中なら、変更だけをやめる
        con.execute("UPDATE users SET email_new=NULL,email_code=NULL,email_expires=NULL WHERE id=?", (user["id"],))
        return {"ok": True}
    con.execute("UPDATE users SET email=NULL,email_parent=0,email_new=NULL,email_code=NULL,email_expires=NULL WHERE id=?", (user["id"],))
    con.execute("DELETE FROM outbox WHERE user_id=?", (user["id"],))
    con.execute("UPDATE arrivals SET due=NULL WHERE user_id=?", (user["id"],))
    return {"ok": True}


# 自分が見られる練習についた、ほかの人のまだ読んでいないコメント
NEWS = ("FROM comments c JOIN practices p ON p.id=c.practice_id WHERE c.user_id<>:me AND (p.student_id=:me OR p.student_id IN "
        "(SELECT student_id FROM viewers WHERE viewer_id=:me)) AND c.id>COALESCE((SELECT comment_id FROM seen "
        "WHERE user_id=:me AND practice_id=p.id),0)")


# 先生がまだ開いていない、担当の生徒の新しい録音
ARRIVED = ("FROM arrivals a JOIN practices p ON p.id=a.practice_id WHERE a.user_id=:me AND EXISTS"
           "(SELECT 1 FROM viewers v WHERE v.student_id=p.student_id AND v.viewer_id=:me)")


@app.get("/api/news")
def news(user: User, con: DB):
    items = []
    for r in con.execute("SELECT x.*,u.name,u.role,s.name student,pc.title,pc.meta FROM (SELECT c.id,c.practice_id,c.user_id,"
                         f"c.measure,c.last,c.t0,c.t1,c.stamp,c.body,c.created,p.student_id,p.piece_id {NEWS} ORDER BY c.id DESC LIMIT 50) x "
                         "JOIN users u ON u.id=x.user_id JOIN users s ON s.id=x.student_id "
                         "LEFT JOIN pieces pc ON pc.id=x.piece_id ORDER BY x.id DESC", {"me": user["id"]}):
        items.append({**{k: r[k] for k in ("id", "practice_id", "name", "role", "student", "title", "created", "stamp")}, "body": r["body"][:200],
                      "place": notify.place(r, r["meta"])})
        items[-1]["kind"] = "comment"
    for r in con.execute("SELECT x.*,s.name student,s.name,pc.title FROM (SELECT p.id practice_id,p.student_id,p.piece_id,p.created,p.seconds,"
                         f"p.memo,json_extract(p.result,'$.scores.total') total {ARRIVED} ORDER BY p.id DESC LIMIT 50) x "
                         "JOIN users s ON s.id=x.student_id LEFT JOIN pieces pc ON pc.id=x.piece_id", {"me": user["id"]}):
        items.append({**{k: r[k] for k in ("practice_id", "student", "title", "created", "seconds", "total")},
                      "memo": r["memo"][:200], "kind": "take"})
    items += [{**{k: r[k] for k in ("student", "school", "name", "created")}, "kind": "request"} for r in asked(con, user)]
    items.sort(key=lambda x: x["created"], reverse=True)
    return {"count": sum(con.execute(f"SELECT COUNT(*) n {q}", {"me": user["id"]}).fetchone()["n"] for q in (NEWS, ARRIVED, ASKED)),
            "items": items[:50]}


@app.post("/api/news/read")
def read_news(user: User, con: DB):
    con.execute(f"INSERT INTO seen SELECT :me,p.id,MAX(c.id) {NEWS} GROUP BY p.id "
                "ON CONFLICT DO UPDATE SET comment_id=excluded.comment_id", {"me": user["id"]})
    con.execute("DELETE FROM arrivals WHERE user_id=?", (user["id"],))
    return {"ok": True}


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
    code = make_code(8)
    con.execute("DELETE FROM invites WHERE expires<? OR (student_id=? AND kind=?)",
                (time.time(), student_id, body.kind))
    con.execute("INSERT INTO invites VALUES(?,?,?,?)",
                (code, student_id, body.kind, time.time() + INVITE_DAYS * 86400))
    return {"code": code, "days": INVITE_DAYS}


class CodeBody(BaseModel):
    code: Annotated[str, StringConstraints(max_length=40)]
    students: list[int] | None = None  # クラスのコードのとき、入る生徒


@app.post("/api/redeem")
def redeem(body: CodeBody, user: User, con: DB):
    throttle(f"redeem:{user['id']}", 20)
    code = clean_code(body.code)
    if user["pending"] and signup_ok(body.code):
        approve(con, [user["id"]])
        return {"approved": True}
    school = con.execute("SELECT school_id FROM staff_invites WHERE code=? AND expires>?", (code, time.time())).fetchone()
    if school:
        if user["role"] != "teacher":
            raise HTTPException(400, "これは先生用の招待コードです。先生として登録したアカウントで使ってください。")
        con.execute("INSERT OR IGNORE INTO staff VALUES(?,?)", (school["school_id"], user["id"]))
        con.execute("DELETE FROM staff_invites WHERE code=?", (code,))
        return {"school_id": school["school_id"]}
    c = con.execute("SELECT c.*,s.name school FROM classes c JOIN schools s ON s.id=c.school_id WHERE c.code=?",
                    (code,)).fetchone()
    if c:
        return join_class(con, user, c, body.students)
    row = con.execute("SELECT * FROM invites WHERE code=? AND expires>?", (code, time.time())).fetchone()
    if not row:
        raise HTTPException(404, "招待コードが違うか、期限が切れています。")
    if row["kind"] != user["role"]:
        who = "先生" if row["kind"] == "teacher" else "保護者"
        raise HTTPException(400, f"これは{who}用の招待コードです。{who}として登録したアカウントで使ってください。")
    con.execute("INSERT OR IGNORE INTO links(student_id,viewer_id,kind) VALUES(?,?,?)",
                (row["student_id"], user["id"], row["kind"]))
    con.execute("DELETE FROM invites WHERE code=?", (code,))
    approve(con, [row["student_id"]])
    return {"student_id": row["student_id"]}


def join_class(con, user, c, students: list[int] | None):
    """クラスに入る。students がなければ、確かめるための内容だけを返す（まだ何も共有しない）。"""
    if user["role"] == "teacher":
        raise HTTPException(400, "これは生徒用のクラスコードです。生徒か保護者のアカウントで使ってください。")
    if user["managed_by"]:
        raise HTTPException(403, "クラスに入る手続きは、アカウントを作った保護者が行います。保護者にこのコードを渡してください。")
    if user["role"] == "student":
        mine = [{"id": user["id"], "name": user["name"]}]
    else:
        mine = [dict(r) for r in con.execute("SELECT id,name FROM users WHERE managed_by=? ORDER BY name", (user["id"],))]
    if students is None:
        already = {r["student_id"] for r in con.execute("SELECT student_id FROM class_students WHERE class_id=?", (c["id"],))}
        return {"class": {"name": c["name"], "note": c["note"], "school": c["school"], "teachers": teachers_of(con, c["id"])},
                "students": [{**s, "joined": s["id"] in already} for s in mine]}
    if not students or not set(students) <= {s["id"] for s in mine}:
        raise HTTPException(422, "クラスに入る人を選んでください。")
    con.executemany("INSERT OR IGNORE INTO class_students VALUES(?,?)", [(c["id"], s) for s in set(students)])
    con.executemany("DELETE FROM class_requests WHERE class_id=? AND student_id=?", [(c["id"], s) for s in set(students)])
    approve(con, students)
    return {"joined": len(set(students))}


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


# ---------- 教室・クラス ----------
# 記録を見られるのは、担当になっている先生だけ。代表でも、担当でなければ名簿しか見えない。

def school_of(con, user, school_id: int, owner: bool = False):
    s = con.execute("SELECT s.* FROM schools s JOIN staff t ON t.school_id=s.id WHERE s.id=? AND t.user_id=?",
                    (school_id, user["id"])).fetchone()
    if not s:
        raise HTTPException(404, "見つかりません。")
    need(not owner or s["owner_id"] == user["id"])
    return s


def class_of(con, user, class_id: int):
    """クラスと、担当かどうか。代表か担当の先生だけが開ける。"""
    c = con.execute("SELECT * FROM classes WHERE id=?", (class_id,)).fetchone()
    if not c:
        raise HTTPException(404, "見つかりません。")
    s = school_of(con, user, c["school_id"])
    mine = con.execute("SELECT 1 FROM class_teachers WHERE class_id=? AND user_id=?", (class_id, user["id"])).fetchone() is not None
    need(mine or s["owner_id"] == user["id"])
    return c, s, mine


class SchoolBody(BaseModel):
    name: Name


class ClassBody(SchoolBody):
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""


class UserBody(BaseModel):
    user_id: int


@app.post("/api/schools")
def add_school(body: SchoolBody, user: User, con: DB):
    need(user["role"] == "teacher")
    if con.execute("SELECT COUNT(*) n FROM schools WHERE owner_id=?", (user["id"],)).fetchone()["n"] >= 10:
        raise HTTPException(400, "1 人で作れる教室は 10 までです。")
    sid = con.execute("INSERT INTO schools(name,owner_id) VALUES(?,?)", (body.name, user["id"])).lastrowid
    con.execute("INSERT INTO staff VALUES(?,?)", (sid, user["id"]))
    return {"id": sid}


@app.get("/api/schools/{school_id}")
def school(school_id: int, user: User, con: DB):
    s = school_of(con, user, school_id)
    owner = s["owner_id"] == user["id"]
    classes = []
    for c in con.execute(
            "SELECT id,name,note,(SELECT COUNT(*) FROM class_students WHERE class_id=c.id) students,"
            "EXISTS(SELECT 1 FROM class_teachers WHERE class_id=c.id AND user_id=?) mine FROM classes c "
            "WHERE school_id=? ORDER BY name", (user["id"], school_id)):
        classes.append({**dict(c), "mine": bool(c["mine"]), "open": owner or bool(c["mine"]), "teachers": teachers_of(con, c["id"])})
    staff = [{"id": r["id"], "name": r["name"], "owner": r["id"] == s["owner_id"]} for r in con.execute(
        "SELECT u.id,u.name FROM staff t JOIN users u ON u.id=t.user_id WHERE t.school_id=? ORDER BY u.id<>?,u.name",
        (school_id, s["owner_id"]))]
    return {"id": s["id"], "name": s["name"], "owner": owner, "classes": classes, "staff": staff}


@app.put("/api/schools/{school_id}")
def rename_school(school_id: int, body: SchoolBody, user: User, con: DB):
    school_of(con, user, school_id, owner=True)
    con.execute("UPDATE schools SET name=? WHERE id=?", (body.name, school_id))
    return {"ok": True}


@app.delete("/api/schools/{school_id}")
def delete_school(school_id: int, user: User, con: DB):
    school_of(con, user, school_id, owner=True)
    con.execute("DELETE FROM schools WHERE id=?", (school_id,))
    return {"ok": True}


@app.post("/api/schools/{school_id}/invites")
def invite_staff(school_id: int, user: User, con: DB):
    school_of(con, user, school_id, owner=True)
    code = make_code(8)
    con.execute("DELETE FROM staff_invites WHERE expires<? OR school_id=?", (time.time(), school_id))
    con.execute("INSERT INTO staff_invites VALUES(?,?,?)", (code, school_id, time.time() + INVITE_DAYS * 86400))
    return {"code": code, "days": INVITE_DAYS}


@app.post("/api/schools/{school_id}/owner")
def hand_over(school_id: int, body: UserBody, user: User, con: DB):
    school_of(con, user, school_id, owner=True)
    if not con.execute("SELECT 1 FROM staff WHERE school_id=? AND user_id=?", (school_id, body.user_id)).fetchone():
        raise HTTPException(404, "見つかりません。")
    con.execute("UPDATE schools SET owner_id=? WHERE id=?", (body.user_id, school_id))
    return {"ok": True}


@app.delete("/api/schools/{school_id}/staff/{user_id}")
def remove_staff(school_id: int, user_id: int, user: User, con: DB):
    s = school_of(con, user, school_id, owner=user_id != user["id"])
    if user_id == s["owner_id"]:
        raise HTTPException(400, "代表の先生は外せません。先に代表を交代してください。")
    con.execute("DELETE FROM staff WHERE school_id=? AND user_id=?", (school_id, user_id))
    con.execute("DELETE FROM class_teachers WHERE user_id=? AND class_id IN (SELECT id FROM classes WHERE school_id=?)",
                (user_id, school_id))
    return {"ok": True}


@app.post("/api/schools/{school_id}/classes")
def add_class(school_id: int, body: ClassBody, user: User, con: DB):
    school_of(con, user, school_id)
    if con.execute("SELECT COUNT(*) n FROM classes WHERE school_id=?", (school_id,)).fetchone()["n"] >= 100:
        raise HTTPException(400, "1 つの教室に作れるクラスは 100 までです。")
    cid = con.execute("INSERT INTO classes(school_id,name,note,code) VALUES(?,?,?,?)",
                      (school_id, body.name, body.note, make_code(8))).lastrowid
    con.execute("INSERT INTO class_teachers VALUES(?,?)", (cid, user["id"]))
    return {"id": cid}


@app.get("/api/classes/{class_id}")
def class_page(class_id: int, user: User, con: DB):
    c, s, mine = class_of(con, user, class_id)
    students = [{"id": r["id"], "name": r["name"],
                 "parents": [p["name"] for p in con.execute(
                     "SELECT u.name FROM links l JOIN users u ON u.id=l.viewer_id WHERE l.student_id=? AND l.kind='parent' "
                     "ORDER BY u.name", (r["id"],))],
                 **(activity(con, user, r["id"]) if mine else {})}
                for r in con.execute("SELECT u.id,u.name FROM class_students m JOIN users u ON u.id=m.student_id "
                                     "WHERE m.class_id=? ORDER BY u.name", (class_id,))]
    staff = [{"id": r["id"], "name": r["name"], "on": bool(r["on_"])} for r in con.execute(
        "SELECT u.id,u.name,EXISTS(SELECT 1 FROM class_teachers WHERE class_id=? AND user_id=u.id) on_ "
        "FROM staff t JOIN users u ON u.id=t.user_id WHERE t.school_id=? ORDER BY u.name", (class_id, s["id"]))]
    return {"id": c["id"], "name": c["name"], "note": c["note"], "code": c["code"], "mine": mine,
            "owner": s["owner_id"] == user["id"], "school": {"id": s["id"], "name": s["name"]},
            "students": students, "staff": staff,
            # 承認されるまでは、先生が入力した ID だけを見せる（名前は出さない）
            "requests": [dict(r) for r in con.execute(
                "SELECT u.id,u.login FROM class_requests q JOIN users u ON u.id=q.student_id WHERE q.class_id=? ORDER BY q.created", (class_id,))]}


@app.put("/api/classes/{class_id}")
def edit_class(class_id: int, body: ClassBody, user: User, con: DB):
    class_of(con, user, class_id)
    con.execute("UPDATE classes SET name=?,note=? WHERE id=?", (body.name, body.note, class_id))
    return {"ok": True}


@app.delete("/api/classes/{class_id}")
def delete_class(class_id: int, user: User, con: DB):
    class_of(con, user, class_id)
    con.execute("DELETE FROM classes WHERE id=?", (class_id,))
    return {"ok": True}


@app.post("/api/classes/{class_id}/code")
def renew_class_code(class_id: int, user: User, con: DB):
    class_of(con, user, class_id)
    code = make_code(8)
    con.execute("UPDATE classes SET code=? WHERE id=?", (code, class_id))
    return {"code": code}


@app.delete("/api/classes/{class_id}/code")
def stop_class_code(class_id: int, user: User, con: DB):
    class_of(con, user, class_id)
    con.execute("UPDATE classes SET code=NULL WHERE id=?", (class_id,))
    return {"ok": True}


class LoginBody(BaseModel):
    login: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


@app.post("/api/classes/{class_id}/requests")
def ask_student(class_id: int, body: LoginBody, user: User, con: DB):
    """ID を指定してクラスに誘う。生徒か保護者が承認するまで、何も共有しない。"""
    class_of(con, user, class_id)
    throttle(f"ask:{user['id']}", 60)
    s = con.execute("SELECT id FROM users WHERE login=? AND role='student'", (body.login,)).fetchone()
    if not s:
        raise HTTPException(404, "この ID の生徒が見つかりません。ログイン ID を確かめてください。")
    if con.execute("SELECT 1 FROM class_students WHERE class_id=? AND student_id=?", (class_id, s["id"])).fetchone():
        raise HTTPException(400, "この生徒は、もうクラスに入っています。")
    throttle(f"ask:{class_id}:{s['id']}", 3, 86400)
    con.execute("INSERT OR IGNORE INTO class_requests VALUES(?,?,?)", (class_id, s["id"], now_iso()))
    return {"ok": True}


@app.delete("/api/classes/{class_id}/requests/{student_id}")
def cancel_request(class_id: int, student_id: int, user: User, con: DB):
    class_of(con, user, class_id)
    con.execute("DELETE FROM class_requests WHERE class_id=? AND student_id=?", (class_id, student_id))
    return {"ok": True}


# 自分が答えられる申し込み。保護者が作った子どものアカウントの分は、保護者が答える
ASKED = "FROM class_requests q JOIN users u ON u.id=q.student_id WHERE COALESCE(u.managed_by,u.id)=:me"


def asked(con, user) -> list[dict]:
    return [{**dict(r), "teachers": teachers_of(con, r["class_id"])} for r in con.execute(
        "SELECT x.*,c.name,c.note,s.name school FROM (SELECT q.class_id,q.student_id,q.created,u.name student "
        f"{ASKED}) x JOIN classes c ON c.id=x.class_id JOIN schools s ON s.id=c.school_id ORDER BY x.created", {"me": user["id"]})]


class AnswerBody(BaseModel):
    accept: bool


@app.post("/api/requests/{class_id}/{student_id}")
def answer_request(class_id: int, student_id: int, body: AnswerBody, user: User, con: DB):
    need(is_manager(con, user, student_id))
    if not con.execute("DELETE FROM class_requests WHERE class_id=? AND student_id=?", (class_id, student_id)).rowcount:
        raise HTTPException(404, "この申し込みは、取り消されたか、もう終わっています。")
    if body.accept:
        con.execute("INSERT OR IGNORE INTO class_students VALUES(?,?)", (class_id, student_id))
        approve(con, [student_id])
    return {"ok": True}


class TeachersBody(BaseModel):
    users: list[int]


@app.put("/api/classes/{class_id}/teachers")
def set_class_teachers(class_id: int, body: TeachersBody, user: User, con: DB):
    _, s, _ = class_of(con, user, class_id)
    need(s["owner_id"] == user["id"])
    staff = {r["user_id"] for r in con.execute("SELECT user_id FROM staff WHERE school_id=?", (s["id"],))}
    if not set(body.users) <= staff:
        raise HTTPException(422, "教室の先生から選んでください。")
    con.execute("DELETE FROM class_teachers WHERE class_id=?", (class_id,))
    con.executemany("INSERT INTO class_teachers VALUES(?,?)", [(class_id, u) for u in set(body.users)])
    return {"ok": True}


@app.delete("/api/classes/{class_id}/students/{student_id}")
def leave_class(class_id: int, student_id: int, user: User, con: DB):
    """先生が外すか、本人（子どものアカウントでは保護者）がやめる。"""
    if not is_manager(con, user, student_id):
        class_of(con, user, class_id)
    if not con.execute("DELETE FROM class_students WHERE class_id=? AND student_id=?", (class_id, student_id)).rowcount:
        raise HTTPException(404, "見つかりません。")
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
            "id": p["id"], "title": p["title"], "composer": p["composer"], "kind": p["kind"], "status": p["status"],
            "count": len(takes), "last_day": max((t["day"] for t in takes), default=None),
            "progress": growth.progress(meta["measures"], meta["staves"], takes, meta.get("skip", ())) if p["kind"] == "xml" else None})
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
            "managed": s["managed_by"] is not None, "strict": s["strict"], "can_strict": can_strict(con, user, student_id, rel),
            "old_grades": old_grades(con, student_id), "pieces": pieces, "recent": recent, "links": links,
            "plans": plans_of(con, "p.student_id=? AND p.day>=? ORDER BY p.day,p.id LIMIT 3", (student_id, today)),
            "classes": [] if rel == "teacher" else classes_of(con, student_id),
            "habit": growth.habit(days, date.fromisoformat(today))}


class LogBody(BaseModel):
    day: str
    minutes: int
    piece_id: int | None = None
    memo: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""


@app.post("/api/students/{student_id}/log")
def log_practice(student_id: int, body: LogBody, user: User, con: DB):
    need(access(con, user, student_id) != "teacher")
    check_approved(con, student_id)
    if not 1 <= body.minutes <= 600:
        raise HTTPException(422, "練習時間は 1〜600 分で入力してください。")
    if body.piece_id and piece_of(con, user, body.piece_id)[0]["student_id"] != student_id:
        raise HTTPException(404, "見つかりません。")
    con.execute("INSERT INTO practices(student_id,piece_id,day,created,seconds,memo) VALUES(?,?,?,?,?,?)",
                (student_id, body.piece_id, local_day(body.day, 60), now_iso(), body.minutes * 60, body.memo))
    return {"ok": True}


# ---------- 練習日とカレンダー ----------

Month = Annotated[str, StringConstraints(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")]


def plans_of(con, where: str, values: tuple) -> list[dict]:
    return [dict(r) for r in con.execute(
        "SELECT p.id,p.student_id,p.day,p.minutes,p.note,p.series,u.name author FROM plans p "
        f"LEFT JOIN users u ON u.id=p.author_id WHERE {where}", values)]


def plan_day(day: str) -> date:
    try:
        d = date.fromisoformat(day)
    except ValueError:
        raise HTTPException(422, "日付が正しくありません。") from None
    if abs((d - datetime.now(timezone.utc).date()).days) > 400:
        raise HTTPException(422, "練習日は、前後 1 年までの日付で決めてください。")
    return d


@app.get("/api/students/{student_id}/calendar")
def student_calendar(student_id: int, month: Month, user: User, con: DB):
    rel = access(con, user, student_id)
    takes = [{"id": r["id"], "day": r["day"], "seconds": r["seconds"], "title": r["title"], "memo": r["memo"], "audio": bool(r["audio"]),
              "total": (json.loads(r["result"]).get("scores") or {}).get("total") if r["result"] else None}
             for r in con.execute("SELECT p.*,pc.title FROM practices p LEFT JOIN pieces pc ON pc.id=p.piece_id "
                                  "WHERE p.student_id=? AND p.day LIKE ? ORDER BY p.day,p.id", (student_id, month + "-%"))]
    name = con.execute("SELECT name FROM users WHERE id=?", (student_id,)).fetchone()["name"]
    return {"name": name, "relation": rel, "takes": takes,
            "plans": plans_of(con, "p.student_id=? AND p.day LIKE ? ORDER BY p.day,p.id", (student_id, month + "-%"))}


@app.get("/api/classes/{class_id}/calendar")
def class_calendar(class_id: int, month: Month, user: User, con: DB):
    c, _, mine = class_of(con, user, class_id)
    need(mine)
    inside = "p.student_id IN (SELECT student_id FROM class_students WHERE class_id=?) AND p.day LIKE ?"
    return {"name": c["name"],
            "students": [dict(r) for r in con.execute(
                "SELECT u.id,u.name FROM class_students m JOIN users u ON u.id=m.student_id WHERE m.class_id=? ORDER BY u.name", (class_id,))],
            "days": [dict(r) for r in con.execute(
                f"SELECT p.student_id,p.day,SUM(p.seconds) seconds FROM practices p WHERE {inside} GROUP BY p.student_id,p.day",
                (class_id, month + "-%"))],
            "plans": plans_of(con, inside + " ORDER BY p.day,p.id", (class_id, month + "-%"))}


class PlanBody(BaseModel):
    minutes: Annotated[int, Field(ge=1, le=600)] | None = None
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""


class NewPlans(PlanBody):
    students: Annotated[list[int], Field(min_length=1, max_length=200)]
    days: Annotated[list[str], Field(min_length=1, max_length=120)]


class PlanEdit(PlanBody):
    day: str
    later: bool = False      # これより後の、いっしょに決めた練習日も
    everyone: bool = False   # いっしょに決めた、ほかの生徒の分も


@app.post("/api/plans")
def add_plans(body: NewPlans, user: User, con: DB):
    students, days = set(body.students), sorted({plan_day(d).isoformat() for d in body.days})
    for s in students:
        need(access(con, user, s) == "teacher")
        if con.execute("SELECT COUNT(*) n FROM plans WHERE student_id=?", (s,)).fetchone()["n"] + len(days) > 2000:
            raise HTTPException(400, "練習日が多すぎます。いらない練習日を消してください。")
    series = secrets.token_hex(8)
    con.executemany("INSERT INTO plans(student_id,author_id,day,minutes,note,series) VALUES(?,?,?,?,?,?)",
                    [(s, user["id"], d, body.minutes, body.note, series) for s in sorted(students) for d in days])
    return {"count": len(students) * len(days)}


def plan_rows(con, user, plan_id: int, later: bool, everyone: bool):
    """変える対象の行。ほかの生徒の分は、自分が担当している生徒の、内容を個別に変えていないものだけ。"""
    p = con.execute("SELECT * FROM plans WHERE id=?", (plan_id,)).fetchone()
    if not p:
        raise HTTPException(404, "見つかりません。")
    need(access(con, user, p["student_id"]) == "teacher")
    return p, con.execute(
        "SELECT * FROM plans WHERE id=:id OR (series=:series AND (day=:day OR (:later AND day>:day)) AND (student_id=:s OR "
        "(:everyone AND note=:note AND minutes IS :minutes AND student_id IN (SELECT student_id FROM viewers WHERE viewer_id=:me AND kind='teacher'))) "
        "AND (:later OR :everyone))",
        {"id": plan_id, "series": p["series"], "day": p["day"], "s": p["student_id"], "me": user["id"], "note": p["note"], "minutes": p["minutes"],
         "later": later, "everyone": everyone}).fetchall()


@app.put("/api/plans/{plan_id}")
def edit_plan(plan_id: int, body: PlanEdit, user: User, con: DB):
    p, rows = plan_rows(con, user, plan_id, body.later, body.everyone)
    move = plan_day(body.day) - date.fromisoformat(p["day"])
    con.executemany("UPDATE plans SET day=?,minutes=?,note=? WHERE id=?",
                    [((date.fromisoformat(r["day"]) + move).isoformat(), body.minutes, body.note, r["id"]) for r in rows])
    return {"count": len(rows)}


@app.delete("/api/plans/{plan_id}")
def delete_plan(plan_id: int, user: User, con: DB, later: bool = False, everyone: bool = False):
    _, rows = plan_rows(con, user, plan_id, later, everyone)
    con.executemany("DELETE FROM plans WHERE id=?", [(r["id"],) for r in rows])
    return {"count": len(rows)}


# ---------- 曲 ----------

def student_files(con, student_id: int) -> list[str]:
    files = []
    for r in con.execute("SELECT file,sources FROM pieces WHERE student_id=?", (student_id,)):
        files += [r["file"], *json.loads(r["sources"])]
    return files + [r["audio"] for r in con.execute(
        "SELECT audio FROM practices WHERE student_id=?", (student_id,))]


def check_quota(con, student_id: int) -> None:
    check_approved(con, student_id)
    if db.used_bytes(con, student_id) > QUOTA:
        raise HTTPException(413, "保存できる容量がいっぱいです。使わない録音や曲を削除してください。")


def read_upload(file: UploadFile) -> bytes:
    data = file.file.read(sc.MAX_XML_BYTES + 1)
    if len(data) > sc.MAX_XML_BYTES:
        raise HTTPException(413, "楽譜ファイルは 1 つ 20MB までです。")
    return data


def load_score(data: bytes) -> tuple[bytes, sc.Score]:
    try:
        xml = sc.read_xml(data)
        return xml, sc.parse(xml)
    except sc.ScoreError as e:
        raise HTTPException(422, str(e)) from None


def start_reading(con, piece_id: int, student_id: int) -> None:
    n = con.execute("SELECT COUNT(*) n FROM pieces WHERE student_id=? AND status='reading' AND id<>?",
                    (student_id, piece_id)).fetchone()["n"]
    if n >= 3:
        raise HTTPException(429, "ほかの楽譜を読み取り中です。終わってから追加してください。")
    con.execute("UPDATE pieces SET status='reading',error='' WHERE id=?", (piece_id,))


def page_images(datas: list[bytes]) -> list[bytes]:
    """写真と PDF を、ページごとの画像にする。写真でも PDF でもないものが混じっていれば空。"""
    try:
        pictures = [omr.is_picture(d) for d in datas]
        images = [p for d in datas for p in omr.pages(d)] if all(pictures) else []
    except omr.ReadError as e:
        raise HTTPException(422, str(e)) from None
    if len(images) > omr.MAX_PAGES:
        raise HTTPException(422, f"楽譜は {omr.MAX_PAGES} ページまでです。")
    return images


@app.post("/api/students/{student_id}/pieces")
def add_piece(student_id: int, user: User, con: DB, title: Annotated[str, Form(max_length=100)] = "",
              sample: Annotated[str, Form()] = "", shared: Annotated[bool, Form()] = False, file: Annotated[list[UploadFile] | None, File()] = None):
    rel = access(con, user, student_id)
    check_quota(con, student_id)
    shared = shared or bool(sample) or rel == "teacher"  # 先生が足した楽譜は、先生がもう持っている
    if sample:
        if sample not in SAMPLES:
            raise HTTPException(422, "サンプルが見つかりません。")
        datas, stem = [(HERE / "samples" / f"{sample}.musicxml").read_bytes()], ""
    elif file:
        if len(file) > omr.MAX_PAGES:
            raise HTTPException(422, f"楽譜は {omr.MAX_PAGES} ページまでです。")
        datas, stem = [read_upload(f) for f in file], Path(file[0].filename or "").stem
    else:
        raise HTTPException(422, "楽譜ファイルを選んでください。")
    title, images = title.strip(), page_images(datas)

    def insert(title, composer, kind, name, meta):
        return con.execute(
            "INSERT INTO pieces(student_id,title,composer,kind,file,mime,meta,created,shared) VALUES(?,?,?,?,?,?,?,?,?)",
            (student_id, title[:100] or "無題の曲", composer[:100], kind, name, "application/xml",
             json.dumps(meta), now_iso(), shared)).lastrowid

    if images:
        pid = insert(title or stem, "", "file", "", {"measures": 0, "staves": 0})
        start_reading(con, pid, student_id)
        con.execute("UPDATE pieces SET sources=? WHERE id=?",
                    (json.dumps([db.save_file(con, d, ".jpg") for d in images]), pid))
        con.commit()
        omr.enqueue(pid)
        return {"id": pid}
    if len(datas) > 1:
        raise HTTPException(422, "まとめて選べるのは写真と PDF だけです。MusicXML は 1 つずつ追加してください。")
    xml, s = load_score(datas[0])
    return {"id": insert(title or s.title or stem, s.composer, "xml", db.save_file(con, xml, ".musicxml"), s.meta())}


@app.get("/api/pieces/{piece_id}")
def piece(piece_id: int, user: User, con: DB):
    p, rel = piece_of(con, user, piece_id)
    meta, takes = json.loads(p["meta"]), takes_of(con, piece_id)
    rows = [{"id": t["id"], "day": t["day"], "seconds": t["seconds"], "hand": t["hand"],
             "first": t["first"], "last": t["last"], "memo": t["memo"], "audio": bool(t["audio"]),
             "scores": (t["result"] or {}).get("scores"), "bpm": (t["result"] or {}).get("bpm")}
            for t in takes]
    return {"id": p["id"], "student_id": p["student_id"], "title": p["title"], "composer": p["composer"],
            "kind": p["kind"], "status": p["status"], "error": p["error"],
            "pages": len(json.loads(p["sources"])), "meta": meta, "relation": rel, "takes": rows,
            "shared": bool(p["shared"]), "visible": can_see(p, rel),
            "progress": growth.progress(meta["measures"], meta["staves"], takes, meta.get("skip", ()))
            if p["kind"] == "xml" else None,
            "trend": growth.trend(takes)}


@app.get("/api/pieces/{piece_id}/bars/{bar}")
def bar_history(piece_id: int, bar: int, user: User, con: DB):
    """1 つの小節が、これまでの録音のどこにあるか。新しい順。"""
    piece_of(con, user, piece_id)
    out = []
    for t in reversed(takes_of(con, piece_id)):
        span = growth.bar_times(t["result"], t["seconds"]).get(bar)
        if span and t["audio"]:
            score = next(m["score"] for m in t["result"]["measures"] if m["i"] == bar)
            out.append({"id": t["id"], "day": t["day"], "hand": t["hand"], "seconds": t["seconds"],
                        "score": score, "start": span[0], "end": span[1]})
    return out[:30]


class ShareBody(BaseModel):
    shared: bool


@app.put("/api/pieces/{piece_id}/share")
def share_score(piece_id: int, body: ShareBody, user: User, con: DB):
    """楽譜を先生にも見せるかを決める。録音、点数、コメントは、どちらでも共有される。"""
    _, rel = piece_of(con, user, piece_id)
    need(rel != "teacher")
    con.execute("UPDATE pieces SET shared=? WHERE id=?", (body.shared, piece_id))
    return {"ok": True}


@app.get("/api/pieces/{piece_id}/score")
def piece_score(piece_id: int, user: User, con: DB):
    p, _ = score_of(con, user, piece_id)
    if p["kind"] != "xml":
        raise HTTPException(404, "見つかりません。")
    return FileResponse(db.file_path(p["file"]), media_type="application/xml", filename=f"score-{piece_id}.musicxml")


@app.get("/api/pieces/{piece_id}/events")
def piece_events(piece_id: int, user: User, con: DB, first: int = 0, last: int | None = None,
                 hand: Literal["both", "right", "left"] = "both", repeats: bool = False):
    """弾く順に並べた音。録音中に、画面が楽譜を追いかけるために使う。"""
    p, _ = score_of(con, user, piece_id)
    if p["kind"] != "xml":
        raise HTTPException(404, "見つかりません。")
    s = sc.parse(db.file_path(p["file"]).read_bytes())
    return [[round(e.beat, 4), e.measure, e.pos, int(e.ornament), [[n.midi, n.staff, round(n.dur, 4)] for n in e.notes]]
            for e in s.events(first, last, hand, repeats)]


@app.get("/api/pieces/{piece_id}/pages/{n}")
def piece_page(piece_id: int, n: int, user: User, con: DB):
    p, _ = score_of(con, user, piece_id)
    names = json.loads(p["sources"])
    if not 0 <= n < len(names):
        raise HTTPException(404, "見つかりません。")
    return FileResponse(db.file_path(names[n]), media_type="image/jpeg")


@app.post("/api/pieces/{piece_id}/read")
def read_again(piece_id: int, user: User, con: DB):
    p, _ = score_of(con, user, piece_id)
    if p["status"] != "failed" or not json.loads(p["sources"]):
        raise HTTPException(400, "この楽譜は読み取れません。")
    start_reading(con, piece_id, p["student_id"])
    con.commit()
    omr.enqueue(piece_id)
    return {"ok": True}


class PieceBody(BaseModel):
    title: Name
    tempo: int
    skip: list[int]


@app.put("/api/pieces/{piece_id}")
def edit_piece(piece_id: int, body: PieceBody, user: User, con: DB):
    """曲名、目標の速さ、採点から外す小節を決める。読み取った楽譜の確認もこれで終わる。"""
    p, _ = score_of(con, user, piece_id)
    meta = json.loads(p["meta"])
    skip = sorted(set(body.skip))
    if p["kind"] != "xml" or not 20 <= body.tempo <= 300 or any(not 0 <= i < meta["measures"] for i in skip):
        raise HTTPException(422, "速さは 20〜300 で入力してください。")
    if len(skip) == meta["measures"]:
        raise HTTPException(422, "すべての小節を採点から外すことはできません。")
    meta.update(tempo=body.tempo, skip=skip)
    con.execute("UPDATE pieces SET title=?,meta=?,status='ready' WHERE id=?",
                (body.title, json.dumps(meta), piece_id))
    return {"ok": True}


@app.post("/api/pieces/{piece_id}/score")
def replace_score(piece_id: int, user: User, con: DB, file: Annotated[UploadFile, File()],
                  keep: Annotated[bool, Form()] = False):
    """直した MusicXML に差し替える。keep なら、曲の設定（速さ、採点から外す小節、状態）をそのまま使う。"""
    p, rel = score_of(con, user, piece_id)
    if p["status"] == "reading":
        raise HTTPException(409, "読み取り中です。終わってから差し替えてください。")
    xml, s = load_score(read_upload(file))
    old, meta = json.loads(p["meta"]), s.meta()
    graded = con.execute("SELECT 1 FROM practices WHERE piece_id=? AND result IS NOT NULL", (piece_id,)).fetchone()
    if graded and old["measures"] != meta["measures"]:
        raise HTTPException(409, "小節の数が変わるため、これまでの採点と合わなくなります。新しい曲として追加してください。")
    status = "review"
    if keep and p["kind"] == "xml":
        status = p["status"]
        meta["tempo"] = old["tempo"]
        if old["measures"] == meta["measures"]:
            meta["skip"] = old.get("skip", [])
    # 付属の曲を別の楽譜に替えたら、見せるかどうかを決め直してもらう
    shared = p["shared"] and (keep or rel == "teacher" or not db.is_sample(p["file"]))
    con.execute("UPDATE pieces SET kind='xml',status=?,error='',file=?,meta=?,shared=? WHERE id=?",
                (status, db.save_file(con, xml, ".musicxml"), json.dumps(meta), shared, piece_id))
    con.commit()
    db.drop_files([p["file"]])
    return {"ok": True}


@app.post("/api/pieces/{piece_id}/clips")
def read_clip(piece_id: int, user: User, con: DB, file: Annotated[list[UploadFile], File()]):
    """編集中の楽譜に足す小節を、画像から読み取り始める。曲そのものは変えない。"""
    score_of(con, user, piece_id)
    if len(file) > omr.MAX_PAGES:
        raise HTTPException(422, f"楽譜は {omr.MAX_PAGES} ページまでです。")
    images = page_images([read_upload(f) for f in file])
    if not images:
        raise HTTPException(422, "写真（JPEG、PNG）か PDF を選んでください。")
    try:
        return {"id": omr.read_clip(user["id"], piece_id, images)}
    except omr.ReadError as e:
        raise HTTPException(429, str(e)) from None


@app.get("/api/pieces/{piece_id}/clips/{key}")
def clip_result(piece_id: int, key: str, user: User, con: DB):
    score_of(con, user, piece_id)
    c = omr.clip(key, user["id"], piece_id)
    if not c:
        raise HTTPException(404, "読み取りが途中で止まりました。もう一度、画像を選んでください。")
    return {"status": c["status"], "error": c.get("error", ""), "xml": c.get("xml", "")}


@app.delete("/api/pieces/{piece_id}")
def delete_piece(piece_id: int, user: User, con: DB):
    p, rel = piece_of(con, user, piece_id)
    need(rel == "self" or is_manager(con, user, p["student_id"]))
    files = [p["file"], *json.loads(p["sources"]), *(r["audio"] for r in con.execute(
        "SELECT audio FROM practices WHERE piece_id=?", (piece_id,)))]
    con.execute("DELETE FROM pieces WHERE id=?", (piece_id,))
    con.commit()
    db.drop_files(files)
    return {"ok": True}


# ---------- 練習 ----------

def origin(request: Request) -> str:
    """通知のメールに書く、アプリの場所。この見出しは Worker が必ず付け直す。"""
    return request.headers.get("x-app-origin") or str(request.base_url).rstrip("/")


_grading = asyncio.Semaphore(2)  # 採点は重いので同時に 2 件まで


async def grading_turn():
    """順番を待つ。待つ間は処理の枠を使わないので、ほかの人の画面は止まらない。"""
    async with _grading:
        yield


@app.post("/api/pieces/{piece_id}/practices", dependencies=[Depends(grading_turn, scope="function")])
def add_practice(piece_id: int, request: Request, user: User, con: DB, day: Annotated[str, Form()],
                 audio: Annotated[UploadFile, File()], first: Annotated[int, Form()] = 0,
                 last: Annotated[int | None, Form()] = None,
                 hand: Annotated[Literal["both", "right", "left"], Form()] = "both",
                 repeats: Annotated[bool, Form()] = False,
                 memo: Annotated[str, Form(max_length=1000)] = ""):
    p, rel = piece_of(con, user, piece_id)
    need(rel != "teacher")
    if p["status"] == "review":
        raise HTTPException(409, "先に、読み取った楽譜を確認してください。")
    check_quota(con, p["student_id"])
    day = local_day(day)
    meta = json.loads(p["meta"])
    end = meta["measures"] - 1
    last = end if last is None else last
    if p["kind"] == "xml" and not 0 <= first <= last <= end:
        raise HTTPException(422, "小節の範囲を確認してください。")
    data = audio.file.read()
    try:
        if p["kind"] == "xml":
            s = sc.parse(db.file_path(p["file"]).read_bytes())
            s.tempo = meta["tempo"]
            result = analysis.analyze(data, s, first, last, hand, repeats, frozenset(meta.get("skip", ())))
            result = strict.grade(result, strict_of(con, p["student_id"]))
            seconds = result["duration"]
        else:
            result, seconds = None, len(analysis.load_wav(data)) / analysis.SR
            first = last = None
    except analysis.AudioError as e:
        raise HTTPException(422, str(e)) from None
    name = db.save_file(con, data, ".wav")
    pid = con.execute(
        "INSERT INTO practices(student_id,piece_id,day,created,seconds,hand,first,last,repeats,audio,memo,result)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (p["student_id"], piece_id, day, now_iso(), seconds, hand, first, last, repeats, name, memo.strip(),
         json.dumps(result, ensure_ascii=False) if result else None)).lastrowid
    notify.arrived(con, pid, p["student_id"], user["id"], origin(request))
    return {"id": pid}


@app.post("/api/practices/{practice_id}/grade", dependencies=[Depends(grading_turn, scope="function")])
def grade_again(practice_id: int, user: User, con: DB):
    """採点できなかった録音を、いまの採点のしかたでもう一度採点する。"""
    row, rel = practice_of(con, user, practice_id)
    need(rel != "teacher")
    old = as_take(row)["result"]
    if not old or old["ok"]:
        raise HTTPException(409, "この録音は、採点し直せません。")
    result = analyze_again(con, row)
    if not result:
        raise HTTPException(409, "この録音は、採点し直せません。")
    save_result(con, practice_id, strict.grade(result, strict_of(con, row["student_id"])))
    return {"ok": result["ok"]}


@app.post("/api/practices/{practice_id}/marks", dependencies=[Depends(grading_turn, scope="function")])
def add_marks(practice_id: int, user: User, con: DB):
    """音ごとの印がなかった頃の録音に、印だけを足す。点数は変えない。"""
    row, _ = practice_of(con, user, practice_id)
    old = as_take(row)["result"]
    if not old or not old["ok"]:
        raise HTTPException(409, "この録音には、印をつけられません。")
    if "marks" not in old:
        new = analyze_again(con, row)
        if not new or not new["ok"]:
            raise HTTPException(409, "この録音には、印をつけられません。")
        save_result(con, practice_id, {**old, "marks": new["marks"]})
    return {"ok": True}


def analyze_again(con, row) -> dict | None:
    """残してある録音を、いまの採点のしかたで調べ直す。"""
    p = con.execute("SELECT * FROM pieces WHERE id=?", (row["piece_id"],)).fetchone()
    if not row["audio"] or not p or p["kind"] != "xml":
        return None
    meta = json.loads(p["meta"])
    s = sc.parse(db.file_path(p["file"]).read_bytes())
    s.tempo = meta["tempo"]
    return analysis.analyze(db.file_path(row["audio"]).read_bytes(), s, row["first"], row["last"], row["hand"],
                            bool(row["repeats"]), frozenset(meta.get("skip", ())))


def save_result(con, practice_id: int, result: dict) -> None:
    con.execute("UPDATE practices SET result=? WHERE id=?", (json.dumps(result, ensure_ascii=False), practice_id))


# ---------- 採点のきびしさ ----------

def strict_of(con, student_id: int) -> int:
    return con.execute("SELECT strict FROM users WHERE id=?", (student_id,)).fetchone()["strict"]


def can_strict(con, user, student_id: int, rel: str) -> bool:
    """決めるのは先生。先生とつながっていない生徒は、本人か、アカウントを作った保護者が決める。"""
    return rel == "teacher" or (is_manager(con, user, student_id) and not con.execute(
        "SELECT 1 FROM viewers WHERE student_id=? AND kind='teacher'", (student_id,)).fetchone())


# 点数の材料を残していなかった頃の採点。きびしさを変えるには、録音から調べ直す
OLD_GRADES = "student_id=? AND json_extract(result,'$.ok')=1 AND json_extract(result,'$.raw') IS NULL"


def old_grades(con, student_id: int) -> int:
    if strict_of(con, student_id) == strict.NORMAL:
        return 0
    return con.execute(f"SELECT COUNT(*) n FROM practices WHERE {OLD_GRADES}", (student_id,)).fetchone()["n"]


class StrictBody(BaseModel):
    level: Annotated[int, Field(ge=1, le=5)]


@app.put("/api/students/{student_id}/strict")
def set_strict(student_id: int, body: StrictBody, user: User, con: DB):
    """きびしさを決め、これまでの録音も同じ物差しの点にそろえる。left は、録音から調べ直す必要のある数。"""
    need(can_strict(con, user, student_id, access(con, user, student_id)))
    con.execute("UPDATE users SET strict=? WHERE id=?", (body.level, student_id))
    for r in con.execute("SELECT id,result FROM practices WHERE student_id=? AND json_extract(result,'$.raw.breaks')"
                         " IS NOT NULL", (student_id,)).fetchall():
        save_result(con, r["id"], strict.grade(json.loads(r["result"]), body.level))
    return {"left": old_grades(con, student_id)}


@app.post("/api/students/{student_id}/regrade", dependencies=[Depends(grading_turn, scope="function")])
def regrade(student_id: int, user: User, con: DB):
    """前の採点を 1 件だけ、録音から調べ直す。left が 0 になるまで画面から続けて呼ぶ。"""
    need(can_strict(con, user, student_id, access(con, user, student_id)))
    row = con.execute(f"SELECT * FROM practices WHERE {OLD_GRADES} ORDER BY id DESC LIMIT 1", (student_id,)).fetchone()
    if row and old_grades(con, student_id):
        try:
            new = analyze_again(con, row)
        except (OSError, analysis.AudioError):
            new = None
        # 調べ直せないものは、前の点のまま残す
        save_result(con, row["id"], strict.grade(new, strict_of(con, student_id)) if new and new["ok"] else
                    {**json.loads(row["result"]), "raw": False})
    return {"left": old_grades(con, student_id)}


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
        ends = growth.bar_times(take["result"], take["seconds"])
        for m in take["result"].get("measures", []):
            m["end"] = ends[m["i"]][1] if m["i"] in ends else None
        take["result"].pop("raw", None)
        if not can_see(p, rel):
            take["result"].pop("marks", None)  # 全部の音が並ぶので、楽譜と同じ
    comments = [dict(r) for r in con.execute(
        "SELECT c.id,c.measure,c.last,c.t0,c.t1,c.stamp,c.body,c.created,c.user_id=:me mine,u.name,u.role FROM comments c "
        "JOIN users u ON u.id=c.user_id WHERE practice_id=:p ORDER BY c.id",
        {"me": user["id"], "p": practice_id})]
    if comments:
        con.execute("INSERT INTO seen VALUES(?,?,?) ON CONFLICT DO UPDATE SET comment_id=excluded.comment_id "
                    "WHERE excluded.comment_id>comment_id",  # 変わらないときは書かない（保存が走るため）
                    (user["id"], practice_id, comments[-1]["id"]))
    con.execute("DELETE FROM arrivals WHERE user_id=? AND practice_id=?", (user["id"], practice_id))
    return {**{k: take[k] for k in ("id", "student_id", "day", "seconds", "hand", "first", "last",
                                    "memo", "result")},
            "audio": bool(take["audio"]), "relation": rel, "compare": comp, "advice": tips,
            "comments": comments,
            "piece": {"id": p["id"], "title": p["title"], "kind": p["kind"],
                      "pages": len(json.loads(p["sources"])), "meta": meta, "visible": can_see(p, rel)} if p else None,
            "can_delete": rel == "self" or is_manager(con, user, row["student_id"])}


@app.get("/api/practices/{practice_id}/audio")
def practice_audio(practice_id: int, user: User, con: DB):
    row, _ = practice_of(con, user, practice_id)
    if not row["audio"]:
        raise HTTPException(404, "録音がありません。")
    return FileResponse(db.file_path(row["audio"]), media_type="audio/wav")


@lru_cache(64)
def peaks_of(name: str) -> list[int]:
    return analysis.peaks(db.file_path(name).read_bytes())


@app.get("/api/practices/{practice_id}/peaks")
def practice_peaks(practice_id: int, user: User, con: DB):
    row, _ = practice_of(con, user, practice_id)
    if not row["audio"]:
        raise HTTPException(404, "録音がありません。")
    return {"peaks": peaks_of(row["audio"])}


@app.delete("/api/practices/{practice_id}")
def delete_practice(practice_id: int, user: User, con: DB):
    row, rel = practice_of(con, user, practice_id)
    need(rel == "self" or is_manager(con, user, row["student_id"]))
    con.execute("DELETE FROM practices WHERE id=?", (practice_id,))
    con.commit()
    db.drop_files([row["audio"]])
    return {"ok": True}


class CommentBody(BaseModel):
    body: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
    stamp: Literal[tuple(notify.STAMPS)] | None = None   # 先生だけ
    measure: int | None = None   # どの小節から
    last: int | None = None      # どの小節まで。なければ measure だけ
    t0: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None   # 録音の何秒から
    t1: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None


@app.post("/api/practices/{practice_id}/comments")
def comment(practice_id: int, body: CommentBody, request: Request, user: User, con: DB):
    row, _ = practice_of(con, user, practice_id)
    if not body.body and not body.stamp:
        raise HTTPException(422, "コメントを書いてください。")
    need(not body.stamp or user["role"] == "teacher")
    if body.measure is not None:
        p = con.execute("SELECT meta FROM pieces WHERE id=?", (row["piece_id"],)).fetchone()
        last = body.measure if body.last is None else body.last
        if not p or not 0 <= body.measure <= last < json.loads(p["meta"])["measures"]:
            raise HTTPException(422, "小節を確認してください。")
    elif body.last is not None:
        raise HTTPException(422, "小節を確認してください。")
    if (body.t0 is None) != (body.t1 is None) or body.t0 is not None and not (
            row["audio"] and body.t0 < body.t1 <= row["seconds"] + 1):
        raise HTTPException(422, "録音の区間を確認してください。")
    cid = con.execute("INSERT INTO comments(practice_id,user_id,measure,last,t0,t1,stamp,body,created) VALUES(?,?,?,?,?,?,?,?,?)",
                      (practice_id, user["id"], body.measure, body.last, body.t0, body.t1, body.stamp, body.body, now_iso())).lastrowid
    notify.queue(con, practice_id, user, cid, origin(request))
    return {"ok": True}


@app.delete("/api/comments/{comment_id}")
def delete_comment(comment_id: int, user: User, con: DB):
    if not con.execute("DELETE FROM comments WHERE id=? AND user_id=?", (comment_id, user["id"])).rowcount:
        raise HTTPException(404, "見つかりません。")
    return {"ok": True}


app.mount("/", StaticFiles(directory=HERE / "static", html=True), name="static")

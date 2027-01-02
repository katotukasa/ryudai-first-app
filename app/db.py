"""SQLite の保存先。DATA_DIR 以下にデータベースと録音・楽譜ファイルを置く。"""
import json
import os
import sqlite3
import time
import uuid
from pathlib import Path

from . import remote

SAMPLES = Path(__file__).resolve().parent / "samples"
CACHE = int(os.environ.get("CACHE_MB", "2000")) * 1024 * 1024  # 手元に置く写しの量

SCHEMA = """
CREATE TABLE IF NOT EXISTS files(name TEXT PRIMARY KEY, size INTEGER NOT NULL) WITHOUT ROWID;  -- 録音と楽譜のファイル
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, login TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('student','teacher','parent')), pw TEXT NOT NULL,
  managed_by INTEGER REFERENCES users(id),   -- 子どものアカウントを作った保護者
  recovery TEXT,                             -- パスワード再設定用コードのハッシュ
  email TEXT,                                -- 確認の済んだ通知先
  email_new TEXT, email_code TEXT, email_expires REAL,   -- 確認待ちの通知先
  email_parent INTEGER NOT NULL DEFAULT 0, email_new_parent INTEGER NOT NULL DEFAULT 0,   -- 生徒が登録した、保護者のアドレス
  strict INTEGER NOT NULL DEFAULT 3,         -- 採点のきびしさ 1〜5（app/strict.py）
  pending INTEGER NOT NULL DEFAULT 0);       -- コードなしで登録し、まだ先生とつながっていない生徒
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS links(
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  viewer_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK(kind IN ('teacher','parent')), UNIQUE(student_id, viewer_id));
CREATE TABLE IF NOT EXISTS invites(
  code TEXT PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS pieces(
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title TEXT NOT NULL, composer TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL CHECK(kind IN ('xml','file')),   -- file = まだ MusicXML がない（自動採点なし）
  file TEXT NOT NULL, mime TEXT NOT NULL, meta TEXT NOT NULL, created TEXT NOT NULL,
  sources TEXT NOT NULL DEFAULT '[]',        -- 元の写真・PDF のページ画像
  status TEXT NOT NULL DEFAULT 'ready',      -- reading → review → ready、または failed
  error TEXT NOT NULL DEFAULT '',
  shared INTEGER NOT NULL DEFAULT 0);        -- 楽譜を先生にも見せるか
CREATE TABLE IF NOT EXISTS practices(
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  piece_id INTEGER REFERENCES pieces(id) ON DELETE CASCADE,
  day TEXT NOT NULL, created TEXT NOT NULL, seconds REAL NOT NULL,
  hand TEXT NOT NULL DEFAULT 'both', first INTEGER, last INTEGER, repeats INTEGER NOT NULL DEFAULT 0,
  audio TEXT, memo TEXT NOT NULL DEFAULT '', result TEXT);
CREATE INDEX IF NOT EXISTS practices_by_student ON practices(student_id, day);
CREATE INDEX IF NOT EXISTS practices_by_piece ON practices(piece_id);
CREATE TABLE IF NOT EXISTS comments(
  id INTEGER PRIMARY KEY, practice_id INTEGER NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  measure INTEGER, body TEXT NOT NULL, created TEXT NOT NULL,   -- measure〜last 小節、t0〜t1 秒。なければ演奏全体
  last INTEGER, t0 REAL, t1 REAL, stamp TEXT);
CREATE INDEX IF NOT EXISTS comments_by_practice ON comments(practice_id);
CREATE TABLE IF NOT EXISTS seen(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  practice_id INTEGER NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
  comment_id INTEGER NOT NULL, PRIMARY KEY(user_id, practice_id));
CREATE TABLE IF NOT EXISTS schools(          -- 教室。owner は代表の先生
  id INTEGER PRIMARY KEY, name TEXT NOT NULL,
  owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS staff(            -- 教室の先生（代表を含む）
  school_id INTEGER NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, PRIMARY KEY(school_id, user_id));
CREATE TABLE IF NOT EXISTS staff_invites(
  code TEXT PRIMARY KEY, school_id INTEGER NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
  expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS classes(
  id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
  name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', code TEXT UNIQUE);   -- code が空なら募集停止
CREATE TABLE IF NOT EXISTS class_teachers(
  class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, PRIMARY KEY(class_id, user_id));
CREATE TABLE IF NOT EXISTS class_students(
  class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
  student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, PRIMARY KEY(class_id, student_id));
CREATE TABLE IF NOT EXISTS class_requests(   -- 先生が ID で申し込み、生徒か保護者の承認を待っているもの
  class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
  student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created TEXT NOT NULL, PRIMARY KEY(class_id, student_id));
CREATE INDEX IF NOT EXISTS class_requests_by_student ON class_requests(student_id);
CREATE TABLE IF NOT EXISTS plans(            -- 先生が決めた練習日。生徒 1 人・1 日で 1 行
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  author_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  day TEXT NOT NULL, minutes INTEGER, note TEXT NOT NULL DEFAULT '',
  series TEXT NOT NULL);                     -- いっしょに決めた練習日に共通の印
CREATE INDEX IF NOT EXISTS plans_by_student ON plans(student_id, day);
CREATE INDEX IF NOT EXISTS plans_by_series ON plans(series);
CREATE TABLE IF NOT EXISTS outbox(           -- 送信待ちのメール（app/notify.py）
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  practice_id INTEGER NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
  since INTEGER NOT NULL, due REAL NOT NULL, tries INTEGER NOT NULL DEFAULT 0, origin TEXT NOT NULL,
  PRIMARY KEY(user_id, practice_id));
CREATE TABLE IF NOT EXISTS arrivals(         -- 先生がまだ開いていない、新しい録音
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  practice_id INTEGER NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
  due REAL, tries INTEGER NOT NULL DEFAULT 0, origin TEXT NOT NULL,   -- due はメールの時刻。送らない・送り終えたなら空
  PRIMARY KEY(user_id, practice_id));
CREATE INDEX IF NOT EXISTS arrivals_by_practice ON arrivals(practice_id);
CREATE INDEX IF NOT EXISTS outbox_by_practice ON outbox(practice_id);
CREATE INDEX IF NOT EXISTS class_students_by_student ON class_students(student_id);
-- 生徒の記録を見られる人: 直接つながった人と、生徒が入っているクラスの担当の先生
CREATE VIEW IF NOT EXISTS viewers AS
  SELECT student_id, viewer_id, kind FROM links
  UNION SELECT s.student_id, t.user_id, 'teacher' FROM class_students s JOIN class_teachers t ON t.class_id=s.class_id;
"""


def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parent.parent / "data"))


def init() -> None:
    (data_dir() / "files").mkdir(parents=True, exist_ok=True)
    if remote.on():
        remote.restore(data_dir() / "app.db")
    con = connect()
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    _upgrade(con)
    _sync_sizes(con)
    con.commit()
    con.close()


def _upgrade(con) -> None:
    """以前の版のデータベースに、足りない列を足す。"""
    def columns(table):
        return {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}

    if "recovery" not in columns("users"):
        con.execute("ALTER TABLE users ADD COLUMN recovery TEXT")
    if "t0" not in columns("comments"):
        for c in ("last INTEGER", "t0 REAL", "t1 REAL", "stamp TEXT"):
            con.execute(f"ALTER TABLE comments ADD COLUMN {c}")
    if "strict" not in columns("users"):
        con.execute("ALTER TABLE users ADD COLUMN strict INTEGER NOT NULL DEFAULT 3")
    if "pending" not in columns("users"):
        con.execute("ALTER TABLE users ADD COLUMN pending INTEGER NOT NULL DEFAULT 0")
    if "email_parent" not in columns("users"):
        for c in ("email_parent", "email_new_parent"):
            con.execute(f"ALTER TABLE users ADD COLUMN {c} INTEGER NOT NULL DEFAULT 0")
    if "email" not in columns("users"):
        for c in ("email TEXT", "email_new TEXT", "email_code TEXT", "email_expires REAL"):
            con.execute(f"ALTER TABLE users ADD COLUMN {c}")
    if "sources" not in columns("pieces"):
        con.execute("ALTER TABLE pieces ADD COLUMN sources TEXT NOT NULL DEFAULT '[]'")
        con.execute("ALTER TABLE pieces ADD COLUMN status TEXT NOT NULL DEFAULT 'ready'")
        con.execute("ALTER TABLE pieces ADD COLUMN error TEXT NOT NULL DEFAULT ''")
        from . import omr
        for r in con.execute("SELECT id,file FROM pieces WHERE kind='file'").fetchall():
            try:
                names = [save_file(con, p, ".jpg") for p in omr.pages(file_path(r["file"]).read_bytes())]
                con.execute("UPDATE pieces SET sources=?,file='',status='failed',error=? WHERE id=?",
                            (json.dumps(names), "まだ読み取っていない楽譜です。", r["id"]))
            except (OSError, omr.ReadError):
                pass

    if "shared" not in columns("pieces"):
        con.execute("ALTER TABLE pieces ADD COLUMN shared INTEGER NOT NULL DEFAULT 0")
        for r in con.execute("SELECT id,file FROM pieces WHERE kind='xml' AND sources='[]'").fetchall():
            if is_sample(r["file"]):
                con.execute("UPDATE pieces SET shared=1 WHERE id=?", (r["id"],))


def is_sample(name: str) -> bool:
    """アプリに付いている曲のままか。著作権の切れた曲なので、先生にも見せてよい。"""
    try:
        path = file_path(name)
        size = path.stat().st_size
        return any(s.stat().st_size == size and s.read_bytes() == path.read_bytes() for s in SAMPLES.glob("*.musicxml"))
    except OSError:
        return False


class Connection(sqlite3.Connection):
    """変更を確定したら、保存領域にも送る。"""
    sent = 0

    def commit(self):
        super().commit()
        if remote.on() and self.total_changes != self.sent:
            self.sent = self.total_changes
            remote.push(data_dir() / "app.db")


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(data_dir() / "app.db", timeout=15, check_same_thread=False, factory=Connection)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def save_file(con, data: bytes, suffix: str) -> str:
    name = uuid.uuid4().hex + suffix
    path = data_dir() / "files" / name
    path.write_bytes(data)
    if remote.on():
        try:
            remote.put_file(name, data)
        except OSError:
            path.unlink(missing_ok=True)
            raise
        _trim()
    con.execute("INSERT INTO files(name,size) VALUES(?,?)", (name, len(data)))
    return name


def file_path(name: str) -> Path:
    """手元のファイルの場所。なければ保存領域から取り寄せる。"""
    path = data_dir() / "files" / name
    if remote.on() and name:
        try:
            os.utime(path)  # 使った順を覚えておく（_trim）
        except FileNotFoundError:
            remote.get_file(name, path)
            _trim()
    return path


def _trim() -> None:
    """手元の写しが増えすぎたら、長く使っていないものから消す。正本は保存領域にある。"""
    found = []
    for e in os.scandir(data_dir() / "files"):
        try:
            st = e.stat()
        except FileNotFoundError:
            continue
        found.append((st.st_mtime, st.st_size, e.path))
    total = sum(f[1] for f in found)
    if total <= CACHE:
        return
    for used, size, path in sorted(found):
        if total <= CACHE * .8 or used > time.time() - 60:  # いま使っているかもしれないものは残す
            return
        Path(path).unlink(missing_ok=True)
        total -= size


def used_bytes(con, student_id: int) -> int:
    return con.execute(f"SELECT COALESCE(SUM(size),0) n FROM files WHERE name IN ({_names('WHERE student_id=:s')})",
                       {"s": student_id}).fetchone()["n"]


def _names(where: str = "") -> str:
    return (f"SELECT audio name FROM practices {where} UNION SELECT file FROM pieces {where} "
            f"UNION SELECT j.value FROM (SELECT sources FROM pieces {where}) p, json_each(p.sources) j")


def _sync_sizes(con) -> None:
    """大きさをまだ控えていないファイルがあるときだけ、一覧を取り寄せて控える。消した曲や練習の控えは片付ける。"""
    lost = [r["name"] for r in con.execute(
        f"SELECT name FROM ({_names()}) WHERE name<>'' AND name NOT IN (SELECT name FROM files)")]
    if lost:
        def local(name):
            path = data_dir() / "files" / name
            return path.stat().st_size if path.exists() else 0
        known = remote.sizes() if remote.on() else {}
        con.executemany("INSERT INTO files(name,size) VALUES(?,?)",
                        [(n, known.get(n, 0) if remote.on() else local(n)) for n in lost])
    con.execute(f"DELETE FROM files WHERE name NOT IN (SELECT name FROM ({_names()}) WHERE name IS NOT NULL)")


def drop_files(names) -> None:
    for n in names:
        if n:
            (data_dir() / "files" / n).unlink(missing_ok=True)
            if remote.on():
                remote.drop_file(n)

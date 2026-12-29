"""SQLite の保存先。DATA_DIR 以下にデータベースと録音・楽譜ファイルを置く。"""
import os
import sqlite3
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, login TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('student','teacher','parent')), pw TEXT NOT NULL,
  managed_by INTEGER REFERENCES users(id));   -- 子どものアカウントを作った保護者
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
  kind TEXT NOT NULL CHECK(kind IN ('xml','file')),   -- file = 写真・PDF（自動採点なし）
  file TEXT NOT NULL, mime TEXT NOT NULL, meta TEXT NOT NULL, created TEXT NOT NULL);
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
  measure INTEGER, body TEXT NOT NULL, created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS comments_by_practice ON comments(practice_id);
CREATE TABLE IF NOT EXISTS seen(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  practice_id INTEGER NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
  comment_id INTEGER NOT NULL, PRIMARY KEY(user_id, practice_id));
"""


def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parent.parent / "data"))


def init() -> None:
    (data_dir() / "files").mkdir(parents=True, exist_ok=True)
    con = connect()
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    con.close()


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(data_dir() / "app.db", timeout=15, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def save_file(data: bytes, suffix: str) -> str:
    name = uuid.uuid4().hex + suffix
    (data_dir() / "files" / name).write_bytes(data)
    return name


def file_path(name: str) -> Path:
    return data_dir() / "files" / name


def drop_files(names) -> None:
    for n in names:
        if n:
            file_path(n).unlink(missing_ok=True)

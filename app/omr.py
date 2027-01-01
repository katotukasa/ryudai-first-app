"""写真・PDF の楽譜をページ画像にそろえ、homr（別プロセス）で MusicXML に読み取る。"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageOps

from . import db, score as sc

MAX_PAGES, MAX_SIDE, MAX_PIXELS = 10, 4000, 80_000_000
SECONDS_PER_PAGE = 180
_queue = ThreadPoolExecutor(1)  # 重いので 1 曲ずつ


class ReadError(ValueError):
    """利用者にそのまま見せられる読み取りエラー。"""


class NoStaff(ReadError):
    pass


def is_picture(data: bytes) -> bool:
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"hevc"):
        raise ReadError("HEIC 形式の写真は開けません。JPEG で撮り直すか、スクリーンショットを選んでください。")
    return data.startswith((b"%PDF-", b"\x89PNG\r\n", b"\xff\xd8\xff"))


def pages(data: bytes) -> list[bytes]:
    """写真か PDF を、ページごとの JPEG にする。位置情報などの付帯情報は残さない。"""
    try:
        if data.startswith(b"%PDF-"):
            pdf = pdfium.PdfDocument(data)
            try:
                if len(pdf) > MAX_PAGES:
                    raise ReadError(f"楽譜は {MAX_PAGES} ページまでです。")
                out = []
                for page in pdf:
                    w, h = page.get_size()
                    # A4 で 300dpi 相当。大きな紙は長辺をそろえる
                    out.append(_jpeg(page.render(scale=min(300 / 72, MAX_SIDE / max(w, h, 1))).to_pil()))
                return out
            finally:
                pdf.close()
        im = Image.open(io.BytesIO(data), formats=["JPEG", "PNG"])
        if im.width * im.height > MAX_PIXELS:
            raise ReadError("写真が大きすぎます。")
        return [_jpeg(ImageOps.exif_transpose(im))]
    except ReadError:
        raise
    except (OSError, ValueError, SyntaxError, pdfium.PdfiumError, Image.DecompressionBombError) as e:
        raise ReadError("楽譜の画像を開けません。ファイルが壊れているか、パスワードがかかっています。") from e


def _jpeg(im: Image.Image) -> bytes:
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        white = Image.new("RGBA", im.size, "white")
        im = Image.alpha_composite(white, im)
    im = im.convert("RGB")
    im.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def _homr() -> str | None:
    beside = Path(sys.executable).with_name("homr")
    return str(beside) if beside.exists() else shutil.which("homr")


def recognize(images: list[bytes]) -> bytes:
    """ページ画像の列を 1 つの MusicXML にする。横向きの写真は回して試す。"""
    exe = _homr()
    if not exe:
        raise ReadError("このサーバーでは楽譜の読み取りが使えません。")
    for turn in (0, 90, 270):
        with tempfile.TemporaryDirectory() as d:
            names = []
            for i, data in enumerate(images):
                names.append(f"p{i}.jpg")
                if turn:
                    Image.open(io.BytesIO(data)).rotate(turn, expand=True).save(Path(d, names[-1]), quality=92)
                else:
                    Path(d, names[-1]).write_bytes(data)
            try:
                run = subprocess.run([exe, "--no-title", *names], cwd=d, capture_output=True, text=True,
                                     timeout=60 + SECONDS_PER_PAGE * len(images),
                                     env={**os.environ, "OMP_NUM_THREADS": "2"})
            except subprocess.TimeoutExpired:
                raise ReadError("読み取りに時間がかかりすぎました。ページを分けてお試しください。") from None
            out = Path(d, "p0.musicxml")
            if run.returncode == 0 and out.exists():
                return out.read_bytes()
            if run.returncode != 2:  # 2 = 五線が見つからない
                print(run.stderr[-3000:], file=sys.stderr)
                raise ReadError("楽譜の読み取り中に問題が起きました。もう一度お試しください。")
    raise NoStaff("五線が見つかりませんでした。明るい所で、楽譜の真上から、ページ全体が入るように撮ってください。")


def enqueue(piece_id: int) -> None:
    _queue.submit(_job, piece_id)


def resume() -> None:
    """サーバーが止まって途切れた読み取りを、1 回だけやり直す。2 回目なら失敗とする。"""
    con = db.connect()
    con.execute("UPDATE pieces SET status='failed',error='読み取りが途中で止まりました。もう一度お試しください。' "
                "WHERE status='reading' AND error='resumed'")
    con.execute("UPDATE pieces SET error='resumed' WHERE status='reading'")
    con.commit()
    ids = [r["id"] for r in con.execute("SELECT id FROM pieces WHERE status='reading' ORDER BY id")]
    con.close()
    for i in ids:
        enqueue(i)


def _job(piece_id: int) -> None:
    con = db.connect()
    try:
        row = con.execute("SELECT * FROM pieces WHERE id=? AND status='reading'", (piece_id,)).fetchone()
        if not row:
            return
        try:
            xml = recognize([db.file_path(n).read_bytes() for n in json.loads(row["sources"])])
            meta = sc.parse(xml).meta()
        except (ReadError, sc.ScoreError) as e:
            con.execute("UPDATE pieces SET status='failed',error=? WHERE id=?", (str(e), piece_id))
        except Exception:
            traceback.print_exc()
            con.execute("UPDATE pieces SET status='failed',error=? WHERE id=?",
                        ("楽譜の読み取り中に問題が起きました。もう一度お試しください。", piece_id))
        else:
            name = db.save_file(con, xml, ".musicxml")
            done = con.execute("UPDATE pieces SET kind='xml',status='review',error='',file=?,meta=? WHERE id=?",
                               (name, json.dumps(meta), piece_id)).rowcount
            if not done:  # 読み取り中に曲が消された
                db.drop_files([name])
        con.commit()
    finally:
        con.close()


# ---------- 編集中の楽譜に足す小節 ----------
# 結果は編集画面が受け取るまでの間だけメモリに置き、写真も保存しない。サーバーが止まったら撮り直してもらう。

CLIP_KEEP = 1800
_clips: dict[str, dict] = {}
_clips_lock = threading.Lock()


def read_clip(user_id: int, piece_id: int, images: list[bytes]) -> str:
    with _clips_lock:
        for k in [k for k, c in _clips.items() if c["status"] != "reading" and time.time() - c["at"] > CLIP_KEEP]:
            del _clips[k]
        if any(c["user"] == user_id and c["status"] == "reading" for c in _clips.values()):
            raise ReadError("前の画像を読み取り中です。終わってから、もう一度お試しください。")
        # 受け取り済みか、使われなかった結果は残さない
        for k in [k for k, c in _clips.items() if c["user"] == user_id]:
            del _clips[k]
        key = uuid.uuid4().hex
        _clips[key] = {"user": user_id, "piece": piece_id, "status": "reading", "at": time.time()}
    _queue.submit(_clip_job, key, images)
    return key


def clip(key: str, user_id: int, piece_id: int) -> dict | None:
    c = _clips.get(key)
    return c if c and (c["user"], c["piece"]) == (user_id, piece_id) else None


def _clip_job(key: str, images: list[bytes]) -> None:
    try:
        xml = recognize(images)
        sc.parse(xml)
        done = {"status": "done", "xml": xml.decode()}
    except NoStaff:
        done = {"status": "failed", "error": "五線が見つかりませんでした。段の左はし（ト音記号やヘ音記号のある所）から入るように写してください。"}
    except (ReadError, sc.ScoreError) as e:
        done = {"status": "failed", "error": str(e)}
    except Exception:
        traceback.print_exc()
        done = {"status": "failed", "error": "楽譜の読み取り中に問題が起きました。もう一度お試しください。"}
    _clips[key] = {**_clips[key], **done, "at": time.time()}

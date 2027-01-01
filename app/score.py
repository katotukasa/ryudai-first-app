"""MusicXML を読み、採点に使う「音符イベント列」に変換する。

時間の単位はすべて四分音符 = 1.0 拍。
"""
from __future__ import annotations

import io
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

MAX_XML_BYTES = 20 * 1024 * 1024
STEP = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


class ScoreError(ValueError):
    """利用者にそのまま見せられる楽譜エラー。"""


@dataclass(frozen=True)
class Note:
    midi: int
    staff: int  # 1 = 右手（上段）, 2 = 左手（下段）
    dur: float


@dataclass
class Event:
    """同時に鳴らし始める音のまとまり。"""

    beat: float  # 演奏順での開始位置
    measure: int  # 楽譜上の小節（0 始まり）
    notes: list[Note]
    ornament: bool = False  # 装飾音つき。譜面にない音が鳴ってよい
    pos: float = 0.0  # 小節の頭からの拍


@dataclass
class Measure:
    number: str
    length: float
    events: dict[float, list[Note]] = field(default_factory=dict)
    ornaments: set[float] = field(default_factory=set)
    repeat_start: bool = False
    repeat_end: int = 0  # 0 = なし, それ以外は演奏回数
    endings: frozenset[int] = frozenset()


@dataclass
class Score:
    title: str
    composer: str
    tempo: float
    measures: list[Measure]

    @property
    def has_repeats(self) -> bool:
        return any(m.repeat_end for m in self.measures)

    @property
    def staves(self) -> list[int]:
        return sorted({n.staff for m in self.measures for ns in m.events.values() for n in ns})

    def meta(self) -> dict:
        return {"measures": len(self.measures), "staves": len(self.staves), "tempo": round(self.tempo),
                "repeats": self.has_repeats, "numbers": [m.number for m in self.measures], "skip": []}

    def play_order(self, repeats: bool) -> list[int]:
        if not repeats or not self.has_repeats:
            # 繰り返さない場合は、最後の括弧だけを通る
            last = [max(m.endings) if m.endings else 0 for m in self.measures]
            top = max(last, default=0)
            return [i for i, e in enumerate(last) if e == 0 or e == top]
        order, i, start, turn = [], 0, 0, 1
        while i < len(self.measures) and len(order) < 5000:
            m = self.measures[i]
            if m.repeat_start and i != start:
                start, turn = i, 1
            if m.endings and turn not in m.endings:
                i += 1
                continue
            order.append(i)
            if m.repeat_end and turn < m.repeat_end:
                turn += 1
                i = start
                continue
            if m.repeat_end:
                start, turn = i + 1, 1
            i += 1
        return order

    def events(self, first: int = 0, last: int | None = None, hand: str = "both",
               repeats: bool = False) -> list[Event]:
        """範囲（小節番号は 0 始まり・両端を含む）と手を絞ったイベント列。"""
        last = len(self.measures) - 1 if last is None else last
        staff = {"both": None, "right": 1, "left": 2}[hand]
        out, base = [], 0.0
        for i in self.play_order(repeats):
            if not first <= i <= last:
                continue
            m = self.measures[i]
            for pos in sorted(m.events):
                notes = [n for n in m.events[pos] if staff is None or n.staff == staff]
                if notes:
                    out.append(Event(base + pos, i, notes, pos in m.ornaments, pos))
            base += m.length
        return out


def read_xml(data: bytes) -> bytes:
    """.mxl（zip）なら中身を取り出し、素の MusicXML を返す。"""
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = z.namelist()
                target = None
                if "META-INF/container.xml" in names:
                    if z.getinfo("META-INF/container.xml").file_size > 100_000:
                        raise ScoreError("楽譜ファイルの形式が正しくありません。")
                    box = _parse(z.read("META-INF/container.xml"))
                    root = box.find(".//{*}rootfile")
                    target = root.get("full-path") if root is not None else None
                if target not in names:
                    target = next((n for n in names if n.lower().endswith((".xml", ".musicxml"))
                                   and not n.startswith("META-INF")), None)
                if target is None:
                    raise ScoreError("ファイルの中に楽譜が見つかりません。")
                if z.getinfo(target).file_size > MAX_XML_BYTES:
                    raise ScoreError("楽譜ファイルが大きすぎます。")
                data = z.read(target)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError) as e:
            raise ScoreError("楽譜ファイルを開けません。ファイルが壊れている可能性があります。") from e
    if len(data) > MAX_XML_BYTES:
        raise ScoreError("楽譜ファイルが大きすぎます。")
    return data


def _parse(data: bytes) -> ET.Element:
    if b"<!ENTITY" in data or b"<\x00!\x00E\x00N\x00T" in data or b"\x00<\x00!\x00E\x00N\x00T" in data:
        raise ScoreError("この楽譜ファイルは安全に読み込めません。")
    try:
        return ET.fromstring(data)
    except (ET.ParseError, ValueError, LookupError) as e:
        raise ScoreError("MusicXML として読み込めません。書き出し直してお試しください。") from e


def _num(el: ET.Element | None, path: str, default: float = 0.0) -> float:
    try:
        return float(el.findtext(path) or default) if el is not None else default
    except ValueError:
        return default


def parse(data: bytes) -> Score:
    root = _parse(read_xml(data))
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    if root.tag != "score-partwise":
        raise ScoreError("対応していない楽譜形式です。MusicXML（partwise）で書き出してください。")
    parts = root.findall("part")
    if not parts:
        raise ScoreError("楽譜にパートがありません。")
    # 大譜表のパートを優先。右手・左手が別パートの楽譜は 2 段として扱う。
    grand = [p for p in parts if any(int(_num(s, ".")) >= 2 for s in p.iter("staves"))]
    chosen = grand[:1] or (parts if len(parts) == 2 else parts[:1])

    measures: list[Measure] = []
    tempo = 0.0
    for offset, part in enumerate(chosen):
        t = _read_part(part, measures, offset)
        tempo = tempo or t
    if not any(m.events for m in measures):
        raise ScoreError("楽譜に音符がありません。")

    title = (root.findtext("work/work-title") or root.findtext("movement-title") or "").strip()
    composer = next((c.text.strip() for c in root.iter("creator")
                     if c.get("type") == "composer" and c.text), "")
    return Score(title, composer, tempo or 100.0, measures)


def _read_part(part: ET.Element, measures: list[Measure], staff_offset: int) -> float:
    div, tempo, open_ending = 1.0, 0.0, frozenset()
    for idx, mel in enumerate(part.findall("measure")):
        if idx == len(measures):
            measures.append(Measure(mel.get("number", str(idx + 1)), 0.0))
        m = measures[idx]
        pos = end = start = 0.0
        closing = False
        for el in mel:
            if el.tag == "attributes":
                div = _num(el, "divisions") or div
            elif el.tag == "backup":
                pos = max(0.0, pos - _num(el, "duration") / div)
            elif el.tag == "forward":
                pos += _num(el, "duration") / div
                end = max(end, pos)
            elif el.tag in ("direction", "sound"):
                sound = el if el.tag == "sound" else el.find("sound")
                if not tempo and sound is not None:
                    try:
                        tempo = float(sound.get("tempo") or 0)
                    except ValueError:
                        pass
                metro = el.find(".//metronome")
                if not tempo and metro is not None:
                    unit = {"half": 2.0, "quarter": 1.0, "eighth": 0.5}.get(
                        metro.findtext("beat-unit") or "", 1.0)
                    if metro.find("beat-unit-dot") is not None:
                        unit *= 1.5
                    tempo = _num(metro, "per-minute") * unit
            elif el.tag == "barline":
                rep = el.find("repeat")
                if rep is not None:
                    if rep.get("direction") == "forward":
                        m.repeat_start = True
                    else:
                        times = rep.get("times") or "2"
                        m.repeat_end = min(int(times), 8) if times.isdigit() else 2
                ending = el.find("ending")
                if ending is not None:
                    if ending.get("type") == "start":
                        open_ending = frozenset(
                            int(x) for x in (ending.get("number") or "1").replace(" ", ",").split(",")
                            if x.isdigit())
                    else:
                        closing = True
            elif el.tag == "note":
                if el.find("grace") is not None:
                    m.ornaments.add(round(pos, 4))
                    continue
                dur = _num(el, "duration") / div
                if el.find("chord") is not None:
                    at = start
                else:
                    at = start = pos
                    pos += dur
                    end = max(end, pos)
                pitch = el.find("pitch")
                if pitch is None or el.find("cue") is not None or pitch.findtext("step") not in STEP:
                    continue
                if any(t.get("type") == "stop" for t in el.findall("tie")):
                    continue  # タイの後ろ側は弾き直さない
                key = round(at, 4)
                if el.find("notations/ornaments") is not None or \
                        el.find("notations/arpeggiate") is not None:
                    m.ornaments.add(key)
                midi = int((_num(pitch, "octave") + 1) * 12 + STEP[pitch.findtext("step")]
                           + _num(pitch, "alter"))
                staff = min(2, int(_num(el, "staff", 1)) + staff_offset)
                bucket = m.events.setdefault(key, [])
                if 21 <= midi <= 108 and all(n.midi != midi for n in bucket):
                    bucket.append(Note(midi, staff, dur))
        m.length = max(m.length, end)
        m.events = {k: v for k, v in m.events.items() if v}
        if open_ending:
            m.endings = open_ending
        if closing:
            open_ending = frozenset()
    return tempo

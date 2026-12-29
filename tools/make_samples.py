"""サンプル楽譜（著作権の切れた曲）を MusicXML で書き出す。

使い方: python tools/make_samples.py
"""
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "app" / "samples"
TYPES = {4: "whole", 3: "half.", 2: "half", 1.5: "quarter.", 1: "quarter", .5: "eighth", .25: "16th"}

# 書式: 小節を | で区切る。音は「音名+オクターブ:長さ」、和音は + でつなぐ。長さ省略 = 1 拍。
SONGS = {
    "twinkle": dict(
        title="きらきら星", composer="フランス民謡", tempo=92, beats=4, fifths=0,
        rh="C4 C4 G4 G4 | A4 A4 G4:2 | F4 F4 E4 E4 | D4 D4 C4:2 |"
           "G4 G4 F4 F4 | E4 E4 D4:2 | G4 G4 F4 F4 | E4 E4 D4:2 |"
           "C4 C4 G4 G4 | A4 A4 G4:2 | F4 F4 E4 E4 | D4 D4 C4:2",
        lh="C3:2 E3:2 | F3:2 E3:2 | D3:2 C3:2 | G2:2 C3:2 |"
           "E3:2 D3:2 | C3:2 G2:2 | E3:2 D3:2 | C3:2 G2:2 |"
           "C3:2 E3:2 | F3:2 E3:2 | D3:2 C3:2 | G2:2 C3:2"),
    "ode": dict(
        title="よろこびの歌", composer="L. v. ベートーヴェン", tempo=100, beats=4, fifths=0,
        rh="E4 E4 F4 G4 | G4 F4 E4 D4 | C4 C4 D4 E4 | E4:1.5 D4:.5 D4:2 |"
           "E4 E4 F4 G4 | G4 F4 E4 D4 | C4 C4 D4 E4 | D4:1.5 C4:.5 C4:2",
        lh="C3+E3+G3:4 | G2+B2+F3:4 | C3+E3+G3:4 | G2+D3+F3:4 |"
           "C3+E3+G3:4 | G2+B2+F3:4 | C3+E3+G3:4 | G2+F3:2 C3+E3:2"),
    "minuet": dict(
        title="メヌエット ト長調", composer="C. ペツォールト", tempo=112, beats=3, fifths=1,
        rh="D5 G4:.5 A4:.5 B4:.5 C5:.5 | D5 G4 G4 | E5 C5:.5 D5:.5 E5:.5 F#5:.5 | G5 G4 G4 |"
           "C5 D5:.5 C5:.5 B4:.5 A4:.5 | B4 C5:.5 B4:.5 A4:.5 G4:.5 | F#4 G4:.5 A4:.5 B4:.5 G4:.5 | A4:3 |"
           "D5 G4:.5 A4:.5 B4:.5 C5:.5 | D5 G4 G4 | E5 C5:.5 D5:.5 E5:.5 F#5:.5 | G5 G4 G4 |"
           "C5 D5:.5 C5:.5 B4:.5 A4:.5 | B4 C5:.5 B4:.5 A4:.5 G4:.5 | A4 B4:.5 A4:.5 G4:.5 F#4:.5 | G4:3",
        lh="G3+B3+D4:2 A3 | B3:3 | C4:3 | B3:3 | A3:3 | G3:3 | D4 B3 G3 | D4 D3:.5 C4:.5 B3:.5 A3:.5 |"
           "B3:2 A3 | G3 B3 G3 | C4:3 | B3 C4:.5 B3:.5 A3:.5 G3:.5 |"
           "A3:2 F#3 | G3:2 B3 | C4 D4 D3 | G3:2 G2"),
}


def notes(bar, staff):
    out, total = [], 0
    for tok in bar.split():
        names, _, d = tok.partition(":")
        d = float(d or 1)
        total += d
        for i, n in enumerate(names.split("+")):
            typ = TYPES[d]
            out.append(
                "<note>" + ("<chord/>" if i else "") +
                f"<pitch><step>{n[0]}</step>{'<alter>1</alter>' if '#' in n else ''}"
                f"<octave>{n[-1]}</octave></pitch><duration>{int(d * 4)}</duration>"
                f"<voice>{staff}</voice><type>{typ.rstrip('.')}</type>"
                f"{'<dot/>' if typ.endswith('.') else ''}<staff>{staff}</staff></note>")
    return "".join(out), total


def build(s):
    rh, lh = s["rh"].split("|"), s["lh"].split("|")
    assert len(rh) == len(lh)
    bars = []
    for i, (r, l) in enumerate(zip(rh, lh)):
        (rx, rt), (lx, lt) = notes(r, 1), notes(l, 2)
        assert rt == lt == s["beats"], (s["title"], i + 1, rt, lt)
        head = "" if i else (
            f"<attributes><divisions>4</divisions><key><fifths>{s['fifths']}</fifths></key>"
            f"<time><beats>{s['beats']}</beats><beat-type>4</beat-type></time><staves>2</staves>"
            "<clef number=\"1\"><sign>G</sign><line>2</line></clef>"
            "<clef number=\"2\"><sign>F</sign><line>4</line></clef></attributes>"
            "<direction placement=\"above\"><direction-type><metronome><beat-unit>quarter</beat-unit>"
            f"<per-minute>{s['tempo']}</per-minute></metronome></direction-type>"
            f"<sound tempo=\"{s['tempo']}\"/></direction>")
        bars.append(f'<measure number="{i + 1}">{head}{rx}<backup><duration>{int(rt * 4)}</duration>'
                    f'</backup>{lx}</measure>')
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<score-partwise version="3.1">'
            f"<work><work-title>{s['title']}</work-title></work><identification>"
            f"<creator type=\"composer\">{s['composer']}</creator></identification>"
            '<part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>'
            '<part id="P1">\n' + "\n".join(bars) + "\n</part></score-partwise>\n")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for key, song in SONGS.items():
        (OUT / f"{key}.musicxml").write_text(build(song), encoding="utf-8")

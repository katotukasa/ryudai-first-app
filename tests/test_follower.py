"""録音中に楽譜を追いかける部分（app/static/follower.js）を、Node で動かして確かめる。"""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from scipy.signal import resample_poly

from tests.synth import load, play

JS = Path(__file__).resolve().parent.parent / "app" / "static" / "follower.js"
RUN = """
import fs from "fs";
const { Follower } = await import(process.argv[1]);
const events = JSON.parse(fs.readFileSync(process.argv[2])), b = fs.readFileSync(process.argv[3]);
const x = new Float32Array(b.buffer.slice(b.byteOffset, b.byteOffset + b.length)), f = new Follower(44100, events, process.argv[4]);
const at = [], marks = {};
for (let i = 0; i + 1024 <= x.length; i += 1024) {
  const r = f.push(x.subarray(i, i + 1024));
  if (r) { at.push([i / 44100, r.at]); for (const [e, hits, wrong] of r.marks) marks[e] = [hits, wrong]; }
}
console.log(JSON.stringify({ at, marks }));
"""


@pytest.fixture
def follow(tmp_path):
    if not shutil.which("node"):
        pytest.skip("node がありません")

    def run(events, notes, bpm, way="back"):
        x = np.frombuffer(play(notes, bpm, lead=.8)[44:], "<i2").astype(np.float32) / 32768
        resample_poly(x, 2, 1).astype("<f4").tofile(tmp_path / "a.f32")
        (tmp_path / "e.json").write_text(json.dumps(
            [[e.beat, e.measure, e.pos, 0, [[n.midi, n.staff, n.dur] for n in e.notes]] for e in events]))
        out = subprocess.run(["node", "--input-type=module", "-e", RUN, JS.as_uri(), str(tmp_path / "e.json"),
                              str(tmp_path / "a.f32"), way], capture_output=True, text=True, check=True, timeout=60)
        return json.loads(out.stdout)
    return run


def where(r, t):
    return min(r["at"], key=lambda p: abs(p[0] - t))[1]


def test_follows_the_player_and_marks_a_wrong_note(follow):
    ev = load("minuet").events(0, 7)
    k = 26
    r = follow(ev, [(e.beat, n.dur, n.midi + 2 * (i == k and n.staff == 1)) for i, e in enumerate(ev) for n in e.notes], 90)
    for i in (5, 15, 30):
        assert where(r, .8 + ev[i].beat * 60 / 90 + .35) == i
    i = next(i for i, n in enumerate(ev[k].notes) if n.staff == 1)
    assert r["marks"][str(k)][0][i] == 0
    assert sum(h == 0 for hits, _ in r["marks"].values() for h in hits) <= 3


def test_goes_back_when_bars_are_played_again(follow):
    ev = load("minuet").events(0, 7)
    b, c = (next(i for i, e in enumerate(ev) if e.measure == m) for m in (3, 5))  # 5 小節まで弾いて、4 小節目から弾き直す
    shift = ev[c].beat - ev[b].beat + 1
    notes = [(e.beat, n.dur, n.midi) for e in ev[:c] for n in e.notes]
    notes += [(e.beat + shift, n.dur, n.midi) for e in ev[b:] for n in e.notes]
    r = follow(ev, notes, 90)
    for i in (c + 2, len(ev) - 2):
        assert where(r, .8 + (ev[i].beat + shift) * 60 / 90 + .35) == i
    t = .8 + (ev[b + 4].beat + shift) * 60 / 90 + .35
    assert where(r, t) == b + 4


def test_waits_for_the_right_note(follow):
    ev = load("twinkle").events(0, 3, "right")
    notes = [(e.beat, n.dur, n.midi) for e in ev[:5] for n in e.notes]
    notes += [(ev[5].beat + i, 1, p) for i, p in enumerate((66, 71, 66))]  # 次の音ではない音を 3 回
    r = follow(ev, notes, 80, "wait")
    assert r["at"][-1][1] <= 5

import json

import numpy as np
import pytest

from app import analysis, score as sc
from tests.synth import SR, load, notes_of, play, to_wav


def test_accurate_playing_scores_high():
    s = load("minuet")
    r = analysis.analyze(play(notes_of(s.events()), 100), s)
    assert r["ok"] and r["scores"]["total"] >= 93
    assert abs(r["bpm"] - 100) <= 3
    assert len(r["measures"]) == 16 and r["restarts"] == 0


def test_wrong_notes_are_located():
    s = load("ode")
    ev = s.events()
    played = notes_of(ev)
    k = next(i for i, (b, _, p) in enumerate(played) if b == 9 and p == 60)  # 3 小節目のド
    played[k] = (played[k][0], played[k][1], 65)
    r = analysis.analyze(play(played, 90), s)
    bar = r["measures"][2]
    assert "ド" in bar["missed"] and "ファ" in bar["extra"]
    assert bar["pitch"] < min(r["measures"][i]["pitch"] for i in (0, 1, 4, 5))


def test_uneven_rhythm_lowers_only_rhythm():
    s = load("twinkle")
    ev = s.events()
    rng = np.random.default_rng(3)
    wobble = {e.beat: rng.uniform(-.28, .28) for e in ev}
    good = analysis.analyze(play(notes_of(ev), 80), s)["scores"]
    bad = analysis.analyze(play([(max(0, b + wobble[b]), d, p) for b, d, p in notes_of(ev)], 80), s)["scores"]
    assert bad["rhythm"] < good["rhythm"] - 25
    assert bad["pitch"] > 85


def test_restart_is_counted_and_not_punished_as_wrong_notes():
    s = load("minuet")
    ev = s.events()
    head = [e for e in ev if e.beat < 12]
    tail = [e for e in ev if e.beat >= 6]
    r = analysis.analyze(play(notes_of(head) + notes_of(tail, shift=7), 100), s)
    assert r["restarts"] == 1
    assert r["scores"]["pitch"] >= 90
    assert r["scores"]["flow"] < 100


def test_stopping_midway_reports_only_played_measures():
    s = load("minuet")
    r = analysis.analyze(play(notes_of([e for e in s.events() if e.measure < 6]), 100), s)
    assert r["ok"] and [m["i"] for m in r["measures"]] == list(range(6))
    assert r["scores"]["pitch"] >= 90


def test_range_and_single_hand():
    s = load("minuet")
    ev = s.events(4, 9, "right")
    r = analysis.analyze(play(notes_of(ev), 100), s, 4, 9, "right")
    assert r["scores"]["total"] >= 90 and r["scores"]["chord"] is None
    assert [m["i"] for m in r["measures"]] == list(range(4, 10))
    # 右手だけの演奏を両手として採点すれば、左手の音が抜けとして出る
    both = analysis.analyze(play(notes_of(ev), 100), s, 4, 9, "both")
    assert both["scores"]["pitch"] < r["scores"]["pitch"] - 10


@pytest.mark.parametrize("make", [
    lambda: to_wav(np.zeros(SR * 5)),
    lambda: to_wav(np.random.default_rng(0).normal(size=SR * 8) * .1),
    lambda: play(notes_of(load("ode").events()), 100),
])
def test_unrelated_audio_is_not_scored(make):
    r = analysis.analyze(make(), load("minuet"))
    assert not r["ok"] and r["reason"] and "scores" not in r


def test_other_sample_rate_and_tuning():
    s = load("ode")
    x = np.frombuffer(play(notes_of(s.events()), 100)[44:], "<i2") / 32768
    # 22050 → 21700 と名乗ると、約 -28 セント低いピアノになる
    r = analysis.analyze(to_wav(x, 21700), s)
    assert r["scores"]["pitch"] >= 93 and -40 < r["tuning_cents"] < -15


def test_broken_audio():
    for data in (b"", b"RIFFxxxxWAVE", to_wav(np.zeros(100))):
        with pytest.raises(analysis.AudioError):
            analysis.load_wav(data)


def _long():
    """見本の曲を移調しながらつないだ、180 小節の曲。"""
    from dataclasses import replace

    class Long:
        tempo, ev = 100, []

        def events(self, first=0, last=None, hand="both", repeats=False):
            return self.ev
    s, beat, bar = Long(), 0, 0
    s.ev = []
    for up in (0, 2, -3, 5, -1):
        for name in ("minuet", "ode", "twinkle"):
            s.ev += [replace(e, beat=e.beat + beat, measure=e.measure + bar, notes=[replace(n, midi=n.midi + up) for n in e.notes])
                     for e in load(name).events()]
            beat, bar = s.ev[-1].beat + 4, s.ev[-1].measure + 1
    return s


@pytest.mark.parametrize("bars", [2, 8])
def test_stopping_early_in_a_long_piece_is_scored(bars):
    s = _long()
    r = analysis.analyze(play(notes_of([e for e in s.events() if e.measure < bars]), 92), s)
    assert r["ok"] and r["stopped"] == bars - 1 and r["scores"]["total"] >= 90
    assert [m["i"] for m in r["measures"]] == list(range(bars))


@pytest.mark.parametrize("how", ["wrong", "retry"])
def test_stumbling_before_stopping_does_not_reach_further(how):
    s = load("minuet")
    ev = [e for e in s.events() if e.measure < 8]
    played, end = notes_of(ev), ev[-1].beat
    if how == "wrong":  # 違う音を探ってから止める
        played += [(end + 1.5 + i, .8, p) for i, p in enumerate((61, 70, 58, 66))]
    else:  # 最後の小節を 3 回弾き直して止める
        bar = [e for e in ev if e.measure == 7]
        for k in (1, 2, 3):
            played += notes_of(bar, shift=k * (end - bar[0].beat + 2))
    r = analysis.analyze(play(played, 92), s)
    assert r["ok"] and r["stopped"] in (7, 8) and r["scores"]["total"] >= 80  # 次の小節に 1 音かかるのは許す


def test_finished_performance_is_not_called_stopped():
    s = load("ode")
    assert analysis.analyze(play(notes_of(s.events()), 90), s)["stopped"] is None


def test_other_music_is_not_scored_as_the_start_of_a_long_piece():
    s = _long()
    s.ev = [e for e in s.ev if e.measure >= 40]
    r = analysis.analyze(play([(i * .5, .45, p) for i, p in enumerate((61, 75, 58, 66, 80, 53, 71, 64) * 4)], 92), s)
    assert not r["ok"]


def test_marks_name_each_note_and_the_wrong_key():
    s = load("minuet")
    ev = s.events()
    k = 26  # 右手の 1 音を、2 半音高く弾く
    target = next(n for n in ev[k].notes if n.staff == 1)
    played = [(e.beat, n.dur, n.midi + 2 * (i == k and n is target)) for i, e in enumerate(ev) for n in e.notes]
    marks = analysis.analyze(play(played, 90), s)["marks"]
    at = [ev[k].measure, ev[k].pos, 1]
    assert [*at, target.midi, 0] in marks["notes"]
    assert [*at, target.midi + 2] in marks["wrong"]
    assert sum(not m[4] for m in marks["notes"]) <= 4
    assert len(marks["notes"]) == sum(len(e.notes) for e in ev)
    json.dumps(marks)

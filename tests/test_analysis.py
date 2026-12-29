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

import io
import zipfile

import pytest

from app import score as sc
from tests.synth import SAMPLES, load


def doc(measures, parts=None):
    parts = parts or [measures]
    return ("<?xml version='1.0'?><score-partwise><part-list/>" + "".join(
        f"<part id='P{i}'>{m}</part>" for i, m in enumerate(parts)) + "</score-partwise>").encode()


def n(step, dur=1, extra=""):
    return f"<note>{extra}<pitch><step>{step}</step><octave>4</octave></pitch><duration>{dur}</duration></note>"


def m(body, i=1):
    return f"<measure number='{i}'><attributes><divisions>1</divisions></attributes>{body}</measure>"


def test_samples():
    s = load("minuet")
    assert s.title == "メヌエット ト長調" and s.tempo == 112 and len(s.measures) == 16
    assert s.staves == [1, 2]
    first = s.events()[0]
    assert sorted(x.midi for x in first.notes) == [55, 59, 62, 74]
    assert {x.staff for x in s.events(hand="left")[0].notes} == {2}


def test_mxl_container():
    xml = (SAMPLES / "ode.musicxml").read_bytes()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("META-INF/container.xml",
                   "<container><rootfiles><rootfile full-path='x/ode.xml'/></rootfiles></container>")
        z.writestr("x/ode.xml", xml)
    assert sc.read_xml(buf.getvalue()) == xml


def test_ties_grace_and_chords():
    tie = m(n("C", 4)[:-7] + "<tie type='start'/></note>") + \
        m(n("C", 2)[:-7] + "<tie type='stop'/></note>" + n("D") + n("F", 1, "<chord/>") + n("E", 0, "<grace/>") + n("G"))
    ev = sc.parse(doc(tie)).events()
    assert [(e.beat, sorted(x.midi for x in e.notes), e.ornament) for e in ev] == [
        (0, [60], False), (6, [62, 65], False), (7, [67], True)]


def test_repeats_with_endings():
    body = m(n("C")) + \
        m("<barline><ending number='1' type='start'/></barline>" + n("D") +
          "<barline><ending number='1' type='stop'/><repeat direction='backward'/></barline>") + \
        m("<barline><ending number='2' type='start'/></barline>" + n("E") +
          "<barline><ending number='2' type='stop'/></barline>") + m(n("F"))
    s = sc.parse(doc(body))
    assert s.play_order(True) == [0, 1, 0, 2, 3]
    assert s.play_order(False) == [0, 2, 3]


def test_two_single_staff_parts_become_two_hands():
    s = sc.parse(doc(None, [m(n("C")), m(n("E"))]))
    assert {(x.midi, x.staff) for x in s.events()[0].notes} == {(60, 1), (64, 2)}


@pytest.mark.parametrize("bad", [
    b"", b"hello", b"PK\x03\x04broken", b"<score-timewise/>", b"<score-partwise/>",
    b"<!DOCTYPE a [<!ENTITY x 'y'>]><score-partwise/>",
    doc(m("<note><rest/><duration>4</duration></note>")),
])
def test_bad_files(bad):
    with pytest.raises(sc.ScoreError):
        sc.parse(bad)

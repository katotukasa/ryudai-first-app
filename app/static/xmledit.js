// MusicXML を直接書き換える編集の中核。画面には触れない。
// 変えた音符だけを書き換え、強弱・スラー・歌詞など、ほかの記号はそのまま残す。
export class EditError extends Error {}

const TYPES = [["whole", 4], ["half", 2], ["quarter", 1], ["eighth", .5], ["16th", .25], ["32nd", .125]];
const STEPS = "CDEFGAB", SEMI = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
// note の子要素は、この順でないと正しい MusicXML にならない
const INFO = ["footnote", "level", "divisions", "key", "time", "staves", "part-symbol", "instruments", "clef", "staff-details", "transpose", "directive", "measure-style"];
const ORDER = ["grace", "cue", "chord", "pitch", "unpitched", "rest", "duration", "tie", "instrument", "footnote", "level", "voice", "type", "dot",
  "accidental", "time-modification", "stem", "notehead", "notehead-text", "staff", "beam", "notations", "lyric", "play"];

const kid = (el, tag) => { for (const c of el.children) if (c.localName === tag) return c; return null; };
const kids = (el, tag) => [...el.children].filter((c) => c.localName === tag);
const text = (el, tag) => kid(el, tag)?.textContent.trim();
const num = (el, tag) => +(text(el, tag) || 0);
const drop = (el, ...tags) => [...el.children].forEach((c) => tags.includes(c.localName) && c.remove());

export const midi = (p) => 12 * (p.octave + 1) + SEMI[p.step] + p.alter;
export const pitchOf = (note) => {
  const p = kid(note, "pitch");
  return p && { step: text(p, "step"), alter: num(p, "alter"), octave: num(p, "octave") };
};
export const same = (a, b) => a && b && a.step === b.step && a.alter === b.alter && a.octave === b.octave;

export class ScoreDoc {
  constructor(xml) {
    this.past = [];
    this.future = [];
    this.read(xml);
    this.tidy();
  }

  read(xml) {
    this.doc = new DOMParser().parseFromString(xml, "application/xml");
    this.root = this.doc.documentElement;
    if (this.root.localName !== "score-partwise") throw new EditError("この楽譜は、ここでは編集できません。");
    this.parts = kids(this.root, "part");
    this.index();
  }

  toString() {
    const s = new XMLSerializer().serializeToString(this.doc);
    return s.startsWith("<?xml") ? s : `<?xml version="1.0" encoding="UTF-8"?>\n${s}`;
  }

  make(tag, value, attrs = {}) {
    const el = this.doc.createElementNS(this.root.namespaceURI, tag);
    if (value != null) el.textContent = value;
    for (const k in attrs) el.setAttribute(k, attrs[k]);
    return el;
  }

  put(note, el) {
    const at = ORDER.indexOf(el.localName);
    const next = [...note.children].find((c) => ORDER.indexOf(c.localName) > at);
    next ? next.before(el) : note.append(el);
  }

  // 全パートを読み、編集できる音符・休符（events）と小節（bars）の一覧を作る
  index() {
    this.events = [];
    this.bars = [];
    let base = 0;
    this.parts.forEach((part, pi) => {
      let div = 1, beats = 4, fifths = 0, staves = 1;
      kids(part, "measure").forEach((el, m) => {
        let pos = 0, end = 0, last = null;
        const bar = this.bars[m] ??= { m, number: el.getAttribute("number") || String(m + 1), parts: [], quarters: 0 };
        const info = bar.parts[pi] = { el, part: pi, base, len: 0, cap: 0, div, fifths };
        for (const c of el.children) {
          const t = c.localName;
          if (t === "attributes") {
            div = num(c, "divisions") || div;
            staves = Math.max(staves, num(c, "staves"));
            const time = kid(c, "time"), key = kid(c, "key");
            if (time && kid(time, "beats")) beats = text(time, "beats").split("+").reduce((a, b) => a + +b, 0) * 4 / (num(time, "beat-type") || 4);
            if (key) fifths = num(key, "fifths");
            if (pos === 0) Object.assign(info, { div, fifths });
          } else if (t === "backup") { pos -= num(c, "duration"); last = null; }
          else if (t === "forward") { pos += num(c, "duration"); last = null; }
          else if (t === "note") {
            const d = num(c, "duration");
            if (kid(c, "grace") || kid(c, "cue")) { if (!kid(c, "grace") && !kid(c, "chord")) pos += d; continue; }
            const lst = num(c, "staff") || 1;
            staves = Math.max(staves, lst);
            if (kid(c, "chord") && last) { last.notes.push(c); continue; }
            last = { m, part: pi, lst, staff: base + lst - 1, voice: text(c, "voice") || "1", pos, dur: d, div, at: pos / div, notes: [c],
              rest: !kid(c, "pitch"), tuplet: !!kid(c, "time-modification"), hidden: c.getAttribute("print-object") === "no" };
            this.events.push(last);
            pos += d;
          }
          end = Math.max(end, pos);
        }
        info.len = end;
        info.time = beats * div;
        info.cap = el.getAttribute("implicit") === "yes" && end ? end : Math.max(end, beats * div);
        info.end = pos;
        info.after = div;
        bar.quarters = Math.max(bar.quarters, (end || beats * div) / div);
      });
      part.staves = staves;
      base += staves;
    });
    this.staves = base;
    this.events.sort((a, b) => a.m - b.m || a.staff - b.staff || (parseInt(a.voice) || 0) - (parseInt(b.voice) || 0) || a.at - b.at);
  }

  // 16 分音符や付点まで割り切れるよう時間の単位を細かくし、何も書かれていない段に全休符を置く
  tidy() {
    const divs = [...this.root.getElementsByTagNameNS("*", "divisions")].map((d) => +d.textContent);
    let k = 1;
    while (divs.some((d) => (d * k) % 8)) k *= 2;
    this.refine(k);
    const used = new Set(this.events.map((e) => `${e.m}/${e.staff}`));
    for (const bar of this.bars) for (const info of bar.parts.filter(Boolean))
      for (let s = 1; s <= this.parts[info.part].staves; s++)
        if (!used.has(`${bar.m}/${info.base + s - 1}`)) { this.layer(info, s); this.index(); }
  }

  refine(k) {
    if (k > 1) for (const t of ["divisions", "duration", "offset"])
      for (const el of this.root.getElementsByTagNameNS("*", t)) if (Number.isFinite(+el.textContent)) el.textContent = String(+el.textContent * k);
    this.index();
  }

  layer(info, lst) {
    info = this.bars[this.bars.findIndex((b) => b.parts[info.part]?.el === info.el)].parts[info.part];
    const voices = new Set(kids(info.el, "note").map((n) => text(n, "voice") || "1"));
    let v = (lst - 1) * 4 + 1;
    while (voices.has(String(v))) v++;
    const dur = info.len || info.time;
    const add = [];
    if (info.end > 0) { const b = this.make("backup"); b.append(this.make("duration", info.end)); add.push(b); }
    const n = this.make("note");
    this.put(n, this.make("rest", null, { measure: "yes" }));
    this.put(n, this.make("duration", dur));
    this.put(n, this.make("voice", v));
    this.put(n, this.make("staff", lst));
    add.push(n);
    // 小節の右端の線は最後に置く
    const tail = kids(info.el, "barline").find((b) => b.getAttribute("location") !== "left" && !b.nextElementSibling);
    tail ? tail.before(...add) : info.el.append(...add);
    return String(v);
  }

  // ---------- 取り消し ----------
  edit(fn) {
    const before = this.toString();
    try {
      const r = fn();
      this.index();
      this.past.push(before);
      if (this.past.length > 60) this.past.shift();
      this.future = [];
      return r;
    } catch (e) {
      this.read(before);
      throw e;
    }
  }
  undo() { if (this.past.length) { this.future.push(this.toString()); this.read(this.past.pop()); } }
  redo() { if (this.future.length) { this.past.push(this.toString()); this.read(this.future.pop()); } }

  // ---------- 調べる ----------
  find(key) {
    return key && (this.events.find((e) => e.m === key.m && e.staff === key.staff && e.voice === key.voice && Math.abs(e.at - key.at) < 1e-6)
      || this.events.findLast((e) => e.m === key.m && e.staff === key.staff && e.voice === key.voice && e.at <= key.at)
      || this.events.find((e) => e.m === Math.min(key.m, this.bars.length - 1) && e.staff === key.staff));
  }
  info(ev) { return this.bars[ev.m].parts[ev.part]; }
  step(ev, dir) {
    const list = this.events.filter((e) => e.staff === ev.staff && (e.voice === ev.voice || e.m !== ev.m));
    const lead = list.filter((e) => e.m === ev.m || e.voice === ev.voice || !list.some((o) => o.m === e.m && o.voice === ev.voice));
    return lead[lead.indexOf(ev) + dir] || null;
  }
  length(ev) {
    const n = ev.notes[0], type = text(n, "type");
    if (ev.tuplet && type) return { type, dots: kids(n, "dot").length };
    const q = ev.dur / ev.div;
    for (const [t, v] of TYPES) for (const dots of [0, 1, 2]) if (Math.abs(q - v * (2 - .5 ** dots)) < 1e-6) return { type: t, dots };
    return { type: type || null, dots: 0 };
  }

  // ---------- 音の高さ ----------
  setPitch(ev, i, p) {
    const n = ev.notes[i];
    if (midi(p) < 21 || midi(p) > 108) throw new EditError("ピアノの鍵盤の外の音です。");
    if (ev.notes.some((o, j) => j !== i && same(pitchOf(o), p))) throw new EditError("その音は、もう和音に入っています。");
    this.untie(ev, n);
    drop(n, "accidental", "stem", "pitch");
    this.put(n, this.pitch(p));
  }
  pitch(p) {
    const el = this.make("pitch");
    el.append(this.make("step", p.step));
    if (p.alter) el.append(this.make("alter", p.alter));
    el.append(this.make("octave", p.octave));
    return el;
  }
  // 音階で dir 段動かす。調号のある音は、調号のとおりにする
  shift(ev, i, dir) {
    const p = pitchOf(ev.notes[i]), n = p.octave * 7 + STEPS.indexOf(p.step) + dir;
    const step = STEPS[((n % 7) + 7) % 7];
    this.setPitch(ev, i, { step, octave: Math.floor(n / 7), alter: Math.abs(dir) === 7 ? p.alter : this.keyAlter(ev, step) });
  }
  keyAlter(ev, step) {
    const f = this.info(ev).fifths;
    return f > 0 ? +("FCGDAEB".indexOf(step) < f) : f < 0 ? -("BEADGCF".indexOf(step) < -f) : 0;
  }
  // 鍵盤の番号を、調に合った書き方の音にする
  spell(ev, key) {
    const f = this.info(ev).fifths, out = [];
    for (const step of STEPS) for (const alter of [0, 1, -1]) {
      const r = key - SEMI[step] - alter;
      if (r % 12 === 0) out.push({ step, alter, octave: r / 12 - 1 });
    }
    const cost = (p) => p.alter === this.keyAlter(ev, p.step) ? 0 : p.alter === 0 ? 1 : (f < 0 ? p.alter < 0 : p.alter > 0) ? 2 : 3;
    return out.sort((a, b) => cost(a) - cost(b))[0];
  }

  // 休符を音符にする。len があれば、その長さにする（入らないときは休符の長さのまま）
  write(ev, p, len) {
    if (midi(p) < 21 || midi(p) > 108) throw new EditError("ピアノの鍵盤の外の音です。");
    const room = ev.dur, want = len && this.ticks(ev, len);
    let l = want && want <= room && !ev.tuplet ? len : this.length(ev);
    if (!l.type || !ev.tuplet && this.ticks(ev, l) !== ev.dur && l !== len) l = this.biggest(ev);
    if (!ev.tuplet) this.setLength(ev, l);
    const n = ev.notes[0];
    n.removeAttribute("print-object");
    drop(n, "rest");
    this.put(n, this.pitch(p));
  }
  biggest(ev) {
    for (const [type] of TYPES) for (const dots of [1, 0]) if (this.ticks(ev, { type, dots }) <= ev.dur) return { type, dots };
    throw new EditError("この休符には音を入れられません。");
  }
  addToChord(ev, p) {
    if (midi(p) < 21 || midi(p) > 108) throw new EditError("ピアノの鍵盤の外の音です。");
    if (ev.notes.some((o) => same(pitchOf(o), p))) throw new EditError("その音は、もう和音に入っています。");
    const src = ev.notes[0], n = this.make("note");
    this.put(n, this.make("chord"));
    this.put(n, this.pitch(p));
    for (const t of ["duration", "voice", "type", "dot", "time-modification", "staff"]) for (const c of kids(src, t)) this.put(n, c.cloneNode(true));
    ev.notes.at(-1).after(n);
    ev.notes.forEach((o) => drop(o, "stem"));
  }

  // ---------- 長さ ----------
  ticks(ev, { type, dots }) { return ev.div * TYPES.find(([t]) => t === type)[1] * (2 - .5 ** dots); }

  rests(pos, dur, ev) {
    const out = [];
    while (dur > 0) {
      const hit = TYPES.find(([, q]) => { const d = q * ev.div; return d <= dur && Number.isInteger(d) && pos % d === 0; });
      if (!hit) throw new EditError("連符のある所は、長さを変えられません。");
      const d = hit[1] * ev.div, n = this.make("note");
      this.put(n, this.make("rest"));
      this.put(n, this.make("duration", d));
      this.put(n, this.make("voice", ev.voice));
      this.put(n, this.make("type", hit[0]));
      if (kid(ev.notes[0], "staff")) this.put(n, this.make("staff", ev.lst));
      out.push(n);
      pos += d;
      dur -= d;
    }
    return out;
  }

  setLength(ev, len) {
    if (ev.tuplet) throw new EditError("連符の音は、長さを変えられません。");
    const want = this.ticks(ev, len), info = this.info(ev), end = ev.pos + want;
    if (!Number.isInteger(want)) throw new EditError("この長さには変えられません。");
    if (end > info.cap) throw new EditError("小節からはみ出す長さです。");
    const later = this.events.filter((e) => e.m === ev.m && e.part === ev.part && e.voice === ev.voice && e.pos > ev.pos).sort((a, b) => a.pos - b.pos);
    const eaten = later.filter((e) => e.pos < end);
    if (eaten.some((e) => e.tuplet)) throw new EditError("次の連符に重なるため、長くできません。");
    const stop = eaten.length ? eaten.at(-1).pos + eaten.at(-1).dur : ev.pos + ev.dur;
    if (eaten.length) {
      const last = eaten.at(-1).notes.at(-1), graces = [];
      for (let el = ev.notes.at(-1).nextElementSibling; el && el !== last; el = el.nextElementSibling) {
        if (el.localName === "backup" || el.localName === "forward" || el.localName === "note" && (text(el, "voice") || "1") !== ev.voice)
          throw new EditError("声部が入り組んでいるため、ここでは長さを変えられません。");
        if (kid(el, "grace")) graces.push(el);
      }
      for (const e of eaten) for (const n of e.notes) { this.untie(e, n); this.unslur(n); n.remove(); }
      graces.forEach((g) => { this.unslur(g); g.remove(); });
    }
    if (want !== ev.dur) for (const n of ev.notes) this.untie(ev, n, "start");
    const fill = stop > end ? this.rests(end, stop - end, ev) : [];
    ev.notes.at(-1).after(...fill);
    if (end > stop) { // 声部の終わりより先へ伸ばしたら、戻る量もふやす
      let el = ev.notes.at(-1).nextElementSibling;
      while (el && !["backup", "forward", "note"].includes(el.localName)) el = el.nextElementSibling;
      if (el?.localName === "backup") kid(el, "duration").textContent = String(num(el, "duration") + end - stop);
      else if (el) throw new EditError("声部が入り組んでいるため、ここでは長さを変えられません。");
    }
    for (const n of ev.notes) {
      drop(n, "duration", "type", "dot");
      kid(n, "rest")?.removeAttribute("measure");
      this.put(n, this.make("duration", want));
      this.put(n, this.make("type", len.type));
      for (let i = 0; i < len.dots; i++) this.put(n, this.make("dot"));
    }
    this.unbeam(ev);
  }

  // ---------- 消す ----------
  remove(ev, i) {
    if (ev.rest) throw new EditError("ここは休符です。長さを変えるか、鍵盤で音を入れてください。");
    const n = ev.notes[i];
    this.untie(ev, n);
    if (ev.notes.length > 1) {
      const next = ev.notes[i === 0 ? 1 : 0];
      if (i === 0) {
        drop(next, "chord");
        const mine = kid(n, "notations"), theirs = kid(next, "notations");
        if (mine) theirs ? theirs.append(...mine.children) : this.put(next, mine);
        for (const t of ["beam", "lyric"]) if (!kid(next, t)) for (const c of kids(n, t)) this.put(next, c);
      }
      n.remove();
      return;
    }
    this.unslur(n);
    drop(n, "pitch", "unpitched", "accidental", "stem", "notehead", "lyric", "tie");
    const notations = kid(n, "notations");
    if (notations) {
      [...notations.children].forEach((c) => c.localName !== "tuplet" && c.remove());
      if (!notations.children.length) notations.remove();
    }
    this.put(n, this.make("rest"));
    this.unbeam(ev);
  }

  unbeam(ev) {
    for (const e of this.events) if (e.m === ev.m && e.part === ev.part && e.voice === ev.voice) e.notes.forEach((n) => drop(n, "beam", "stem"));
  }

  // タイの片方が残らないよう、相手の側も外す
  untie(ev, n, only) {
    const p = pitchOf(n);
    const cut = (note, type) => {
      kids(note, "tie").forEach((t) => t.getAttribute("type") === type && t.remove());
      const box = kid(note, "notations");
      if (box) { kids(box, "tied").forEach((t) => t.getAttribute("type") === type && t.remove()); if (!box.children.length) box.remove(); }
    };
    for (const [type, other, dir] of [["start", "stop", 1], ["stop", "start", -1]]) {
      if (only && only !== type) continue;
      const box = kid(n, "notations");
      if (![...kids(n, "tie"), ...(box ? kids(box, "tied") : [])].some((t) => t.getAttribute("type") === type)) continue;
      cut(n, type);
      const line = this.events.filter((e) => e.part === ev.part && Math.abs(e.m - ev.m) < 2 && e !== ev && (dir > 0 ? e.m > ev.m || e.pos > ev.pos : e.m < ev.m || e.pos < ev.pos))
        .sort((a, b) => dir * (a.m - b.m || a.pos - b.pos));
      const mate = line.flatMap((e) => e.notes).find((o) => same(pitchOf(o), p) && kids(o, "tie").some((t) => t.getAttribute("type") === other));
      if (mate) cut(mate, other);
    }
  }
  unslur(n) {
    const box = kid(n, "notations");
    if (!box) return;
    const part = this.parts.find((p) => p.contains(n));
    for (const s of kids(box, "slur")) {
      const type = s.getAttribute("type"), no = s.getAttribute("number") || "1";
      const all = [...part.getElementsByTagNameNS("*", "slur")].filter((o) => (o.getAttribute("number") || "1") === no);
      const at = all.indexOf(s), mate = type === "start" ? all.slice(at + 1).find((o) => o.getAttribute("type") !== "start") : all.slice(0, at).findLast((o) => o.getAttribute("type") !== "stop");
      if (mate && mate.getAttribute("type") !== "continue") {
        const b = mate.parentNode;
        mate.remove();
        if (!b.children.length) b.remove();
      }
      s.remove();
    }
  }

  // ---------- 小節 ----------
  addVoice(ev) {
    if (new Set(this.events.filter((e) => e.m === ev.m && e.staff === ev.staff).map((e) => e.voice)).size >= 2) throw new EditError("この小節には、もう別の動きが重なっています。");
    return this.layer(this.info(ev), ev.lst);
  }
  addBar(m) {
    for (const e of this.events) if (e.m === m + 1 && e.at === 0) e.notes.forEach((n) => this.untie(e, n, "stop"));
    for (const info of this.bars[m].parts.filter(Boolean)) {
      const el = this.make("measure", null, { number: "0" });
      const time = this.timeAfter(info.part, m), staves = this.parts[info.part].staves;
      for (let s = 1; s <= staves; s++) {
        if (s > 1) { const b = this.make("backup"); b.append(this.make("duration", time)); el.append(b); }
        const n = this.make("note");
        this.put(n, this.make("rest", null, { measure: "yes" }));
        this.put(n, this.make("duration", time));
        this.put(n, this.make("voice", (s - 1) * 4 + 1));
        if (staves > 1) this.put(n, this.make("staff", s));
        el.append(n);
      }
      if (m === this.bars.length - 1) el.append(...kids(info.el, "barline").filter((b) => b.getAttribute("location") !== "left" && !kid(b, "repeat") && !kid(b, "ending")));
      info.el.after(el);
    }
    this.renumber(m + 1, 1);
  }
  timeAfter(part, m) { return this.bars[m].parts[part].time; }

  // a〜b 小節目（0 始まり、両端を含む）を消す
  removeBars(a, b = a) {
    if (b - a + 1 >= this.bars.length) throw new EditError("すべての小節は消せません。1 小節は残してください。");
    for (const e of this.events) if (e.m >= a && e.m <= b) e.notes.forEach((n) => { this.untie(e, n); this.unslur(n); });
    for (const part of this.parts) {
      const list = kids(part, "measure"), gone = list.slice(a, b + 1), prev = list[a - 1], next = list[b + 1];
      this.keepRepeats(gone, prev, next);
      if (next) {
        // 調号・拍子・音部記号・速さは、次の小節に引きつぐ
        const first = [...next.children].findIndex((c) => c.localName === "note");
        const early = [...next.children].slice(0, first < 0 ? undefined : first);
        const tempo = (c) => c.localName === "direction" && [...c.getElementsByTagNameNS("*", "sound")].some((x) => x.hasAttribute("tempo"));
        const beat = gone.flatMap((el) => [...el.children].filter(tempo)).at(-1);
        if (beat && !early.some(tempo)) next.prepend(beat);
        this.lead(next, gone.flatMap((el) => kids(el, "attributes")));
      } else if (prev) { // 曲の終わりの線は、新しい最後の小節へ
        const end = kids(gone.at(-1), "barline").find((x) => x.getAttribute("location") !== "left" && kid(x, "bar-style"));
        if (end) { const line = this.barline(prev, "right"); if (!kid(line, "repeat")) { drop(line, "bar-style"); line.prepend(kid(end, "bar-style")); } }
      }
      gone.forEach((el) => el.remove());
    }
    this.renumber(a, a - b - 1);
    this.index();
  }

  // 消す範囲の外に相手が残る、くり返しと 1 番・2 番のかっこを、残る小節へ移す
  keepRepeats(gone, prev, next) {
    for (const tag of ["repeat", "ending"]) {
      const open = [], shut = [];
      for (const el of gone) for (const mark of kids(el, "barline").map((x) => kid(x, tag)).filter(Boolean)) {
        if (mark.getAttribute("direction") === "forward" || mark.getAttribute("type") === "start") open.push(mark);
        else open.length ? open.pop() : shut.push(mark);
      }
      for (const [mark, bar, side] of [[open.at(-1), next, "left"], [shut[0], prev, "right"]]) {
        if (!mark || !bar) continue;
        const style = kid(mark.parentNode, "bar-style"), line = this.barline(bar, side);
        if (kid(line, tag)) continue;
        if (tag === "repeat") { line.append(mark); if (style) { drop(line, "bar-style"); line.prepend(style); } }
        else kid(line, "repeat") ? kid(line, "repeat").before(mark) : line.append(mark);
      }
    }
  }
  barline(bar, side) {
    let line = kids(bar, "barline").find((x) => (x.getAttribute("location") || "right") === side);
    if (!line) { line = this.make("barline", null, { location: side }); side === "left" ? bar.prepend(line) : bar.append(line); }
    return line;
  }

  // 小節の頭に attributes をまとめて置く。同じ項目は、あとのもの（もともとその小節にあるもの）を優先する
  lead(bar, list) {
    const own = [];
    for (const c of bar.children) { if (["note", "backup", "forward"].includes(c.localName)) break; if (c.localName === "attributes") own.push(c); }
    const last = new Map();
    for (const a of [...list, ...own]) for (const c of a.children) last.set(`${c.localName}/${c.getAttribute("number") || (c.localName === "clef" ? 1 : "")}`, c);
    if (!last.size) return;
    const box = this.make("attributes");
    box.append(...[...last.values()].sort((x, y) => INFO.indexOf(x.localName) - INFO.indexOf(y.localName) || (+x.getAttribute("number") || 1) - (+y.getAttribute("number") || 1)));
    [...list, ...own].forEach((a) => a.remove());
    const left = kids(bar, "barline").find((x) => x.getAttribute("location") === "left");
    left ? left.after(box) : bar.prepend(box);
  }

  // m 小節目の頭で効いている音部記号（段ごと）。before なら、その小節自身の指定は含めない
  clefs(part, m, before = false) {
    const now = {};
    for (const [i, bar] of kids(this.parts[part], "measure").entries()) {
      if (i > m || before && i === m) break;
      for (const c of bar.children) {
        if (i === m && ["note", "backup", "forward"].includes(c.localName)) break;
        if (c.localName === "attributes") for (const f of kids(c, "clef")) now[f.getAttribute("number") || 1] = f;
      }
    }
    return now;
  }

  // ほかの楽譜 src の小節を全部、at 小節目の前に入れる（at が小節の数なら最後）。
  // map[この楽譜の段] = src の段。ない段は休みにする。調は、この楽譜のものを使う
  insertBars(at, src, map) {
    const count = src.bars.length, end = at === this.bars.length, near = Math.min(at, this.bars.length - 1), prior = Math.max(at - 1, 0);
    for (const e of this.events) if (e.m === at && e.at === 0) e.notes.forEach((n) => this.untie(e, n, "stop"));
    const gcd = (a, b) => b ? gcd(b, a % b) : a;
    // 3 連符などが割り切れるように、時間の単位をそろえる
    let k = 1;
    for (const info of this.bars[prior].parts.filter(Boolean)) for (const e of src.events) k *= e.div / gcd(e.div, (at ? info.after : info.div) * k);
    this.refine(k);
    const sign = (c) => c ? `${text(c, "sign")}${text(c, "line") || ""}${text(c, "clef-octave-change") || ""}` : "";
    this.parts.forEach((part, pi) => {
      const info = this.bars[prior].parts[pi], div = at ? info.after : info.div, list = kids(part, "measure"), anchor = list[near], now = this.clefs(pi, at, at > 0), before = { ...now };
      const made = src.bars.map((bar) => {
        const el = this.make("measure", null, { number: "0" }), rows = [], clefs = [];
        for (let st = 1; st <= part.staves; st++) {
          const from = map[info.base + st - 1], evs = from == null ? [] : src.events.filter((e) => e.m === bar.m && e.staff === from);
          if (from != null) {
            const sp = src.parts.findIndex((p, i) => bar.parts[i] && from >= bar.parts[i].base && from < bar.parts[i].base + p.staves);
            const clef = src.clefs(sp, bar.m)[from - bar.parts[sp].base + 1];
            if (clef && sign(clef) !== sign(now[st])) { const c = this.doc.importNode(clef, true); if (part.staves > 1) c.setAttribute("number", st); else c.removeAttribute("number"); clefs.push(now[st] = c); }
          }
          const voices = [...new Set(evs.map((e) => e.voice))];
          if (!voices.length) rows.push({ st, v: (st - 1) * 4 + 1, evs: [] });
          voices.forEach((v, i) => rows.push({ st, v: (st - 1) * 4 + 1 + i, evs: evs.filter((e) => e.voice === v).sort((a, b) => a.pos - b.pos) }));
        }
        const long = Math.max(info.time, ...rows.flatMap((r) => r.evs).map((e) => Math.round((e.pos + e.dur) * div / e.div)));
        const fill = (from, to, r) => {
          const ev = { div, voice: String(r.v), lst: r.st, notes: [this.make("note")] };
          if (part.staves > 1) this.put(ev.notes[0], this.make("staff", r.st));
          try { el.append(...this.rests(from, to - from, ev)); }
          catch { // 連符の途中など、ふつうの休符では埋まらない所
            const n = ev.notes[0];
            this.put(n, this.make("rest"));
            this.put(n, this.make("duration", to - from));
            this.put(n, this.make("voice", r.v));
            el.append(n);
          }
        };
        rows.forEach((r, i) => {
          if (i) { const b = this.make("backup"); b.append(this.make("duration", long)); el.append(b); }
          if (r.evs.every((e) => e.rest && !e.tuplet)) {
            const n = this.make("note");
            this.put(n, this.make("rest", null, { measure: "yes" }));
            this.put(n, this.make("duration", long));
            this.put(n, this.make("voice", r.v));
            if (part.staves > 1) this.put(n, this.make("staff", r.st));
            el.append(n);
            return;
          }
          let pos = 0;
          for (const e of r.evs) {
            const p = Math.round(e.pos * div / e.div), d = Math.round(e.dur * div / e.div);
            if (p < pos) continue;
            if (p > pos) fill(pos, p, r);
            const graces = [];
            for (let g = e.notes[0].previousElementSibling; g && kid(g, "grace"); g = g.previousElementSibling) graces.unshift(g);
            for (const n of [...graces, ...e.notes]) {
              const c = this.doc.importNode(n, true);
              drop(c, "voice", "staff", "duration", "stem", "accidental");
              kid(c, "rest")?.removeAttribute("measure");
              if (!kid(c, "grace")) this.put(c, this.make("duration", d));
              this.put(c, this.make("voice", r.v));
              if (part.staves > 1) this.put(c, this.make("staff", r.st));
              el.append(c);
            }
            pos = p + d;
          }
          if (pos < long) fill(pos, long, r);
        });
        if (clefs.length) { const a = this.make("attributes"); a.append(...clefs); el.prepend(a); }
        return el;
      });
      end ? anchor.after(...made) : anchor.before(...made);
      if (end) { // 曲の終わりの線を、新しい最後の小節へ
        const line = kids(anchor, "barline").find((x) => x.getAttribute("location") !== "left" && !kid(x, "repeat") && !kid(x, "ending"));
        if (line) made.at(-1).append(line);
        return;
      }
      if (at === 0) { // はじめの調号・拍子・速さを、新しい最初の小節へ
        const head = [];
        for (const c of [...anchor.children]) {
          if (["note", "backup", "forward"].includes(c.localName)) break;
          if (c.localName === "attributes" || c.localName === "direction" && c.getElementsByTagNameNS("*", "sound").length) head.push(c);
        }
        for (const c of head) if (c.localName === "direction") made[0].prepend(c);
        this.lead(made[0], head.filter((c) => c.localName === "attributes"));
      }
      // 音部記号が変わったままなら、続きの小節で元にもどす
      const back = Object.keys(now).filter((st) => before[st] && sign(now[st]) !== sign(before[st]));
      if (back.length) { const a = this.make("attributes"); a.append(...back.map((st) => before[st].cloneNode(true))); this.lead(anchor, [a]); }
    });
    this.renumber(at, count);
    this.index();
  }
  // from 番目から、by > 0 なら足した by 小節に番号をふって後ろを送り、by < 0 なら後ろをつめる
  renumber(from, by) {
    for (const part of this.parts) {
      const list = kids(part, "measure"), before = parseInt(list[from - 1]?.getAttribute("number"));
      const old = parseInt(list[by]?.getAttribute("number"));
      const first = from > 0 ? (Number.isNaN(before) ? 1 : before + 1) : Number.isNaN(old) ? 1 : old;
      list.slice(from).forEach((el, i) => {
        const n = el.getAttribute("number");
        if (i < by) el.setAttribute("number", first + i);
        else if (/^\d+$/.test(n)) el.setAttribute("number", +n + by);
      });
    }
  }

  setTitle(title) {
    let work = kid(this.root, "work");
    if (!work) this.root.prepend(work = this.make("work"));
    let t = kid(work, "work-title");
    if (!t) {
      t = this.make("work-title");
      const no = kid(work, "work-number");
      no ? no.after(t) : work.prepend(t);
    }
    t.textContent = title;
    const mv = kid(this.root, "movement-title");
    if (mv) mv.textContent = title;
  }

  // ---------- 音で確かめる ----------
  // m 小節目からの音を {t, d（四分音符単位）, key, m} で返す。タイはつなげる
  sounds(m) {
    const start = [];
    let q = 0;
    this.bars.forEach((b) => { start[b.m] = q; q += b.quarters; });
    const held = new Map(), out = [];
    for (const e of [...this.events].sort((a, b) => a.m - b.m || a.at - b.at)) {
      if (e.rest || e.m < m) continue;
      const t = start[e.m] + e.at - start[m], d = e.dur / e.div;
      for (const n of e.notes) {
        const p = pitchOf(n);
        if (!p) continue;
        const key = midi(p), id = `${e.part}/${key}`, types = kids(n, "tie").map((x) => x.getAttribute("type")), h = held.get(id);
        let s;
        if (types.includes("stop") && h && Math.abs(h.t + h.d - t) < .01) (s = h).d += d;
        else out.push(s = { t, d, key, m: e.m });
        types.includes("start") ? held.set(id, s) : held.delete(id);
      }
    }
    return { notes: out, bars: this.bars.slice(m).map((b) => ({ m: b.m, t: start[b.m] - start[m] })), end: q - start[m] };
  }
}

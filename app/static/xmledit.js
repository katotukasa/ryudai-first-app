// MusicXML を直接書き換える編集の中核。画面には触れない。
// 変えた音符だけを書き換え、強弱・スラー・歌詞など、ほかの記号はそのまま残す。
export class EditError extends Error {}

const TYPES = [["whole", 4], ["half", 2], ["quarter", 1], ["eighth", .5], ["16th", .25], ["32nd", .125]];
const STEPS = "CDEFGAB", SEMI = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
// note の子要素は、この順でないと正しい MusicXML にならない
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
    if (k > 1) for (const t of ["divisions", "duration", "offset"])
      for (const el of this.root.getElementsByTagNameNS("*", t)) if (Number.isFinite(+el.textContent)) el.textContent = String(+el.textContent * k);
    this.index();
    const used = new Set(this.events.map((e) => `${e.m}/${e.staff}`));
    for (const bar of this.bars) for (const info of bar.parts.filter(Boolean))
      for (let s = 1; s <= this.parts[info.part].staves; s++)
        if (!used.has(`${bar.m}/${info.base + s - 1}`)) { this.layer(info, s); this.index(); }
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

  removeBar(m) {
    if (this.bars.length === 1) throw new EditError("最後の 1 小節は消せません。");
    for (const info of this.bars[m].parts.filter(Boolean)) {
      if (kids(info.el, "barline").some((b) => kid(b, "repeat") || kid(b, "ending"))) throw new EditError("くり返し記号のある小節は消せません。");
      for (const e of this.events) if (e.m === m && e.part === info.part) e.notes.forEach((n) => { this.untie(e, n); this.unslur(n); });
      const next = info.el.nextElementSibling, prev = info.el.previousElementSibling;
      // 調号・拍子・音部記号・速さは、次の小節に引きつぐ
      if (next) next.prepend(...[...info.el.children].filter((c) => c.localName === "attributes" || c.localName === "direction" && c.getElementsByTagNameNS("*", "sound").length));
      else if (prev) { kids(prev, "barline").filter((b) => b.getAttribute("location") === "right" && !kid(b, "repeat")).forEach((b) => b.remove()); prev.append(...kids(info.el, "barline")); }
      info.el.remove();
    }
    this.renumber(m, -1);
  }
  renumber(from, by) {
    for (const part of this.parts) {
      const list = kids(part, "measure"), before = parseInt(list[from - 1]?.getAttribute("number"));
      list.slice(from).forEach((el, i) => {
        const n = el.getAttribute("number");
        if (by > 0 && i === 0) el.setAttribute("number", Number.isNaN(before) ? "1" : before + 1);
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

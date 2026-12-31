// 楽譜に「ドレミ」をふる。歌詞として楽譜に足してから描くので、文字の分だけ段や音符の間が広がり、重ならない
import { s } from "./ui.js";

const NAMES = { C: "ド", D: "レ", E: "ミ", F: "ファ", G: "ソ", A: "ラ", B: "シ" };
const PLAIN = "\u200b", RAISED = "\u2060"; // 描いたあとで見分けるための、見えない印。RAISED は半音変わる音
const KEY = "solfa";

export const solfaOn = () => { try { return localStorage.getItem(KEY) !== "off"; } catch { return true; } };
export const setSolfa = (on) => { try { localStorage.setItem(KEY, on ? "on" : "off"); } catch { /* 覚えられなくても、その場では切り替わる */ } };

const kid = (el, name) => [...el.children].find((c) => c.localName === name);
const num = (el, name) => Number(kid(el, name)?.textContent) || 0;

export function withSolfa(xml) {
  const doc = new DOMParser().parseFromString(xml, "application/xml");
  if (doc.querySelector("parsererror")) return xml;
  const make = (name, text, attrs = {}) => {
    const el = doc.createElementNS(doc.documentElement.namespaceURI, name);
    if (text != null) el.textContent = text;
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    return el;
  };
  const chords = [];
  for (const measure of doc.querySelectorAll("part > measure")) {
    // 同じ段で同時に鳴り始める音を、声部が分かれていてもまとめる
    const groups = new Map();
    let at = 0, start = 0;
    for (const el of measure.children) {
      if (el.localName === "backup") at -= num(el, "duration");
      else if (el.localName === "forward") at += num(el, "duration");
      else if (el.localName === "note" && !kid(el, "grace")) {
        if (!kid(el, "chord")) { start = at; at += num(el, "duration"); }
        const pitch = kid(el, "pitch");
        // タイでつながった 2 つ目の音は、弾き直さないのでふらない
        if (!pitch || [...el.children].some((c) => c.localName === "tie" && c.getAttribute("type") === "stop")) continue;
        const key = `${kid(el, "staff")?.textContent || 1}/${start}`;
        if (!groups.has(key)) groups.set(key, []);
        const step = kid(pitch, "step").textContent.trim(), alter = num(pitch, "alter");
        groups.get(key).push({ el, step, alter, height: num(pitch, "octave") * 7 + "CDEFGAB".indexOf(step) });
      }
    }
    chords.push(...groups.values());
  }
  // もとからある歌詞は、ドレミの下へ送る
  const most = Math.max(0, ...chords.map((c) => c.length));
  for (const l of doc.querySelectorAll("note > lyric")) l.setAttribute("number", String((parseInt(l.getAttribute("number"), 10) || 1) + most));
  for (const c of chords) {
    const host = c.find((n) => !kid(n.el, "chord"))?.el || c[0].el, seen = new Set();
    let line = 0;
    for (const n of c.sort((a, b) => b.height - a.height || b.alter - a.alter)) {
      if (seen.has(`${n.height}/${n.alter}`)) continue;
      seen.add(`${n.height}/${n.alter}`);
      const lyric = make("lyric", null, { number: String(++line) });
      lyric.append(make("syllabic", "single"), make("text", (n.alter ? RAISED : PLAIN) + NAMES[n.step]));
      host.append(lyric);
    }
  }
  return new XMLSerializer().serializeToString(doc);
}

// 描いたあとに、色をつけ、半音変わる音を ○ で囲む
export function circleSolfa(paper) {
  const rows = new Map(), pages = [...paper.querySelectorAll("svg")];
  for (const t of paper.querySelectorAll("svg text")) {
    const mark = t.textContent[0];
    if (mark !== PLAIN && mark !== RAISED) continue;
    t.textContent = t.textContent.slice(1);
    t.classList.add("solfa");
    const row = `${pages.indexOf(t.ownerSVGElement)}/${Math.round(t.getAttribute("y"))}`;
    if (!rows.has(row)) rows.set(row, []);
    // 「ファ」は幅を詰める
    rows.get(row).push({ t, ring: mark === RAISED, x: +t.getAttribute("x"), wide: t.textContent.length > 1 ? 1.35 : 1 });
  }
  for (const row of rows.values()) {
    const full = parseFloat(getComputedStyle(row[0].t).fontSize);
    row.sort((a, b) => a.x - b.x).forEach((n) => (n.size = full));
    // 細かい音符で隣と重なる所だけ、字を小さくする
    row.forEach((n, i) => {
      const next = row[i + 1];
      if (!next) return;
      const fit = Math.max(full * .6, (next.x - n.x) / (n.wide + (n.ring ? .2 : .05) + (next.ring ? .2 : .05)));
      n.size = Math.min(n.size, fit);
      next.size = Math.min(next.size, fit);
    });
    for (const { t, ring, size, wide } of row) {
      t.style.fontSize = `${size}px`;
      if (wide > 1) { t.setAttribute("textLength", size * wide); t.setAttribute("lengthAdjust", "spacingAndGlyphs"); }
      if (!ring) continue;
      const b = t.getBBox();
      t.after(s("ellipse", { class: "solfa-ring", cx: b.x + b.width / 2, cy: b.y + b.height / 2, rx: Math.max(b.width / 2 + size * .1, size * .64), ry: size * .64 }));
    }
  }
}

export function solfaRules(osmd) {
  osmd.EngravingRules.VerticalBetweenLyricsDistance = .9;
}

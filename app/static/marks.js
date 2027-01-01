// 楽譜の音符に印をつける。弾けた音は塗り、外した音は赤い丸で囲み、代わりに弾いた音の名前を書き添える
import { s } from "./ui.js";

const KEY = "marks", NAMES = ["ド", "ド♯", "レ", "ミ♭", "ミ", "ファ", "ファ♯", "ソ", "ソ♯", "ラ", "シ♭", "シ"];
export const marksOn = () => { try { return localStorage.getItem(KEY) !== "off"; } catch { return true; } };
export const setMarks = (on) => { try { localStorage.setItem(KEY, on ? "on" : "off"); } catch { /* 覚えられなくても、その場では切り替わる */ } };

export function marker(paper) {
  const state = new Map(), wrong = new Map(); // 描き直しても消えないよう、印は位置で覚えておく
  let heads = new Map(), spots = new Map(), drawn = new Map(), layer = null, shown = true, here = null, row = null;
  const spot = (m, pos) => `${m}/${Math.round(pos * 100)}`;

  // 描いた楽譜から、音符の頭の場所を集める
  function collect(osmd) {
    heads = new Map(); spots = new Map(); drawn = new Map();
    // 採点が見るのは、2 段の楽器があればその楽器、なければ先頭から
    let base = 0, k = 0;
    for (const part of osmd.Sheet.Instruments) { if (part.Staves.length > 1) { base = k; break; } k += part.Staves.length; }
    const o = paper.getBoundingClientRect(), put = (key, el) => { if (!heads.has(key)) heads.set(key, []); heads.get(key).push(el); };
    const ties = [];
    osmd.GraphicSheet.MeasureList.forEach((staves, m) => staves.forEach((measure, n) => measure?.staffEntries.forEach((entry) => {
      const at = spot(m, entry.relInMeasureTimestamp.RealValue * 4), staff = Math.min(2, n - base + 1);
      if (staff < 1) return;
      entry.graphicalVoiceEntries.forEach((voice) => voice.notes.forEach((g) => {
        const note = g.sourceNote;
        if (!note || note.isRest() || note.IsGraceNote) return;
        const el = g.getSVGGElement?.()?.querySelectorAll(".vf-notehead")[g.vfnoteIndex ?? 0];
        if (!el) return;
        const r = el.getBoundingClientRect(), head = { el, staff, x: r.left - o.left + r.width / 2, y: r.top - o.top + r.height / 2, w: r.width, h: r.height };
        const key = `${at}/${staff}/${note.halfTone + 12}`, tie = note.NoteTie;
        // タイの続きは、はじめの音と同じ印にする
        if (tie && tie.StartNote !== note) ties.push([tie.StartNote, head]); else { put(key, head); note.markKey = key; }
        if (!spots.has(at)) spots.set(at, []);
        spots.get(at).push(head);
      }));
    })));
    for (const [first, head] of ties) if (first.markKey) put(first.markKey, head);
  }

  function paint(key) {
    const v = state.get(key);
    for (const d of heads.get(key) || []) {
      d.el.classList.remove("hit", "miss");
      d.ring?.remove();
      if (!shown || v == null) continue;
      d.el.classList.add(v ? "hit" : "miss");
      d.ring = s("ellipse", { class: v ? "hit" : "miss", cx: d.x, cy: d.y, rx: d.w / 2 + 4, ry: d.h / 2 + 4 });
      layer?.prepend(d.ring);
    }
  }
  // 代わりに弾いた音の札
  function write(key) {
    drawn.get(key)?.remove();
    const keys = wrong.get(key), [m, pos, staff] = key.split("/"), all = (spots.get(`${m}/${pos}`) || []).filter((d) => d.staff === +staff);
    if (!shown || !keys?.length || !all.length || !layer) return;
    const top = all.reduce((a, b) => (b.y < a.y ? b : a)), text = keys.map((k) => NAMES[k % 12]).filter((n, i, a) => a.indexOf(n) === i).slice(0, 3).join("・");
    const w = text.length * 11 + 8, y = top.y - top.h / 2 - 24, x = Math.max(w / 2 + 1, Math.min(top.x, paper.clientWidth - w / 2 - 1));
    const tag = s("g", { class: "tag" }, s("title", {}, `弾いた音: ${text}`), s("rect", { x: x - w / 2, y, width: w, height: 18, rx: 5 }), s("text", { x, y: y + 13.5 }, text));
    drawn.set(key, tag);
    layer.append(tag);
  }
  function point() {
    layer?.querySelector(".here")?.remove();
    const all = here && spots.get(spot(...here));
    if (!all || !layer) return;
    const x = all.reduce((a, d) => a + d.x, 0) / all.length, ys = all.map((d) => d.y), w = Math.max(...all.map((d) => d.w)) + 18, y = Math.min(...ys) - 26;
    layer.prepend(s("rect", { class: "here", x: x - w / 2, y, width: w, height: Math.max(...ys) + 26 - y, rx: 8 }));
    // 段が変わったら、その段が見えるように送る
    const bar = paper.querySelectorAll(".bar")[here[0]], top = bar?.offsetTop ?? y;
    if (row != null && Math.abs(top - row) < 10) return;
    row = top;
    const at = (bar || paper).getBoundingClientRect().top;
    scrollBy({ top: at - innerHeight * .16, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }
  const all = () => { heads.forEach((_, k) => paint(k)); wrong.forEach((_, k) => write(k)); };
  return {
    drawn(osmd) { layer?.remove(); layer = s("svg", { class: "ink", "aria-hidden": "true" }); paper.append(layer); collect(osmd); all(); row = null; point(); },
    show(on) { if (on === shown) return; shown = on; all(); },
    at(m, pos) { const same = here && here[0] === m && here[1] === pos; if (same) return; here = m == null ? null : [m, pos]; if (!here) row = null; point(); },
    add({ notes, wrong: bad, at = [] }, fresh) {
      if (fresh) { state.clear(); wrong.clear(); drawn.forEach((t) => t.remove()); drawn.clear(); heads.forEach((_, k) => paint(k)); }
      // 書き直す所の札は、いったん外す
      for (const [m, pos] of at) for (const staff of [1, 2]) { const k = `${spot(m, pos)}/${staff}`; if (wrong.delete(k)) write(k); }
      for (const [m, pos, staff, key, ok] of notes) { const k = `${spot(m, pos)}/${staff}/${key}`; if (ok == null) state.delete(k); else state.set(k, ok); paint(k); }
      const touched = new Set();
      for (const [m, pos, staff, key] of bad) { const k = `${spot(m, pos)}/${staff}`; if (!wrong.has(k)) wrong.set(k, []); wrong.get(k).push(key); touched.add(k); }
      touched.forEach(write);
    },
  };
}

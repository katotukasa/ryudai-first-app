import { h, level, hanamaru } from "./ui.js";
import { parse, readNotes } from "./notes.js";
import { marker, marksOn, setMarks } from "./marks.js";
import { withSolfa, circleSolfa, solfaRules, solfaOn, setSolfa } from "./solfa.js";

let loading;
export const library = () => loading ??= new Promise((ok, ng) => {
  const el = h("script", { src: "vendor/opensheetmusicdisplay.min.js" });
  el.onload = ok;
  el.onerror = () => { loading = null; ng(new Error("楽譜を表示する部品を読み込めませんでした。再読み込みしてください。")); };
  document.head.append(el);
});

// 元の写真・PDF
export const pagesView = (piece) => h("div", { class: "score pages" }, Array.from({ length: piece.pages }, (_, i) =>
  h("img", { src: `/api/pieces/${piece.id}/pages/${i}`, alt: `元の楽譜 ${i + 1}ページ`, loading: "lazy" })));

// 楽譜を見せない曲。小節の番号だけを並べ、出来の色とコメントの場所が分かるようにする
function numbersView(piece, { values = [], onpick, notes = [], pins = {} }) {
  const said = h("p", { class: "sr", "aria-live": "polite" });
  let now = null;
  const cells = piece.kind === "file" ? [] : piece.meta.numbers.map((n, i) => h("button", { type: "button", class: `cell s${level(values[i])}${notes.includes(i) ? " noted" : ""}`,
    "aria-label": `第${n}小節${values[i] == null ? "" : ` ${values[i]}点`}${notes.includes(i) ? " コメントあり" : ""}`, onclick: () => { view.select(i); onpick?.(i); } }, n, pins[i] && h("span", { class: "pin", "aria-hidden": "true" }, pins[i].join("・"))));
  const view = { keys: async () => null, marks() {}, at() {},
    el: h("div", { class: "score numbers" }, h("p", { class: "small" }, h("b", {}, "この曲の楽譜は、共有されていません。"), h("br"), cells.length ? "お手元の楽譜を見ながら、小節の番号で場所を選べます。見る必要があるときは、生徒か保護者に「先生に楽譜を見せる」を選んでもらってください。" : "見る必要があるときは、生徒か保護者に「先生に楽譜を見せる」を選んでもらってください。"), said, h("div", { class: "cells" }, cells)),
    now(i) { if (i === now) return; cells[now]?.classList.remove("now"); cells[now = i]?.classList.add("now"); },
    select(i, scroll, last = i) {
      cells.forEach((c, k) => c.classList.toggle("sel", i != null && k >= i && k <= last));
      said.textContent = i == null ? "" : `第${piece.meta.numbers[i]}${last > i ? `〜${piece.meta.numbers[last]}` : ""}小節`;
      if (scroll) cells[i]?.scrollIntoView({ block: "center" });
    } };
  return view;
}

// 楽譜を描き、小節ごとに押せる色つきの枠を重ねる。
export function scoreView(piece, { values = [], onpick, notes = [], pins = {} } = {}) {
  if (piece.visible === false) return numbersView(piece, { values, onpick, notes, pins });
  const box = h("div", { class: "score" });
  const url = `/api/pieces/${piece.id}/score`;
  const view = { el: box, now() {}, select() {}, keys: async () => null, marks() {}, at() {} };
  if (piece.kind === "file") return { ...view, el: pagesView(piece) };
  const paper = h("div", { class: "osmd" }), layer = h("div");
  const wait = h("p", { class: "soft" }, "楽譜を開いています…");
  const solfa = h("input", { type: "checkbox", checked: solfaOn() });
  const bar = h("div", { class: "solfa-bar", hidden: true }, h("label", { class: "check" }, solfa, "ドレミをふる"), h("span", { class: "small soft" }, "○ は、半音変わる音（♯や♭）です"));
  const marked = h("input", { type: "checkbox", checked: marksOn() }), key = h("div", { class: "marks-key small", hidden: true }, h("span", {}, h("i", { class: "hit" }), "弾けた音"), h("span", {}, h("i", { class: "miss" }), "外した音"), h("span", {}, h("i", { class: "tag" }, "ラ"), "代わりに弾いた音"));
  const marksLine = h("div", { class: "solfa-bar", hidden: true }, h("label", { class: "check" }, marked, "弾いた音に印をつける"), key);
  box.append(wait, bar, marksLine, paper);
  const ink = marker(paper);
  const showMarks = () => { key.hidden = !marked.checked; ink.show(marked.checked); };
  marked.onchange = () => { setMarks(marked.checked); showMarks(); };
  // 音ごとの印。notes は [小節, 拍, 段, 鍵, 弾けたか]、wrong は [小節, 拍, 段, 代わりに弾いた鍵]
  view.marks = (marks, fresh) => { marksLine.hidden = false; showMarks(); ink.add(marks, fresh); };
  // いま弾いている所
  view.at = (m, pos) => ink.at(m, pos);
  const flag = h("span", { class: "bar-flag" }), said = h("p", { class: "sr", "aria-live": "polite" });
  box.append(said);
  const name = (a, b) => `第${piece.meta.numbers[a]}${b > a ? `〜${piece.meta.numbers[b]}` : ""}小節`;
  let bars = [], selected = null, until = null, current = null;
  let opened;
  const text = new Promise((ok) => (opened = ok));
  // その小節で押さえる音。左手の段があるかどうかも返す
  view.keys = async (i) => {
    view.notes ??= text.then((xml) => { const doc = parse(xml); return doc ? readNotes(doc) : []; });
    const all = await view.notes;
    return { notes: all.filter((n) => n.m === i), two: all.some((n) => n.staff > 0) };
  };
  const off = new Set(piece.meta.skip);
  view.skip = (i) => { off.has(i) ? off.delete(i) : off.add(i); bars[i]?.classList.toggle("off", off.has(i)); return [...off]; };
  view.now = (i) => {
    if (i === current) return;
    bars[current]?.classList.remove("now");
    bars[current = i]?.classList.add("now");
  };
  view.select = (i, scroll, last = i) => {
    selected = i;
    until = last;
    bars.forEach((b, k) => b.classList.toggle("sel", i != null && k >= i && k <= last));
    // 選んだ小節の番号を、楽譜の上に旗で出す
    const at = bars[i];
    flag.remove();
    said.textContent = i == null ? "" : name(i, last);
    if (at) {
      flag.textContent = name(i, last);
      layer.append(flag);
      flag.style.left = Math.max(0, Math.min(parseFloat(at.style.left), paper.clientWidth - flag.offsetWidth)) + "px";
      flag.style.top = Math.max(-18, parseFloat(at.style.top) - 24) + "px";
    }
    if (scroll) bars[i]?.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  };
  (async () => {
    try {
      const [, xml] = await Promise.all([library(), fetch(url).then((r) => { if (!r.ok) throw new Error("楽譜を読み込めませんでした。"); return r.text(); })]);
      const osmd = new window.opensheetmusicdisplay.OpenSheetMusicDisplay(paper, {
        autoResize: false, backend: "svg", drawTitle: false, drawPartNames: false, drawingParameters: "compact", autoBeam: true,
        autoGenerateMultipleRestMeasuresFromRestMeasures: false });
      opened(xml);
      solfaRules(osmd);
      const load = () => osmd.load(solfa.checked ? withSolfa(xml) : xml);
      await load();
      const draw = () => {
        if (!paper.isConnected) return;
        osmd.zoom = paper.clientWidth < 600 ? .62 : .85;
        layer.remove();
        osmd.render();
        circleSolfa(paper);
        ink.drawn(osmd);
        bar.hidden = false;
        bar.lastChild.hidden = !solfa.checked;
        wait.remove();
        const k = 10 * osmd.zoom;
        bars = [];
        layer.replaceChildren();
        osmd.GraphicSheet.MeasureList.forEach((staves, i) => {
          const m = staves.filter(Boolean);
          if (!m.length || i >= piece.meta.measures) return;
          const a = m[0].PositionAndShape, z = m.at(-1).PositionAndShape;
          const pos = { left: a.AbsolutePosition.x * k + "px", top: (a.AbsolutePosition.y - 1.5) * k + "px" };
          const width = a.Size.width * k, v = values[i];
          bars[i] = h("button", { type: "button", class: `bar s${level(v)}${notes.includes(i) ? " noted" : ""}${off.has(i) ? " off" : ""}`,
            "aria-label": `第${piece.meta.numbers[i]}小節${v == null ? "" : ` ${v}点`}${notes.includes(i) ? " コメントあり" : ""}`, title: `${name(i, i)}${v == null ? "" : ` ${v}点`}`,
            style: { ...pos, width: width + "px", height: (z.AbsolutePosition.y - a.AbsolutePosition.y + 7) * k + "px" },
            onclick: () => { view.select(i); onpick?.(i); } });
          layer.append(bars[i]);
          if (pins[i]) layer.append(h("span", { class: "pin on-score", "aria-hidden": "true", style: { left: pos.left, top: parseFloat(pos.top) - 20 + "px" } }, pins[i].join("・")));
          const top = parseFloat(pos.top) - 18 + "px";
          if (v >= 85) layer.append(h("span", { class: "mark", style: { left: parseFloat(pos.left) + width - 34 + "px", top } }, hanamaru(22)));
        });
        paper.append(layer);
        if (selected != null) view.select(selected, false, until);
      };
      draw();
      solfa.onchange = async () => { setSolfa(solfa.checked); await load(); draw(); };
      let width = paper.clientWidth, t;
      new ResizeObserver(() => {
        if (Math.abs(paper.clientWidth - width) < 8) return;
        clearTimeout(t);
        t = setTimeout(() => { width = paper.clientWidth; draw(); }, 200);
      }).observe(box);
    } catch (e) {
      wait.textContent = e.message || "楽譜を表示できませんでした。";
      wait.className = "error";
      if (!wait.isConnected) box.prepend(wait);
    }
  })();
  return view;
}

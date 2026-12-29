import { h, s, day, dur, HAND } from "./ui.js";

// 録音ごとの点の推移。系列は 1 本なので凡例は置かず、見出しで何の点かを示す。
export function lineChart(rows, label) {
  const W = 640, H = 220, L = 34, R = 40, T = 14, B = 28;
  const x = (i) => rows.length === 1 ? (L + W - R) / 2 : L + (i / (rows.length - 1)) * (W - L - R);
  const y = (v) => T + (1 - v / 100) * (H - T - B);
  const tip = h("div", { class: "tip", hidden: true });
  const cross = s("line", { y1: T, y2: H - B, stroke: "#8593ad", "stroke-width": 1, visibility: "hidden" });
  const ticks = [...new Set(rows.length < 6 ? rows.map((_, i) => i) : [0, Math.round((rows.length - 1) / 2), rows.length - 1])]
    .filter((i, k, a) => !k || rows[i].day !== rows[a[k - 1]].day);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${label}の推移。最初 ${rows[0].v} 点、最新 ${rows.at(-1).v} 点` },
    [0, 50, 100].map((v) => [s("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: "#d3dcea" }),
      s("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, String(v))]).flat(),
    s("line", { x1: L, x2: W - R, y1: y(85), y2: y(85), stroke: "#55637f", "stroke-width": 1.5, "stroke-dasharray": "6 4" }),
    s("text", { x: L + 4, y: y(85) - 5 }, "仕上がり 85"),
    ticks.map((i) => s("text", { x: x(i), y: H - 6, "text-anchor": "middle" }, day(rows[i].day))),
    cross,
    s("polyline", { points: rows.map((r, i) => `${x(i)},${y(r.v)}`).join(" "), fill: "none", stroke: "#2450a4", "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }),
    rows.map((r, i) => s("circle", { cx: x(i), cy: y(r.v), r: 5, fill: "#2450a4", stroke: "#fff", "stroke-width": 2 })),
    s("text", { x: x(rows.length - 1) + 9, y: y(rows.at(-1).v) + 5, style: "font-weight:700;font-size:15px;fill:#1b2a4a" }, String(rows.at(-1).v)));
  const show = (e) => {
    const b = svg.getBoundingClientRect(), px = ((e.clientX - b.left) / b.width) * W;
    let i = 0;
    rows.forEach((_, k) => { if (Math.abs(x(k) - px) < Math.abs(x(i) - px)) i = k; });
    cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
    tip.textContent = `${day(rows[i].day)} ${rows[i].v}点（${HAND[rows[i].hand]}${rows[i].range}）`;
    tip.hidden = false;
    const half = tip.offsetWidth / 2, cx = (x(i) / W) * b.width;
    tip.style.left = Math.min(Math.max(cx, half), b.width - half) + "px";
    tip.style.top = (y(rows[i].v) / H) * b.height + "px";
  };
  const hide = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); };
  return h("div", { class: "chart", onpointermove: show, onpointerdown: show, onpointerleave: hide }, svg, tip);
}

// 直近 12 週間。縦が曜日、横が週。
export function calendar(cells) {
  const tip = h("div", { class: "tip", hidden: true });
  const grid = h("div", { class: "cal", role: "img", "aria-label": `直近12週間で${cells.filter((c) => c.minutes > 0).length}日練習` });
  for (let d = 0; d < 7; d++) {
    grid.append(h("span", {}, d % 2 ? "" : "月火水木金土日"[d]));
    for (let w = 0; w < 12; w++) {
      const c = cells[w * 7 + d];
      const m = c?.minutes ?? 0;
      grid.append(h("span", { class: `c ${c ? "" : "future"} ${m <= 0 ? "" : m < 15 ? "c1" : m < 40 ? "c2" : "c3"} ${w * 7 + d === cells.length - 1 ? "today" : ""}`,
        onpointerenter: c && ((e) => {
          tip.textContent = `${day(c.day)} ${m > 0 ? dur(m * 60) : "練習なし"}`;
          tip.hidden = false;
          const half = tip.offsetWidth / 2, el = e.currentTarget;
          tip.style.left = Math.min(Math.max(el.offsetLeft + el.offsetWidth / 2, half), wrap.offsetWidth - half) + "px";
          tip.style.top = el.offsetTop + "px";
        }) }));
    }
  }
  const wrap = h("div", { class: "chart", onpointerleave: () => (tip.hidden = true) }, grid, tip);
  return wrap;
}

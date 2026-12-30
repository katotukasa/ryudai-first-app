// 録音の波形。コメントの付いた区間を示し、押すとそこから聞け、なぞると区間を選べる。
import { h, s, get, clock } from "./ui.js";

export const span = (a, b) => `${clock(a)}〜${clock(b)}`;

export function waveView(id, audio, seconds, marks, { onrange, onmark }) {
  const W = 1000, H = 100, total = () => Number.isFinite(audio.duration) ? audio.duration : seconds;
  const bars = s("g", { class: "bars" }), bands = s("g"), range = s("rect", { class: "range", y: 0, height: H, width: 0 }), head = s("rect", { class: "head-line", y: 0, height: H, width: 3 });
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", "aria-hidden": "true" }, bands, range, bars, head);
  const pins = h("div", { class: "pins" }), box = h("div", { class: "wave" }, svg), el = h("div", {}, pins, box);
  const x = (t) => Math.min(1, Math.max(0, t / total())) * W;
  let picking = false, from = null;
  const place = () => {
    bands.replaceChildren(...marks.map((m) => s("rect", { class: "band", "data-n": m.no, x: x(m.start), width: Math.max(6, x(m.end) - x(m.start)), y: 0, height: H })));
    pins.replaceChildren(...marks.map((m) => h("button", { type: "button", class: "pin", style: { left: `${x(m.start) / W * 100}%` }, "aria-label": `コメント ${m.no} の箇所を聞く`, onclick: () => onmark(m.no) }, m.no)));
  };
  get(`/practices/${id}/peaks`).then(({ peaks }) => {
    const w = W / peaks.length;
    bars.append(...peaks.map((p, i) => { const v = Math.max(2, p * .92); return s("rect", { x: i * w + w * .15, width: w * .7, y: (H - v) / 2, height: v }); }));
  }).catch(() => { /* 波形がなくても、押して選ぶことはできる */ });
  const time = (e) => { const r = box.getBoundingClientRect(); return Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * total(); };
  box.addEventListener("pointerdown", (e) => { from = { x: e.clientX, t: time(e), moved: false }; if (picking) box.setPointerCapture(e.pointerId); });
  box.addEventListener("pointermove", (e) => {
    if (!from || !picking) return;
    if (Math.abs(e.clientX - from.x) > 6) from.moved = true;
    if (from.moved) onrange(...[from.t, time(e)].sort((a, b) => a - b));
  });
  box.addEventListener("pointerup", (e) => { if (from && !from.moved) audio.currentTime = time(e); from = null; });
  box.addEventListener("pointercancel", () => (from = null));
  const tick = () => head.setAttribute("x", x(audio.currentTime) - 1.5);
  audio.addEventListener("timeupdate", tick);
  audio.addEventListener("seeking", tick);
  audio.addEventListener("loadedmetadata", place);
  place();
  return {
    el, total,
    picking(on) { picking = on; box.classList.toggle("picking", on); if (!on) range.setAttribute("width", 0); },
    range(a, b) { range.setAttribute("x", x(a)); range.setAttribute("width", Math.max(4, x(b) - x(a))); },
    active(no) { for (const c of [...bands.children]) c.classList.toggle("on", c.dataset.n === String(no)); },
  };
}

// 区間だけを鳴らす
export function player(audio) {
  let stop = null, frame = 0;
  const watch = () => { if (stop == null) return; if (audio.currentTime >= stop) { audio.pause(); stop = null; } else frame = requestAnimationFrame(watch); };
  audio.addEventListener("pause", () => { stop = null; cancelAnimationFrame(frame); });
  return (a, b) => { cancelAnimationFrame(frame); stop = null; audio.currentTime = Math.max(0, a); audio.play().then(() => { stop = b; watch(); }).catch(() => {}); };
}

// メトロノーム。採点は 5600Hz より下だけを見るので、それより高い音で鳴らせば、録音に入っても点数は変わらない
import { h, input } from "./ui.js";

const STRONG = 8000, WEAK = 6500, SLOW = 20, FAST = 300;
const kept = new Map(); // 曲ごとの速さと拍子。曲の画面と録音の画面で同じものを使う
const METERS = ["2/4", "3/4", "4/4", "6/8"];

// 楽譜の拍子。読めなければ 4/4
async function meterOf(piece) {
  if (piece.kind !== "xml" || piece.visible === false) return "4/4";
  const xml = await fetch(`/api/pieces/${piece.id}/score`).then((r) => (r.ok ? r.text() : "")).catch(() => "");
  const m = xml.match(/<beats>\s*(\d+)\s*<\/beats>\s*<beat-type>\s*(\d+)\s*<\/beat-type>/);
  return m && +m[1] <= 16 && [1, 2, 4, 8, 16].includes(+m[2]) ? `${+m[1]}/${+m[2]}` : "4/4";
}

export function metronome(piece) {
  const clamp = (v) => Math.min(FAST, Math.max(SLOW, Math.round(v) || SLOW));
  const state = kept.get(piece.id) || { bpm: clamp(piece.meta.tempo || 80), meter: null };
  kept.set(piece.id, state);
  let ctx = null, timer = 0, next = 0, beat = 0, left = Infinity, waits = [], ended = null;
  const beats = () => +(state.meter || "4/4").split("/")[0];
  const bpm = input("bpm", { type: "number", min: SLOW, max: FAST, value: String(state.bpm), inputmode: "numeric", "aria-label": "速さ（1 分間の四分音符の数）" });
  const slide = h("input", { type: "range", min: 40, max: 208, value: String(state.bpm), "aria-label": "速さ" });
  const meter = h("select", { "aria-label": "拍子" }), dots = h("div", { class: "beats", "aria-hidden": "true" });
  const button = h("button", { class: "btn", type: "button" });
  const setBpm = (v, typing) => { state.bpm = clamp(v); if (!typing) bpm.value = String(state.bpm); slide.value = String(state.bpm); };
  const paintDots = () => dots.replaceChildren(...Array.from({ length: beats() }, () => h("i")));
  const paintMeter = () => {
    const now = state.meter || "4/4";
    meter.replaceChildren(...[...new Set([...METERS, now])].map((m) => h("option", { value: m, selected: m === now }, m.replace("/", " / "))));
    paintDots();
  };
  const paint = () => { button.textContent = timer ? "メトロノームを止める" : "メトロノームを鳴らす"; button.setAttribute("aria-pressed", String(!!timer)); };

  function click(at, strong) {
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.frequency.value = strong ? STRONG : WEAK;
    // 急に鳴らすと低い音が混ざって採点に響くので、3 ミリ秒かけて立ち上げる
    g.gain.setValueAtTime(0, at);
    g.gain.linearRampToValueAtTime(strong ? .9 : .5, at + .003);
    g.gain.exponentialRampToValueAtTime(.001, at + .06);
    o.connect(g).connect(ctx.destination);
    o.start(at);
    o.stop(at + .07);
  }
  function plan() {
    // 画面の処理が遅れても音がずれないよう、少し先の分まで予約しておく
    while (timer && next < ctx.currentTime + .15) {
      if (left <= 0) { const f = ended; waits.push(setTimeout(() => { stop(); f?.(); }, Math.max(0, (next - ctx.currentTime) * 1000))); left = NaN; }
      if (Number.isNaN(left)) return;
      const n = beats(), k = beat % n, type = +(state.meter || "4/4").split("/")[1];
      click(next, k === 0 || (type === 8 && n % 3 === 0 && k % 3 === 0 && k));
      waits.push(setTimeout(() => [...dots.children].forEach((d, i) => d.classList.toggle("on", i === k)), Math.max(0, (next - ctx.currentTime) * 1000)));
      if (waits.length > 40) waits = waits.slice(-20);
      next += (60 / state.bpm) * (4 / type);
      beat++;
      left--;
    }
  }
  // 押した瞬間に呼ぶこと。スマートフォンでは、あとから音を出す許可が下りない
  const ready = () => { ctx ??= new AudioContext(); return ctx.resume(); };
  function start(bars = Infinity, done = null) {
    stop();
    ready();
    beat = 0; left = bars * beats(); ended = done; next = ctx.currentTime + .12;
    timer = setInterval(plan, 25);
    plan(); paint();
  }
  function stop() {
    clearInterval(timer); timer = 0;
    waits.forEach(clearTimeout); waits = [];
    for (const d of dots.children) d.classList.remove("on");
    paint();
  }
  button.onclick = () => (timer ? stop() : start());
  bpm.oninput = () => { if (+bpm.value >= SLOW && +bpm.value <= FAST) setBpm(+bpm.value, true); };
  bpm.onchange = () => setBpm(+bpm.value);
  slide.oninput = () => setBpm(+slide.value);
  meter.onchange = () => { state.meter = meter.value; beat = 0; paintDots(); };
  const step = (by) => h("button", { class: "btn", type: "button", "aria-label": `速さを ${Math.abs(by)} ${by < 0 ? "下げる" : "上げる"}`, onclick: () => setBpm(state.bpm + by) }, by < 0 ? "−" : "＋");
  paintMeter(); paint();
  if (!state.meter) meterOf(piece).then((m) => { if (!state.meter) { state.meter = m; paintMeter(); } });
  const tempo = piece.meta.tempo;
  const el = h("div", { class: "metro" }, h("div", { class: "pace" }, step(-2), h("label", {}, h("span", {}, "♩="), bpm), step(2)), slide, dots,
    h("div", { class: "row" }, button, h("label", { class: "row small" }, "拍子", meter)),
    tempo && h("div", { class: "row small" }, [[1, "楽譜の速さ"], [.75, "ゆっくり"], [.5, "半分の速さ"]].map(([r, t]) => h("button", { class: "link", type: "button", onclick: () => setBpm(tempo * r) }, `${t} ♩=${clamp(tempo * r)}`))));
  return { el, button, ready, start, stop, beats, close() { stop(); ctx?.close(); ctx = null; } };
}

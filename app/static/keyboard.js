// 選んだ小節で押さえる鍵を、鍵盤の絵に色で示す
import { h, s } from "./ui.js";

const BLACK = [1, 3, 6, 8, 10], isBlack = (k) => BLACK.includes(k % 12), H = 92, SHORT = 56;
const MIDDLE = 60;

export function keyboard(notes, twoHands) {
  const el = h("div", { class: "keys" });
  if (!notes.length) { el.append(h("p", { class: "small soft" }, "この小節は、休みです。押さえる鍵はありません。")); return { el, draw() {} }; }
  const hand = (n) => (twoHands && n.staff > 0 ? "left" : "right"), HANDS = { right: "右手", left: "左手" };
  const times = [...new Set(notes.map((n) => n.start))].sort((a, b) => a - b);
  // 使う鍵のまわりを、ド〜シ の単位で。短すぎると場所が分かりにくいので 2 オクターブは見せる
  let lo = Math.floor(Math.min(...notes.map((n) => n.key)) / 12) * 12, hi = Math.floor(Math.max(...notes.map((n) => n.key)) / 12) * 12 + 11;
  while (hi - lo < 23) if (lo > MIDDLE) lo -= 12; else hi += 12;
  let step = null; // null は、小節の音をまとめて
  const stage = h("div", { class: "keys-stage" }), said = h("p", { class: "keys-now", "aria-live": "polite" });
  const back = h("button", { class: "btn", type: "button", onclick: () => go(step - 1) }, "前の音"), next = h("button", { class: "btn", type: "button", onclick: () => go(step == null ? 0 : step + 1) });
  const all = h("button", { class: "link", type: "button", onclick: () => go(null) }, "まとめて見る");
  const names = (list) => list.sort((a, b) => a.key - b.key).map((n) => n.name).filter((n, i, a) => a.indexOf(n) === i).join("・");

  function draw() {
    const now = step == null ? notes : notes.filter((n) => n.start <= times[step] && n.end > times[step] + 1e-3);
    const lit = new Map();
    for (const n of now) { const k = lit.get(n.key) || { hands: new Set(), name: n.name }; k.hands.add(hand(n)); lit.set(n.key, k); }
    const whites = [], blacks = [];
    for (let k = lo; k <= hi; k++) (isBlack(k) ? blacks : whites).push(k);
    const w = Math.min(30, Math.max(12, (stage.clientWidth || 320) / whites.length)), bw = w * .64, x = new Map(whites.map((k, i) => [k, i * w]));
    const key = (k, left, width, height, cls) => {
      const on = lit.get(k), kind = on ? (on.hands.size > 1 ? "both" : [...on.hands][0]) : "", mid = left + width / 2;
      // 黒鍵は幅が狭いので、音名と ♯♭ を 2 段に分ける
      const sign = on?.name.match(/[♯♭𝄪]+$/u)?.[0] || "", word = on?.name.slice(0, on.name.length - sign.length), size = Math.min(13, width * .8);
      const text = (t, y, c = "") => { const n = s("text", { x: mid, y, "font-size": size, "text-anchor": "middle", class: c }, t); if (t.length > 1) { n.setAttribute("textLength", Math.min(size * 1.4, width * .94)); n.setAttribute("lengthAdjust", "spacingAndGlyphs"); } return n; };
      return s("g", { class: `${cls} ${kind}`, "data-key": k }, s("rect", { x: left + .5, y: .5, width: width - 1, height: height - 1, rx: Math.min(4, width / 5) }),
        on && [text(word, height - (sign ? size + 7 : 8)), sign && text(sign, height - 6)],
        !on && k === MIDDLE && text("ド", height - 8, "middle"));
    };
    const W = whites.length * w;
    stage.replaceChildren(s("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `押さえる鍵: ${names([...now])}` },
      whites.map((k) => key(k, x.get(k), w, H, "white")), blacks.map((k) => key(k, x.get(k - 1) + w - bw / 2, bw, SHORT, "black"))));
    if (stage.scrollWidth > stage.clientWidth) { const ks = [...lit.keys()]; stage.scrollLeft = (Math.min(...ks) + Math.max(...ks) - 2 * lo) / 2 * W / (hi - lo + 1) - stage.clientWidth / 2; }
    const part = (k) => { const l = now.filter((n) => hand(n) === k); return l.length ? h("span", {}, h("i", { class: k }), `${twoHands ? HANDS[k] + " " : ""}${names(l)}`) : null; };
    said.replaceChildren(...[part("right"), part("left"), h("span", { class: "soft" }, step == null ? "この小節で使う鍵の全部" : `${times.length} 回のうち ${step + 1} 回目`)].filter(Boolean));
    back.disabled = !step;
    next.textContent = step == null ? "1 つずつ見る" : "次の音";
    next.disabled = step === times.length - 1;
    back.hidden = all.hidden = step == null;
  }
  function go(to) { step = to; draw(); }
  el.append(stage, said, h("div", { class: "row" }, back, next, all));
  return { el, draw };
}

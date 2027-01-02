// DOM を組み立てる小さな道具。文字は必ずテキストとして入れるので、入力内容が HTML になることはない。
export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "style") Object.assign(el.style, v);
    else if (k in el && typeof v !== "string" && k !== "list") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(9).filter((x) => x != null && x !== false));
  return el;
}
export function s(tag, props = {}, ...kids) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(props)) if (v != null) el.setAttribute(k, v);
  el.append(...kids.flat().filter((x) => x != null && x !== false));
  return el;
}

export async function api(method, url, body) {
  const form = body instanceof FormData;
  let res;
  try {
    res = await fetch("/api" + url, {
      method, body: form ? body : body && JSON.stringify(body),
      headers: body && !form ? { "Content-Type": "application/json" } : {},
    });
  } catch {
    throw new Error("サーバーにつながりません。通信状況を確認してください。");
  }
  if (!res.ok) {
    const d = await res.json().catch(() => ({}));
    const e = new Error(typeof d.detail === "string" ? d.detail : "うまくいきませんでした。もう一度お試しください。");
    e.status = res.status;
    throw e;
  }
  return res.json();
}
export const get = (u) => api("GET", u);
export const put = (u, b) => api("PUT", u, b);
export const post = (u, b) => api("POST", u, b);
export const del = (u) => api("DELETE", u);

let timer;
export function toast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  clearTimeout(timer);
  timer = setTimeout(() => (t.textContent = ""), 5000);
}

// 送信中の二重押しを防ぎ、エラーをフォームの中に出す
export function form(props, submit, ...kids) {
  const err = h("p", { class: "error", role: "alert", hidden: true });
  const f = h("form", { ...props, onsubmit: async (e) => {
    e.preventDefault();
    const btn = e.submitter;
    err.hidden = true;
    if (btn) btn.disabled = true;
    try { await submit(new FormData(f), f); }
    catch (x) { err.textContent = x.message; err.hidden = false; }
    finally { if (btn) btn.disabled = false; }
  } }, ...kids);
  f.lastElementChild ? f.lastElementChild.before(err) : f.append(err);
  return f;
}

export const field = (label, input, hint) => h("label", {}, label, hint && h("small", {}, hint), input);
export const submit = (text, cls = "main") => h("div", {}, h("button", { class: `btn ${cls}` }, text));
export const input = (name, props = {}) => h("input", { name, ...props });
export const radios = (legend, name, options, value) => h("fieldset", { class: "pick" }, h("legend", {}, legend),
  options.map(([v, text]) => h("label", {}, h("input", { type: "radio", name, required: true, value: String(v), checked: v === value }), text)));

// 楽譜を取り込む所に出す、著作権の注意
export const rightsNote = (teacher) => h("div", { class: "guide-note small" }, h("b", {}, "著作権について"), h("ul", { class: "tips" },
  (teacher ? ["生徒に使わせるための取り込みは、著作権のある曲では、ふつう権利者の許可が要ります。著作権の切れた曲か、許可を得た楽譜を選んでください。",
    "著作権のある曲は、生徒が自分で買った楽譜を、生徒か保護者が取り込んでください。"] :
    ["自分で買った楽譜や、著作権の切れた曲の楽譜を、自分の練習のために取り込んでください。", "借りた楽譜や、ネットに無断で載っている楽譜は取り込まないでください。"])
    .concat("古い曲でも、新しく編曲された楽譜は、編曲した人に権利があることがあります。").map((t) => h("li", {}, t))));

export const HAND = { both: "両手", right: "右手", left: "左手" };
export const STRICT = { 1: "とてもやさしい", 2: "やさしい", 3: "ふつう", 4: "きびしい", 5: "とてもきびしい" };
export const SKILLS = { pitch: "音の正確さ", rhythm: "リズム", melody: "メロディ", chord: "和音", flow: "流れ・テンポ" };
export function today() {
  const d = new Date();
  return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-");
}
export const day = (iso) => { const [, m, d] = iso.split("-"); return `${+m}月${+d}日`; };
export const dur = (sec) => sec < 60 ? `${Math.round(sec)}秒` : `${Math.floor(sec / 60)}分${sec < 600 && Math.round(sec % 60) ? Math.round(sec % 60) + "秒" : ""}`;
export const clock = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
export const signed = (n) => (n > 0 ? "+" : n < 0 ? "−" : "±") + Math.abs(n);
export const level = (v) => v == null ? 0 : v >= 85 ? 3 : v >= 60 ? 2 : 1;

export const legend = (noted) => h("div", { class: "key" },
  [[3, "仕上がり（85点〜）"], [2, "もう少し（60点〜）"], [1, "重点練習"], [0, "まだ"]].map(([c, t]) =>
    h("span", {}, h("i", { class: "s" + c }), t)),
  noted && h("span", {}, h("i", { class: "n" }), "コメントあり"));
export const strip = (p) => h("div", { class: "strip", role: "img",
  "aria-label": `全${p.total}小節のうち${p.mastered}小節が仕上がり、${p.tried}小節を練習済み` },
  p.measures.map((v) => h("i", { class: "s" + level(v) })));

// 花丸
export function hanamaru(size) {
  let petals = "";
  const n = 9, R = 38, c = 50;
  for (let i = 0; i < n; i++) {
    const a = (i / n) * 2 * Math.PI - 1.5, b = ((i + 1) / n) * 2 * Math.PI - 1.5;
    const p = (t) => `${(c + R * Math.cos(t)).toFixed(1)} ${(c + R * Math.sin(t)).toFixed(1)}`;
    petals += (i ? "" : `M${p(a)}`) + `A13.5 13.5 0 0 1 ${p(b)}`;
  }
  return s("svg", { viewBox: "0 0 100 100", width: size, height: size, "aria-hidden": "true", fill: "none", stroke: "currentColor",
    "stroke-width": size < 40 ? 7 : 3, "stroke-linecap": "round" },
    s("path", { d: petals, pathLength: 1 }),
    size < 40 ? s("circle", { cx: 50, cy: 50, r: 18 }) : s("path", { pathLength: 1, d: "M17 52a33 33 0 1 0 6-21" }));
}
export const circle = (size) => s("svg", { viewBox: "0 0 100 100", width: size, height: size, "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": 3, "stroke-linecap": "round" },
  s("path", { d: "M22 28a37 37 0 1 1-7 14", pathLength: 1 }));

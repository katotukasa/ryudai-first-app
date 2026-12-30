// 先生が押せるスタンプ。鍵と名前は app/notify.py の STAMPS と同じにする。
import { h } from "./ui.js";

const RED = "#c4243d", PINK = "#f7b9c4", ORANGE = "#f2b05e", BROWN = "#7a4a12", BLUE = "#2450a4", SKY = "#8fb0e6", YELLOW = "#ffe36e", GREEN = "#7dbb78", DARK = "#1b2a4a";
const line = (c, w = 4) => `fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"`;
const turn = (n, f) => Array.from({ length: n }, (_, i) => `<g transform="rotate(${360 / n * i} 50 50)">${f}</g>`).join("");

export const STAMPS = {
  hanamaru: ["はなまる", turn(9, `<path d="M50 13A13.5 13.5 0 0 1 73.8 21.7" ${line(RED, 5)}/>`) + `<path d="M52.0 50.0L52.3 50.6L52.5 51.3L52.4 52.1L52.1 53.0L51.5 53.8L50.6 54.5L49.4 54.9L48.1 55.0L46.8 54.8L45.4 54.1L44.2 53.1L43.2 51.7L42.6 50.1L42.4 48.2L42.6 46.3L43.4 44.3L44.7 42.6L46.5 41.2L48.7 40.2L51.1 39.7L53.6 39.9L56.2 40.7L58.5 42.2L60.5 44.2L62.0 46.8L62.8 49.7L62.9 52.9L62.2 56.1L60.8 59.1L58.5 61.7L55.6 63.8L52.2 65.2L48.5 65.7L44.7 65.3L41.0 63.9L37.6 61.6L34.8 58.5L32.8 54.8L31.8 50.6L31.7 46.1L32.8 41.7L35.0 37.6L38.1 34.0L42.1 31.3L46.8 29.5L51.8 28.9L56.9 29.5L61.8 31.4L66.2 34.5L69.8 38.6L72.3 43.5L73.6 49.0L73.6 54.8L72.2 60.4L69.4 65.7L65.3 70.2L60.2 73.6L54.4 75.8L48.1 76.5L41.7 75.7" ${line(RED, 5)}/>`],
  great: ["よくできました", turn(5, `<path d="M50 50C32 38 30 18 43 8L50 16L57 8C70 18 68 38 50 50Z" fill="${PINK}" stroke="${RED}" stroke-width="3" stroke-linejoin="round"/>`) + turn(5, `<path d="M50 50V34" ${line(RED, 2.5)}/><circle cx="50" cy="32" r="2.8" fill="${RED}"/>`)],
  sound: ["いい音", `<circle cx="50" cy="50" r="42" fill="#dbe6f8"/><path d="M38 68V30L68 23V61" ${line(BLUE, 6)}/><path d="M38 42L68 35" ${line(BLUE, 6)}/><ellipse cx="31" cy="69" rx="9" ry="7" fill="${BLUE}"/><ellipse cx="61" cy="62" rx="9" ry="7" fill="${BLUE}"/><path d="M80 12v12M74 18h12M17 28v8M13 32h8" ${line(RED, 3.5)}/>`],
  rhythm: ["リズムばっちり", `<path d="M38 12H62L78 88H22Z" fill="${ORANGE}" stroke="${BROWN}" stroke-width="4" stroke-linejoin="round"/><path d="M28 66H72" ${line(BROWN)}/><path d="M50 66L72 20" ${line(DARK)}/><circle cx="64" cy="37" r="6.5" fill="${RED}"/><circle cx="42" cy="76" r="2.5" fill="${DARK}"/><circle cx="58" cy="76" r="2.5" fill="${DARK}"/><path d="M46 79Q50 83 54 79" ${line(DARK, 2.5)}/><path d="M12 30Q6 42 11 54M88 40Q94 50 89 62" ${line(SKY)}/>`],
  tried: ["がんばったね", `<path d="M18 46L20 14L42 26Q50 24 58 26L80 14L82 46Q90 84 50 86Q10 84 18 46Z" fill="${ORANGE}" stroke="${BROWN}" stroke-width="3.5" stroke-linejoin="round"/><path d="M44 28V38M50 27V40M56 28V38" ${line(BROWN, 3)}/><path d="M28 54Q34 46 40 54M60 54Q66 46 72 54" ${line(DARK, 3.5)}/><path d="M46 62H54L50 66Z" fill="${RED}"/><path d="M50 66Q44 74 39 68M50 66Q56 74 61 68" ${line(DARK, 3)}/><circle cx="26" cy="65" r="5.5" fill="${PINK}"/><circle cx="74" cy="65" r="5.5" fill="${PINK}"/>`],
  grow: ["上手になったね", `<path d="M50 8L61 35L90 37L68 56L75 85L50 69L25 85L32 56L10 37L39 35Z" fill="${YELLOW}" stroke="#6b5200" stroke-width="4" stroke-linejoin="round"/><circle cx="42" cy="47" r="3" fill="${DARK}"/><circle cx="58" cy="47" r="3" fill="${DARK}"/><path d="M43 55Q50 62 57 55" ${line(DARK, 3)}/>`],
  slow: ["ゆっくりね", `<ellipse cx="29" cy="73" rx="8" ry="6" fill="${GREEN}"/><ellipse cx="59" cy="73" rx="8" ry="6" fill="${GREEN}"/><circle cx="81" cy="52" r="11" fill="${GREEN}"/><path d="M14 68Q14 30 45 30Q76 30 76 68Z" fill="#4f8f58" stroke="#2f5c39" stroke-width="3.5" stroke-linejoin="round"/><path d="M45 31V67M30 36L24 67M60 36L66 67M18 52H73" ${line("#a8d5a2", 3)}/><circle cx="84" cy="49" r="2.5" fill="${DARK}"/><path d="M81 57Q85 59 88 56" ${line(DARK, 2.5)}/>`],
  again: ["もう一回", `<path d="M78 38A32 32 0 1 0 82 56" ${line(BLUE, 8)}/><path d="M82 18V40H60" ${line(BLUE, 8)}/><circle cx="42" cy="47" r="3.5" fill="${DARK}"/><circle cx="58" cy="47" r="3.5" fill="${DARK}"/><path d="M42 57Q50 65 58 57" ${line(RED, 4)}/>`],
};

export const stampName = (k) => STAMPS[k]?.[0] ?? "スタンプ";

export function stamp(k, size = 64) {
  const el = h("span", { class: "stamp-art", "aria-hidden": "true", style: { width: `${size}px`, height: `${size}px` } });
  if (STAMPS[k]) el.innerHTML = `<svg viewBox="0 0 100 100" width="${size}" height="${size}">${STAMPS[k][1]}</svg>`;
  return el;
}

// 1 つだけ選べて、もう一度押すと外れる
export function stampPicker() {
  let value = null;
  const buttons = Object.keys(STAMPS).map((k) => h("button", { type: "button", "aria-pressed": "false", onclick: () => {
    value = value === k ? null : k;
    buttons.forEach((b, i) => b.setAttribute("aria-pressed", String(Object.keys(STAMPS)[i] === value)));
  } }, stamp(k, 48), stampName(k)));
  return { el: h("div", { class: "stamps", role: "group", "aria-label": "スタンプ" }, buttons), get value() { return value; } };
}

// MusicXML から、どの音が、どの小節の、どの段で、いつ鳴るかを読む
export const NAMES = { C: "ド", D: "レ", E: "ミ", F: "ファ", G: "ソ", A: "ラ", B: "シ" };
const SEMI = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const SIGN = { 1: "♯", "-1": "♭", 2: "𝄪", "-2": "♭♭" };

export const kid = (el, name) => [...el.children].find((c) => c.localName === name);
const num = (el, name) => Number(kid(el, name)?.textContent) || 0;

export function parse(xml) {
  const doc = new DOMParser().parseFromString(xml, "application/xml");
  return doc.querySelector("parsererror") ? null : doc;
}

// start と end は、小節の頭からの拍（四分音符 = 1）。held は、前の音からタイでつながった音
export function readNotes(doc) {
  const out = [];
  let base = 0;
  for (const part of doc.querySelectorAll("part")) {
    let div = 1, staves = 1;
    [...part.children].filter((c) => c.localName === "measure").forEach((measure, m) => {
      let at = 0, start = 0;
      for (const el of measure.children) {
        const d = num(el, "duration") / div;
        if (el.localName === "attributes") { div = num(el, "divisions") || div; staves = Math.max(staves, num(el, "staves")); }
        else if (el.localName === "backup") at -= d;
        else if (el.localName === "forward") at += d;
        else if (el.localName === "note" && !kid(el, "grace")) {
          if (!kid(el, "chord")) { start = at; at += d; }
          const pitch = kid(el, "pitch");
          if (!pitch) continue;
          const step = kid(pitch, "step").textContent.trim(), alter = num(pitch, "alter"), octave = num(pitch, "octave");
          out.push({ el, m, staff: base + (num(el, "staff") || 1) - 1, start: Math.round(start * 1e4) / 1e4, end: start + d, step, alter,
            height: octave * 7 + "CDEFGAB".indexOf(step), key: (octave + 1) * 12 + SEMI[step] + alter, name: NAMES[step] + (SIGN[alter] || ""),
            held: [...el.children].some((c) => c.localName === "tie" && c.getAttribute("type") === "stop") });
        }
      }
    });
    base += staves;
  }
  return out;
}

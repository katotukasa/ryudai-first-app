// 楽譜の編集画面と、楽譜のダウンロード・印刷
import { h, s, post, put, form, field, input, toast, submit } from "./ui.js";
import { library } from "./score.js";
import { withSolfa, circleSolfa, solfaRules, solfaOn } from "./solfa.js";
import { ScoreDoc, EditError, midi, pitchOf } from "./xmledit.js";

const NAMES = { C: "ド", D: "レ", E: "ミ", F: "ファ", G: "ソ", A: "ラ", B: "シ" };
const LENGTHS = [["whole", "全音符"], ["half", "二分音符"], ["quarter", "四分音符"], ["eighth", "八分音符"], ["16th", "十六分音符"]];
const lengthName = (l) => l.type ? (l.dots ? "付点" : "") + (LENGTHS.find(([t]) => t === l.type)?.[1] || "細かい音符") : "小節いっぱい";
const pitchName = (p) => NAMES[p.step] + ({ 1: "♯", "-1": "♭", 2: "𝄪", "-2": "♭♭" }[p.alter] || "") + p.octave;
const options = { autoResize: false, backend: "svg", drawPartNames: false, autoBeam: true, autoGenerateMultipleRestMeasuresFromRestMeasures: false };

// ---------- 下書き ----------
const key = (id) => `draft-${id}`;
const draft = {
  get(id) { try { return localStorage.getItem(key(id)); } catch { return null; } },
  set(id, xml) { try { localStorage.setItem(key(id), xml); } catch { /* 容量がいっぱいなら、下書きなしで続ける */ } },
  drop(id) { try { localStorage.removeItem(key(id)); } catch { /* 同上 */ } },
};
export function clearDrafts() {
  try { Object.keys(localStorage).filter((k) => k.startsWith("draft-")).forEach((k) => localStorage.removeItem(k)); } catch { /* 使えない環境 */ }
}

// ---------- ダウンロードと印刷 ----------
async function scoreXml(piece) {
  const r = await fetch(`/api/pieces/${piece.id}/score`);
  if (!r.ok) throw new Error("楽譜を読み込めませんでした。");
  return r.text();
}
const titled = (xml, title) => { const d = new ScoreDoc(xml); d.setTitle(title); return d.toString(); };

export async function download(piece, xml, title = piece.title) {
  xml = titled(xml ?? await scoreXml(piece), title);
  const url = URL.createObjectURL(new Blob([xml], { type: "application/vnd.recordare.musicxml+xml" }));
  const a = h("a", { href: url, download: `${title.replace(/[\\/:*?"<>|]/g, "_")}.musicxml` });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

export async function printScore(piece, xml, title = piece.title) {
  toast("印刷用の楽譜を作っています…");
  xml = titled(xml ?? await scoreXml(piece), title);
  await library();
  document.getElementById("print")?.remove();
  const box = h("div", { id: "print" });
  document.body.append(box);
  const osmd = new window.opensheetmusicdisplay.OpenSheetMusicDisplay(box, { ...options, drawTitle: true, drawSubtitle: false, drawComposer: true, pageFormat: "A4_P", pageBackgroundColor: "#ffffff" });
  solfaRules(osmd);
  await osmd.load(solfaOn() ? withSolfa(xml) : xml);
  osmd.zoom = .75;
  osmd.render();
  circleSolfa(box);
  toast("印刷画面で「PDF に保存」を選ぶと、PDF になります。");
  await new Promise((r) => setTimeout(r, 300));
  const done = () => { box.remove(); removeEventListener("afterprint", done); };
  addEventListener("afterprint", done);
  window.print();
}

// ---------- 編集 ----------
const noteIcon = (type) => {
  const open = type === "whole" || type === "half", flags = { eighth: 1, "16th": 2 }[type] || 0;
  return s("svg", { viewBox: "0 0 24 32", width: 21, height: 28, "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": 2.4, "stroke-linecap": "round" },
    s("ellipse", { cx: 10, cy: type === "whole" ? 17 : 25, rx: 5.6, ry: 4, transform: `rotate(-20 10 ${type === "whole" ? 17 : 25})`, fill: open ? "none" : "currentColor" }),
    type !== "whole" && s("path", { d: "M15.500 23V5" }), Array.from({ length: flags }, (_, i) => s("path", { d: `M15.500 ${5 + i * 6}c1 4 6 4 5 9` })));
};

export async function editPage(main, piece, { live, go }) {
  const [, original] = await Promise.all([library(), scoreXml(piece)]);
  if (!live()) return;
  const doc = new ScoreDoc(original);
  const clean = doc.toString();
  let cur = doc.events.find((e) => e.m === 0) || doc.events[0], at = 0, pen = { type: "quarter", dots: 0 }, chord = false, saved = clean, places = [], player = null;
  const review = piece.status === "review";
  const dirty = () => doc.toString() !== saved;

  // ----- 楽譜 -----
  const paper = h("div", { class: "osmd" }), ring = h("div", { class: "ring", hidden: true }), glow = h("div", { class: "glow", hidden: true });
  const sheet = h("div", { class: "score editing", tabindex: "0", role: "application", "aria-label": "楽譜。矢印キーで音を選び、上下キーで高さを変えられます" }, h("div", { class: "on-paper" }, paper, glow, ring));
  const osmd = new window.opensheetmusicdisplay.OpenSheetMusicDisplay(paper, { ...options, drawTitle: false, drawingParameters: "compact" });
  solfaRules(osmd);
  let k = 10, barBoxes = [];

  async function draw() {
    const small = sheet.clientWidth < 600;
    await osmd.load(solfaOn() ? withSolfa(doc.toString()) : doc.toString());
    if (!live()) return;
    osmd.zoom = small ? .75 : .95;
    osmd.render();
    circleSolfa(paper);
    k = 10 * osmd.zoom;
    places = [];
    barBoxes = [];
    const by = new Map(doc.events.map((e) => [`${e.m}/${e.staff}/${e.voice}/${e.at.toFixed(4)}`, e]));
    osmd.GraphicSheet.MeasureList.forEach((staves, m) => staves.forEach((g, staff) => {
      if (!g) return;
      const box = g.PositionAndShape, y = box.AbsolutePosition.y;
      const b = barBoxes[m] ??= { x: box.AbsolutePosition.x, w: box.Size.width, y, end: y + 4 };
      b.end = Math.max(b.end, y + 4);
      for (const entry of g.staffEntries) for (const v of entry.graphicalVoiceEntries) {
        const src = v.parentVoiceEntry;
        if (src.IsGrace) continue;
        const ev = by.get(`${m}/${staff}/${src.ParentVoice.VoiceId}/${(src.Timestamp.RealValue * 4).toFixed(4)}`);
        if (!ev) continue;
        const heads = v.notes.map((n) => ({ y: n.PositionAndShape.AbsolutePosition.y, key: n.sourceNote.Pitch ? n.sourceNote.Pitch.getHalfTone() + 12 : null }));
        const whole = ev.rest && kidMeasureRest(ev);
        places.push({ ev, x: whole ? box.AbsolutePosition.x + box.Size.width / 2 : entry.PositionAndShape.AbsolutePosition.x, y, heads });
      }
    }));
    mark();
  }
  const kidMeasureRest = (ev) => ev.notes[0].querySelector("rest")?.getAttribute("measure") === "yes";

  sheet.addEventListener("click", (e) => {
    const r = paper.getBoundingClientRect(), x = (e.clientX - r.left) / k, y = (e.clientY - r.top) / k;
    let best = null, d = 1e9;
    for (const p of places) {
      const dy = y < p.y - 1 ? p.y - 1 - y : y > p.y + 5 ? y - p.y - 5 : 0;
      const near = p.heads.length ? Math.min(...p.heads.map((o) => Math.abs(o.y - y))) : 0;
      const dist = Math.abs(p.x - x) + dy * 2.5 + near * .12;
      if (dist < d) { d = dist; best = p; }
    }
    if (!best) return;
    cur = best.ev;
    at = 0;
    if (!cur.rest && cur.notes.length > 1) {
      const order = cur.notes.map((n, i) => {
        const head = best.heads.find((o) => o.key === midi(pitchOf(n)));
        return [Math.abs((head?.y ?? 99) - y), i];
      }).sort((a, b) => a[0] - b[0]);
      at = order[0][1];
    }
    sheet.focus({ preventScroll: true });
    mark();
    if (!cur.rest) beep([midi(pitchOf(cur.notes[at]))]);
  });

  // ----- 操作盤 -----
  const status = h("p", { class: "now", role: "status" });
  const btn = (label, title, onclick, cls = "") => h("button", { type: "button", class: `tool ${cls}`, title, "aria-label": title, onclick }, label);
  const lens = LENGTHS.map(([t, name]) => btn(noteIcon(t), name, () => setLen({ type: t, dots: 0 })));
  const dot = btn("付点", "付点をつける・外す", () => { const l = shown(); setLen({ type: l.type || "quarter", dots: l.dots ? 0 : 1 }); });
  const chordBtn = btn("和音に足す", "鍵盤で押した音を、選んだ音に重ねる", () => { chord = !chord; mark(); }, "wide");
  const undo = btn("もどす", "ひとつ前にもどす", () => history("undo")), redo = btn("やり直す", "もどしたのを取り消す", () => history("redo"));
  const play = btn("聞く", "選んだ小節から鳴らす", () => toggle());
  const accs = [["♯", 1], ["♮", 0], ["♭", -1]].map(([t, a]) => btn(t, `${{ 1: "シャープ", 0: "ナチュラル", "-1": "フラット" }[a]}にする`, () => onNote((p) => doc.setPitch(cur, at, { ...p, alter: a }))));
  const piano = h("div", { class: "piano", role: "group", "aria-label": "鍵盤" });
  const keys = new Map();
  for (let n = 24; n <= 103; n++) {
    const black = [1, 3, 6, 8, 10].includes(n % 12), o = Math.floor(n / 12) - 1;
    const el = h("button", { type: "button", class: black ? "black" : "white", tabindex: "-1", "aria-label": `${["ド", "ド♯", "レ", "ミ♭", "ミ", "ファ", "ファ♯", "ソ", "ソ♯", "ラ", "シ♭", "シ"][n % 12]}${o}`, onclick: () => press(n) },
      n % 12 === 0 && h("small", {}, `ド${o}`));
    keys.set(n, el);
    piano.append(el);
  }

  const shown = () => cur.rest ? pen : doc.length(cur);
  const keyOf = (e) => ({ m: e.m, staff: e.staff, voice: e.voice, at: e.at });

  function change(fn, { sound, next } = {}) {
    stop();
    try {
      const where = keyOf(cur);
      doc.edit(fn);
      cur = doc.find(where);
      if (next) { const n = doc.step(cur, 1); if (n) { cur = n; at = 0; } }
      at = Math.min(at, cur.notes.length - 1);
      if (sound) beep(sound);
      draft.set(piece.id, doc.toString());
    } catch (e) {
      cur = doc.find(keyOf(cur));
      if (!(e instanceof EditError)) console.error(e);
      toast(e instanceof EditError ? e.message : "この操作はできませんでした。");
    }
    return draw();
  }
  function onNote(fn) {
    if (cur.rest) return toast("先に音符を選んでください。休符には、鍵盤で音を入れられます。");
    change(() => fn(pitchOf(cur.notes[at]))).then(() => cur.rest || beep([midi(pitchOf(cur.notes[at]))]));
  }
  function setLen(l) {
    if (cur.rest) pen = l;
    change(() => doc.setLength(cur, l));
  }
  function press(n) {
    const p = doc.spell(cur, n);
    if (cur.rest) return change(() => doc.write(cur, p, pen), { sound: [n], next: !chord });
    if (chord) return change(() => doc.addToChord(cur, p), { sound: [...cur.notes.map((x) => midi(pitchOf(x))), n] });
    change(() => doc.setPitch(cur, at, p), { sound: [n] });
  }
  function move(dir) { const n = doc.step(cur, dir); if (n) { cur = n; at = 0; mark(true); if (!cur.rest) beep(cur.notes.map((x) => midi(pitchOf(x)))); } }
  function history(which) { stop(); const where = keyOf(cur); doc[which](); cur = doc.find(where); at = 0; draft.set(piece.id, doc.toString()); draw(); }

  function mark(scroll = true) {
    const p = places.find((o) => o.ev === cur), bar = barBoxes[cur.m];
    ring.hidden = !(p || bar);
    if (p) {
      const pitch = cur.rest ? null : midi(pitchOf(cur.notes[at])), head = p.heads.find((o) => o.key === pitch);
      const top = Math.min(p.y - .5, ...p.heads.map((o) => o.y - 1)), end = Math.max(p.y + 4.5, ...p.heads.map((o) => o.y + 1));
      Object.assign(ring.style, { left: (p.x - 1.3) * k + "px", width: 2.6 * k + "px", top: top * k + "px", height: (end - top) * k + "px" });
      ring.replaceChildren(head && cur.notes.length > 1 ? h("i", { style: { top: (head.y - top - .7) * k + "px", height: 1.4 * k + "px" } }) : "");
    } else if (bar) Object.assign(ring.style, { left: bar.x * k + "px", width: bar.w * k + "px", top: bar.y * k + "px", height: (bar.end - bar.y) * k + "px" });
    const l = shown(), real = doc.length(cur);
    status.textContent = `${doc.bars[cur.m].number}小節 ${doc.staves === 2 ? (cur.staff ? "左手" : "右手") : doc.staves > 1 ? `${cur.staff + 1}段目` : ""}　${cur.rest ? "休符" : cur.notes.map((n) => pitchName(pitchOf(n))).join("・")}（${lengthName(real).replace("音符", cur.rest ? "休符" : "音符")}）`;
    lens.forEach((b, i) => b.setAttribute("aria-pressed", String(LENGTHS[i][0] === l.type)));
    dot.setAttribute("aria-pressed", String(!!l.dots));
    chordBtn.setAttribute("aria-pressed", String(chord));
    accs.forEach((b, i) => b.setAttribute("aria-pressed", String(!cur.rest && pitchOf(cur.notes[at]).alter === [1, 0, -1][i])));
    undo.disabled = !doc.past.length;
    redo.disabled = !doc.future.length;
    const on = cur.rest ? [] : cur.notes.map((n) => midi(pitchOf(n)));
    keys.forEach((el, n) => el.classList.toggle("on", on.includes(n)));
    if (on.length) center(on[at]);
    else if (piano.dataset.staff !== String(cur.staff)) center(cur.staff % 2 ? 48 : 67);
    piano.dataset.staff = cur.staff;
    if (scroll && !ring.hidden) {
      const r = ring.getBoundingClientRect(), low = deck.getBoundingClientRect().top;
      if (r.top < 60 || r.bottom > low - 10) scrollBy({ top: r.top - Math.max(80, (low - r.height) / 2), behavior: "auto" });
    }
  }
  const center = (n) => { const el = keys.get(Math.min(103, Math.max(24, n))); piano.scrollLeft = el.offsetLeft - piano.clientWidth / 2; };

  // ----- 音 -----
  let audio;
  const ctx = () => { audio ??= new AudioContext(); audio.resume(); return audio; };
  function tone(n, t, d, out) {
    const a = ctx(), f = 440 * 2 ** ((n - 69) / 12), g = a.createGain(), long = Math.max(.12, d) + .25;
    g.gain.setValueAtTime(0, t);
    g.gain.linearRampToValueAtTime(.16, t + .006);
    g.gain.exponentialRampToValueAtTime(.05, t + Math.min(.5, long * .7));
    g.gain.exponentialRampToValueAtTime(.0005, t + long);
    g.connect(out || a.destination);
    [[1, 1], [2, .35], [3, .12]].forEach(([m, v]) => {
      const o = a.createOscillator(), w = a.createGain();
      o.frequency.value = f * m;
      w.gain.value = v;
      o.connect(w).connect(g);
      o.start(t);
      o.stop(t + long + .02);
    });
  }
  const beep = (list) => { if (!player) list.forEach((n) => tone(n, ctx().currentTime + .01, .35)); };
  const label = (t) => (play.textContent = t);
  function stop() { if (!player) return; clearInterval(player.timer); player.out.disconnect(); player = null; glow.hidden = true; label("聞く"); }
  function toggle() {
    if (player) return stop();
    const { notes, bars, end } = doc.sounds(cur.m), beat = 60 / (piece.meta.tempo || 100), a = ctx(), out = a.createGain(), t0 = a.currentTime + .1;
    out.connect(a.destination);
    label("止める");
    let i = 0;
    const tick = () => {
      const now = a.currentTime - t0;
      while (i < notes.length && notes[i].t * beat < now + .6) { const n = notes[i++]; tone(n.key, t0 + n.t * beat, n.d * beat, out); }
      const b = bars.findLast((x) => x.t * beat <= now), box = b && barBoxes[b.m];
      glow.hidden = !box;
      if (box) Object.assign(glow.style, { left: box.x * k + "px", width: box.w * k + "px", top: (box.y - 1) * k + "px", height: (box.end - box.y + 2) * k + "px" });
      if (now > end * beat + .3) stop();
    };
    player = { out, timer: setInterval(tick, 100) };
    notes.sort((x, y) => x.t - y.t);
    tick();
  }

  const row = (...c) => h("div", { class: "tools" }, c);
  const deck = h("section", { class: "deck", "aria-label": "編集の道具" }, h("div", { class: "in" },
    h("div", { class: "tools" }, btn("◀", "前の音へ", () => move(-1)), btn("▶", "次の音へ", () => move(1)), status, play, undo, redo),
    row(...lens, dot, ...accs, btn("▲", "1 つ上の音へ", () => onNote(() => doc.shift(cur, at, 1))), btn("▼", "1 つ下の音へ", () => onNote(() => doc.shift(cur, at, -1))),
      chordBtn, btn("音を消す", "選んだ音を消して休符にする", () => change(() => doc.remove(cur, at)), "wide"),
      btn("小節を足す", "この小節の後ろに、空の小節を足す", () => { const m = cur.m; change(() => doc.addBar(m)).then(() => { cur = doc.events.find((e) => e.m === m + 1 && e.staff === cur.staff) || cur; at = 0; mark(); }); }, "wide"),
      btn("小節を消す", "この小節を消す", () => change(() => doc.removeBar(cur.m)), "wide"),
      btn("別の動きを重ねる", "この小節の同じ段に、もう 1 つ別のリズムを書けるようにする", () => { let v; const { m, staff } = cur; change(() => { v = doc.addVoice(cur); }).then(() => { const n = v && doc.events.find((e) => e.m === m && e.staff === staff && e.voice === v); if (n) { cur = n; at = 0; mark(); } }); }, "wide")),
    piano));

  const onkey = (e) => {
    if (e.target.closest("input, textarea, select, form")) return;
    const mod = e.ctrlKey || e.metaKey, code = e.key;
    const map = { ArrowLeft: () => move(-1), ArrowRight: () => move(1), ArrowUp: () => onNote(() => doc.shift(cur, at, mod ? 7 : 1)), ArrowDown: () => onNote(() => doc.shift(cur, at, mod ? -7 : -1)),
      Delete: () => change(() => doc.remove(cur, at)), Backspace: () => change(() => doc.remove(cur, at)) };
    const fn = mod && code.toLowerCase() === "z" ? () => history(e.shiftKey ? "redo" : "undo") : mod && code.toLowerCase() === "y" ? () => history("redo") : map[code];
    if (!fn) return;
    e.preventDefault();
    fn();
  };

  // ----- 保存 -----
  const name = input("title", { required: true, maxlength: 40, value: `${piece.title.slice(0, 36)}（編曲）` });
  const upload = (extra) => { const f = new FormData(); f.set("file", new Blob([doc.toString()], { type: "application/xml" }), "score.musicxml"); for (const x in extra) f.set(x, extra[x]); return f; };
  const finish = (msg, to) => { saved = doc.toString(); draft.drop(piece.id); toast(msg); go(to); };
  const saveOver = async () => {
    await post(`/pieces/${piece.id}/score`, upload({ keep: "true" }));
    finish("楽譜を直しました。", review ? `#/p/${piece.id}/check` : `#/p/${piece.id}`);
  };
  const saveNew = async (f) => {
    const title = f.get("title").trim(), d = new ScoreDoc(doc.toString());
    d.setTitle(title);
    const r = await post(`/students/${piece.student_id}/pieces`, (() => { const x = new FormData(); x.set("title", title); x.set("file", new Blob([d.toString()], { type: "application/xml" }), "score.musicxml"); return x; })());
    await put(`/pieces/${r.id}`, { title, tempo: piece.meta.tempo, skip: doc.bars.length === piece.meta.measures ? piece.meta.skip : [] });
    finish("編曲した楽譜を保存しました。", `#/p/${r.id}`);
  };
  const card = (title, ...c) => h("section", { class: "sheet" }, h("h2", {}, title), c);
  const over = form({}, saveOver, h("p", {}, review ? "読み取りの間違いを直したら、保存して確認の画面に戻ります。" : "読み取りの間違いなどを直すときに使います。元の楽譜は残りません。これまでの採点はそのままです。"), submit(review ? "直した楽譜を保存する" : "元の楽譜を置きかえる", review ? "main" : ""));
  const out = (fn) => () => fn(piece, doc.toString(), dirty() ? name.value.trim() || piece.title : piece.title).catch((e) => toast(e.message));
  const old = draft.get(piece.id), resume = old && old !== clean && h("section", { class: "sheet row" }, h("p", { style: { flex: "1 1 14rem" } }, "保存していない編集が残っています。"),
    h("button", { class: "btn main", type: "button", onclick: () => { try { doc.read(old); doc.past.push(clean); cur = doc.events[0]; at = 0; resume.remove(); draw(); } catch { draft.drop(piece.id); toast("前の編集を読み込めませんでした。"); } } }, "続きから始める"),
    h("button", { class: "btn", type: "button", onclick: () => { draft.drop(piece.id); resume.remove(); } }, "使わない"));

  let ends;
  main.replaceChildren(
    h("div", { class: "head" }, h("div", {}, h("a", { class: "back", href: review ? `#/p/${piece.id}/check` : `#/p/${piece.id}` }, review ? "楽譜の確認に戻る" : "曲に戻る"), h("h1", {}, `${piece.title}を編集`),
      h("p", { class: "soft" }, "楽譜の音符か休符を押して選び、下の道具で変えます。休符を選んで鍵盤を押すと、音符が入ります。")),
      h("button", { class: "btn main", type: "button", onclick: () => ends.scrollIntoView({ block: "start" }) }, "保存・ダウンロードへ")),
    h("div", { class: "stack" }, resume || "", sheet,
      ends = h("div", { class: "cols even ends" },
        !review && card("新しい曲として保存", form({}, saveNew, h("p", {}, "元の曲と採点はそのまま残ります。保存した楽譜でも、録音と採点ができます。"), field("曲名", name), submit("保存する"))),
        card(review ? "保存" : "元の曲を直す", over),
        card("ダウンロード", h("p", {}, "いま見えている楽譜を、保存する前でもダウンロードできます。"),
          h("div", { class: "row", style: { margin: ".9rem 0 .5rem" } }, h("button", { class: "btn", type: "button", onclick: out(printScore) }, "PDF・印刷"), h("button", { class: "btn", type: "button", onclick: out(download) }, "MusicXML")),
          h("p", { class: "small soft" }, "MusicXML は、MuseScore などの楽譜ソフトで開ける形式です。")))),
    deck);
  await draw();
  if (!live()) return;
  scrollTo(0, 0);
  addEventListener("keydown", onkey);
  let width = sheet.clientWidth, timer;
  const watch = new ResizeObserver(() => { if (Math.abs(sheet.clientWidth - width) < 8) return; clearTimeout(timer); timer = setTimeout(() => { width = sheet.clientWidth; draw(); }, 200); });
  watch.observe(sheet);
  return () => { stop(); audio?.close(); watch.disconnect(); clearTimeout(timer); removeEventListener("keydown", onkey); };
}

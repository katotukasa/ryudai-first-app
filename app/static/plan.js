// 月のカレンダー。練習した日と、先生が決めた練習日を重ねて見せる。
import { h, get, post, put, del, form, field, input, submit, toast, today, day as dayText, dur, hanamaru } from "./ui.js";

const pad = (n) => String(n).padStart(2, "0");
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const date = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d || 1); };
const plus = (s, n) => { const d = date(s); d.setDate(d.getDate() + n); return iso(d); };
const WEEK = "月火水木金土日";
const full = (s) => `${dayText(s)}（${WEEK[(date(s).getDay() + 6) % 7]}）`;
const minutes = (sec) => Math.max(1, Math.round(sec / 60));

// 予定と実際を比べた、その日の状態
const stateOf = (plans, sec, d) => !plans.length ? "" : sec ? "done" : d < today() ? "past" : "todo";
export const planText = (p) => [p.minutes && `${p.minutes} 分`, p.note].filter(Boolean).join("　");

// 次の練習日（生徒の最初の画面に出す）
export const nextPlans = (plans) => h("ul", { class: "list" }, plans.map((p) => h("li", { style: { padding: ".5rem 0" } },
  h("b", {}, p.day === today() ? "きょう" : full(p.day)), planText(p) && h("div", {}, planText(p)), p.author && h("div", { class: "small soft" }, `${p.author}先生が決めました`))));

function planForm(p, { act, reload, group }) {
  // 1 件の練習日を直す・消す。group はクラスの画面で、同じ練習日の生徒をまとめて扱う
  const later = () => box.querySelector("[name=later]").checked;
  const box = form({}, async (f) => {
    const r = await put(`/plans/${p.id}`, { day: f.get("day"), minutes: +f.get("minutes") || null, note: f.get("note"), later: later(), everyone: group });
    toast(`練習日を ${r.count} 件直しました。`);
    await reload(f.get("day"));
  }, h("div", { class: "two" }, field("日付", input("day", { type: "date", required: true, value: p.day })),
    field("目標の時間（分）", input("minutes", { type: "number", min: 1, max: 600, inputmode: "numeric", value: p.minutes ? String(p.minutes) : "" }))),
    field("練習すること", input("note", { maxlength: 300, value: p.note })),
    h("label", { class: "check" }, input("later", { type: "checkbox" }), "これより後の、いっしょに決めた練習日も同じように変える"),
    h("div", { class: "row" }, submit("直す"), h("button", { class: "link", type: "button", onclick: act(async () => {
      if (!confirm(later() ? "この日と、これより後の、いっしょに決めた練習日を消します。" : "この練習日を消します。")) return;
      const r = await del(`/plans/${p.id}?later=${later()}&everyone=${!!group}`);
      toast(`練習日を ${r.count} 件消しました。`);
      await reload();
    }) }, "この練習日を消す")));
  return h("details", {}, h("summary", {}, "直す・消す"), box);
}

// kind: "student" か "class"
export async function calendarPage(main, { kind, id, back, live, act, sheet }) {
  const klass = kind === "class", url = klass ? `/classes/${id}/calendar` : `/students/${id}/calendar`;
  let month = today().slice(0, 7), data = await get(`${url}?month=${month}`), picked = today(), choosing = false;
  if (!live()) return;
  const chosen = new Set(), canEdit = klass || data.relation === "teacher";
  const grid = h("div", { class: "month", role: "group" }), title = h("h2", { "aria-live": "polite" }), side = h("div", { class: "stack" }), note = h("p", { class: "small soft" });
  const reload = async (to) => {
    if (to) { picked = to; month = to.slice(0, 7); }
    data = await get(`${url}?month=${month}`);
    if (live()) draw();
  };
  const go = (n) => act(async () => { const d = date(month); d.setMonth(d.getMonth() + n); month = iso(d).slice(0, 7); picked = today().startsWith(month) ? today() : `${month}-01`; await reload(); });

  function draw() {
    const first = date(month), days = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate(), lead = (first.getDay() + 6) % 7;
    title.textContent = `${first.getFullYear()}年${first.getMonth() + 1}月`;
    grid.replaceChildren(...[...WEEK].map((w) => h("span", { class: "wd", "aria-hidden": "true" }, w)), ...Array.from({ length: lead }, () => h("span")),
      ...Array.from({ length: days }, (_, i) => {
        const d = `${month}-${pad(i + 1)}`, plans = data.plans.filter((p) => p.day === d), did = (klass ? data.days : data.takes).filter((t) => t.day === d);
        const sec = did.reduce((a, t) => a + t.seconds, 0), st = klass ? (plans.length ? "todo" : "") : stateOf(plans, sec, d);
        const on = klass ? new Set(plans.map((p) => p.student_id)).size : plans.length;
        const label = [full(d), klass ? did.length && `${did.length}人が練習` : sec && `${minutes(sec)}分練習`,
          on && (klass ? `練習日 ${on}人` : { done: "練習日、できました", past: "練習日、記録なし", todo: "練習日" }[st])].filter(Boolean).join("、");
        return h("button", { type: "button", class: `d ${st}${sec ? ` did${sec >= 1800 && !klass ? " more" : ""}` : ""}${d === today() ? " now" : ""}`, "aria-label": label,
          "aria-pressed": String(choosing ? chosen.has(d) : d === picked),
          onclick: () => { if (choosing) chosen.has(d) ? chosen.delete(d) : chosen.add(d); else picked = d; draw(); grid.querySelector(`[aria-label^="${full(d)}"]`)?.focus(); } },
          h("b", {}, i + 1), st === "done" ? hanamaru(20) : st && h("i", {}), sec > 0 && h("small", {}, klass ? `${did.length}人` : `${minutes(sec)}分`));
      }));
    grid.classList.toggle("choosing", choosing);
    counter.hidden = !choosing;
    const all = data.plans, past = all.filter((p) => p.day <= today());
    const ok = past.filter((p) => (klass ? data.days : data.takes).some((t) => t.day === p.day && (!klass || t.student_id === p.student_id)));
    const daysDone = new Set((klass ? data.days : data.takes).map((t) => t.day)).size;
    note.textContent = klass ? (past.length ? `きょうまでの練習日 ${past.length} 人日のうち、${ok.length} 人日で練習しました。` : "") :
      `この月は ${daysDone} 日練習しました。${past.length ? `きょうまでの練習日 ${new Set(past.map((p) => p.day)).size} 日のうち、${new Set(ok.map((p) => p.day)).size} 日できました。` : ""}`;
    counter.textContent = chosen.size ? `選んだ日 ${chosen.size} 日: ${[...chosen].sort().slice(0, 8).map(dayText).join("、")}${chosen.size > 8 ? "…" : ""}` : "カレンダーで、練習日にする日を押してください。いくつでも選べます。";
    side.replaceChildren(choosing ? chooser : detail());
  }

  const counter = h("p", { class: "picks", "aria-live": "polite" });
  const stopChoosing = () => { choosing = false; chosen.clear(); draw(); };
  const chooser = canEdit && sheet("練習日を決める", form({}, async (f) => {
    if (!chosen.size) throw new Error("カレンダーで、日を選んでください。");
    const students = klass ? f.getAll("who").map(Number) : [id], weeks = +f.get("weeks");
    if (!students.length) throw new Error("生徒を選んでください。");
    const days = [...new Set([...chosen].flatMap((d) => Array.from({ length: weeks }, (_, i) => plus(d, i * 7))))];
    const r = await post("/plans", { students, days, minutes: +f.get("minutes") || null, note: f.get("note") });
    toast(`練習日を ${r.count} 件決めました。`);
    picked = [...chosen].sort()[0];
    choosing = false; chosen.clear();
    await reload(picked);
  }, klass && h("fieldset", { class: "pick" }, h("legend", {}, "生徒"), data.students.map((s) => h("label", {}, h("input", { type: "checkbox", name: "who", value: String(s.id), checked: true }), s.name))),
    h("div", { class: "two" }, field("くり返し", h("select", { name: "weeks" }, [[1, "しない"], [4, "毎週、4 週間"], [8, "毎週、8 週間"], [12, "毎週、12 週間"]].map(([v, t]) => h("option", { value: String(v) }, t)))),
      field("目標の時間（分）", input("minutes", { type: "number", min: 1, max: 600, inputmode: "numeric" }))),
    field("練習すること", input("note", { maxlength: 300 }), "例: 左手だけ、5〜8小節をゆっくり"),
    h("div", { class: "row" }, submit("練習日にする"), h("button", { class: "link", type: "button", onclick: stopChoosing }, "やめる"))));
  const tool = { act, reload, group: klass };

  function detail() {
    const plans = data.plans.filter((p) => p.day === picked), body = [];
    if (klass) {
      const groups = new Map();
      for (const p of plans) {
        const k = JSON.stringify([p.series, p.minutes, p.note]);
        if (!groups.has(k)) groups.set(k, []);
        groups.get(k).push(p);
      }
      const name = (sid) => data.students.find((s) => s.id === sid)?.name;
      for (const g of groups.values()) body.push(h("div", { class: "plan" }, h("b", {}, planText(g[0]) || "練習日"), h("div", { class: "small soft" }, g.map((p) => name(p.student_id)).join("、")), planForm(g[0], tool)));
      const did = data.days.filter((t) => t.day === picked);
      body.push(data.students.length ? h("ul", { class: "list" }, data.students.map((s) => {
        const t = did.find((x) => x.student_id === s.id), due = plans.some((p) => p.student_id === s.id);
        return h("li", {}, h("a", { class: "item", href: `#/s/${s.id}/cal` }, h("div", { class: "top" }, h("b", {}, s.name),
          h("span", { class: "small soft" }, t ? `${minutes(t.seconds)} 分練習` : due ? (picked < today() ? "練習日、記録なし" : "練習日") : "ー"))));
      })) : h("p", { class: "empty" }, "まだ生徒がいません。"));
    } else {
      const takes = data.takes.filter((t) => t.day === picked);
      for (const p of plans) body.push(h("div", { class: "plan" }, h("b", {}, { done: "練習日、できました", past: "練習日", todo: "練習日" }[stateOf(plans, takes.length, picked)]),
        planText(p) && h("p", {}, planText(p)), p.author && h("div", { class: "small soft" }, `${p.author}先生が決めました`), canEdit && planForm(p, tool)));
      body.push(takes.length ? h("ul", { class: "list" }, takes.map((t) => h("li", {}, h("a", { class: "item", href: `#/t/${t.id}` },
        h("div", { class: "top" }, h("b", {}, t.title || "練習の記録"), t.total != null && h("span", { class: "pt" }, t.total, h("small", {}, "点"))),
        h("div", { class: "small soft" }, dur(t.seconds), t.audio ? "" : "　録音なし"), t.memo && h("div", { class: "small" }, t.memo))))) :
        h("p", { class: "empty" }, picked > today() ? (plans.length ? "" : "予定はありません。") : "この日の練習の記録はありません。"));
    }
    return sheet(full(picked), body);
  }

  const key = h("div", { class: "key" }, klass ? [h("span", {}, h("i", { class: "k did" }), "練習した生徒がいる日"), h("span", {}, h("i", { class: "k todo" }), "練習日")] :
    [h("span", {}, h("i", { class: "k did" }), "練習した日"), h("span", {}, h("i", { class: "k more" }), "30 分以上"), h("span", {}, h("i", { class: "k todo" }), "練習日"), h("span", {}, hanamaru(18), "練習日にできた")]);
  main.replaceChildren(
    h("div", { class: "head" }, h("div", {}, h("a", { class: "back", href: back.href }, back.text), h("h1", {}, klass ? `${data.name}のカレンダー` : back.mine ? "練習カレンダー" : `${data.name}さんのカレンダー`)),
      canEdit && h("button", { class: "btn main", type: "button", onclick: () => { choosing = true; draw(); grid.scrollIntoView({ block: "nearest" }); } }, "練習日を決める")),
    h("div", { class: "cols" }, h("section", { class: "sheet" }, h("div", { class: "turn" }, h("button", { class: "btn", type: "button", "aria-label": "前の月", onclick: go(-1) }, "◀"), title, h("button", { class: "btn", type: "button", "aria-label": "次の月", onclick: go(1) }, "▶")),
      counter, grid, key, note), side));
  draw();
}

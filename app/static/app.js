import { h, s, get, post, put, del, form, field, radios, toast, today, day, dur, clock, signed, legend, strip, hanamaru, circle, submit, input, HAND, SKILLS, STRICT, rightsNote } from "./ui.js";
import { lineChart, calendar } from "./charts.js";
import { editPage, download, printScore, clearDrafts } from "./edit.js";
import { waveView, player, span } from "./wave.js";
import { stamp, stampName, stampPicker } from "./stamps.js";
import { calendarPage, nextPlans } from "./plan.js";
import { scoreView, pagesView } from "./score.js";
import { metronome } from "./metronome.js";
import { keyboard } from "./keyboard.js";
import { helpPage, firstSteps } from "./help.js";
import { record, fileToWav, MAX_SECONDS } from "./recorder.js";

const main = document.getElementById("app"), bar = document.getElementById("bar");
let me = null, cleanup = null, turn = 0;
const go = (hash) => { if (location.hash === hash) route(); else location.hash = hash; };
const sheet = (title, ...kids) => h("section", { class: "sheet" }, title && h("h2", {}, title), ...kids);
const STATUS = { reading: "楽譜を読み取り中", review: "楽譜の確認待ち", failed: "楽譜を読めませんでした" };
const greet = (title, text) => h("div", { class: "greet" }, h("img", { src: "cat.svg", alt: "", width: 300, height: 130 }), h("div", {}, h("h1", {}, title), h("p", { class: "soft" }, text), h("p", { class: "row small" }, h("a", { href: "#/help" }, "使い方"), h("a", { href: "#/metronome" }, "メトロノーム"))));
const home = (sid) => (me.role === "student" ? "#/" : `#/s/${sid}`);
const act = (fn) => async (e) => {
  const b = e.currentTarget;
  b.disabled = true;
  try { await fn(); } catch (x) { toast(x.message); } finally { b.disabled = false; }
};

function header() {
  bar.replaceChildren(...(me ? [h("nav", {}, h("a", { class: "brand", href: "#/" }, h("img", { src: "icon.svg", alt: "", width: 32, height: 32 }), "ピアノート"),
    bell, h("a", { href: "#/me" }, me.name),
    h("button", { type: "button", onclick: act(async () => { await post("/logout"); clearDrafts(); me = null; go("#/"); }) }, "ログアウト"))] : []));
}

// ---------- お知らせ ----------
const who = (n) => `${n.name}${{ teacher: "先生", parent: "さん（保護者）", student: "さん" }[n.role]}`;
const strips = document.getElementById("news"), pageTitle = document.title;
const badge = h("b", { hidden: true }), bell = h("a", { class: "bell", href: "#/news", "aria-label": "お知らせ" },
  s("svg", { viewBox: "0 0 24 24", width: 24, height: 24, "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round" },
    s("path", { d: "M6 16V11a6 6 0 0 1 12 0v5l1.500 2h-15zM10 20.500a2.200 2.200 0 0 0 4 0" })), badge);
let told = "", active = Date.now(), asked = 0;
async function checkNews() {
  if (!me) { strips.replaceChildren(); document.title = pageTitle; told = ""; return; }
  const mine = me;
  asked = Date.now();
  const n = await get("/news").catch(() => null);
  if (!n || me?.id !== mine.id) return;
  badge.hidden = !n.count;
  badge.textContent = n.count > 99 ? "99+" : n.count;
  bell.setAttribute("aria-label", n.count ? `お知らせ ${n.count} 件` : "お知らせ");
  document.title = (n.count ? `(${n.count}) ` : "") + pageTitle;
  const top = n.items[0];
  if (!top || location.hash === "#/news") strips.replaceChildren();
  else if (top.created > told) strips.replaceChildren(h("div", { class: "in" }, h("p", {}, h("b", {}, top.kind === "request" ? "クラスへの誘いが届きました" : top.kind === "take" ? `${top.student}さんの新しい録音が届きました` : `${who(top)}からコメントが届きました`),
    h("span", {}, top.kind === "request" ? `${top.school}　${top.name}` : top.kind === "take" ? top.title || "練習の記録" : [top.stamp && `「${stampName(top.stamp)}」のスタンプ`, top.body].filter(Boolean).join("　"))),
    h("a", { class: "btn red", href: top.kind === "request" ? "#/" : `#/t/${top.practice_id}` }, "見る"), h("button", { class: "link", type: "button", onclick: () => strips.replaceChildren() }, "閉じる")));
  if (top?.created > told) told = top.created;
}
// 画面を見ている間だけ、1 分ごとに確かめる。10 分さわっていなければ休む
for (const e of ["pointerdown", "keydown", "scroll"]) addEventListener(e, () => { const rest = Date.now() - active > 6e5; active = Date.now(); if (rest) checkNews(); }, { passive: true, capture: true });
const due = () => me && !document.hidden && Date.now() - asked > 55000;
setInterval(() => { if (due() && Date.now() - active < 6e5) checkNews(); }, 10000);
document.addEventListener("visibilitychange", () => { if (due()) { active = Date.now(); checkNews(); } });

async function newsPage(live) {
  const n = await get("/news");
  if (!live()) return;
  main.replaceChildren(h("div", { class: "head" }, h("div", {}, h("a", { class: "back", href: "#/" }, "最初の画面に戻る"), h("h1", {}, "お知らせ")),
    n.items.some((x) => x.kind !== "request") && h("button", { class: "btn", type: "button", onclick: act(async () => { await post("/news/read"); await checkNews(); route(); }) }, "すべて読んだことにする")),
    h("div", { class: "stack" }, sheet(n.count ? `新しいお知らせ ${n.count} 件` : null, n.items.length ? h("ul", { class: "list" }, n.items.map((x) => h("li", {}, h("a", { class: "item", href: x.kind === "request" ? "#/" : `#/t/${x.practice_id}` },
      h("div", { class: "top" }, h("b", {}, x.kind === "request" ? "クラスへの誘い" : x.kind === "take" ? `${x.student}さんの録音` : who(x)), h("span", { class: "small soft" }, new Date(x.created).toLocaleString("ja-JP", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }))),
      h("div", { class: "small soft" }, (x.kind === "request" ? [x.school, x.name, me.role === "parent" && `${x.student}さん`] : x.kind === "take" ? [x.title || "練習の記録", dur(x.seconds), x.total != null && `${x.total}点`] : [me.role !== "student" && `${x.student}さん`, x.title || "練習の記録", x.place]).filter(Boolean).join("　")),
      x.stamp && h("div", { class: "pressed" }, stamp(x.stamp, 40), stampName(x.stamp)), x.body && h("div", { class: "said" }, x.body), x.memo && h("div", { class: "small" }, x.memo))))) : h("p", { class: "empty" }, "新しいお知らせはありません。")),
      mailSheet(() => route())));
}

// 通知先のメールアドレス。子どものアカウントの分は保護者に届く
// 通知先は全員に登録してもらう。届かなくて先へ進めないことがないよう、アドレスを入れたあとの確認は後回しにできる
let mailLater = false;
const needsMail = () => me.mail && !me.managed && !me.pending && !me.email && !me.parent_mail && !mailLater;
const whose = (value) => radios("だれのアドレス", "whose", [["parent", "保護者"], ["me", "自分"]], value);
const WHOSE = "お子さまの場合は、保護者のアドレスをおすすめします。先生のコメントに、保護者の方が気づけます。";
function mailPage() {
  const later = h("p", {}, h("button", { class: "link", type: "button", onclick: () => { mailLater = true; route(); } }, "あとで確認する"), h("span", { class: "small soft" }, "　確認が済むまで、メールは届きません。"));
  later.hidden = !me.email_draft;
  main.replaceChildren(greet("お知らせの届け先", me.role === "teacher" ? "生徒が録音すると、メールでお知らせします。" : "先生のコメントが届くと、メールでお知らせします。"),
    h("div", { class: "stack", style: { maxWidth: "36rem" } }, mailSheet(() => route(), () => { later.hidden = false; }), later));
}
function mailSheet(done, failed) {
  if (!me.mail || me.pending) return "";
  const what = me.role === "teacher" ? "担当の生徒の新しい録音" : "先生のコメント";
  if (me.managed) return sheet("メールでの通知", h("p", {}, me.parent_mail ? "先生のコメントは、保護者のメールアドレスに届きます。" : "先生のコメントは、保護者のメールアドレスに届きます。まだアドレスが登録されていないので、保護者の画面で登録してもらってください。"));
  const again = async () => { me = await get("/me"); done(); };
  const off = (label) => h("button", { class: "link", type: "button", onclick: act(async () => { await del("/me/email"); toast("通知先を外しました。"); await again(); }) }, label);
  const ask = () => form({}, async (f) => { 
      try { await post("/me/email", { email: f.get("email"), parent: f.get("whose") === "parent" }); } catch (e) { if (e.status === 502 || e.status === 429) failed?.(); throw e; }
      toast("確認コードを送りました。"); await again(); },
    me.role === "student" && whose(me.email || me.email_draft ? (me.email_draft ? me.email_new_parent : me.email_parent) ? "parent" : "me" : null),
    me.role === "student" && h("p", { class: "small soft" }, WHOSE),
    field("メールアドレス", input("email", { type: "email", required: true, maxlength: 254, autocomplete: "email", value: me.email_draft || "" }), "確認コードを送ります。通知のほかには使いません"), submit("確認コードを送る"));
  if (me.email_new) return sheet("メールでの通知", form({}, async (f) => { await post("/me/email/verify", { code: f.get("code") }); toast("メールで通知します。"); await again(); },
    h("p", {}, `${me.email_new} に送った 6 けたの確認コードを${me.email_new_parent ? "保護者に聞いて、" : ""}入力してください。届かないときは、迷惑メールも確かめてください。`),
    field("確認コード", input("code", { required: true, inputmode: "numeric", autocomplete: "one-time-code", maxlength: 7 })), submit("確認する")), h("p", {}, off("アドレスを入れ直す")));
  if (me.email) return sheet("メールでの通知", h("p", {}, `${what}を ${me.email}${me.email_parent ? "（保護者）" : ""} に送ります。`), h("p", { class: "small soft" }, me.role === "teacher" ? "30 分ごとに 1 通にまとめて送ります。先にアプリで開いたものは送りません。" : "書かれてから 2 分ほど待って、まとめて送ります。先にアプリで読んだものは送りません。"),
    h("details", {}, h("summary", {}, "アドレスを変える"), ask()), h("p", {}, off("このアドレスを外す")));
  return sheet("メールでの通知", h("p", {}, `${what}が届いたら、メールでもお知らせします。`), me.parent_mail && h("p", {}, "保護者のアドレスには、もう届くようになっています。自分でも受け取りたいときだけ登録してください。"), ask());
}

// 再設定コードは一度しか見せられないので、控えたことを確かめてから進む
function showRecovery(code) {
  main.replaceChildren(h("section", { class: "sheet stack", style: { maxWidth: "36rem", margin: "2rem auto" } },
    h("h1", {}, "再設定コードを控えてください"),
    h("p", {}, "パスワードを忘れたときに、このコードで決め直せます。この画面を閉じると、もう表示できません。紙に書くか、写真に撮っておいてください。"),
    h("p", { class: "code" }, code),
    h("div", {}, h("button", { class: "btn main", type: "button", onclick: () => go("#/") }, "控えました"))));
}

// ---------- ログイン ----------
async function gate(live) {
  const config = await get("/config").catch(() => ({}));
  if (!live()) return;
  const body = h("div");
  const enter = async (code) => { me = await get("/me"); mailLater = false; header(); code ? showRecovery(code) : go("#/"); };
  const val = (f, k) => f.get(k).trim();
  const id = () => field("ログイン ID", input("login", { required: true, autocomplete: "username", autocapitalize: "none", pattern: "[A-Za-z0-9_.\\-]{3,30}", title: "半角の英数字 3〜30 文字" }), "半角の英数字 3〜30 文字");
  // 生徒は、コードをあとから入れられる
  const signup = input("signup_code", { autocomplete: "off" }), signupHint = h("small"), signupName = h("span");
  const whoIs = radios("使う人", "role", [["student", "ピアノを習う人"], ["parent", "保護者"], ["teacher", "ピアノの先生"]], "student");
  const mailOf = whose(null), mailHint = h("p", { class: "small soft" }, WHOSE);
  whoIs.onchange = () => {
    const student = whoIs.querySelector("[value=student]").checked;
    signup.required = !student;
    mailOf.hidden = mailOf.disabled = mailHint.hidden = !student;
    signupName.textContent = student ? "登録コード（あとからでも入力できます）" : "登録コード";
    signupHint.textContent = student ? "先生がいない方は、運営者から受け取った登録コードを入力してください。先生に習っている方は、空のまま登録して、あとで先生のコードを入力できます" : "試験公開中です。運営者から受け取ったコードを入力してください";
  };
  whoIs.onchange();
  const tabs = {
    login: ["ログイン", () => form({}, async (f) => { await post("/login", { login: val(f, "login"), password: f.get("password") }); await enter(); },
      id(), field("パスワード", input("password", { type: "password", required: true, autocomplete: "current-password" })), submit("ログイン"),
      h("div", {}, h("button", { class: "link", type: "button", onclick: () => open("reset") }, "パスワードを忘れたとき")))],
    join: ["はじめて使う", () => form({}, async (f) => {
      const r = await post("/register", { login: val(f, "login"), name: val(f, "name"), password: f.get("password"), role: f.get("role"), signup_code: f.get("signup_code") || "",
        ...(config.mail && { email: val(f, "email"), email_parent: f.get("whose") === "parent" }) });
      // コードなしの生徒には、使い始めるときに確認コードを送る
      if (config.mail && (f.get("role") !== "student" || val(f, "signup_code")))
        await post("/me/email", { email: val(f, "email"), parent: f.get("whose") === "parent" }).catch((e) => toast(e.message));
      await enter(r.recovery);
    }, whoIs,
      h("p", { class: "small soft" }, "小さなお子さまの場合は、先に保護者が登録し、その中でお子さまのアカウントを作ってください。"),
      field("名前", input("name", { required: true, maxlength: 40, autocomplete: "name" }), "先生や家族に表示されます"), id(),
      field("パスワード", input("password", { type: "password", required: true, minlength: 8, autocomplete: "new-password" }), "8 文字以上"),
      config.mail && [mailOf, mailHint, field("メールアドレス", input("email", { type: "email", required: true, maxlength: 254, autocomplete: "email" }), "お知らせを送ります。ほかの人には表示しません")],
      config.signup_code && h("label", {}, signupName, signupHint, signup), submit("登録する"))],
  };
  const resetForm = () => form({}, async (f) => {
    const r = await post("/reset", { login: val(f, "login"), code: f.get("code"), password: f.get("password") });
    await enter(r.recovery);
  }, h("h2", {}, "パスワードを決め直す"), id(), field("再設定コード", input("code", { required: true, autocomplete: "off", autocapitalize: "characters" }), "登録したときに控えた 16 文字のコード"),
    field("新しいパスワード", input("password", { type: "password", required: true, minlength: 8, autocomplete: "new-password" }), "8 文字以上"),
    h("p", { class: "small soft" }, "お子さまのパスワードは、保護者の画面の「共有と設定」から決め直せます。"), submit("決め直す"));
  const heads = Object.entries(tabs).map(([k, [t]]) => h("button", { type: "button", role: "tab", onclick: () => open(k) }, t));
  function open(k) {
    heads.forEach((b, i) => b.setAttribute("aria-selected", String(Object.keys(tabs)[i] === k)));
    body.replaceChildren(k === "reset" ? resetForm() : tabs[k][1]());
  }
  open("login");
  main.replaceChildren(h("div", { class: "gate" },
    h("div", { class: "hello" }, h("img", { src: "lesson.svg", width: 640, height: 500, alt: "ピアノを弾く子どもと、そばで見守る先生、ピアノの上で眠るねこの「ぽろん」の挿絵" }),
      h("h1", {}, "ピアノート"), h("p", { class: "catch" }, h("span", {}, "きょうの練習を、"), h("span", {}, "楽譜の上に。"))),
    h("div", { class: "about" }, h("p", { class: "lead" }, "弾いた音を録ると、どの小節が仕上がって、どこがもう少しかを楽譜に色で示します。先生からの言葉も、同じ楽譜の上に届きます。"),
      strip({ total: 24, mastered: 11, tried: 19, measures: [96, 92, 88, 90, 74, 91, 95, 70, 66, 90, 93, 52, 48, 71, 87, 92, 78, 55, 64] .concat(Array(5).fill(null)) }), legend()),
    h("section", { class: "sheet" }, h("div", { class: "tabs", role: "tablist" }, heads), body)));
}

// ---------- 招待コード ----------
const pretty = (code) => `${code.slice(0, 4)}-${code.slice(4)}`;
// 先生・保護者・教室・クラスのどのコードもここで受ける。クラスは、内容を確かめてもらってから入る。
function codeSheet(hint, only, title = "招待コードを使う") {
  const box = h("div");
  const ask = () => box.replaceChildren(form({}, async (f) => {
    const code = f.get("code"), r = await post("/redeem", { code });
    if (r.class) return confirmClass(code, r);
    if (r.approved) { toast("使い始められます。"); me = await get("/me"); route(); return; }
    toast("つながりました。");
    go(r.school_id ? `#/school/${r.school_id}` : `#/s/${r.student_id}`);
  }, field(me.pending ? "コード" : "招待コード", input("code", { required: true, autocomplete: "off", autocapitalize: "characters" }), hint), submit("次へ")));
  const confirmClass = (code, r) => {
    const c = r.class, list = only ? r.students.filter((s) => s.id === only) : r.students, free = list.filter((s) => !s.joined);
    const back = h("button", { class: "link", type: "button", onclick: ask }, "入らない");
    box.replaceChildren(form({}, async (f) => {
      const students = free.length === 1 ? [free[0].id] : f.getAll("who").map(Number);
      if (!students.length) throw new Error("クラスに入る人を選んでください。");
      await post("/redeem", { code, students });
      me = await get("/me");
      toast("クラスに入りました。");
      go(students.length === 1 && me.role !== "student" ? `#/s/${students[0]}` : "#/");
    }, h("p", {}, h("b", { class: "big-name" }, c.school), h("br"), c.name, c.note && h("span", { class: "soft" }, `（${c.note}）`)),
      h("p", {}, `担当: ${c.teachers.map((t) => `${t}先生`).join("、") || "まだ決まっていません"}`),
      free.length > 1 && h("fieldset", { class: "pick" }, h("legend", {}, "クラスに入る人"), free.map((s) => h("label", {}, h("input", { type: "checkbox", name: "who", value: String(s.id) }), s.name))),
      free.length === 1 && me.role === "parent" && h("p", {}, `${free[0].name}さんがクラスに入ります。`),
      free.length > 0 && h("p", { class: "small soft" }, SHARED),
      free.length ? h("div", { class: "row" }, submit("クラスに入る"), back) :
        h("div", { class: "stack" }, h("p", {}, list.length ? "もうこのクラスに入っています。" : "先に、お子さまのアカウントを作ってください。お子さま本人が自分で登録している場合は、本人の「共有と設定」でこのコードを入力します。"), h("div", {}, back))));
  };
  ask();
  return sheet(title, box);
}

const SHARED = "クラスに入ると、担当の先生が、楽譜、録音、採点、練習の記録を見てコメントできます。先生には保護者の名前も表示されます。担当の先生は、教室の代表が変えることがあります。ほかの生徒には何も見えません。いつでもやめられます。";
// 先生から ID で届いた、クラスへの誘い
const askedSheet = () => me.requests.map((r) => {
  const answer = (accept) => act(async () => { await post(`/requests/${r.class_id}/${r.student_id}`, { accept }); toast(accept ? "クラスに入りました。" : "断りました。"); me = await get("/me"); checkNews(); route(); });
  return sheet("クラスへの誘いが届いています", h("p", {}, h("b", { class: "big-name" }, r.school), h("br"), r.name, r.note && h("span", { class: "soft" }, `（${r.note}）`)),
    h("p", {}, `担当: ${r.teachers.map((t) => `${t}先生`).join("、") || "まだ決まっていません"}`), me.role === "parent" && h("p", {}, `${r.student}さんがクラスに入ります。`),
    h("p", { class: "small soft" }, SHARED, "知らない先生からの誘いは、断ってください。"),
    h("div", { class: "row", style: { marginTop: ".75rem" } }, h("button", { class: "btn main", type: "button", onclick: answer(true) }, "クラスに入る"), h("button", { class: "link", type: "button", onclick: answer(false) }, "断る")));
});

// ---------- 先生・保護者の入口 ----------
function beginSteps() {
  if (me.role === "parent") return firstSteps([
    { title: "お子さまのアカウントを作る", text: "この画面の「お子さまのアカウントを作る」に入力します。お子さまが自分で登録しているときは、「招待コードを使う」にお子さまのコードを入れます。" },
    { title: "先生のクラスコードを入れる" }, { title: "曲を追加して、録音する" }]);
  const s = me.schools.find((x) => x.classes) || me.schools[0];
  return firstSteps([
    { title: "教室を作る", done: !!s, text: "この画面の「教室」に、教室の名前を入れます。" },
    { title: "クラスを作る", done: !!s?.classes, text: "教室の画面で、クラスの名前を入れます。", button: "教室を開く", href: s && `#/school/${s.id}` },
    { title: "生徒をクラスに入れる", text: "クラスコードを生徒か保護者に伝えるか、生徒の ID で登録します。", button: "教室を開く", href: s && `#/school/${s.id}` }]);
}

async function studentsPage(live) {
  me = await get("/me");
  if (!live()) return;
  const parent = me.role === "parent";
  const row = (s) => h("li", {}, h("a", { class: "item", href: `#/s/${s.id}` },
    h("div", { class: "top" }, h("b", {}, s.name), h("span", { class: "small soft" }, `この 7 日間 ${s.week_count} 回`)),
    h("div", { class: "row small" }, h("span", { class: "soft" }, s.last_day ? `最後の練習 ${day(s.last_day)}` : "まだ練習がありません"),
      s.unread > 0 && h("span", { class: "tag" }, "新しいコメント"),
      !parent && s.waiting > 0 && h("span", { class: "tag" }, `コメント待ち ${s.waiting} 件`)),
    parent && s.classes.map((c) => h("div", { class: "small soft" }, `${c.school}　${c.name}`))));
  // 先生の一覧は、クラスごとにまとめる
  const groups = new Map();
  if (!parent) for (const s of me.students) for (const c of s.classes.length ? s.classes : [null]) {
    const k = c ? c.id : 0;
    if (!groups.has(k)) groups.set(k, { c, list: [] });
    groups.get(k).list.push(s);
  }
  const grouped = [...groups.values()].sort((a, b) => !a.c - !b.c || (a.c && (a.c.school + a.c.name).localeCompare(b.c.school + b.c.name, "ja")));
  main.replaceChildren(h("div", { class: "head" }, greet(parent ? "お子さまの練習" : "生徒の練習", parent ? "小さな「できた」を、いっしょに見つけましょう。" : "コメントは、赤えんぴつの文字で生徒に届きます。")),
    h("div", { class: "cols" },
      h("div", { class: "stack" }, parent && askedSheet(), !me.students.length && beginSteps(), !me.students.length ? sheet(null, h("p", { class: "empty" }, parent ? "お子さまのアカウントを作るか、招待コードを入力すると、ここに表示されます。" : "教室とクラスを作って、クラスコードを生徒か保護者に渡してください。クラスに入った生徒が、ここに表示されます。")) :
        parent ? sheet(null, h("ul", { class: "list" }, me.students.map(row))) :
          grouped.map(({ c, list }) => sheet(c ? h("a", { href: `#/class/${c.id}` }, `${c.school}　${c.name}`) : groups.size > 1 ? "クラスに入っていない生徒" : null, h("ul", { class: "list" }, list.map(row))))),
      h("div", { class: "stack" },
        !parent && sheet("教室", me.schools.length > 0 && h("ul", { class: "list" }, me.schools.map((s) => h("li", {}, h("a", { class: "item", href: `#/school/${s.id}` },
          h("div", { class: "top" }, h("b", {}, s.name), h("span", { class: "small soft" }, `${s.classes} クラス`)))))),
          h(me.schools.length ? "details" : "div", {}, me.schools.length > 0 && h("summary", {}, "教室をもう 1 つ作る"),
            form({}, async (f) => { const r = await post("/schools", { name: f.get("name") }); toast("教室を作りました。"); go(`#/school/${r.id}`); },
              field("教室の名前", input("name", { required: true, maxlength: 40, autocomplete: "organization" }), "個人の先生は、ご自分の名前でもかまいません"), submit("教室を作る")))),
        codeSheet(parent ? "先生から受け取ったクラスコードか、お子さまから受け取った招待コード（8 文字）" : "生徒か、教室の代表の先生から受け取った 8 文字のコード"),
        parent && sheet("お子さまのアカウントを作る", form({}, async (f) => {
          const r = await post("/children", Object.fromEntries(f)); toast("アカウントを作りました。"); go(`#/s/${r.id}`);
        }, field("お子さまの名前", input("name", { required: true, maxlength: 40, autocomplete: "off" })),
          field("ログイン ID", input("login", { required: true, autocomplete: "off", autocapitalize: "none", pattern: "[A-Za-z0-9_.\\-]{3,30}" }), "半角の英数字 3〜30 文字"),
          field("パスワード", input("password", { type: "password", required: true, minlength: 8, autocomplete: "new-password" }), "8 文字以上"),
          h("p", { class: "small soft" }, "だれと共有するかは、保護者だけが決められます。"), submit("作る"))))));
}

// ---------- 教室・クラス ----------
const danger = (label, message, fn) => h("button", { class: "link", type: "button", onclick: act(async () => { if (confirm(message)) await fn(); }) }, label);

async function schoolPage(live, id) {
  const s = await get(`/schools/${id}`);
  if (!live()) return;
  const out = h("div", { "aria-live": "polite" });
  main.replaceChildren(h("div", { class: "head" }, h("div", {}, h("a", { class: "back", href: "#/" }, "最初の画面に戻る"), h("h1", {}, s.name))),
    h("div", { class: "cols" },
      h("div", { class: "stack" },
        sheet("クラス", s.classes.length ? h("ul", { class: "list" }, s.classes.map((c) => h("li", {}, h(c.open ? "a" : "div", { class: "item", href: c.open ? `#/class/${c.id}` : null },
          h("div", { class: "top" }, h("b", {}, c.name), h("span", { class: "small soft" }, `生徒 ${c.students} 人`)),
          h("div", { class: "small soft" }, [c.note, c.teachers.length ? `担当 ${c.teachers.map((t) => `${t}先生`).join("、")}` : "担当が決まっていません"].filter(Boolean).join("　")))))) :
          h("p", { class: "empty" }, "まだクラスがありません。1 対 1 のレッスンだけなら、「個人レッスン」のようなクラスを 1 つ作れば十分です。")),
        sheet("クラスを作る", form({}, async (f) => { const r = await post(`/schools/${id}/classes`, Object.fromEntries(f)); toast("クラスを作りました。"); go(`#/class/${r.id}`); },
          field("クラスの名前", input("name", { required: true, maxlength: 40 })), field("曜日や時間など", input("note", { maxlength: 100 }), "空欄でもかまいません"), submit("クラスを作る")))),
      h("div", { class: "stack" },
        sheet("先生", h("ul", { class: "list" }, s.staff.map((t) => h("li", { class: "row" }, h("span", { style: { flex: 1, padding: ".6rem 0" } }, t.name, t.owner && h("span", { class: "small soft" }, "（代表）")),
          s.owner && !t.owner && [danger("代表を交代", `${t.name}先生を代表にします。教室の設定は、${t.name}先生だけが変えられるようになります。`, async () => { await post(`/schools/${id}/owner`, { user_id: t.id }); toast("代表を交代しました。"); route(); }),
            danger("外す", `${t.name}先生を教室から外しますか？ 担当していたクラスの生徒の記録は見られなくなります。`, async () => { await del(`/schools/${id}/staff/${t.id}`); toast("教室から外しました。"); route(); })],
          !s.owner && t.id === me.id && danger("教室をやめる", "この教室をやめますか？ 担当していたクラスの生徒の記録は見られなくなります。", async () => { await del(`/schools/${id}/staff/${t.id}`); toast("教室をやめました。"); go("#/"); })))),
          s.owner && h("div", { style: { marginTop: "1rem" } }, h("button", { class: "btn", type: "button", onclick: act(async () => {
            const r = await post(`/schools/${id}/invites`);
            out.replaceChildren(h("p", { class: "code" }, pretty(r.code)), h("p", { class: "small soft" }, `「ピアノの先生」として登録し、最初の画面の「招待コードを使う」に入力してもらってください。${r.days} 日間、1 回だけ使えます。`));
          }) }, "ほかの先生を招待"), out)),
        s.owner && sheet("教室の設定", form({}, async (f) => { await put(`/schools/${id}`, { name: f.get("name") }); toast("名前を変えました。"); route(); },
          field("教室の名前", input("name", { required: true, maxlength: 40, value: s.name })), submit("名前を変える", "")),
          h("p", { style: { marginTop: "1rem" } }, danger("この教室を削除する", `「${s.name}」と、すべてのクラスを削除します。先生と生徒のつながりがなくなります。生徒の録音や楽譜は、生徒の手元に残ります。`, async () => { await del(`/schools/${id}`); toast("教室を削除しました。"); go("#/"); }))))));
}

async function classPage(live, id) {
  const c = await get(`/classes/${id}`);
  if (!live()) return;
  const renew = (label, cls) => h("button", { class: cls, type: "button", onclick: act(async () => {
    if (c.code && !confirm("新しいコードにすると、前のコードでは入れなくなります。いまの生徒はそのままです。")) return;
    await post(`/classes/${id}/code`); route();
  }) }, label);
  main.replaceChildren(h("div", { class: "head" }, h("div", {}, h("a", { class: "back", href: `#/school/${c.school.id}` }, `${c.school.name}に戻る`), h("h1", {}, c.name), c.note && h("p", { class: "soft" }, c.note)), c.mine && h("a", { class: "btn main", href: `#/class/${id}/cal` }, "カレンダーと練習日")),
    h("div", { class: "cols" },
      sheet(`生徒 ${c.students.length} 人`, !c.mine && c.students.length > 0 && h("p", { class: "small soft" }, "担当の先生だけが、練習の記録を見られます。"),
        c.students.length ? h("ul", { class: "list" }, c.students.map((s) => h("li", { class: "row" }, h(c.mine ? "a" : "div", { class: "item", style: { flex: "1 1 14rem" }, href: c.mine ? `#/s/${s.id}` : null },
          h("div", { class: "top" }, h("b", {}, s.name), c.mine && h("span", { class: "small soft" }, `この 7 日間 ${s.week_count} 回`)),
          h("div", { class: "row small soft" }, h("span", {}, s.parents.length ? `保護者 ${s.parents.join("、")}` : "保護者はつながっていません"),
            c.mine && s.waiting > 0 && h("span", { class: "tag" }, `コメント待ち ${s.waiting} 件`))),
          danger("外す", `${s.name}さんをクラスから外しますか？ 担当の先生は、記録を見られなくなります。`, async () => { await del(`/classes/${id}/students/${s.id}`); toast("クラスから外しました。"); route(); })))) :
          h("p", { class: "empty" }, "クラスコードを生徒か保護者に渡すか、生徒の ID で登録してください。")),
      h("div", { class: "stack" },
        sheet("生徒を ID で登録", form({}, async (f) => { await post(`/classes/${id}/requests`, { login: f.get("login") }); toast("申し込みを送りました。"); route(); },
          field("生徒のログイン ID", input("login", { required: true, autocomplete: "off", autocapitalize: "none", maxlength: 30 }), "メールアドレスではなく、生徒がログインに使う ID です。生徒か、お子さまのアカウントを作った保護者が承認すると、クラスに入ります"), submit("申し込む")),
          c.requests.length > 0 && [h("h3", { style: { marginTop: "1rem" } }, "承認待ち"), h("ul", { class: "list" }, c.requests.map((r) => h("li", { class: "row", style: { justifyContent: "space-between" } }, h("span", {}, r.login),
            h("button", { class: "link", type: "button", onclick: act(async () => { await del(`/classes/${id}/requests/${r.id}`); route(); }) }, "取り消す"))))]),
        sheet("クラスコード", c.code ? [h("p", { class: "code" }, pretty(c.code)),
          h("p", { class: "small" }, "何人でも使えます。生徒か保護者に渡してください。"),
          h("ul", { class: "tips small" }, h("li", {}, "小さなお子さま: 保護者が登録し、お子さまのアカウントを作ってから、最初の画面で入力します。"), h("li", {}, "自分で登録する生徒: 「共有と設定」で入力します。保護者も同じ画面から招待できます。")),
          h("div", { class: "row", style: { marginTop: ".75rem" } }, renew("コードを作り直す", "link"), danger("受付を止める", "このコードでは入れなくなります。いまの生徒はそのままです。", async () => { await del(`/classes/${id}/code`); route(); }))] :
          [h("p", { style: { marginBottom: ".75rem" } }, "新しい生徒の受付を止めています。"), renew("受付を始める", "btn main")]),
        sheet("担当の先生", c.owner ? form({}, async (f) => {
          const users = f.getAll("t").map(Number);
          await put(`/classes/${id}/teachers`, { users }); toast("担当を決めました。"); route();
        }, h("fieldset", { class: "pick" }, h("legend", { class: "small soft" }, "生徒の記録を見て、コメントできる先生"), c.staff.map((t) => h("label", {}, h("input", { type: "checkbox", name: "t", value: String(t.id), checked: t.on }), t.name))), submit("担当を決める", "")) :
          h("p", {}, c.staff.filter((t) => t.on).map((t) => t.name).join("、"))),
        sheet("クラスの設定", form({}, async (f) => { await put(`/classes/${id}`, Object.fromEntries(f)); toast("保存しました。"); route(); },
          field("クラスの名前", input("name", { required: true, maxlength: 40, value: c.name })), field("曜日や時間など", input("note", { maxlength: 100, value: c.note })), submit("保存する", "")),
          h("p", { style: { marginTop: "1rem" } }, danger("このクラスを削除する", `「${c.name}」を削除します。担当の先生は、生徒の記録を見られなくなります。生徒の録音や楽譜は、生徒の手元に残ります。`, async () => { await del(`/classes/${id}`); toast("クラスを削除しました。"); go(`#/school/${c.school.id}`); }))))));
}

// ---------- カレンダー ----------
const studentCal = (live, id) => calendarPage(main, { kind: "student", id, live, act, sheet, back: { href: home(id), text: "練習に戻る", mine: me.role === "student" } });
const classCal = (live, id) => calendarPage(main, { kind: "class", id, live, act, sheet, back: { href: `#/class/${id}`, text: "クラスに戻る" } });

// ---------- 生徒のページ ----------
async function studentPage(live, id) {
  const s = await get(`/students/${id}?today=${today()}`);
  if (!live()) return;
  if (me.role === "student") me = await get("/me");
  if (!live()) return;
  if (needsMail()) return mailPage();
  if (me.pending) return main.replaceChildren(
    greet("ようこそ", "コードを入力すると、楽譜の追加や録音を始められます。"),
    ...askedSheet().map((x) => h("div", { style: { marginBottom: "1.5rem" } }, x)), h("div", { class: "cols even" }, codeSheet("先生がいる方は、先生から受け取ったクラスコード（8 文字）。先生がいない方は、登録コード", id, "コードを入力する"),
      sheet("コードをまだ持っていないとき", h("ul", { class: "tips" }, h("li", {}, "先生がいない方は、運営者から登録コードを受け取って入力してください。ひとりでも、楽譜の追加、録音、採点、練習の記録を使えます。"),
        h("li", {}, "先生がアプリでクラスを作ると、クラスコードが出ます。受け取ったら、この画面で入力してください。"),
        h("li", {}, "自分の招待コードを先生に渡す方法もあります。先生が入力すると、この画面も使えるようになります。")),
        h("p", { style: { marginTop: "1rem" } }, h("a", { class: "btn", href: `#/s/${id}/share` }, "自分の招待コードを出す")))));
  const mine = s.relation === "self", canLog = s.relation !== "teacher", b = s.habit;
  const compare = b.last_week_minutes ? `先週は ${b.last_week_days} 日、${b.last_week_minutes} 分` : "先週の記録はありません";
  main.replaceChildren(
    h("div", { class: "head" }, h("div", {}, !mine && h("a", { class: "back", href: "#/" }, "一覧に戻る"), mine ?
      greet("わたしの練習", s.recent.some((r) => r.day === today()) ? "きょうも弾けましたね。おつかれさまでした。" : "きょうは、どの曲を弾きますか？") : h("h1", {}, `${s.name}さんの練習`)),
      h("a", { class: "btn", href: `#/s/${id}/share` }, s.manager ? "共有と設定" : "共有"), h("a", { class: "btn main", href: `#/s/${id}/add` }, "曲を追加")),
    h("div", { class: "cols" },
      h("div", { class: "stack" }, mine && askedSheet(), canLog && !s.pieces.some((p) => p.count) && startSteps(s),
        sheet("練習中の曲", s.pieces.length ? [h("ul", { class: "list" }, s.pieces.map((p) => h("li", {}, h("a", { class: "item", href: `#/p/${p.id}` },
          h("div", { class: "top" }, h("b", {}, p.title), STATUS[p.status] ? h("span", { class: "tag" }, STATUS[p.status]) : p.progress && h("span", { class: "pt" }, p.progress.percent, h("small", {}, "% 仕上がり"))),
          p.status === "ready" && p.progress && strip(p.progress),
          h("div", { class: "small soft" }, p.count ? `${p.count} 回練習、最後は ${day(p.last_day)}` : "まだ録音がありません"))))),
          s.pieces.some((p) => p.progress) && legend()] :
          h("p", { class: "empty" }, "まだ曲がありません。「曲を追加」から、楽譜を取り込むかサンプル曲を選んでください。")),
        sheet("最近の練習", s.recent.length ? h("ul", { class: "list" }, s.recent.map((r) => h("li", {}, h("a", { class: "item", href: `#/t/${r.id}` },
          h("div", { class: "top" }, h("b", {}, r.title || "練習の記録"), r.total != null ? h("span", { class: "pt" }, r.total, h("small", {}, "点")) : null),
          h("div", { class: "row small soft" }, `${day(r.day)}　${dur(r.seconds)}${r.audio ? `　${HAND[r.hand]}` : ""}`,
            r.unread ? h("span", { class: "tag" }, "新しいコメント") : r.comments > 0 && h("span", {}, `コメント ${r.comments} 件`)),
          r.memo && h("div", { class: "small" }, r.memo))))) : h("p", { class: "empty" }, "録音すると、ここに並びます。"))),
      h("div", { class: "stack" },
        s.plans.length > 0 && sheet("次の練習日", nextPlans(s.plans)),
        sheet("練習の頻度", h("p", { class: "week" }, `今週 ${b.week_days} 日、${b.week_minutes} 分`), h("p", { class: "small soft" }, compare),
          b.streak >= 2 && h("p", {}, `${b.streak} 日続けて練習しています。`), calendar(b.calendar),
          h("p", { style: { margin: ".75rem 0" } }, h("a", { class: "btn", href: `#/s/${id}/cal` }, canLog ? "カレンダーを見る" : "カレンダーと練習日")),
          canLog && h("details", {}, h("summary", {}, "録音しない練習を記録する"), form({}, async (f) => {
            await post(`/students/${id}/log`, { day: f.get("day"), minutes: +f.get("minutes"), piece_id: +f.get("piece") || null, memo: f.get("memo") });
            toast("練習を記録しました。"); route();
          }, h("div", { class: "two" }, field("日付", input("day", { type: "date", value: today(), max: today(), required: true })),
            field("時間（分）", input("minutes", { type: "number", min: 1, max: 600, value: "20", required: true, inputmode: "numeric" }))),
            field("曲", h("select", { name: "piece" }, h("option", { value: "" }, "指定しない"), s.pieces.map((p) => h("option", { value: String(p.id) }, p.title)))),
            field("メモ", input("memo", { maxlength: 1000 })), submit("記録する")))),
        s.relation === "teacher" && strictSheet(s),
        s.classes.length > 0 && sheet("教室", h("ul", { class: "list" }, s.classes.map((c) => h("li", { style: { padding: ".5rem 0" } }, h("b", {}, c.school), h("div", {}, c.name, c.note && h("span", { class: "soft" }, `（${c.note}）`)),
          h("div", { class: "small soft" }, c.teachers.length ? `担当 ${c.teachers.map((t) => `${t}先生`).join("、")}` : "担当が決まっていません"))))))));
}

// 採点のきびしさ。先生が生徒ごとに決める
function strictSheet(s) {
  const notes = { 1: "弾けた所を大きく認めます。始めたばかりの方に。", 2: "小さなずれは、あまり引きません。", 3: "はじめの設定です。", 4: "間違いやずれを、はっきり点に出します。", 5: "発表会やコンクールの仕上げに。" };
  const lost = { 1: 95, 2: 93, 3: 90, 4: 85, 5: 80 }; // 音を 1 割まちがえたときの「音の正確さ」
  const pick = h("fieldset", { class: "pick levels" }, h("legend", {}, "5 段階から選んでください"), [1, 2, 3, 4, 5].map((v) =>
    h("label", {}, h("input", { type: "radio", name: "level", value: String(v), checked: v === s.strict }), h("span", {}, h("b", {}, STRICT[v]), h("small", {}, notes[v], h("br"), `1 割まちがえると、音の正確さは ${lost[v]} 点`)))));
  const work = h("p", { class: "small soft", "aria-live": "polite" }), here = turn;
  // 点数の材料が残っていない古い採点は、録音から 1 件ずつ調べ直す
  const redo = async (left) => { while (left && here === turn) { work.textContent = `前の録音を採点し直しています。あと ${left} 件です。`; ({ left } = await post(`/students/${s.id}/regrade`)); } };
  if (s.old_grades) redo(s.old_grades).then(() => here === turn && route()).catch((e) => (work.textContent = e.message));
  return sheet("採点のきびしさ", h("p", { class: "small soft" }, s.relation === "teacher" ? `${s.name}さんの録音に使います。担当の先生が何人かいるときは、全員で同じ設定を使います。` : "先生とつながると、先生が決めます。"),
    form({}, async (f) => {
      const v = +f.get("level"), { left } = await put(`/students/${s.id}/strict`, { level: v });
      await redo(left);
      if (here !== turn) return;
      toast(`採点を「${STRICT[v]}」にしました。`); route();
    }, pick, submit("この設定にする", "")), work,
    h("p", { class: "small soft", style: { marginTop: ".5rem" } }, "変えると、これまでの録音の点数も新しい設定にそろえます。元の設定に戻せば、点数も戻ります。"));
}

function startSteps(s) {
  const p = s.pieces.find((x) => x.status === "ready") || s.pieces[0], wait = p?.status === "reading", check = p?.status === "review";
  return firstSteps([
    { title: "曲を追加する", done: !!p && !check && !wait, ...(check ? { text: "楽譜を読み取りました。元の楽譜と見比べてください。", button: "読み取った楽譜を確かめる", href: `#/p/${p.id}` } :
      wait ? { text: "楽譜を読み取っています。1 ページに 10〜40 秒ほどかかります。", button: "読み取りの様子を見る", href: `#/p/${p.id}` } :
        { text: "楽譜の写真か PDF を取り込みます。楽譜がなければ、サンプル曲を選べます。", button: "曲を追加", href: `#/s/${s.id}/add` }) },
    { title: "弾いて録音する", text: "「録音を始める」を押して弾き、終わったら止めます。", button: "録音する", href: p && `#/p/${p.id}/rec`, kind: "red" },
    { title: "点数と、直すところを見る" }]);
}

async function sharePage(live, id) {
  const s = await get(`/students/${id}?today=${today()}`);
  if (!live()) return;
  const out = h("div", { "aria-live": "polite" });
  const make = (kind, who) => act(async () => {
    const r = await post(`/students/${id}/invites`, { kind });
    out.replaceChildren(h("p", {}, `${who}に、このコードを伝えてください。`), h("p", { class: "code" }, `${r.code.slice(0, 4)}-${r.code.slice(4)}`),
      h("p", { class: "small soft" }, `${who}は、このアプリに「${who === "先生" ? "ピアノの先生" : "保護者"}」として登録し、最初の画面でコードを入力します。${r.days} 日間、1 回だけ使えます。`));
  });
  main.replaceChildren(h("div", { class: "head" }, h("div", {}, h("a", { class: "back", href: home(id) }, "練習に戻る"), h("h1", {}, s.manager ? "共有と設定" : "共有"))),
    h("div", { class: "cols" },
      sheet("見られる人", h("p", { class: "small soft" }, "録音、採点、練習の記録を見て、コメントできます。楽譜は、保護者にはすべて見えます。先生に見えるのは、曲の画面で「見せる」を選んだ曲だけです。"),
        s.links.length ? h("ul", { class: "list" }, s.links.map((l) => h("li", { class: "row" }, h("span", { style: { flex: 1, padding: ".6rem 0" } }, `${l.name}（${l.kind === "teacher" ? "先生" : "保護者"}）`),
          s.manager && !l.fixed && h("button", { class: "link", type: "button", onclick: act(async () => {
            if (!confirm(`${l.name}さんとの共有をやめますか？ 録音や記録は見られなくなります。`)) return;
            await del(`/links/${l.id}`); toast("共有をやめました。"); route();
          }) }, "共有をやめる")))) : h("p", { class: "empty" }, s.classes.length ? "クラスの先生のほかには、共有していません。" : "まだだれとも共有していません。")),
      s.classes.length > 0 && sheet("入っているクラス", h("p", { class: "small soft" }, "担当の先生も、記録を見てコメントできます。"),
        h("ul", { class: "list" }, s.classes.map((c) => h("li", { class: "row" }, h("div", { style: { flex: 1, padding: ".6rem 0" } }, `${c.school}　${c.name}`, h("div", { class: "small soft" }, c.teachers.length ? `担当 ${c.teachers.map((t) => `${t}先生`).join("、")}` : "担当が決まっていません")),
          s.manager && danger("やめる", `「${c.name}」をやめますか？ 担当の先生は、録音や記録を見られなくなります。`, async () => { await del(`/classes/${c.id}/students/${id}`); toast("クラスをやめました。"); route(); }))))),
      s.manager && codeSheet("先生から受け取ったクラスコード（8 文字）", id),
      sheet("招待する", s.manager ? h("div", { class: "stack" }, h("div", { class: "row" },
        h("button", { class: "btn main", type: "button", onclick: make("teacher", "先生") }, "先生を招待"),
        h("button", { class: "btn", type: "button", onclick: make("parent", "保護者") }, "保護者を招待")), out) :
        h("p", {}, s.managed ? "共有する相手は、アカウントを作った保護者が決めます。" : "共有する相手は、本人が決めます。")),
      s.can_strict && s.relation !== "teacher" && strictSheet(s),
      s.managed && s.manager && sheet(`${s.name}さんのパスワード`, form({}, async (f, el) => {
        await post(`/children/${id}/password`, { password: f.get("password") }); el.reset(); toast("パスワードを変えました。");
      }, field("新しいパスワード", input("password", { type: "password", required: true, minlength: 8, autocomplete: "new-password" }), "8 文字以上"), submit("変える"))),
      s.managed && s.manager && sheet(`${s.name}さんのアカウントを削除`, form({}, async (f) => {
        await post(`/children/${id}/delete`, { password: f.get("password") }); toast("アカウントを削除しました。"); go("#/");
      }, h("p", {}, "楽譜、録音、採点、コメントがすべて消えます。元に戻せません。"),
        field("保護者のパスワード", input("password", { type: "password", required: true, autocomplete: "current-password" })), submit("削除する", "red")))));
}

async function addPage(live, id) {
  const teacher = me.role === "teacher";
  main.replaceChildren(h("div", { class: "head" }, h("div", {}, h("a", { class: "back", href: home(id) }, "練習に戻る"), h("h1", {}, "曲を追加"))),
    h("div", { class: "cols" },
      sheet("楽譜を取り込む", form({}, async (f) => {
        const r = await post(`/students/${id}/pieces`, f); toast("曲を追加しました。"); go(`#/p/${r.id}`);
      }, field("楽譜ファイル", input("file", { type: "file", required: true, multiple: true, accept: ".jpg,.jpeg,.png,.pdf,.musicxml,.mxl,.xml" }), "写真、PDF、MusicXML（.mxl .musicxml）。写真はページ順に 10 枚まで選べます"),
        field("曲名", input("title", { maxlength: 100 }), "空欄なら楽譜から読み取ります"),
        !teacher && h("div", {}, radios("先生に楽譜を見せますか", "shared", [["false", "見せない"], ["true", "見せる"]], "false"),
          h("p", { class: "small soft", style: { marginTop: ".4rem" } }, "見せなくても、録音、点数、小節の番号は先生に伝わります。あとから曲の画面で変えられます。")),
        rightsNote(teacher),
        h("div", { class: "small soft" }, h("p", {}, "写真と PDF は、自動で楽譜を読み取ります。1 ページに 10〜40 秒ほどかかります。"),
          h("p", {}, "写真は、明るい所で真上から、ページ全体が入るように撮ってください。手書きの楽譜は読めません。")), submit("追加する"))),
      sheet("サンプル曲で試す", h("ul", { class: "list" }, [["twinkle", "きらきら星", "12 小節、はじめの一曲に"], ["ode", "よろこびの歌", "8 小節、左手は和音"], ["minuet", "メヌエット ト長調", "16 小節、両手が独立して動く"]].map(([k, t, d]) =>
        h("li", { class: "row", style: { padding: ".6rem 0" } }, h("div", { style: { flex: 1 } }, h("b", {}, t), h("div", { class: "small soft" }, d)),
          h("button", { class: "btn", type: "button", onclick: act(async () => {
            const f = new FormData(); f.set("sample", k);
            const r = await post(`/students/${id}/pieces`, f); go(`#/p/${r.id}`);
          }) }, "追加")))))));
}

// ---------- 曲 ----------
const rangeText = (t, meta) => !meta.numbers || (t.first === 0 && t.last === meta.measures - 1) || t.first == null ? "" : `、${meta.numbers[t.first]}〜${meta.numbers[t.last]}小節`;

// 選んだ小節のことを、画面の下に出す。長い楽譜のどこを押しても見える
function barPanel() {
  const top = h("div"), piano = h("div"), body = h("div");
  const el = h("aside", { class: "bar-panel", hidden: true, "aria-label": "選んだ小節" }, top, piano, body, h("button", { class: "link", type: "button", onclick: () => (el.hidden = true) }, "閉じる"));
  let turn = 0;
  // 押した小節が、この欄に隠れたら見える所まで動かす
  const reveal = () => {
    const r = document.querySelector(".bar.sel")?.getBoundingClientRect(), under = r && r.bottom + 12 - el.getBoundingClientRect().top;
    if (under > 0 && r.top < innerHeight) scrollBy({ top: Math.min(under, r.top - 40), behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  };
  return { el, show(title, ...kids) { top.replaceChildren(title); body.replaceChildren(...kids.filter(Boolean)); el.hidden = false; reveal(); }, hide() { el.hidden = true; },
    // その小節で押さえる鍵
    async keys(view, i) {
      const mine = ++turn;
      piano.replaceChildren();
      el.scrollTop = 0;
      const k = await view.keys(i);
      if (!k || mine !== turn) return;
      const board = keyboard(k.notes, k.two);
      piano.replaceChildren(board.el);
      board.draw();
      reveal();
    } };
}
// 録音全体のうち、その小節がどこか
const barPlace = (a, b, total) => h("div", { class: "where-bar", "aria-hidden": "true" }, h("i", { style: { left: `${a / total * 100}%`, width: `${Math.max(1.5, (b - a) / total * 100)}%` } }));
const barName = (meta, i) => `第${meta.numbers[i]}小節`;
let wanted = null; // 曲の画面で選んだ小節を、録音の画面でも開く

async function piecePage(live, id) {
  const p = await get(`/pieces/${id}`);
  if (!live()) return;
  if (p.status === "review" && p.visible) return checkPage(live, id, p);
  if (p.status === "reading") waitReading(live, id);
  const graded = p.takes.filter((t) => t.scores), can = p.relation !== "teacher";
  const shareSheet = () => {
    const pick = radios("楽譜（写真、PDF もふくむ）", "shared", [["false", "見せない"], ["true", "見せる"]], String(p.shared));
    let kept = String(p.shared);
    pick.onchange = async () => {
      const v = pick.querySelector(":checked").value;
      try { await put(`/pieces/${id}/share`, { shared: v === "true" }); kept = v; toast(v === "true" ? "先生に楽譜を見せます。" : "先生には楽譜を見せません。"); }
      catch (e) { pick.querySelector(`[value=${kept}]`).checked = true; toast(e.message); }
    };
    return sheet("先生に楽譜を見せる", pick, h("p", { class: "small soft", style: { marginTop: ".6rem" } }, "どちらを選んでも、録音、点数、小節の番号、コメントは先生に伝わります。見せた場合も、先生の画面では楽譜のダウンロードと印刷はできません。保護者には、いつも見えます。"));
  };
  const chartBox = h("div");
  let metric = "total", hand = p.trend?.hand || graded.at(-1)?.hand;
  const hands = [...new Set(graded.map((t) => t.hand))];
  const names = { total: "総合点", ...SKILLS };
  const draw = () => {
    const rows = graded.filter((t) => t.hand === hand && t.scores[metric] != null).map((t) => ({ day: t.day, v: t.scores[metric], hand: t.hand, range: rangeText(t, p.meta) }));
    const seg = (items, cur, set) => h("div", { class: "seg" }, items.map(([k, t]) => h("button", { type: "button", "aria-pressed": String(k === cur), onclick: () => { set(k); draw(); } }, t)));
    chartBox.replaceChildren(hands.length > 1 ? seg(hands.map((k) => [k, HAND[k]]), hand, (k) => (hand = k)) : "",
      seg(Object.entries(names), metric, (k) => (metric = k)),
      rows.length ? lineChart(rows, names[metric]) : h("p", { class: "empty" }, "この項目の点はまだありません。"));
  };
  if (graded.length) draw();
  const tr = p.trend, canMetro = p.status !== "reading", metro = canMetro && metronome(p);
  const panel = barPanel(), sound = h("audio", { preload: "none" }), playBar = player(sound);
  cleanup = () => { metro?.close(); sound.pause(); };
  let asked = 0;
  const view = scoreView(p, { values: p.progress?.measures, onpick: (i) => { pickBar(i); panel.keys(view, i); } });
  const pickBar = async (i) => {
    const turn = ++asked, v = p.progress?.measures[i], title = h("h3", {}, barName(p.meta, i), v != null && `　${v}点`);
    panel.show(title, h("p", { class: "small soft" }, "録音を探しています…"));
    const rows = await get(`/pieces/${id}/bars/${i}`).catch((e) => { if (turn === asked) panel.show(title, h("p", { class: "error" }, e.message)); return null; });
    if (!rows || turn !== asked || !live()) return;
    panel.show(title, rows.length ? h("ul", { class: "list" }, rows.map((r) => h("li", {}, h("div", { class: "row small" }, h("b", {}, day(r.day)), `${HAND[r.hand]}　${r.score}点`, h("span", { class: "soft" }, span(r.start, r.end))), barPlace(r.start, r.end, r.seconds),
      h("div", { class: "row" }, h("button", { class: "btn", type: "button", onclick: () => {
        const go = () => playBar(Math.max(0, r.start - .1), r.end);
        if (sound.dataset.id === String(r.id)) return go();
        sound.dataset.id = r.id; sound.src = `/api/practices/${r.id}/audio`; go();
      } }, "この小節を聞く"), h("a", { class: "small", href: `#/t/${r.id}`, onclick: () => { wanted = { take: r.id, bar: i }; } }, "録音を開く"))))) : h("p", { class: "small soft" }, "この小節を採点できた録音は、まだありません。"));
  };
  main.replaceChildren(
    h("div", { class: "head" }, h("div", {}, h("a", { class: "back", href: home(p.student_id) }, "曲の一覧に戻る"), h("h1", {}, p.title), p.composer && h("p", { class: "soft" }, p.composer)),
      can && h("a", { class: "btn red", href: `#/p/${id}/rec` }, "録音する")),
    h("div", { class: "stack" },
      p.status === "reading" && sheet("楽譜を読み取っています", h("div", { class: "busy", role: "progressbar", "aria-label": "読み取り中" }, h("i")),
        h("p", {}, `${p.pages} ページあります。1 ページに 10〜40 秒ほどかかります。この画面を閉じても、読み取りは続きます。`)),
      p.status === "review" && sheet("楽譜の確認待ち", h("p", {}, "生徒か保護者が、読み取った楽譜を確かめると、録音できるようになります。")),
      p.status === "failed" && sheet("楽譜を読み取れませんでした", h("p", {}, p.error), h("p", { class: "small soft" }, "このままでも、録音、練習記録、コメントは使えます。点数はつきません。"),
        h("div", { class: "row", style: { marginTop: ".75rem" } }, h("button", { class: "btn main", type: "button", onclick: act(async () => { await post(`/pieces/${id}/read`); route(); }) }, "もう一度読み取る"),
          h("a", { class: "btn", href: `#/s/${p.student_id}/add` }, "撮り直して追加する"))),
      p.progress && h("section", { class: "sheet" }, h("div", { class: "item" }, h("div", { class: "top" }, h("h2", {}, `${p.progress.total} 小節のうち ${p.progress.mastered} 小節が仕上がり`), h("span", { class: "pt" }, p.progress.percent, h("small", {}, "%"))), strip(p.progress), legend()),
        h("p", { class: "small soft" }, "それぞれの小節の、いちばん新しい出来です。両手の曲は、両手で弾いて 85 点以上になると仕上がりです。")),
      canMetro && sheet("メトロノーム", metro.el),
      view.el, panel.el, can && shareSheet(),
      tr && sheet("成長の記録", h("p", { class: "week" }, tr.level), h("p", {}, tr.text), h("p", { class: "small soft" }, `${HAND[tr.hand]}の録音で、弾き始めの頃と最近を比べています。`)),
      graded.length > 0 && sheet("点数の推移", chartBox),
      sheet("練習の履歴", p.takes.length ? h("div", { class: "wide" }, h("table", {}, h("thead", {}, h("tr", {}, ["日付", "弾き方", "総合", "速さ", "時間"].map((t) => h("th", { scope: "col" }, t)))),
        h("tbody", {}, p.takes.toReversed().map((t) => h("tr", {}, h("td", {}, h("a", { href: `#/t/${t.id}` }, day(t.day))),
          h("td", {}, t.audio ? HAND[t.hand] + rangeText(t, p.meta) : "録音なし"), h("td", { class: "num" }, t.scores ? `${t.scores.total}点` : "ー"),
          h("td", { class: "num" }, t.bpm ? `♩=${t.bpm}` : "ー"), h("td", { class: "num" }, dur(t.seconds))))))) : h("p", { class: "empty" }, "まだ録音がありません。")),
      p.kind === "xml" && p.visible && sheet(can ? "楽譜の編集とダウンロード" : "楽譜の編集", h("p", {}, "音符や小節を足したり消したりして、編曲した楽譜を新しい曲として保存できます。小節は、写真からも足せます。"),
        h("div", { class: "row", style: { margin: ".9rem 0 .5rem" } }, h("a", { class: "btn main", href: `#/p/${id}/edit` }, "楽譜を編集する"),
          can && h("button", { class: "btn", type: "button", onclick: act(() => printScore(p)) }, "PDF・印刷"),
          can && h("button", { class: "btn", type: "button", onclick: act(() => download(p)) }, "MusicXML")),
        h("p", { class: "small soft" }, can ? "MusicXML は、MuseScore などの楽譜ソフトで開ける形式です。" : "著作権を守るため、先生の画面では楽譜のダウンロードと印刷はできません。"),
        h("a", { class: "small", href: `#/p/${id}/check` }, "曲名、目標の速さ、採点する小節を変える")),
      p.relation !== "teacher" && h("div", {}, h("button", { class: "link", type: "button", onclick: act(async () => {
        if (!confirm(`「${p.title}」と、この曲の録音 ${p.takes.length} 件をすべて削除します。元に戻せません。`)) return;
        await del(`/pieces/${id}`); toast("曲を削除しました。"); go(home(p.student_id));
      }) }, "この曲を削除する"))));
}

async function waitReading(live, id) {
  while (live()) {
    await new Promise((r) => setTimeout(r, 3000));
    const p = live() && await get(`/pieces/${id}`).catch(() => null);
    if (p && p.status !== "reading" && live()) return route();
  }
}

// 読み取った楽譜と元の楽譜を見比べる。あとから設定を変えるときにも使う
async function checkPage(live, id, p) {
  p = p?.id ? p : await get(`/pieces/${id}`);
  if (!live()) return;
  if (p.kind !== "xml" || !p.visible) return go(`#/p/${id}`);
  const review = p.status === "review", photo = p.pages > 0;
  let skip = [...p.meta.skip];
  const said = h("p", { class: "small", role: "status" });
  const tell = () => (said.textContent = skip.length ? `採点から外す小節: ${skip.toSorted((a, b) => a - b).map((i) => p.meta.numbers[i]).join("、")}` : "すべての小節を採点します。");
  tell();
  const view = scoreView(p, { onpick: (i) => { skip = view.skip(i); tell(); } });
  const swap = input("file", { type: "file", accept: ".musicxml,.mxl,.xml", "aria-label": "直した MusicXML" });
  swap.onchange = async () => {
    const f = new FormData(); f.set("file", swap.files[0]);
    try { await post(`/pieces/${id}/score`, f); toast("楽譜を差し替えました。"); route(); } catch (e) { toast(e.message); }
  };
  main.replaceChildren(
    h("div", { class: "head" }, h("div", {}, h("a", { class: "back", href: review ? home(p.student_id) : `#/p/${id}` }, review ? "曲の一覧に戻る" : "曲に戻る"),
      h("h1", {}, review ? "読み取った楽譜を確かめてください" : `${p.title}の設定`),
      h("p", { class: "soft" }, photo ? "元の楽譜と見比べて、音が違う小節があれば押してください。その小節は採点から外れます。" : "採点しない小節があれば、楽譜の小節を押してください。"))),
    h("div", { class: "stack" },
      h("div", { class: photo ? "cols even" : "" }, h("div", { class: "stack" }, h("h2", {}, photo ? `読み取った楽譜（${p.meta.measures} 小節）` : ""), view.el),
        photo && h("div", { class: "stack" }, h("h2", {}, "元の楽譜"), pagesView(p))),
      h("div", { class: "cols" },
        sheet(null, form({}, async (f) => {
          await put(`/pieces/${id}`, { title: f.get("title"), tempo: +f.get("tempo"), skip });
          toast("保存しました。"); go(`#/p/${id}`); if (review) route();
        }, said, field("曲名", input("title", { required: true, maxlength: 40, value: p.title })),
          field("目標の速さ（♩=）", input("tempo", { type: "number", min: 20, max: 300, required: true, value: String(p.meta.tempo), inputmode: "numeric" }), photo ? "速さの表示は写真から読み取れません。楽譜を見て入力してください" : "1 分間の四分音符の数"),
          submit(review ? "この楽譜で始める" : "保存する"))),
        sheet("音を直したいとき", h("p", {}, "この画面で、音符を足したり直したりできます。"),
          h("p", { style: { margin: ".75rem 0" } }, h("a", { class: "btn", href: `#/p/${id}/edit` }, "楽譜を編集する")),
          p.relation !== "teacher" && [h("p", {}, "楽譜ソフトを使う場合は、書き出して直し、差し替えてください。"),
            h("p", {}, h("a", { href: `/api/pieces/${id}/score`, download: `${p.title}.musicxml` }, "MusicXML を書き出す")), field("直した楽譜に差し替える", swap)],
          review && h("button", { class: "link", type: "button", onclick: act(async () => {
            if (!confirm("この曲を削除して、最初からやり直しますか？")) return;
            await del(`/pieces/${id}`); go(`#/s/${p.student_id}/add`);
          }) }, "この曲を削除してやり直す")))));
}

async function editPiece(live, id) {
  const p = await get(`/pieces/${id}`);
  if (!live()) return;
  if (p.kind !== "xml" || !p.visible) return go(`#/p/${id}`);
  const close = await editPage(main, p, { live, go });
  live() ? (cleanup = close) : close?.();
}

// ---------- 設定・案内 ----------
async function accountPage(live) {
  const kids = me.role === "parent";
  const pw = () => field("今のパスワード", input("password", { type: "password", required: true, autocomplete: "current-password" }));
  me = await get("/me");
  if (!live()) return;
  main.replaceChildren(h("div", { class: "head" }, h("div", {}, h("a", { class: "back", href: "#/" }, "最初の画面に戻る"), h("h1", {}, me.name), h("p", { class: "soft" }, `ログイン ID ${me.login}`))),
    h("div", { class: "cols even" }, mailSheet(() => route()),
      sheet("再設定コードを作り直す", form({}, async (f) => showRecovery((await post("/me/recovery", { password: f.get("password") })).recovery),
        h("p", {}, "控えたコードをなくしたときに使います。前のコードは使えなくなります。"), pw(), submit("作り直す"))),
      sheet("アカウントを削除", form({}, async (f) => { await post("/me/delete", { password: f.get("password") }); me = null; toast("アカウントを削除しました。"); go("#/"); },
        h("p", {}, me.role === "student" ? "楽譜、録音、採点、コメントがすべて消えます。元に戻せません。" : "生徒との共有と、書いたコメントがすべて消えます。元に戻せません。"),
        kids && h("p", { class: "small soft" }, "お子さまのアカウントがあるときは、先にそちらを削除してください。"), pw(), submit("削除する", "red")))));
}

function aboutPage() {
  const link = (t, u) => h("a", { href: u, rel: "noopener" }, t);
  main.replaceChildren(h("div", { class: "head" }, h("h1", {}, "このアプリについて")), h("div", { class: "stack" },
    sheet("録音と楽譜の扱い", h("ul", { class: "tips" }, ["録音、楽譜、記録を見られるのは、本人と、共有した先生・保護者、入っているクラスの担当の先生だけです。同じクラスの生徒どうしは見えません。サーバーの管理者は、保守のために技術的には見ることができます。",
      "楽譜を先生に見せるかは、曲ごとに生徒か保護者が決めます。見せていない曲でも、録音、点数、小節の番号、弾けなかった音の名前は先生に伝わります。先生の画面には、楽譜のダウンロードと印刷がありません。",
      "楽譜の写真に含まれる撮影場所などの情報は、保存する前に取り除きます。", "曲や練習を削除すると、録音と楽譜のファイルも消えます。アカウントを削除すると、その人の記録がすべて消えます。障害に備えたバックアップがある場合は、7 日以内にそこからも消えます。",
      "登録には、通知を受け取るメールアドレスが必要です。先生のコメントか、担当の生徒の録音を知らせるためだけに使い、アドレスを外すとすぐに消えます。", "ログインを保つための Cookie だけを使います。広告や行動の追跡はありません。"].map((t) => h("li", {}, t)))),
    sheet("使っているソフトウェア", h("ul", { class: "tips" },
      h("li", {}, "楽譜の読み取り: Uses homr (", link("https://github.com/liebharc/homr", "https://github.com/liebharc/homr"), "), licensed under AGPL-3.0"),
      h("li", {}, "読み取りの学習済みモデル: homr model weights by the homr contributors, ", link("CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/")),
      h("li", {}, "楽譜の表示: ", link("OpenSheetMusicDisplay", "https://opensheetmusicdisplay.org/"), "（BSD-3-Clause）"),
      h("li", {}, "見出しの文字: ", link("Zen Maru Gothic", "https://github.com/googlefonts/zen-marugothic"), "（SIL Open Font License 1.1）")))));
}

// 曲を選ばずに使うメトロノーム。ログインしなくても使える
function metroPage() {
  const metro = metronome({ id: "free", kind: null, meta: {} });
  cleanup = metro.close;
  main.replaceChildren(h("div", { class: "solo" }, h("div", { class: "head" }, h("div", {}, h("a", { class: "back", href: "#/" }, "最初の画面に戻る"), h("h1", {}, "メトロノーム"))), sheet(null, metro.el)));
}

// ---------- 録音 ----------
const keptWay = () => { try { const w = localStorage.getItem("way"); return ["back", "wait", "on"].includes(w) ? w : "back"; } catch { return "back"; } };
async function recordPage(live, id) {
  const p = await get(`/pieces/${id}`);
  if (!live()) return;
  if (p.status === "review") return go(`#/p/${id}`);
  const xml = p.kind === "xml", nums = p.meta.numbers;
  const pickBar = (name, at) => h("select", { name }, nums.map((n, i) => h("option", { value: String(i), selected: i === at }, n)));
  const opts = h("form", { onsubmit: (e) => e.preventDefault() },
    xml && p.meta.staves > 1 && radios("弾く手", "hand", Object.entries(HAND), "both"),
    xml && h("div", { class: "two" }, field("始まりの小節", pickBar("first", 0)), field("終わりの小節", pickBar("last", nums.length - 1))),
    xml && p.meta.repeats && h("label", { class: "check" }, input("repeats", { type: "checkbox", value: "true" }), "繰り返し記号のとおりに繰り返す"),
    field("メモ", input("memo", { maxlength: 1000 }), "気をつけたこと、先生に聞きたいことなど"));
  const time = h("div", { class: "clock" }, "0:00"), lv = h("i"), msg = h("p", { role: "status" }), err = h("p", { class: "error", role: "alert" });
  const start = h("button", { class: "btn red big", type: "button" }, "録音を始める");
  const file = input("file", { type: "file", accept: "audio/*,video/mp4,.m4a,.mp3,.wav" });
  const player = h("audio", { controls: true, hidden: true });
  const send = h("button", { class: "btn main big", type: "button", hidden: true }, xml ? "採点する" : "保存する");
  const metro = metronome(p);
  const beat = radios("録音するとき", "metro", [["off", "鳴らさない"], ["count", "はじめに 1 小節だけ"], ["on", "ずっと鳴らす"]], "off");
  const ways = radios("弾き間違えたとき", "way", [["back", "弾き直したら、その所へ戻る"], ["wait", "合う音を弾くまで、次へ進まない"], ["on", "戻らずに進む"]], keptWay());
  const way = () => ways.querySelector(":checked").value;
  ways.addEventListener("change", () => { try { localStorage.setItem("way", way()); } catch { /* 覚えられなくても使える */ } });
  const beatMode = () => beat.querySelector(":checked").value;
  let rec = null, take = null, url = null, busy = false;
  // 弾いた音を聞き取り、楽譜に印をつけながら追いかける
  let ear = null, heard = [];
  const deaf = () => { ear?.terminate(); ear = null; heard = []; };
  async function follow() {
    deaf();
    view.marks({ notes: [], wrong: [] }, true);
    view.at(null);
    const f = new FormData(opts), q = new URLSearchParams({ first: f.get("first"), last: f.get("last"), hand: f.get("hand") || "both", repeats: String(!!f.get("repeats")) });
    const events = await get(`/pieces/${id}/events?${q}`);
    if (!live() || events.length < 2) return;
    const me = ear = new Worker("follow-worker.js", { type: "module" });
    me.events = events;
    me.way = way();
    me.onerror = () => { if (ear === me) deaf(); };
    me.onmessage = ({ data: { at, marks } }) => {
      if (ear !== me) return;
      view.marks({ notes: marks.flatMap(([e, hits]) => hits.map((v, k) => [events[e][1], events[e][2], events[e][4][k][1], events[e][4][k][0], v])),
        wrong: marks.flatMap(([e, , wrong]) => wrong.map((k) => [events[e][1], events[e][2], nearStaff(events[e][4], k), k])), at: marks.map(([e]) => [events[e][1], events[e][2]]) });
      // 待つ設定のときは、次に弾く音を示す
      const show = me.way === "wait" ? Math.min((at ?? -1) + 1, events.length - 1) : at;
      if (show != null && show >= 0) view.at(events[show][1], events[show][2]);
    };
  }
  const nearStaff = (notes, k) => notes.reduce((a, b) => (Math.abs(b[0] - k) < Math.abs(a[0] - k) ? b : a))[1];
  const hear = (data, rate) => {
    if (!xml) return;
    heard.push(data);
    if (heard.length < 8 || !ear) { if (heard.length > 4000) heard.shift(); return; }
    if (!ear.ready) { ear.postMessage({ rate, events: ear.events, way: ear.way }); ear.ready = true; }
    const all = new Float32Array(heard.reduce((n, x) => n + x.length, 0));
    heard.reduce((o, x) => (all.set(x, o), o + x.length), 0);
    heard = [];
    ear.postMessage(all, [all.buffer]);
  };
  const ready = (t) => {
    take = t;
    if (url) URL.revokeObjectURL(url);
    player.src = url = URL.createObjectURL(t.wav);
    player.hidden = send.hidden = false;
    time.textContent = clock(t.seconds);
    start.textContent = "録り直す";
    msg.textContent = "聞いて確かめてから進めてください。";
  };
  async function stop() {
    if (!rec) return;
    const r = rec;
    rec = null;
    metro.stop();
    deaf();
    view.at(null);
    cols.classList.remove("playing");
    box.scrollIntoView({ block: "start" });
    lv.style.transform = "";
    start.disabled = true;
    try { ready(await r.stop()); } catch (e) { err.textContent = e.message; } finally { start.disabled = false; file.disabled = false; }
  }
  start.onclick = async () => {
    if (rec) return stop();
    err.textContent = msg.textContent = "";
    if (xml && +opts.elements.first.value > +opts.elements.last.value) { err.textContent = "終わりの小節は、始まりの小節より後にしてください。"; return; }
    start.disabled = true;
    metro.stop();
    if (xml) follow().catch(deaf); // 追いかけられなくても、録音は続ける
    if (beatMode() !== "off") metro.ready();
    try {
      const r = await record((peak, sec) => {
        time.textContent = clock(sec);
        lv.style.transform = `scaleX(${Math.min(1, Math.sqrt(peak))})`;
        if (sec >= MAX_SECONDS) stop();
      }, hear);
      if (!live()) return r.cancel();
      rec = r;
      if (xml) { panel.hide(); cols.classList.add("playing"); view.el.scrollIntoView({ block: "start" }); }
      player.pause();
      player.hidden = send.hidden = true;
      file.disabled = true;
      start.textContent = "録音を止める";
      const go = "録音しています。途中で止めても、弾いた所まで採点します。";
      msg.textContent = go;
      if (beatMode() === "on") metro.start();
      if (beatMode() === "count") {
        msg.textContent = `${metro.beats()} つ数えたら、弾き始めてください。`;
        metro.start(1, () => { msg.textContent = go; });
      }
    } catch (e) { deaf(); err.textContent = e.message; } finally { start.disabled = false; }
  };
  file.onchange = async () => {
    if (!file.files[0]) return;
    err.textContent = ""; msg.textContent = "音声を読み込んでいます…";
    try { ready(await fileToWav(file.files[0])); } catch (e) { msg.textContent = ""; err.textContent = e.message; }
  };
  send.onclick = async () => {
    if (busy) return;
    err.textContent = "";
    const f = new FormData(opts);
    if (xml && +f.get("first") > +f.get("last")) { err.textContent = "終わりの小節は、始まりの小節より後にしてください。"; return; }
    f.set("audio", take.wav, "take.wav");
    f.set("day", today());
    busy = send.disabled = start.disabled = true;
    msg.textContent = xml ? "楽譜と聞き比べています…" : "保存しています…";
    try { const r = await post(`/pieces/${id}/practices`, f); if (live()) go(`#/t/${r.id}`); }
    catch (e) { msg.textContent = ""; err.textContent = e.message; }
    finally { busy = send.disabled = start.disabled = false; }
  };
  cleanup = () => { rec?.cancel(); deaf(); metro.close(); if (url) URL.revokeObjectURL(url); };
  const panel = barPanel(), setBar = (name, i) => {
    const a = opts.elements.first, b = opts.elements.last;
    (name === "first" ? a : b).value = String(i);
    if (+a.value > +b.value) (name === "first" ? b : a).value = String(i);
    toast(`${barName(p.meta, +a.value)}から${barName(p.meta, +b.value)}までを弾きます。`);
  };
  const view = scoreView(p, { onpick: (i) => { showBar(i); panel.keys(view, i); } });
  const showBar = (i) => panel.show(h("h3", {}, barName(p.meta, i)), h("div", { class: "row" },
    h("button", { class: "btn", type: "button", onclick: () => setBar("first", i) }, "ここから弾く"), h("button", { class: "btn", type: "button", onclick: () => setBar("last", i) }, "ここまで弾く")));
  const box = h("section", { class: "sheet rec" }, time, h("div", { class: "meter", "aria-hidden": "true" }, lv), start, msg, player, send, err);
  const cols = h("div", { class: "cols" }, h("div", { class: "stack" }, box,
      sheet("メトロノーム", beat, h("p", { class: "small soft", style: { margin: ".5rem 0 1rem" } }, "録音に音が入っても、点数には響きません。イヤホンを使うと、演奏だけをきれいに残せます。"), metro.el),
      xml && sheet("楽譜の進み方", ways, h("p", { class: "small soft", style: { margin: ".5rem 0 0" } }, "録音中、楽譜は弾いた音を聞いて進みます。同じ所や少し前から弾き直すと、自動で見分けます。点数は、どれを選んでも変わりません。")),
      view.el, panel.el),
      h("div", { class: "stack aside" }, sheet(xml ? "どこを弾くか" : "メモ", opts),
        sheet("録音ファイルを使う", field("音声ファイル", file, "スマートフォンなどで録った音声も使えます")),
        sheet("きれいに採点するコツ", h("ul", { class: "tips" }, ["端末をピアノから 1 m ほど離して置く", "テレビや、ほかの機器のメトロノームの音は止める", "録音を始めて、1 秒ほど待ってから弾く"].map((t) => h("li", {}, t))))));
  main.replaceChildren(h("div", { class: "head" }, h("div", {}, h("a", { class: "back", href: `#/p/${id}` }, "曲に戻る"), h("h1", {}, `${p.title}を録音`),
    xml && h("p", { class: "soft" }, "弾いた音に、楽譜の上で色がつきます。間違えた音も楽譜に残ります。"))), cols);
}

// ---------- 1 回の練習 ----------
async function takePage(live, id) {
  const t = await get(`/practices/${id}`);
  if (!live()) return;
  const r = t.result, ok = r?.ok, meta = t.piece?.meta, num = (i) => meta.numbers[i];
  const values = [];
  if (ok) r.measures.forEach((m) => (values[m.i] = m.score));
  const audio = t.audio && h("audio", { controls: true, preload: "metadata", src: `/api/practices/${id}/audio` });
  const xml = t.piece?.kind === "xml", play = audio && player(audio);
  // 小節と録音の時刻の対応（採点できた録音だけ）
  const times = ok ? r.measures.filter((m) => m.time != null).sort((a, b) => a.time - b.time).map((m, k, all) => ({ i: m.i, a: m.time, b: m.end ?? all[k + 1]?.time ?? t.seconds })) : [];
  const timeOf = (a, b) => { const x = times.filter((m) => m.i >= a && m.i <= b); return x.length ? [Math.max(0, Math.min(...x.map((m) => m.a)) - .1), Math.max(...x.map((m) => m.b))] : null; };
  const barsOf = (a, b) => { const x = times.filter((m) => Math.min(b, m.b) - Math.max(a, m.a) > Math.min(.4, (m.b - m.a) / 2)).map((m) => m.i); return x.length ? [Math.min(...x), Math.max(...x)] : null; };
  // 場所のあるコメントには番号を振り、波形・楽譜・一覧で同じ番号を使う
  let no = 0;
  const spots = t.comments.map((n) => {
    const bars = n.measure != null && meta ? [n.measure, n.last ?? n.measure] : null, time = n.t0 != null ? [n.t0, n.t1] : bars && audio ? timeOf(...bars) : null;
    return bars || time ? { no: ++no, bars, time } : null;
  });
  const pins = {};
  spots.forEach((x) => x?.bars && (pins[x.bars[0]] ??= []).push(x.no));
  const cards = [];
  const show = (x, scroll) => {
    cards.forEach((c, k) => c.classList.toggle("on", spots[k] === x));
    wave?.active(x.no);
    if (x.bars) view.select(x.bars[0], scroll, x.bars[1]);
    if (x.time) play(...x.time);
  };
  const wave = audio && waveView(id, audio, t.seconds, spots.filter((x) => x?.time).map((x) => ({ no: x.no, start: x.time[0], end: x.time[1] })), {
    onrange: (a, b) => setTime(a, b), onmark: (k) => { const x = spots.find((o) => o?.no === k); show(x); cards[spots.indexOf(x)].scrollIntoView({ block: "nearest" }); },
    onseek: (at) => { const m = times.findLast((x) => x.a <= at + .05 && at < x.b); if (m) pick(m.i); } });
  const panel = barPanel();

  const detail = h("div", { "aria-live": "polite" }, h("p", { class: "small soft" }, ok ? "小節を押すと、その小節の採点と音を確かめられます。" : "小節を押すと、その小節にコメントを書けます。"));
  const pick = (i, scroll) => {
    if (part()) return setBars(i, i);
    view?.select(i, scroll);
    const m = ok && r.measures.find((x) => x.i === i), at = m?.time != null && audio && timeOf(i, i);
    if (view) panel.keys(view, i);
    if (at) wave.bar(...at, `${barName(meta, i)}　${span(...at)}`); else wave?.clear();
    panel.show(h("h3", {}, barName(meta, i), m && `　${m.score}点`),
      at ? [h("p", { class: "small" }, `${me.role === "student" ? "あなたの" : "この"}録音では、${span(...at)} のところです。`), barPlace(...at, t.seconds),
        h("button", { class: "btn", type: "button", onclick: () => play(...at) }, "この小節を聞く")].reduce((d, x) => (d.append(x), d), h("div", { class: "stack-s" })) :
        h("p", { class: "small soft" }, ok ? "この録音では弾いていない小節です。" : "採点できていない録音なので、どこにあたるか分かりません。"));
    detail.replaceChildren(h("h3", {}, `${barName(meta, i)}${m ? `　${m.score}点` : ""}`),
      !m ? ok && h("p", { class: "small soft" }, "この録音では弾いていない小節です。") : h("div", {},
        h("p", {}, `音 ${m.pitch}点${m.rhythm != null ? `、リズム ${m.rhythm}点` : ""}`),
        m.missed.length > 0 && h("p", {}, `聞こえなかった音: ${m.missed.join("、")}`),
        m.extra.length > 0 && h("p", {}, `楽譜にない音: ${m.extra.join("、")}`)),
      h("div", { class: "row", style: { marginTop: ".5rem" } }, m?.time != null && audio && h("button", { class: "btn", type: "button", onclick: () => play(...timeOf(i, i)) }, "この小節を聞く"),
        h("button", { class: "btn", type: "button", onclick: () => { setPart(true); setBars(i, i); write.scrollIntoView({ block: "center" }); } }, "この小節にコメントする")));
  };
  const view = t.piece && scoreView(t.piece, { values, pins, notes: spots.flatMap((x) => x?.bars ? Array.from({ length: x.bars[1] - x.bars[0] + 1 }, (_, k) => x.bars[0] + k) : []), onpick: (i) => pick(i) });
  if (ok && r.marks) view.marks(r.marks, true);
  if (audio && ok) audio.addEventListener("timeupdate", () => view.now(times.findLast((m) => m.a <= audio.currentTime + .05)?.i));

  // ----- コメントする場所 -----
  let time = null;
  const barSelect = (label) => h("select", { "aria-label": label, onchange: () => { const a = first.value, b = last.value; if (a === "") { if (b !== "") last.value = ""; view.select(null); } else setBars(+a, Math.max(+a, b === "" ? +a : +b)); } },
    h("option", { value: "" }, "ー"), meta?.numbers?.map((n, i) => h("option", { value: String(i) }, n)));
  const first = xml && barSelect("始まりの小節"), last = xml && barSelect("終わりの小節");
  const clockText = (x) => `${clock(x)}.${Math.floor(x * 10 + 1e-6) % 10}`;
  const spot = h("b", { "aria-live": "polite" }), hear = h("button", { class: "btn", type: "button", onclick: () => play(...time) }, "この区間を聞く");
  const paintTime = () => { write.querySelector(".error").hidden = true; spot.textContent = time ? `${clockText(time[0])}〜${clockText(time[1])}` : "まだ選んでいません"; hear.disabled = !time; ends.hidden = !time; if (time) wave.range(...time); };
  function setTime(a, b, keep) {
    const end = wave.total();
    a = Math.min(Math.max(0, a), end - .3);
    time = [a, Math.min(end, Math.max(b, a + .3))];
    paintTime();
    const x = !keep && barsOf(...time);
    if (x) { first.value = String(x[0]); last.value = String(x[1]); view.select(x[0], false, x[1]); }
  }
  function setBars(a, b) {
    first.value = String(a);
    last.value = String(b);
    view.select(a, false, b);
    const x = audio && timeOf(a, b);
    if (x) setTime(...x, true);
    else if (ok) { time = null; paintTime(); }
  }
  const nudge = (k, by) => h("button", { class: "tool", type: "button", "aria-label": `${k ? "終わり" : "始まり"}を 0.5 秒${by < 0 ? "前" : "後ろ"}へ`, onclick: () => setTime(time[0] + (k ? 0 : by), time[1] + (k ? by : 0)) }, by < 0 ? "−" : "＋");
  const ends = h("div", { class: "row small", hidden: true }, h("span", { class: "nudge" }, "始まり", nudge(0, -.5), nudge(0, .5)), h("span", { class: "nudge" }, "終わり", nudge(1, -.5), nudge(1, .5)));
  const where = h("div", { class: "where", hidden: true },
    audio && h("div", {}, h("p", { class: "small" }, "上の波形をなぞるか、聞きながら下のボタンで区間を決めます。"),
      h("div", { class: "row" }, h("button", { class: "btn", type: "button", onclick: () => setTime(audio.currentTime, time && time[1] > audio.currentTime ? time[1] : audio.currentTime + 3) }, "いまの位置から"),
        h("button", { class: "btn", type: "button", onclick: () => setTime(time && time[0] < audio.currentTime ? time[0] : audio.currentTime - 3, audio.currentTime) }, "いまの位置まで")),
      h("div", { class: "row" }, spot, hear), ends),
    xml && h("div", { class: "row" }, h("span", { class: "small" }, audio ? "小節" : "どの小節"), first, "〜", last, h("span", { class: "small soft" }, t.piece.visible ? "楽譜を押しても選べます" : "小節の番号を押しても選べます")));
  const kinds = (audio || xml) && radios("どこについて", "where", [["all", "演奏全体"], ["part", "特定の箇所"]], "all");
  const part = () => !!kinds && kinds.querySelector("[value=part]").checked;
  const setPart = (on) => { kinds.querySelector(on ? "[value=part]" : "[value=all]").checked = true; kinds.onchange(); };
  // 画面が狭いと波形が遠いので、選んでいる間はコメント欄に移す
  const listen = audio && h("div", { class: "listen" }, wave.el, audio), spotHome = h("span", { hidden: true });
  if (kinds) kinds.onchange = () => { if (part()) panel.hide(); where.hidden = !part(); if (audio && matchMedia("(max-width: 899px)").matches && part()) where.prepend(listen); else if (audio) spotHome.after(listen); wave?.picking(part()); if (part()) { if (audio) paintTime(); } else { time = null; if (xml) { first.value = last.value = ""; view.select(null); } } };
  const stamps = me.role === "teacher" ? stampPicker() : null;
  const write = form({ style: { marginTop: "1rem" } }, async (f) => {
    const body = { body: f.get("body"), stamp: stamps?.value ?? null };
    if (!body.body.trim() && !body.stamp) throw new Error(stamps ? "スタンプを選ぶか、コメントを書いてください。" : "コメントを書いてください。");
    if (part()) {
      if (xml && first.value !== "") Object.assign(body, { measure: +first.value, last: +last.value });
      if (time) Object.assign(body, { t0: +time[0].toFixed(2), t1: +time[1].toFixed(2) });
      if (body.measure == null && !time) throw new Error("コメントする箇所を選んでください。演奏全体についてなら「演奏全体」を選びます。");
    }
    await post(`/practices/${id}/comments`, body);
    toast("コメントを送りました。"); route();
  }, kinds, where, stamps && h("div", { class: "stack-s" }, h("b", { class: "small" }, "スタンプ"), stamps.el), field(stamps ? "コメント（スタンプだけでも送れます）" : "コメント", h("textarea", { name: "body", maxlength: 2000 })), submit("送る", "red"));

  const spotText = (x) => [x.time && span(...x.time), x.bars && `${num(x.bars[0])}${x.bars[1] > x.bars[0] ? `〜${num(x.bars[1])}` : ""}小節`].filter(Boolean).join("　");
  cards.push(...t.comments.map((n, k) => { const x = spots[k]; return h("div", { class: `note ${n.role !== "student" ? "staff" : ""}` },
    h("div", { class: "row small" }, h("b", {}, `${n.name}${{ teacher: "先生", parent: "（保護者）", student: "" }[n.role]}`), h("span", { class: "soft" }, new Date(n.created).toLocaleString("ja-JP", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }))),
    x ? h("button", { class: "jump", type: "button", "aria-label": `${spotText(x)}${x.time ? "を聞く" : "を見る"}`, onclick: () => show(x, true) }, h("i", { class: "pin" }, x.no), x.time && "▶ ", spotText(x)) : h("span", { class: "whole" }, "演奏全体"),
    n.stamp && h("div", { class: "pressed" }, stamp(n.stamp, 72), stampName(n.stamp)), n.body && h("p", {}, n.body),
    !!n.mine && h("button", { class: "link", type: "button", onclick: act(async () => { if (confirm("このコメントを削除しますか？")) { await del(`/comments/${n.id}`); route(); } }) }, "削除")); }));
  if (audio) audio.addEventListener("timeupdate", () => { if (!audio.paused) cards.forEach((c, k) => { const x = spots[k]?.time; c.classList.toggle("on", !!x && audio.currentTime >= x[0] && audio.currentTime < x[1]); }); });
  const c = t.compare, sc = r?.scores, a = t.advice;
  const notes = h("section", { class: "sheet notes" }, h("h2", {}, "先生・家族とのやりとり"), cards.length ? cards : h("p", { class: "empty" }, "まだコメントはありません。"), write);
  main.replaceChildren(
    h("div", { class: "head" }, h("div", {}, h("a", { class: "back", href: t.piece ? `#/p/${t.piece.id}` : home(t.student_id) }, t.piece ? "曲に戻る" : "練習に戻る"),
      h("h1", {}, t.piece?.title || "練習の記録"), h("p", { class: "soft" }, `${day(t.day)}　${dur(t.seconds)}${t.audio && t.piece.kind === "xml" ? `　${HAND[t.hand]}${rangeText(t, meta)}` : ""}`), t.memo && h("p", {}, t.memo)),
      t.piece && t.relation !== "teacher" && h("a", { class: "btn", href: `#/p/${t.piece.id}/rec` }, "もう一度録音する")),
    h("div", { class: "cols" },
      h("div", { class: "stack" },
        r && !ok && sheet("採点できませんでした", h("p", {}, r.reason), h("p", { class: "small soft" }, "録音と練習時間は残っています。"),
          t.audio && t.relation !== "teacher" && h("p", { style: { marginTop: ".75rem" } }, h("button", { class: "btn", type: "button", onclick: act(async () => {
            const g = await post(`/practices/${id}/grade`); toast(g.ok ? "採点しました。" : "やはり採点できませんでした。"); if (live()) route();
          }) }, "もう一度採点する"))),
        ok && sheet(null, r.stopped != null && h("p", { class: "guide-note", style: { marginBottom: "1rem" } }, h("b", {}, `${num(r.measures[0].i)}〜${num(r.stopped)}小節を採点しました。`), h("br"), "途中で止めた演奏なので、弾いた所だけの点数です。"), h("div", { class: "result" },
          h("div", { class: "grade" }, sc.total >= 85 ? hanamaru(132) : circle(132), h("b", {}, sc.total, h("small", {}, "点"))),
          h("div", { class: "skills" }, Object.entries(SKILLS).map(([k, label]) => h("div", { class: "skill" }, h("span", {}, label),
            sc[k] == null ? h("span", { class: "small soft", style: { gridColumn: "span 3" } }, "この範囲では採点しません") :
              [h("span", { class: "track" }, h("i", { style: { width: sc[k] + "%" } })), h("span", { class: "v num" }, sc[k]), h("span", { class: "small soft num" }, c?.scores[k] != null ? signed(c.scores[k]) : "")])),
            h("p", { class: "small soft" }, `速さは ♩=${r.bpm ?? "ー"}（楽譜は ♩=${r.target_bpm}）。${c ? `右端は ${day(c.day)}の録音との差です。` : ""}`),
            h("p", { class: "small soft" }, "採点のきびしさ: ", h("b", {}, STRICT[r.level ?? 3]), "（5 段階の ", String(r.level ?? 3), "）")))),
        ok && xml && audio && !r.marks && t.piece.visible && h("p", { class: "small" }, "この録音には、音ごとの印がまだありません。　", h("button", { class: "btn", type: "button", onclick: act(async () => { await post(`/practices/${id}/marks`); toast("印をつけました。"); if (live()) route(); }) }, "音ごとの印をつける")),
        spotHome, listen, view?.el, panel.el, ok && legend(t.comments.some((n) => n.measure != null))),
      h("div", { class: "stack" },
        t.piece?.kind === "xml" && sheet("小節ごとの出来", detail),
        ok && sheet("今回の振り返り", h("div", { class: "tips" },
          a.good.length > 0 && h("div", {}, h("h3", {}, "よかったところ"), h("ul", {}, a.good.map((x) => h("li", {}, x)))),
          a.care.length > 0 && h("div", {}, h("h3", {}, "気になるところ"), h("ul", {}, a.care.map((x) => h("li", {}, x)))),
          h("div", { class: "next" }, h("h3", {}, "次の練習"), h("ul", {}, a.next.map((x) => h("li", {}, x))))),
          h("p", { class: "small soft", style: { marginTop: ".75rem" } }, "自動採点は目安です。正しく弾いた音を聞き落とすこともあります。")),
        notes,
        t.can_delete && h("button", { class: "link", type: "button", style: { justifySelf: "start" }, onclick: act(async () => {
          if (!confirm("この練習の録音、採点、コメントを削除します。元に戻せません。")) return;
          await del(`/practices/${id}`); toast("練習を削除しました。"); go(t.piece ? `#/p/${t.piece.id}` : home(t.student_id));
        }) }, "この練習を削除する"))));
  if (wanted?.take === id && xml) pick(wanted.bar);
  wanted = null;
}

// ---------- 画面の切り替え ----------
const routes = [
  [/^#\/s\/(\d+)$/, studentPage], [/^#\/s\/(\d+)\/share$/, sharePage], [/^#\/s\/(\d+)\/add$/, addPage],
  [/^#\/school\/(\d+)$/, schoolPage], [/^#\/class\/(\d+)$/, classPage], [/^#\/class\/(\d+)\/cal$/, classCal], [/^#\/s\/(\d+)\/cal$/, studentCal],
  [/^#\/p\/(\d+)$/, piecePage], [/^#\/p\/(\d+)\/check$/, checkPage], [/^#\/p\/(\d+)\/edit$/, editPiece], [/^#\/me$/, accountPage], [/^#\/news$/, newsPage], [/^#\/p\/(\d+)\/rec$/, recordPage], [/^#\/t\/(\d+)$/, takePage],
];
let last = "";
async function route() {
  const mineTurn = ++turn, live = () => mineTurn === turn;
  cleanup?.();
  cleanup = null;
  const hash = location.hash || "#/";
  try {
    if (hash === "#/about") { aboutPage(); return; }
    if (hash === "#/metronome") { me ??= await get("/me").catch(() => null); if (live()) { header(); metroPage(); } return; }
    if (hash === "#/help") { me ??= await get("/me").catch(() => null); if (live()) { header(); helpPage(main, me?.role); } return; }
    me ??= await get("/me");
    header();
    if (needsMail() && hash !== "#/me") { mailPage(); return; }
    const hit = routes.find(([re]) => re.test(hash));
    if (hit) await hit[1](live, +hash.match(hit[0])[1]);
    else if (me.role === "student") await studentPage(live, me.id);
    else await studentsPage(live);
  } catch (e) {
    if (!live()) return;
    if (e.status === 401) { me = null; header(); await gate(live); }
    else main.replaceChildren(h("section", { class: "sheet" }, h("h1", {}, "開けませんでした"), h("p", {}, e.message), h("p", {}, h("a", { href: "#/" }, "最初の画面へ"))));
  }
  if (live()) checkNews();
  if (live() && hash !== last) { last = hash; scrollTo(0, 0); main.focus({ preventScroll: true }); }
}
addEventListener("hashchange", route);
route();

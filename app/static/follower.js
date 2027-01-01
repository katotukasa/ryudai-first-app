// 弾いている音を聞き取り、楽譜のどこを弾いているかを、その場で追いかける。
// 仕組みは採点（app/analysis.py）と同じで、録音を最後まで待たずに進める形にしたもの。
// ここで出す印は録音中の目安で、止めたあとの採点で付け直す。
const LOW = 21, KEYS = 88, HARMONICS = 12, DWELL = 3, AHEAD = 3;
const FLOOR = .55, START = 25;
// 楽譜の中を動くときの不利。1 つ飛ばす・遠くへ飛ぶ・戻る・同じ所の弾き直し・すぐ前からの弾き直し
export const MOVES = { SKIP1: 4, SKIP: 16, FAR: .15, BACK: 6, SELF: 1, RETRY: 2, FAR_BACK: .2, PAUSE: 4, RUSH: 3 };
// 進み方。back = 弾き直したら戻る、wait = 合う音を弾くまで待つ、on = 戻らずに進む
export const WAYS = { back: {}, wait: { SKIP1: 25, SKIP: 60, BACK: 30, FAR_BACK: 1, PAUSE: 0, STRICT: 1 }, on: { BACK: 60, RETRY: 60, PAUSE: 0 } };
const NOTE_ON = .38, EXTRA_ON = .55;
const interp = (x, xs, ys) => {
  if (x <= xs[0]) return ys[0];
  for (let i = 1; i < xs.length; i++) if (x <= xs[i]) return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - xs[i - 1]) / (xs[i] - xs[i - 1]);
  return ys.at(-1);
};
const median = (v) => { const s = [...v].sort((a, b) => a - b), m = s.length >> 1; return s.length ? (s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2) : 0; };

// 実数の列の、周波数ごとの大きさ
function spectrum(n) {
  const re = new Float32Array(n), im = new Float32Array(n), win = new Float32Array(n), rev = new Uint32Array(n), bits = Math.log2(n);
  const cos = new Float32Array(n / 2), sin = new Float32Array(n / 2);
  for (let i = 0; i < n; i++) { win[i] = .5 - .5 * Math.cos(2 * Math.PI * i / (n - 1)); let r = 0; for (let b = 0; b < bits; b++) r |= ((i >> b) & 1) << (bits - 1 - b); rev[i] = r; }
  for (let i = 0; i < n / 2; i++) { cos[i] = Math.cos(2 * Math.PI * i / n); sin[i] = -Math.sin(2 * Math.PI * i / n); }
  return (x, from, out) => {
    for (let i = 0; i < n; i++) { re[rev[i]] = x[from + i] * win[i]; im[i] = 0; }
    for (let size = 2; size <= n; size *= 2) {
      const half = size / 2, step = n / size;
      for (let a = 0; a < n; a += size) for (let k = 0, w = 0; k < half; k++, w += step) {
        const p = a + k, q = p + half, r = re[q] * cos[w] - im[q] * sin[w], i = re[q] * sin[w] + im[q] * cos[w];
        re[q] = re[p] - r; im[q] = im[p] - i; re[p] += r; im[p] += i;
      }
    }
    for (let k = 0; k < out.length; k++) out[k] = Math.hypot(re[k], im[k]);
    return out;
  };
}

export class Follower {
  // events: [[拍, 小節, 小節の頭からの拍, 装飾音, [[鍵, 段, 長さ]…]]…]
  constructor(rate, events, way = "back") {
    this.moves = { ...MOVES, ...(WAYS[way] || way) };
    this.rate = rate;
    this.events = events.map(([beat, m, pos, orn, notes]) => ({ beat, m, pos, orn, notes: notes.map(([key, staff, dur]) => ({ k: key - LOW, staff, dur })) }));
    // 先頭に「まだ弾いていない」を置く。最初の音を、2 つ目の音と取り違えないため
    this.events.unshift({ beat: this.events[0].beat - 1, orn: true, notes: [] });
    const n = this.n = this.events.length;
    this.win = 2 ** Math.round(Math.log2(rate * .186));
    this.fine = Math.round(rate * 128 / 22050);
    this.hop = this.fine * 4;
    this.short = 2 ** Math.round(Math.log2(rate * .0464));
    this.bins = Math.floor(5500 * this.win / rate);
    this.big = spectrum(this.win);
    this.small = spectrum(this.short);
    this.spec = new Float32Array(this.bins);
    this.sBins = [Math.max(1, Math.floor(130 * this.short / rate)), Math.floor(5600 * this.short / rate)];
    this.past = [0, 1].map(() => new Float32Array(this.sBins[1]));
    this.sNow = new Float32Array(this.sBins[1]);
    this.buf = new Float32Array(this.win * 4);
    this.len = 0;
    this.H = [];
    this.G = [];
    this.flux = [];
    this.peaks = [];
    this.noise = null;
    this.quiet = [];
    this.top = 0;
    this.loudest = 0;
    this.riseTop = 1;
    this.turn = [0, 0];
    this.beatLen = 0;
    this.t = 0;
    this.sent = new Map();
    this.kept = new Map(); // もう決まった、代わりに弾いた音。弾き直して合っても、間違えた記録として残す
    this.tune(0);

    // それぞれの位置で鳴っているはずの音と、そこで弾き始める音
    this.E = [];
    let ringing = [];
    for (const ev of this.events) {
      const e = new Float32Array(KEYS);
      ringing = ringing.filter((r) => r.end > ev.beat + 1e-3);
      for (const r of ringing) e[r.k] = .7;
      for (const x of ev.notes) { e[x.k] = 1; ringing.push({ k: x.k, end: ev.beat + x.dur }); }
      const len = Math.hypot(...e) || 1;
      this.E.push([...e].map((v, k) => [k, v / len]).filter((v) => v[1]));
    }
    this.score = new Float64Array(n);
    this.node = Array.from({ length: n }, (_, i) => ({ event: i, frame: 0, prev: null }));
    this.entering = Array.from({ length: DWELL - 1 }, () => new Float64Array(n).fill(-1e9));
    this.enterFrom = Array.from({ length: DWELL - 1 }, () => new Array(n).fill(null));
    this.strikes = [];
  }

  // 鍵ごとの倍音の型。tuning は平均律からのずれ（半音）
  tune(tuning) {
    this.tuning = tuning;
    const W = this.W = [], { bins, win, rate } = this;
    for (let key = 0; key < KEYS; key++) {
      const midi = key + LOW, f0 = 440 * 2 ** ((midi + tuning - 69) / 12), stiff = 1e-4 * 2 ** (Math.abs(midi - 50) / 14), slope = interp(midi, [21, 60, 108], [.8, 1.6, 2.6]);
      const col = new Map();
      for (let h = 1; h <= HARMONICS; h++) {
        const c = h * f0 * Math.sqrt(1 + stiff * h * h) * win / rate, a = h ** -slope * (h === 1 ? interp(midi, [21, 45], [.15, 1]) : 1);
        for (let b = Math.max(0, Math.ceil(c - 2)); b <= Math.min(bins - 1, c + 2); b++) {
          const d = b - c, lobe = Math.abs(Math.abs(d) - 1) < 1e-3 ? .5 : Math.abs(d) < 1e-6 ? 1 : Math.abs(Math.sin(Math.PI * d) / (Math.PI * d) / (1 - d * d));
          col.set(b, (col.get(b) || 0) + lobe * a);
        }
      }
      const at = [...col.keys()], v = at.map((b) => Math.sqrt(col.get(b))), len = Math.hypot(...v) + 1e-9;
      W.push({ at: Uint16Array.from(at), v: Float32Array.from(v, (x) => x / len) });
    }
    const WW = this.WW = new Float32Array(KEYS * KEYS), full = new Float32Array(bins);
    for (let i = 0; i < KEYS; i++) {
      full.fill(0);
      W[i].at.forEach((b, k) => (full[b] = W[i].v[k]));
      for (let j = 0; j < KEYS; j++) { let s = 0; for (let k = 0; k < W[j].at.length; k++) s += full[W[j].at[k]] * W[j].v[k]; WW[i * KEYS + j] = s; }
    }
  }

  // ピアノ全体の調律のずれを、聞きながら見積もる
  listenTuning(s) {
    const { win, rate } = this, lo = Math.floor(200 * win / rate), hi = Math.floor(2000 * win / rate);
    let top = 0;
    for (const v of s) top = Math.max(top, v);
    for (let k = lo; k < hi; k++) {
      if (!(s[k] > s[k - 1] && s[k] >= s[k + 1] && s[k] > .1 * top)) continue;
      const a = Math.log(s[k - 1] + 1e-9), b = Math.log(s[k] + 1e-9), c = Math.log(s[k + 1] + 1e-9);
      const midi = 69 + 12 * Math.log2((k + .5 * (a - c) / Math.min(a - 2 * b + c, -1e-6)) * rate / win / 440);
      this.turn[0] += s[k] / top * Math.cos(2 * Math.PI * midi);
      this.turn[1] += s[k] / top * Math.sin(2 * Math.PI * midi);
    }
    if (this.H.length % 90 === 89) { const t = Math.atan2(this.turn[1], this.turn[0]) / (2 * Math.PI); if (Math.abs(t - this.tuning) > .08) this.tune(t); }
  }

  // マイクの音を足す。印が変わったら、その内容を返す
  push(samples) {
    let moved = false;
    for (let o = 0; o < samples.length;) {
      const take = Math.min(samples.length - o, this.buf.length - this.len);
      this.buf.set(samples.subarray(o, o + take), this.len);
      this.len += take;
      o += take;
      let from = 0;
      while (this.len - from >= this.win) { this.frame(from); from += this.hop; moved = true; }
      this.buf.copyWithin(0, from, this.len);
      this.len -= from;
    }
    return moved && this.H.length % 4 === 0 ? this.report() : null;
  }

  frame(from) {
    const { bins, win } = this, s = this.big(this.buf, from, this.spec);
    let power = 0;
    for (let b = 0; b < bins; b++) power += s[b];
    // 弾く前の静かさと比べて、はっきり大きいときだけ、弾いているとみなす
    this.calm = Math.min(power, (this.calm ?? power) * 1.0005);
    const loudEnough = power / bins > 1e-3 * win / 4096 && power > 2.5 * this.calm;
    // 打鍵らしさ
    let hit = 0;
    for (let q = 0; q < 4; q++) {
      const at = from + (win - this.short >> 1) + q * this.fine, now = this.small(this.buf, at, this.sNow), old = this.past[0];
      let f = 0;
      for (let b = this.sBins[0]; b < this.sBins[1]; b++) { const v = Math.log1p(30 * 1024 / this.short * now[b]); f += Math.max(0, v - old[b]); now[b] = v; }
      hit = Math.max(hit, f);
      this.past = [this.past[1], now];
      this.sNow = old;
    }
    this.flux.push(hit);
    // ずっと鳴っている雑音を引く
    const V = new Float32Array(bins);
    for (let b = 0; b < bins; b++) V[b] = Math.sqrt(s[b]);
    if (this.H.length % 6 === 0) {
      this.quiet.push(V.slice());
      if (this.quiet.length > 60) this.quiet.splice(1 + Math.floor(Math.random() * 40), 1);
      if (this.quiet.length % 6 === 1 || this.quiet.length < 6) {
        this.noise = new Float32Array(bins);
        const col = new Float32Array(this.quiet.length);
        for (let b = 0; b < bins; b++) { this.quiet.forEach((q, i) => (col[i] = q[b])); col.sort(); this.noise[b] = this.quiet.length < 8 ? 0 : 1.2 * col[Math.floor(.1 * (col.length - 1))]; }
      }
    }
    let high = 0;
    for (let b = 0; b < bins; b++) { V[b] = Math.max(0, V[b] - this.noise[b]); high = Math.max(high, V[b]); }
    this.top = Math.max(high, this.top * .9995);
    const scale = 1 / (.85 * Math.max(this.top, Math.sqrt(.003 * win / 4)) + 1e-9), WV = new Float32Array(KEYS);
    let most = 0;
    for (let k = 0; k < KEYS; k++) { const { at, v } = this.W[k]; let x = 0; for (let i = 0; i < at.length; i++) x += V[at[i]] * v[i]; WV[k] = x * scale; most = Math.max(most, WV[k]); }
    const H = Float32Array.from(WV, (x) => Math.max(x, 1e-6)), D = new Float32Array(KEYS);
    this.usual = Math.max(most, (this.usual || 0) * .9995);
    for (let it = 0; it < 40; it++) {
      for (let i = 0; i < KEYS; i++) { let x = 0; const r = i * KEYS; for (let j = 0; j < KEYS; j++) x += this.WW[r + j] * H[j]; D[i] = x; }
      for (let i = 0; i < KEYS; i++) H[i] *= WV[i] / (D[i] + .02 * this.usual + 1e-9);
    }
    this.H.push(H);
    let loud = 0;
    for (const v of H) loud = Math.max(loud, v);
    this.loudest = Math.max(loud, this.loudest * .9995);
    const G = H.map((v) => Math.log1p(20 * v));
    // 弾き始める前の物音は、どの鍵も同じくらい鳴って見える。いくつかの鍵に集まった音が来てから追いかけ始める
    const power2 = [...H].map((v) => v * v).sort((a, b) => b - a), clear = power2.slice(0, 6).reduce((a, b) => a + b, 0) > .6 * power2.reduce((a, b) => a + b, 0);
    if (!this.began && clear && loudEnough) this.began = true;
    G.active = loudEnough && this.began && loud > .08 * Math.max(this.loudest, .5);
    G.len = Math.hypot(...G) + 1e-6;
    G.max = Math.max(...G) + 1e-6;
    this.G.push(G);
    if (G.active && high > .3 * this.top) this.listenTuning(s);
    while (this.t + AHEAD + 1 < this.H.length) this.advance(this.t++);
  }

  // その時刻に、それぞれの位置の音が立ち上がったか
  strikeAt(t) {
    const G = this.G, a = G[t - 1] || G[t], b = G[t + 1], out = new Float32Array(this.n);
    let top = 0;
    const rise = new Float32Array(KEYS);
    for (let k = 0; k < KEYS; k++) { rise[k] = Math.max(0, b[k] - a[k]); top = Math.max(top, rise[k]); }
    this.riseTop = Math.max(1, top, this.riseTop * .999);
    const near = this.flux.slice(Math.max(0, t - 4), t + 5), f = this.flux[t];
    if (G[t].active && f >= Math.max(...near)) { this.peaks.push(f); if (this.peaks.length > 60) this.peaks.shift(); const big = Math.max(...this.peaks); const strong = this.peaks.filter((v) => v > .45 * big);
      // 弾き始めの 1 打は強いことが多い。数がそろうまでは、低めに見積もる
      this.peakMid = strong.length < 4 ? Math.min(...strong) * (strong.length < 2 ? .6 : .85) : median(strong); }
    const hit = Math.max(0, (f / ((this.peakMid || f) + 1e-6) - .35) / .4);
    // 待つ設定では、この打鍵でいちばん強く鳴り始めた鍵を見て、それが合う音のときだけ進む
    let lead = -1, fresh = null;
    if (this.moves.STRICT) {
      const old = G[Math.max(0, t - 5)];
      fresh = b.map((v, k) => v - old[k]);
      const most = Math.max(...fresh);
      const k = fresh.indexOf(most);
      if (most > .45 * this.riseTop && b[k] > .7 * G[t + 1].max) lead = k;
    }
    this.events.forEach((ev, i) => {
      let r = 0, g = 0;
      for (const x of ev.notes) { r += rise[x.k]; g += G[t][x.k]; }
      const c = ev.notes.length || 1;
      // 隣の鍵の音も少し漏れて見えるので、いちばん強い鍵に近い強さを求める。倍音が強く見えることもある
      if (lead >= 0 && !ev.notes.some((x) => fresh[x.k] > .6 * fresh[lead] || [12, 19, 24, 28].includes(lead - x.k) && fresh[x.k] > .3 * fresh[lead])) return;
      out[i] = Math.max(r / c / (.9 * this.riseTop), .9 * hit * Math.min(1, g / c / G[t].max * 1.5));
    });
    return out;
  }

  advance(t) {
    const { n, score, entering, enterFrom, G } = this, g = G[t], { SKIP1, SKIP, FAR, BACK, SELF, RETRY, FAR_BACK, PAUSE, RUSH, STRICT } = this.moves;
    if (!t) for (let k = 0; k < AHEAD; k++) this.strikes.push(this.strikeAt(k));
    this.strikes.push(this.strikeAt(t + AHEAD));
    if (this.strikes.length > 2 * AHEAD + 1) this.strikes.shift();
    const now = this.strikes[this.strikes.length - 1 - AHEAD];
    const obs = new Float32Array(n).fill(FLOOR), gain = new Float32Array(n).fill(STRICT ? -10 : -1);
    for (let i = 0; i < n; i++) {
      if (!g.active) continue;
      let sim = 0;
      for (const [k, v] of this.E[i]) sim += v * g[k];
      obs[i] = Math.max(FLOOR, sim / g.len);
      if (this.strikes.every((s) => now[i] >= s[i])) gain[i] = 3 * Math.min(1, now[i]) - 1;
      if (STRICT && gain[i] < 0) gain[i] = -10; // 打鍵がなければ進まない
    }
    if (!t) { for (let i = 0; i < n; i++) score[i] = obs[i] - Math.min(i * .7, START); return; }
    const enter = new Float64Array(n).fill(-1e9), from = new Int32Array(n);
    let far = -1e9, farAt = 0;
    for (let i = 1; i < n; i++) {
      const v = score[i - 1] + FAR * (i - 1);
      if (v > far) { far = v; farAt = i - 1; }
      enter[i] = score[i - 1]; from[i] = i - 1;
      // 間があいたあとは、先へ進むより、弾き直しのことが多い。同じ節が続く曲では、これで見分ける
const since = t - this.node[i - 1].frame, due = this.beatLen * (this.events[i].beat - this.events[i - 1].beat);
      if (i > 1 && due && since > 1.7 * due + 14) enter[i] -= PAUSE;
      // 1 回の打鍵で、同じ高さの音を 2 つ分進まないようにする
      if (i > 1 && since < (due ? Math.min(.4 * due, 12) : 12)) enter[i] -= RUSH;
      if (i > 1 && score[i - 2] - SKIP1 > enter[i]) { enter[i] = score[i - 2] - SKIP1; from[i] = i - 2; }
      if (far - SKIP - FAR * i > enter[i]) { enter[i] = far - SKIP - FAR * i; from[i] = farAt; }
    }
    let back = -1e9, backAt = 0, near = -1e9, nearAt = 0;
    for (let i = n - 1; i >= 0; i--) {
      if (score[i] >= back) { back = score[i]; backAt = i; }
      if (score[i] - FAR_BACK * i >= near) { near = score[i] - FAR_BACK * i; nearAt = i; }
      if (back - BACK > enter[i]) { enter[i] = back - BACK; from[i] = backAt; }
      if (near + FAR_BACK * i - RETRY > enter[i]) { enter[i] = near + FAR_BACK * i - RETRY; from[i] = nearAt; }
      if (score[i] - SELF > enter[i]) { enter[i] = score[i] - SELF; from[i] = i; }
    }
    const prev = Array.from(from, (k) => this.node[k]), last = entering.length - 1, arrive = entering[last], arriveFrom = enterFrom[last];
    for (let i = 0; i < n; i++) {
      const stay = score[i] + obs[i], come = arrive[i] + obs[i];
      if (come > stay) { score[i] = come; this.node[i] = { event: i, frame: t - last - 1, prev: arriveFrom[i] }; } else score[i] = stay;
    }
    for (let k = last; k > 0; k--) { entering[k] = entering[k - 1].map((v, i) => v + obs[i]); enterFrom[k] = enterFrom[k - 1]; }
    entering[0] = enter.map((v, i) => v + gain[i] + obs[i]);
    enterFrom[0] = prev;
    entering[0][0] = -1e9;
  }

  // いまの位置と、変わった印。印の値は 1 = 弾けた、0 = 外した。wrong は代わりに鳴った鍵
  report() {
    let best = 0;
    for (let i = 1; i < this.n; i++) if (this.score[i] > this.score[best]) best = i;
    const path = [];
    let older = this.node[best];
    for (; older && path.length < 14; older = older.prev) path.unshift(older);
    if (!path[0].event) path.shift();
    if (!path.length) return { at: null, marks: [] };
    const { H, events } = this, T = H.length;
    this.beatLen = this.pace(path);
    const seen = path.map((v, j) => {
      const next = path[j + 1]?.frame ?? T, a = Math.max(v.frame - 3, 0), b = Math.min(Math.max(v.frame + 5, Math.min(v.frame + 9, next)), T);
      return events[v.event].notes.map((x) => { let top = 0, low = 1e9; for (let t = a; t < b; t++) top = Math.max(top, H[t][x.k]); for (let t = Math.max(a - 4, 0); t < Math.max(a, 1); t++) low = Math.min(low, H[t][x.k]); return top - .8 * low; });
    });
    const ref = [...seen.flat()].sort((a, b) => a - b), high = ref[Math.floor(.7 * (ref.length - 1))] || 0, out = new Map();
    const mark = (e) => { if (!out.has(e)) out.set(e, { hits: null, wrong: [] }); return out.get(e); };
    path.forEach((v, j) => {
      if (j < 2 && older) return; // 前のほうは、もう決めてある
      const ev = events[v.event], next = path[j + 1], level = Math.max(median(seen.slice(Math.max(0, j - 4), j + 5).flat()), .4 * high);
      let ok = seen[j].map((x) => x > NOTE_ON * level);
      // 余韻の残る同じ鍵の弾き直しは、音量がほとんど増えないので、打鍵の立ち上がりで見分ける
      if (j && !ok.some(Boolean) && Math.max(...this.flux.slice(Math.max(0, v.frame - 3), v.frame + 6)) > .4 * this.peakMid && !this.other(v, level)) ok = ev.notes.map((x) => events[path[j - 1].event].notes.some((y) => y.k === x.k) && Math.max(...H.slice(v.frame, v.frame + 6).map((h) => h[x.k])) > .6 * level);
      const ripe = next || T - v.frame > 9;
      const hits = ok.map((x) => (x ? 1 : ripe ? 0 : null)), again = path[j - 1]?.event === v.event && out.get(v.event)?.hits;
      // 続けて同じ所を弾いたときは、どちらかで合っていればよい
      if (!(j === 2 && older && path[1].event === v.event)) mark(v.event).hits = again ? hits.map((x, i) => (x || again[i] ? 1 : x)) : hits;
      // 次に合った所との間で、飛ばした位置
      const gap = next && next.event > v.event + 1 && next.event - v.event <= 8;
      if (gap) for (let k = v.event + 1; k < next.event; k++) mark(k).hits = events[k].notes.map(() => 0);
      // 楽譜にない音
      if (ev.orn) return;
      const from = Math.max(v.frame - 2, 3), to = next ? next.frame - 3 : T, need = EXTRA_ON * Math.max(level, ...seen[j]);
      const pace = this.pace(path), found = [];
      for (let k = 0; k < KEYS; k++) {
        let up = 0, when = 0;
        for (let t = from; t < to; t++) { const d = H[t][k] - H[t - 3][k]; if (d > up) { up = d; when = t; } }
        if (up > need && (next || T - when > 2)) found.push({ k, up, when });
      }
      found.sort((a, b) => b.up - a.up);
      const kept = [];
      for (const { k, when } of found) {
        const late = when - v.frame > 5;
        let to = v.event;
        if (late) {
          const beat = gap ? ev.beat + (events[next.event].beat - ev.beat) * (when - v.frame) / Math.max(1, next.frame - v.frame) : pace ? ev.beat + (when - v.frame) / pace : ev.beat;
          // 次の音を弾くはずの頃に鳴った違う音は、次の音の間違いとみなす
          const end = gap ? next.event - 1 : Math.min(v.event + 1, this.n - 1);
          for (let e = v.event; e <= end; e++) if (Math.abs(events[e].beat - beat) < Math.abs(events[to].beat - beat)) to = e;
        }
        const struck = [...(late ? [] : ev.notes.filter((_, i) => ok[i]).map((x) => x.k)), ...kept], due = events[to].notes.map((x) => x.k), held = ev.notes.map((x) => x.k);
        if (due.includes(k) || held.includes(k) || struck.some((q) => [1, 12, 19, 24, 28, 31, 34, 36].includes(Math.abs(k - q))) || held.some((q) => [12, 19, 24, 28, 31, 34, 36].includes(k - q))) continue;
        kept.push(k);
        const m = mark(to);
        if (m.wrong.length >= 2 || m.wrong.includes(k + LOW)) continue;
        m.hits ??= events[to].notes.map(() => 0);
        m.wrong.push(k + LOW);
        if (j === 2 && older) this.kept.set(to, [...new Set([...(this.kept.get(to) || []), k + LOW])].slice(-2));
      }
    });
    const marks = [];
    for (const [e, m] of out) {
      if (!m.hits) continue;
      m.wrong = [...new Set([...(this.kept.get(e) || []), ...m.wrong])].slice(-2);
      const key = JSON.stringify(m);
      if (this.sent.get(e) === key) continue;
      this.sent.set(e, key);
      marks.push([e - 1, m.hits, m.wrong]);
    }
    return { at: best - 1, marks };
  }

  // その瞬間に、楽譜にない鍵が鳴り始めたか
  other({ event, frame }, level) {
    const own = new Set(this.events[event].notes.flatMap((x) => [0, 12, 19, 24, 28, 31].map((d) => x.k + d)));
    for (let k = 0; k < KEYS; k++) {
      if (own.has(k)) continue;
      let top = 0, low = 1e9;
      for (let t = Math.max(0, frame - 7); t < Math.min(this.H.length, frame + 6); t++) { const h = this.H[t][k]; if (t < frame - 2) low = Math.min(low, h); else top = Math.max(top, h); }
      if (top - low > EXTRA_ON * level) return true;
    }
    return false;
  }

  // 1 拍あたりのコマ数
  pace(path) {
    // 同じ所を続けて弾いたときは、最後に弾いた時刻から次までを測ると短すぎるので、数えない
    const v = [];
    for (let j = path.length - 1; j > 0 && v.length < 6; j--) {
      const d = this.events[path[j].event].beat - this.events[path[j - 1].event].beat;
      if (d > 0 && path[j - 2]?.event !== path[j - 1].event) v.push((path[j].frame - path[j - 1].frame) / d);
    }
    return v.length ? median(v) : 0;
  }
}

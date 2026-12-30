// 画面を配り、/api をコンテナに渡す。コンテナからの保存は R2 に取り次ぐ（app/remote.py の相手）。
import { Container, ContainerProxy, getContainer } from "@cloudflare/containers";
import files from "./static.json";

export { ContainerProxy };

const DB = "db/app.db.gz", KEEP_DAYS = 7;

async function* list(bucket, prefix) {
  let cursor;
  do {
    const page = await bucket.list({ prefix, cursor });
    yield* page.objects;
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor);
}

async function store(req, env) {
  const reply = (body, status = 200, etag = "") => new Response(body, { status, headers: { "X-Store": "1", "X-Etag": etag } });
  const body = () => {
    const { readable, writable } = new FixedLengthStream(+req.headers.get("X-Size"));
    const sent = req.body ? req.body.pipeTo(writable) : writable.close();
    sent.catch(() => {});
    return readable;
  };
  const { pathname } = new URL(req.url), bucket = env.STORE;

  if (pathname === "/db") {
    if (req.method === "GET") {
      const o = await bucket.get(DB);
      return o ? reply(o.body, 200, o.etag) : reply(null, 404);
    }
    if (req.method === "PUT") {
      // 読んだときから変わっていなければ書く
      const seen = req.headers.get("X-If-Etag");
      const o = await bucket.put(DB, body(), { onlyIf: seen === "none" ? { etagDoesNotMatch: "*" } : { etagMatches: seen } });
      return o ? reply(null, 200, o.etag) : reply(null, 412, (await bucket.head(DB))?.etag);
    }
  }
  if (pathname === "/files" && req.method === "GET") {
    const sizes = {};
    for await (const o of list(bucket, "files/")) sizes[o.key.slice(6)] = o.size;
    return reply(JSON.stringify(sizes));
  }
  if (/^\/files\/[0-9a-f]{32}\.\w+$/.test(pathname)) {
    const key = pathname.slice(1);
    if (req.method === "GET") {
      const o = await bucket.get(key);
      return o ? reply(o.body, 200, o.etag) : reply(null, 404);
    }
    if (req.method === "PUT") return reply(null, 200, (await bucket.put(key, body())).etag);
    if (req.method === "DELETE") { await bucket.delete(key); return reply(null); }
  }
  if (pathname === "/mail" && req.method === "POST") {
    const { to, subject, text } = await req.json();
    try {
      await env.EMAIL.send({ to, from: { email: env.MAIL_FROM, name: "ピアノート" }, subject, text });
      return reply(null);
    } catch (e) {
      console.error("メール", e.code, e.message);
      return reply(e.code || "", 502);
    }
  }
  return reply(null, 400);
}

export class Piano extends Container {
  defaultPort = 8000;
  sleepAfter = "10m";
  enableInternet = false;
  pingEndpoint = "localhost/api/health";
  envVars = {
    STORE_URL: "http://store.internal",
    // 登録コードを決めるまでは、先生と保護者は登録できない（生徒は登録しても何も保存できない）
    SIGNUP_CODE: this.env.SIGNUP_CODE || crypto.randomUUID(),
    MAIL: this.env.MAIL_FROM ? "1" : "",
  };

  // 既定では、8 秒以内にアプリが応答しないと、起動待ちから戻らなくなることがある
  startAndWaitForPorts(ports, cancel, options) {
    return super.startAndWaitForPorts(ports, { ...cancel, instanceGetTimeoutMS: 90_000, portReadyTimeoutMS: 90_000 }, options);
  }
}
Piano.outboundByHost = { "store.internal": store };

const HEADERS = {
  "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    + "media-src 'self' blob:; font-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "same-origin",
  "Strict-Transport-Security": "max-age=31536000",
};

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (!url.pathname.startsWith("/api/")) {
      const f = Object.hasOwn(files, url.pathname) && files[url.pathname];
      if (!f) return new Response("見つかりません。", { status: 404, headers: HEADERS });
      const headers = { ...HEADERS, "Content-Type": f.type, ETag: f.etag, "Cache-Control": f.binary ? "public, max-age=604800" : "no-cache" };
      const same = req.headers.get("If-None-Match")?.includes(f.etag.slice(1, -1));
      return new Response(same || req.method === "HEAD" ? null : f.binary ? Uint8Array.from(atob(f.body), (c) => c.charCodeAt(0)) : f.body, { status: same ? 304 : 200, headers });
    }
    const headers = new Headers(req.headers);
    headers.set("X-Forwarded-For", req.headers.get("CF-Connecting-IP") || "");
    headers.set("X-Forwarded-Proto", "https");
    headers.set("X-App-Origin", url.origin);
    try {
      const res = await getContainer(env.PIANO).fetch(new Request(req, { headers }));
      // コンテナの起動に失敗したときは、アプリの JSON ではない文が返る
      if (res.status < 500 || res.headers.get("Content-Type")?.startsWith("application/json")) return res;
      console.error(res.status, await res.text());
    } catch (e) {
      console.error(e);
    }
    return Response.json({ detail: "サーバーが応答しませんでした。少し待ってから、もう一度お試しください。" }, { status: 503 });
  },

  // 毎日 1 回、データベースを写しておく
  async scheduled(event, env) {
    const now = await env.STORE.get(DB);
    if (now) await env.STORE.put(`backup/${new Date(event.scheduledTime).toISOString().slice(0, 10)}.db.gz`, await now.arrayBuffer());
    for await (const o of list(env.STORE, "backup/"))
      if (event.scheduledTime - o.uploaded > (KEEP_DAYS - .5) * 864e5) await env.STORE.delete(o.key);
  },
};

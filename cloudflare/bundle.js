// 画面のファイルを 1 つの JSON にまとめ、Worker に含める（wrangler が配置の前に実行する）
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { extname } from "node:path";

const root = new URL("../app/static/", import.meta.url);
const types = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml" };
const files = {};
for (const f of readdirSync(root, { recursive: true, withFileTypes: true })) {
  if (!f.isFile()) continue;
  const path = `${f.parentPath}/${f.name}`.slice(root.pathname.length).replace(/^\/+/, "");
  const body = readFileSync(new URL(path, root), "utf8");
  files["/" + path] = { body, type: `${types[extname(path)] || "text/plain"}; charset=utf-8`, etag: `"${createHash("sha256").update(body).digest("hex").slice(0, 20)}"` };
}
files["/"] = files["/index.html"];
writeFileSync(new URL("static.json", import.meta.url), JSON.stringify(files));

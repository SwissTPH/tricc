// Static server for the UAT page: LHC-Forms from node_modules, built exports from ../.out.
import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = fileURLToPath(new URL(".", import.meta.url));
const roots = {
  "/lforms/": resolve(here, "node_modules/lforms/dist/lforms"),
  "/out/": resolve(here, "../.out"),
  "/": resolve(here, "page"),
};
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json" };
const port = Number(process.env.UAT_PORT || 4917);

createServer((req, res) => {
  const path = decodeURIComponent(new URL(req.url, "http://x").pathname);
  const prefix = Object.keys(roots).find((p) => path.startsWith(p));
  const base = roots[prefix];
  const file = normalize(join(base, path.slice(prefix.length) || "index.html"));
  if (!file.startsWith(base) || !existsSync(file) || statSync(file).isDirectory()) {
    res.writeHead(404).end();
    return;
  }
  res.writeHead(200, { "content-type": types[extname(file)] || "application/octet-stream" });
  createReadStream(file).pipe(res);
}).listen(port, "127.0.0.1", () => console.log(`uat server on http://127.0.0.1:${port}`));

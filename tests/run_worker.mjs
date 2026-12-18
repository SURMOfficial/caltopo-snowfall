// Usage: node run_worker.mjs <site folder> <out folder> <url path>...   Prints one status per path.
import { readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
const [site, out, ...paths] = process.argv.slice(2);
globalThis.fetch = async url => {
  const path = String(url).replace("http://origin/", "");
  if (path.includes("/broken/") || site === "BROKEN") return new Response("", { status: 500 });
  try { return new Response(await readFile(`${site}/${path}`)); } catch { return new Response("", { status: 404 }); }
};
const source = await readFile(resolve("worker/worker.js"), "utf8");
const worker = (await import("data:text/javascript," + encodeURIComponent(source))).default;
for (const [i, path] of paths.entries()) {
  const r = await worker.fetch(new Request("http://w" + path), { ORIGIN: "http://origin" });
  await writeFile(`${out}/${i}.png`, Buffer.from(await r.arrayBuffer()));
  console.log(r.status);
}

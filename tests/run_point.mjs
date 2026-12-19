// Usage: node run_point.mjs <data folder> <lat,lon,metres>...   Prints one forecast per line.
import { readFile } from "node:fs/promises";
const [dir, ...points] = process.argv.slice(2);
(0, eval)(await readFile("point.js", "utf8"));
const point = createPoint(async url => { const b = await readFile(`${dir}/${url.split("?")[0]}`); return b.buffer.slice(b.byteOffset, b.byteOffset + b.length) });
for (const p of points) console.log(JSON.stringify(await point.forecast(...p.split(",").map(Number)).catch(e => ({ error: String(e) }))));

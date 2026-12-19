// Usage: node run_air.mjs <data folder> <lat,lon,metres>...   Prints temperature, wind and sky for each point.
import { readFile } from "node:fs/promises";
const [dir, ...points] = process.argv.slice(2);
(0, eval)(await readFile("point.js", "utf8"));
const point = createPoint(async url => { const b = await readFile(`${dir}/${url.split("?")[0]}`); return b.buffer.slice(b.byteOffset, b.byteOffset + b.length) });
for (const p of points) { const [lat, lon, m] = p.split(",").map(Number); console.log(JSON.stringify(await point.air(lat, lon, { here: m }).catch(e => ({ error: String(e) })))) }

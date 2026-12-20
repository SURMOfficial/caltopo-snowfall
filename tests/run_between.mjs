// Usage: node run_between.mjs <folder of between.py; or <parent>/a,b for two grids> <lat,lon,from hour,to hour,zoom[,model]>...   Prints the color band of the map at each spot
import { readFile } from "node:fs/promises";
const [where, ...asks] = process.argv.slice(2), two = where.split(","), dir = two[0], up = dir.slice(0, dir.lastIndexOf("/") + 1);
globalThis.fetch = async url => { try { const b = await readFile(two[1] ? up + url.split("?")[0] : `${dir}/${url.split("?")[0]}`); return new Response(b) } catch { return new Response(null, { status: 404 }) } };
globalThis.L = { GridLayer: { extend: p => function () { Object.assign(this, p) } } };
globalThis.ImageData = class { constructor(data) { this.data = data } };
(0, eval)(await readFile("snow.js", "utf8"));
(0, eval)(await readFile("point.js", "utf8"));
const point = createPoint(async url => { const b = await readFile(`${dir}/../${url.split("?")[0]}`); return b.buffer.slice(b.byteOffset, b.byteOffset + b.length) });
const bands = [0.1, 1, 2, 4, 6, 8, 12, 18, 24, 36, 48, 72, 100, 150], layer = snowMap.range(two[1] ? ["a/", "b/"] : [""], { bands, colors: bands.map((_, i) => "#0000" + (i + 1).toString(16).padStart(2, "0")) }, {}, [point]);
const start = +new Date(JSON.parse(await readFile(`${dir}/index.json`, "utf8")).start);
for (const ask of asks) {
  const [lat, lon, from, to, z] = ask.split(",").slice(0, 5).map(Number), model = ask.split(",")[5], n = 2 ** z * 256, px = (lon + 180) / 360 * n, py = (1 - Math.asinh(Math.tan(lat * Math.PI / 180)) / Math.PI) / 2 * n;
  let got;
  const canvas = { getContext: () => ({ putImageData: i => got = i.data }) };
  layer.span = [start + from * 36e5, start + to * 36e5, model];
  await layer._paint(canvas, { x: Math.floor(px / 256), y: Math.floor(py / 256), z });
  console.log(got[((Math.floor(py) % 256) * 256 + Math.floor(px) % 256) * 4 + 2]);
}

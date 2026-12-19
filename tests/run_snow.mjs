// Usage: node run_snow.mjs <grid file> <out file> <z/x/y>...   Writes the color bands of each tile
import { readFile, writeFile } from "node:fs/promises";
const [grid, out, ...tiles] = process.argv.slice(2);
(0, eval)(await readFile("snow.js", "utf8"));
const raw = await readFile(grid), values = new Uint16Array(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.length));
const edges = [0.1, 1, 2, 4, 6, 8, 12, 18, 24, 36, 48, 72, 100, 150].map(v => v * 100);
await writeFile(out, Buffer.concat(tiles.map(t => { const got = snowMap.paint(values, ...t.split("/").map(Number), edges); return typeof got === "number" ? Buffer.alloc(65536, got) : Buffer.from(got) })));

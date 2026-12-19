// Cloudflare Worker: snowfall map tiles at any zoom.
// Zooms 0-9 are passed through from GitHub Pages. Closer ones are drawn here
// from the numbers GitHub publishes (values/, see tiles.py).
const ORIGIN = "https://surmofficial.github.io/caltopo-snowfall";
const BASE = 7;          // zoom of the number grids
const SIDE = 258;        // 256 values plus a 1-value border
const STORED_TO = 9;     // deepest zoom passed through
const MAX_ZOOM = 22;
const BANDS = [0.1, 1, 2, 4, 6, 8, 12, 18, 24, 36, 48, 72, 100].map(v => v * 100); // hundredths of an inch
const COLORS = [[190, 225, 250], [135, 195, 240], [80, 155, 225], [35, 110, 200], [15, 65, 160],
                [95, 45, 160], [145, 45, 175], [195, 45, 160], [225, 60, 110], [250, 130, 70],
                [255, 190, 60], [255, 242, 140], [110, 20, 30]];   // the same as in tiles.py
const ALPHA = 165;
// Each layer: how its label starts, and the pixel row it is printed on (so layers can be stacked)
const LAYERS = {
  "gdps-3day": ["GDPS 3d", 11],
  "gdps-7day": ["GDPS 7d", 32],
  "gfs-3day": ["GFS 3d", 53],
  "gfs-7day": ["GFS 7d", 74],
  "7day": ["7d", 95],
  "3day": ["3d", 116],
  "mix-7day": ["MIX 7d", 137],
  "mix-3day": ["MIX 3d", 158],
  "ecmwf-7day": ["EC 7d", 179],
  "ecmwf-3day": ["EC 3d", 200],
  "gefs-15day": ["15d", 221],
  "depth": ["", 242],
};
const RANGE_BASE = 5;    // zoom of the low and high grids some layers have
const HAS_RANGE = /^(mix|gefs)-/;
const LABEL_FROM = 10;   // print the amount on each tile from this zoom in
const INK = COLORS.length + 1, HALO = INK + 1;   // at most 15
const TEXT_HEIGHT = 16;
// Letter shapes: width, then one hex number per row (lowest bit = left pixel)
const FONT = {
  "0": [11, "0 f8 3fe 38e 78f 707 707 707 707 707 707 707 78f 38e 3fe f8"],
  "1": [7, "0 78 7e 7f 77 70 70 70 70 70 70 70 70 70 70 70"],
  "2": [11, "0 1f8 3fc 78e 70e 707 700 380 3c0 1e0 f0 78 3c 1e 7ff 7ff"],
  "3": [11, "0 1f8 3fc 70e 70e 700 7c0 3f0 3e0 780 700 707 707 78e 3fe 1fc"],
  "4": [12, "0 380 3c0 3e0 3e0 3f0 3b8 3b8 39c 38e 38f fff 380 380 380 380"],
  "5": [12, "0 ffc 7fc 1c c c 3fe 7fe f1e e0c e00 e0e e0e 71e 7fc 1f8"],
  "6": [11, "0 1f8 3fc 78e 70e 7 1ff 3ff 78f 707 707 707 707 38e 3fe fc"],
  "7": [11, "0 7ff 7ff 380 380 1c0 1c0 e0 e0 70 70 38 38 1c 1c e"],
  "8": [11, "0 1f8 3fc 78e 70e 70e 79c 3f8 3fe 38f 707 707 707 78f 3fe 1fc"],
  "9": [11, "0 fc 3fe 38f 707 707 707 78f 7de 7fc 700 707 387 38e 1fe fc"],
  '"': [6, "3f 3f 3f 3f 3f 0 0 0 0 0 0 0 0 0 0 0"],
  "<": [10, "0 0 0 0 0 380 1e0 f8 3e f 7 1e 78 1e0 380 0"],
  "d": [12, "e00 e00 e00 e00 ff8 ffc f0e f0f e07 e07 e07 e07 f0f f0e ffe ff8"],
  "E": [11, "0 7ff 3ff 7 7 7 7 7 3ff 7 7 7 7 7 3ff 7ff"],
  "C": [14, "0 7f0 ffc 1e1e 1c0e 380f 7 7 7 7 7 3c0f 1c0e 1e1e ffc 7f0"],
  "G": [15, "0 7f0 1ffc 1e1c 3c0e 380f 7 7 7 3f87 3807 380f 3c0e 3e1e 3ffc 3bf0"],
  "F": [11, "0 7ff 3ff 7 7 7 7 7 3ff 7 7 7 7 7 7 7"],
  "S": [12, "0 3f8 7fc 70e e0e e 1e fc 3f8 780 f00 e06 e0f f0e 7fc 3f8"],
  "D": [13, "0 1ff 7ff f07 e07 1e07 1c07 1c07 1c07 1c07 1c07 1e07 e07 f07 7ff 1ff"],
  "P": [11, "0 1ff 3ff 787 707 707 707 387 1ff 7 7 7 7 7 7 7"],
  "M": [16, "0 f00f f81f f81f f81f fc3f fc3f fc3f ee77 ee77 ee77 e7e7 e7e7 e7e7 e3c7 e3c7"],
  "I": [3, "0 7 7 7 7 7 7 7 7 7 7 7 7 7 7 7"],
  "T": [13, "0 1fff 1fff e0 e0 e0 e0 e0 e0 e0 e0 e0 e0 e0 e0 e0"],
  "H": [13, "0 1c07 1c07 1c07 1c07 1c07 1c07 1fff 1fff 1c07 1c07 1c07 1c07 1c07 1c07 1c07"],
  "X": [15, "0 3c0e 1c1c e3c f38 770 3f0 3e0 1e0 3e0 3f0 778 f38 e1c 1c1e 380e"],
  "(": [6, "1c c c e e 6 6 6 6 6 6 6 e e c c"],
  ")": [5, "6 e c c 1c 1c 18 18 18 18 18 1c 1c c c e"],
  "-": [5, "0 0 0 0 0 0 0 0 0 1f 0 0 0 0 0 0"] };

const CRC = new Uint32Array(256).map((_, n) => {
  for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1;
  return n;
});

function chunk(type, data) {
  const out = new Uint8Array(data.length + 12), view = new DataView(out.buffer);
  view.setUint32(0, data.length);
  for (let i = 0; i < 4; i++) out[4 + i] = type.charCodeAt(i);
  out.set(data, 8);
  let c = 0xffffffff;
  for (let i = 4; i < data.length + 8; i++) c = CRC[(c ^ out[i]) & 255] ^ (c >>> 8);
  view.setUint32(data.length + 8, (c ^ 0xffffffff) >>> 0);
  return out;
}

async function png(pixels) {
  const rows = new Uint8Array(256 * 129);      // 4 bits per pixel, one filter byte per row
  for (let y = 0, p = 0; y < 256; y++)
    for (let x = 0, o = y * 129 + 1; x < 128; x++, p += 2) rows[o + x] = pixels[p] << 4 | pixels[p + 1];
  const packed = new Uint8Array(await new Response(
    new Blob([rows]).stream().pipeThrough(new CompressionStream("deflate"))).arrayBuffer());
  return new Blob([
    new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]),
    chunk("IHDR", new Uint8Array([0, 0, 1, 0, 0, 0, 1, 0, 4, 3, 0, 0, 0])),
    chunk("PLTE", new Uint8Array([0, 0, 0, ...COLORS.flat(), 20, 24, 40, 255, 255, 255])),
    chunk("tRNS", new Uint8Array([0, ...COLORS.map(() => ALPHA), 255, 255])),
    chunk("IDAT", packed), chunk("IEND", new Uint8Array(0))], { type: "image/png" });
}

const bandOf = v => { let b = 0; while (b < BANDS.length && v >= BANDS[b]) b++; return b; };

// Up close most tiles are one color: draw each of those once and reuse it
const solids = [];
async function solid(band) {
  solids[band] ??= await (await png(new Uint8Array(65536).fill(band))).arrayBuffer();
  return solids[band];
}

// Smoothly enlarge the number grid and give each pixel its color band.
// Returns a single band number when the whole tile is one color.
function draw(values, z, x, y) {
  const scale = 2 ** (z - BASE), pixels = new Uint8Array(65536);
  const place = t => {
    const cell = new Uint16Array(256), part = new Float64Array(256);
    for (let i = 0; i < 256; i++) {
      const v = ((t % scale) * 256 + i + 0.5) / scale + 0.5;   // +1 for the border, -0.5 for cell centers
      cell[i] = Math.floor(v); part[i] = v - cell[i];
    }
    return [cell, part];
  };
  const [cx, px] = place(x), [cy, py] = place(y);
  let low = 65535, high = 0;
  for (let r = cy[0]; r <= cy[255] + 1; r++)
    for (let c = cx[0]; c <= cx[255] + 1; c++) {
      const v = values[r * SIDE + c];
      if (v < low) low = v;
      if (v > high) high = v;
    }
  if (bandOf(low) === bandOf(high)) return bandOf(low);
  for (let j = 0, p = 0; j < 256; j++) {
    const a = cy[j] * SIDE, b = a + SIDE, f = py[j];
    for (let i = 0; i < 256; i++, p++) {
      const c = cx[i], g = px[i];
      const v = (values[a + c] * (1 - g) + values[a + c + 1] * g) * (1 - f)
              + (values[b + c] * (1 - g) + values[b + c + 1] * g) * f;
      pixels[p] = bandOf(v);
    }
  }
  return pixels;
}

// The amount at one pixel of the tile
function valueAt(values, base, z, x, y, row) {
  const scale = 2 ** (z - base);
  const at = (t, p) => Math.round(((t % scale) * 256 + p) / scale + 0.5);
  return values[at(y, row) * SIDE + at(x, 128)];
}

function labelFor(v, name, range) {
  if (v < BANDS[0]) return "";
  const [low, high] = range ? [Math.min(range[0], v), Math.max(range[1], v)].map(n => Math.round(n / 100)) : [0, 0];
  return `${name} ${v < 100 ? "<1" : Math.round(v / 100)}"`.trim() + (high > low ? ` (${low}-${high})` : "");
}

function print(pixels, text, row) {
  const shapes = [...text].map(c => FONT[c] ?? [4, ""]);
  let left = 128 - Math.round(shapes.reduce((n, s) => n + s[0] + 2, -2) / 2);
  const ink = [];
  for (const [width, rows] of shapes) {
    rows.split(" ").forEach((hex, j) => {
      const bits = parseInt(hex, 16) || 0;
      for (let i = 0; i < width; i++) if (bits >> i & 1) ink.push((row - (TEXT_HEIGHT >> 1) + j) * 256 + left + i);
    });
    left += width + 2;
  }
  for (const p of ink) for (let j = -2; j <= 2; j++) for (let i = -2; i <= 2; i++) pixels[p + j * 256 + i] = HALO;
  for (const p of ink) pixels[p] = INK;
}

// The low and high amounts at a label, or null (label without a range) if they cannot be read
async function lowHigh(origin, layer, z, x, y, row) {
  const shift = 2 ** (z - RANGE_BASE);
  try {
    return await Promise.all(["low", "high"].map(async end => {
      const r = await fetch(`${origin}/values/${layer}-${end}/${Math.floor(x / shift)}/${Math.floor(y / shift)}.bin`,
        { cf: { cacheEverything: true } });
      if (r.status === 404) return 0;
      const raw = r.ok ? await r.arrayBuffer() : new ArrayBuffer(0);
      if (raw.byteLength !== SIDE * SIDE * 2) throw new Error("unreadable");
      return valueAt(new Uint16Array(raw), RANGE_BASE, z, x, y, row);
    }));
  } catch { return null; }
}

function reply(body, status = 200, type = "image/png") {
  return new Response(body, { status, headers: {
    "Content-Type": type, "Access-Control-Allow-Origin": "*",
    "Cache-Control": status === 200 ? "public, max-age=600" : "no-store" } });
}

export default {
  async fetch(request, env) {
    const origin = env?.ORIGIN ?? ORIGIN;
    if (request.method !== "GET" && request.method !== "HEAD") return reply("Not allowed", 405, "text/plain");
    const m = new URL(request.url).pathname.match(/^\/([a-z]*-?\d+day|depth)\/(\d{1,2})\/(\d{1,8})\/(\d{1,8})\.png$/);
    if (!m || !Object.hasOwn(LAYERS, m[1])) return reply("Snowfall map tiles: /{layer}/{z}/{x}/{y}.png where layer is " + Object.keys(LAYERS).join(", "), 404, "text/plain");
    const [z, x, y] = m.slice(2).map(Number);
    if (z > MAX_ZOOM || x >= 2 ** z || y >= 2 ** z) return reply("No such tile", 404, "text/plain");

    const shift = 2 ** Math.max(0, z - BASE);
    const path = z <= STORED_TO ? `tiles/${m[1]}/${z}/${x}/${y}.png`
      : `values/${m[1]}/${Math.floor(x / shift)}/${Math.floor(y / shift)}.bin`;
    let source;
    try {
      const get = p => fetch(`${origin}/${p}`, { cf: { cacheEverything: true } });
      source = await get(path);
      // Nothing stored means no snow there, but only if this model made it into the latest update
      if (source.status === 404 && !(await get(`values/${m[1]}/ok`)).ok) return reply("Forecast unavailable", 503, "text/plain");
    } catch { return reply("Forecast unavailable", 503, "text/plain"); }
    if (source.status === 404) return reply(await solid(0));
    if (!source.ok) return reply("Forecast unavailable", 503, "text/plain");
    if (z <= STORED_TO) return reply(source.body);
    const raw = await source.arrayBuffer();
    if (raw.byteLength !== SIDE * SIDE * 2) return reply("Forecast unavailable", 503, "text/plain");
    const values = new Uint16Array(raw);
    const drawn = draw(values, z, x, y);
    const [name, row] = LAYERS[m[1]];
    let label = "";
    if (z >= LABEL_FROM && !new URL(request.url).searchParams.has("plain")) {   // ?plain: no numbers, for the ski page
      const v = valueAt(values, BASE, z, x, y, row);
      const range = v >= BANDS[0] && HAS_RANGE.test(m[1]) ? await lowHigh(origin, m[1], z, x, y, row) : null;
      label = labelFor(v, name, range);
    }
    if (!label) return reply(typeof drawn === "number" ? await solid(drawn) : await png(drawn));
    const pixels = typeof drawn === "number" ? new Uint8Array(65536).fill(drawn) : drawn;
    print(pixels, label, row);
    return reply(await png(pixels));
  },
};

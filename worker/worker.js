// Cloudflare Worker: snowfall map tiles at any zoom.
// Zooms 0-7 are passed through from GitHub Pages. Closer ones are drawn here
// from the numbers GitHub publishes (values/, see tiles.py).
const ORIGIN = "https://surmofficial.github.io/caltopo-snowfall";
const BASE = 7;          // zoom of the number grids
const SIDE = 258;        // 256 values plus a 1-value border
const STORED_TO = 7;     // deepest zoom passed through
const MAX_ZOOM = 22;
const BANDS = [0.1, 1, 2, 4, 6, 8, 12, 18, 24, 36, 48, 72, 100, 150].map(v => v * 100); // hundredths of an inch
const COLORS = [[190, 225, 250], [135, 195, 240], [80, 155, 225], [35, 110, 200], [15, 65, 160],
                [95, 45, 160], [145, 45, 175], [195, 45, 160], [225, 60, 110], [250, 130, 70],
                [255, 190, 60], [255, 242, 140], [205, 232, 120], [120, 205, 130]];   // the same as in tiles.py
const ALPHA = 165;
// Each layer: how its label starts, and the pixel row it is printed on (so layers can be stacked). There is room for
// 12 rows, so a model's 1 and 2-day labels share the rows of its 7 and 3-day ones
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
  "gdps-1day": ["GDPS 1d", 32],
  "gdps-2day": ["GDPS 2d", 11],
  "gfs-1day": ["GFS 1d", 74],
  "gfs-2day": ["GFS 2d", 53],
  "1day": ["1d", 95],
  "2day": ["2d", 116],
  "mix-1day": ["MIX 1d", 137],
  "mix-2day": ["MIX 2d", 158],
  "ecmwf-1day": ["EC 1d", 179],
  "ecmwf-2day": ["EC 2d", 200],
  "past-1day": ["PAST 1d", 11],
  "past-2day": ["PAST 2d", 32],
  "past-3day": ["PAST 3d", 53],
};
const RANGE_BASE = 5;    // zoom of the low and high grids some layers have
const HAS_RANGE = /^(mix|gefs)-/;
const LABEL_FROM = 10;   // print the amount on each tile from this zoom in
// From zoom 14 a tile is smaller than a forecast grid cell (2.5 km), so fewer tiles get a number: one in 4, then
// one in 8 in staggered rows. The same tiles for every layer, so stacked labels stay together
const labeled = (z, x, y) => z >= LABEL_FROM && (z < 14 || (z === 14 ? x % 2 === 0 && y % 2 === 0 : y % 2 === 0 && (x + y) % 4 === 0));
const INK = [20, 24, 40], SOFT = [62, 70, 96];   // the amount; the name and range beside it
const EDGE = [0.3, 0.62, 0.86];                 // the white glow around letters, from outside in
// Letter shapes, made by font.py: width, first row, then darkness 0-7 of each pixel, row by row
const AMOUNT = {
  "0": [11, 1, "00013431 004777774 0377767773 0777101777 27750005772 37730003773 47720002774 47720002774 47720002774 37730003773 27750005772 0777101777 0377767773 004777774 00013431"],
  "1": [11, 1, "000002441 000167772 004777772 017777772 017624772 002004772 000004772 000004772 000004772 000004772 000004772 000004772 000004772 000004772 000002441"],
  "2": [11, 1, "00024431 005777773 0477767771 0776004773 1773002774 1661003773 0000006771 000005774 00004776 00047761 0037761 027771 2777666663 4777777774 2444444442"],
  "3": [11, 1, "00003442 0027777761 0177767776 04773006771 06760004772 0342000677 0000256773 0000477773 00003677771 13300004773 27730002774 17761005773 0577767776 0167777761 00023442"],
  "4": [11, 1, "0000002441 0000017772 0000057772 0000277772 0000677772 0004777772 0017754772 0067714772 0377404772 17775467752 47777777774 36666667763 0000004772 0000004772 0000002441"],
  "5": [11, 1, "0144444442 0477777775 0477666664 0576 06763442 077777775 1777767774 2776002777 15510005771 14400004772 37730005771 2776002776 0677767772 016777773 00024431"],
  "6": [11, 1, "00003432 002777775 0177767774 0577101777 1775344566 377777775 4777767774 4776102777 47730005771 47720004772 37730005771 1776102776 0477767772 005777773 00024431"],
  "7": [11, 1, "24444444442 47777777774 36666667772 0000002775 0000005772 000002775 000006771 00002775 00006771 0003775 0006771 003774 006771 03774 02441"],
  "8": [11, 1, "00024442 0157777761 0577767775 17761016771 27740004772 17760006771 0577656773 0277777772 0677767776 37750016771 47720004772 37750016771 1777767775 026777775 00023432"],
  "9": [11, 1, "00024431 015777773 0577767772 2776002775 4773000577 47720005771 37750016772 17776567772 02777777771 1454554677 3773000776 2776004773 067766776 016777761 0003442"],
  "\"": [8, 1, "0245542 0477774 0477774 0477774 0477774 0245542"],
  "<": [11, 5, "0000000142 0000014774 0000377772 00367773 047774 047762 01577762 0002577751 0000026774 0000000264"],
};
const NAME = {
  "0": [9, 6, "00277761 00772376 027400671 037300472 047300472 037300472 027400671 00772376 00277761 000122"],
  "1": [9, 6, "0015773 0077773 0062473 0000473 0000473 0000473 0000473 0000473 0000473 000012"],
  "2": [9, 6, "00267773 006722671 027400472 002100671 00000574 0000575 000575 00576111 047777772 01222222"],
  "3": [9, 6, "00267774 007722671 027400472 00001376 00006775 000013671 047100472 027522671 00477762 000122"],
  "4": [9, 6, "00001673 00005773 00037773 00176473 00572473 03752574 077777773 02222574 00000473 0000012"],
  "5": [9, 6, "00677777 00751111 017411 01777762 02762377 013100572 037200472 02762377 00477762 000122"],
  "6": [9, 6, "00167772 00672277 027411461 03777762 04772377 047300572 037300472 00762277 00377762 000122"],
  "7": [9, 6, "057777772 01111276 00000572 0000176 0000572 000275 000571 00275 00571 0022"],
  "8": [9, 6, "00477773 027622671 047300472 02762366 00677775 027623771 047300472 027522671 00577773 000122"],
  "9": [9, 6, "00377762 01762376 037300471 037300572 017623772 003777772 02632167 01762374 0047775 000121"],
  "d": [9, 6, "000000473 000122473 002777773 017623773 037400573 047300473 037400573 017623773 003777773 00012112"],
  "E": [8, 6, "04777777 04731111 0473 04742221 04777775 04742221 0473 04731111 04777777 01222222"],
  "C": [10, 6, "000477774 0047522574 0176000076 0373000023 0473 0373000022 0176000176 0057522573 000577774 00001221"],
  "G": [11, 6, "0004777762 00475224771 01760000573 0374001222 04730067772 03740012673 01760000673 00575225773 00057777673 0000122112"],
  "F": [8, 6, "04777777 04731111 0473 04742221 04777774 04742221 0473 0473 0473 012"],
  "S": [9, 6, "00477762 02752376 037300461 0277531 00367773 000014771 066000472 047522671 00577773 000122"],
  "M": [12, 6, "047720003773 047740005773 047770017773 047672037673 047474057473 047367175473 047347572473 047317770473 047306750473 01200121012"],
  "I": [4, 6, "0473 0473 0473 0473 0473 0473 0473 0473 0473 012"],
  "X": [9, 6, "047400177 006720572 00176374 0004776 0001773 00057771 00275375 017610573 057200167 022000012"],
  "D": [10, 6, "04777774 047312574 047300067 0473000572 0473000472 0473000572 047300176 047312673 04777773 012222"],
  "P": [9, 6, "04777773 047312671 047300472 047422671 04777773 047422 0473 0473 0473 012"],
  "(": [5, 5, "00165 00471 0076 0274 0373 0473 0373 0274 0076 00471 00165 00012"],
  ")": [5, 5, "065 0373 0076 00571 00472 00472 00472 00571 0076 0373 065 021"],
  "-": [5, 11, "06773 0122"],
  " ": [4, 0, ""],
  "A": [9, 6, "0000775 0002777 00057572 00076275 00375277 005777773 017622375 037300067 067100047 022000012"],
  "T": [9, 6, "057777777 011147311 0000473 0000473 0000473 0000473 0000473 0000473 0000473 000012"],
};
// Colors of a tile with a label: the bands, each band under each strength of glow, then 7 shades of each ink
const glow = (c, a, w) => { const out = w + a * (1 - w); return [...c.map(v => Math.round((255 * w + v * a * (1 - w)) / out)), Math.round(255 * out)] };
const PLAIN = [[0, 0, 0, 0], ...COLORS.map(c => [...c, ALPHA])];
const PALETTE = [...PLAIN, ...EDGE.flatMap(w => PLAIN.map(([r, g, b, a]) => glow([r, g, b], a / 255, w))),
  ...[INK, SOFT].flatMap(ink => [1, 2, 3, 4, 5, 6, 7].map(n => [...ink.map(v => Math.round(255 + (v - 255) * n / 7)), Math.round(219 + 36 * n / 7)]))];
const FIRST_INK = PLAIN.length * (EDGE.length + 1);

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

async function png(pixels, palette = PLAIN) {
  const small = palette.length <= 16, wide = small ? 129 : 257;      // 4 or 8 bits per pixel, one filter byte per row
  const rows = new Uint8Array(256 * wide);
  for (let y = 0, p = 0; y < 256; y++) {
    const o = y * wide + 1;
    if (small) for (let x = 0; x < 128; x++, p += 2) rows[o + x] = pixels[p] << 4 | pixels[p + 1];
    else { rows.set(pixels.subarray(p, p + 256), o); p += 256; }
  }
  const packed = new Uint8Array(await new Response(
    new Blob([rows]).stream().pipeThrough(new CompressionStream("deflate"))).arrayBuffer());
  return new Blob([
    new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]),
    chunk("IHDR", new Uint8Array([0, 0, 1, 0, 0, 0, 1, 0, small ? 4 : 8, 3, 0, 0, 0])),
    chunk("PLTE", new Uint8Array(palette.flatMap(c => c.slice(0, 3)))),
    chunk("tRNS", new Uint8Array(palette.map(c => c[3]))),
    chunk("IDAT", packed), chunk("IEND", new Uint8Array(0))], { type: "image/png" });
}

const bandOf = v => { let b = 0; while (b < BANDS.length && v >= BANDS[b]) b++; return b; };

// Up close most tiles are one color: draw each of those once and reuse it
const solids = [];
async function solid(band) {
  solids[band] ??= await (await png(new Uint8Array(65536).fill(band))).arrayBuffer();
  return solids[band];
}

// The numbers of a grid: packed as in tiles.py, or plain as they were before that. Null when unreadable
async function numbers(raw) {
  if (raw.byteLength === SIDE * SIDE * 2) return new Uint16Array(raw);
  try {
    const b = new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer());
    const n = SIDE * SIDE, v = new Uint16Array(n);
    if (b.length !== n * 2) return null;
    for (let r = 0, i = 0; r < SIDE; r++)
      for (let c = 0, left = 0; c < SIDE; c++, i++) { left += b[i] | b[n + i] << 8; v[i] = left + (r ? v[i - SIDE] : 0); }
    return v;
  } catch { return null; }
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

// What to print: [name, amount, range]
function labelFor(v, name, range) {
  if (v < BANDS[0]) return null;
  const [low, high] = range ? [Math.min(range[0], v), Math.max(range[1], v)].map(n => Math.round(n / 100)) : [0, 0];
  return [name, `${v < 100 ? "<1" : Math.round(v / 100)}"`, high > low ? `(${low}-${high})` : ""];
}

function print(pixels, [name, amount, range], row) {
  const parts = [[name, NAME, 1], [amount, AMOUNT, 0], [range, NAME, 1]].filter(p => p[0]);
  const wide = ([text, font]) => [...text].reduce((n, c) => n + font[c][0], 0), gap = 4;
  let left = 128 - Math.round((parts.reduce((n, p) => n + wide(p), 0) + gap * (parts.length - 1)) / 2);
  const ink = new Map(), edge = new Map();
  for (const [text, font, soft] of parts) {
    for (const c of text) {
      const [width, top, shades] = font[c];
      shades.split(" ").forEach((line, j) => [...line].forEach((n, i) => { if (n !== "0") ink.set((row - 9 + top + j) * 256 + left + i, soft * 7 + +n); }));
      left += width;
    }
    left += gap;
  }
  for (const [p, shade] of ink) if ((shade - 1) % 7 >= 2)
    for (let j = -3; j <= 3; j++) for (let i = -3; i <= 3; i++) {
      const far = i * i + j * j, level = far <= 2 ? 3 : far <= 5 ? 2 : far <= 9 ? 1 : 0, q = p + j * 256 + i;
      if (level > (edge.get(q) ?? 0)) edge.set(q, level);
    }
  for (const [p, level] of edge) pixels[p] += level * PLAIN.length;
  for (const [p, shade] of ink) pixels[p] = FIRST_INK + shade - 1;
}

// The low and high amounts at a label, or null (label without a range) if they cannot be read
async function lowHigh(origin, layer, z, x, y, row) {
  const shift = 2 ** (z - RANGE_BASE);
  try {
    return await Promise.all(["low", "high"].map(async end => {
      const r = await fetch(`${origin}/values/${layer}-${end}/${Math.floor(x / shift)}/${Math.floor(y / shift)}.bin`,
        { cf: { cacheEverything: true } });
      if (r.status === 404) return 0;
      const values = r.ok && await numbers(await r.arrayBuffer());
      if (!values) throw new Error("unreadable");
      return valueAt(values, RANGE_BASE, z, x, y, row);
    }));
  } catch { return null; }
}

function reply(body, status = 200, type = "image/png") {
  return new Response(body, { status, headers: {
    "Content-Type": type, "Access-Control-Allow-Origin": "*",
    "Cache-Control": status === 200 ? "public, max-age=3600" : "no-store" } });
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
    const values = await numbers(await source.arrayBuffer());
    if (!values) return reply("Forecast unavailable", 503, "text/plain");
    const drawn = draw(values, z, x, y);
    const [name, row] = LAYERS[m[1]];
    let label = null;
    if (labeled(z, x, y) && !new URL(request.url).searchParams.has("plain")) {   // ?plain: no numbers, for the ski page
      const v = valueAt(values, BASE, z, x, y, row);
      const range = v >= BANDS[0] && HAS_RANGE.test(m[1]) ? await lowHigh(origin, m[1], z, x, y, row) : null;
      label = labelFor(v, name, range);
    }
    if (!label) return reply(typeof drawn === "number" ? await solid(drawn) : await png(drawn));
    const pixels = typeof drawn === "number" ? new Uint8Array(65536).fill(drawn) : drawn;
    print(pixels, label, row);
    return reply(await png(pixels, PALETTE));
  },
};

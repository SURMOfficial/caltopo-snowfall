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
// From zoom 14 a tile is smaller than a forecast grid cell (2.5 km), so fewer tiles get a number: one in 4, then
// one in 8 in staggered rows. The same tiles for every layer, so stacked labels stay together
const labeled = (z, x, y) => z >= LABEL_FROM && (z < 14 || (z === 14 ? x % 2 === 0 && y % 2 === 0 : y % 2 === 0 && (x + y) % 4 === 0));
const INK = [20, 24, 40], SOFT = [62, 70, 96];   // the amount; the name and range beside it
const EDGE = [0.3, 0.62, 0.86];                 // the white glow around letters, from outside in
// Letter shapes, made by font.py: width, then darkness 0-7 of each pixel, row by row
const AMOUNT = {
  '0': [11, "00000000000000134310000047777740003777677730077710177702775000577237730003773477200027744772000277447720002774377300037732775000577207771017770037776777300047777740000013431"],
  '1': [11, "000000000000000024410000016777200004777772000177777720001762477200002004772000000047720000000477200000004772000000047720000000477200000004772000000047720000000477200000002441"],
  '2': [11, "0000000000000024431000005777773000477767771007760047730177300277401661003773000000067710000005774000000477600000047761000003776100000277710000027776666630477777777402444444442"],
  '3': [11, "00000000000000034420000027777761001777677760047730067710676000477203420006770000025677300000477773000003677771133000047732773000277417761005773057776777600167777761000023442"],
  '4': [11, "0000000000000000024410000001777200000057772000002777720000067777200004777772000177547720006771477200377404772017775467752477777777743666666776300000047720000000477200000002441"],
  '5': [11, "00000000000014444444200477777775004776666640057600000000676344200007777777500177776777402776002777015510005771144000047723773000577127760027760067776777200167777730000024431"],
  '6': [11, "00000000000000034320000027777750001777677740057710177701775344566037777777500477776777404776102777047730005771477200047723773000577117761027760047776777200057777730000024431"],
  '7': [11, "00000000000244444444424777777777436666667772000000277500000005772000000277500000006771000000277500000006771000000377500000006771000000377400000006771000000377400000002441"],
  '8': [11, "00000000000000244420000157777761005777677750177610167712774000477217760006771057765677300277777772006777677760377500167714772000477237750016771177776777500267777750000023432"],
  '9': [11, "0000000000000024431000015777773000577767772027760027750477300057704772000577137750016772177765677720277777777114545546770377300077602776004773006776677600016777761000003442"],
  '"': [8, "0000000002455420047777400477774004777740047777400245542"],
  '<': [11, "00000000000000000000000000000000000000000000000000000000000000142000000147740000037777200036777300004777400000047762000000157776200000025777510000002677400000000264"],
};
const NAME = {
  '0': [9, "000000000000000000000000000000000000000000000000000000002777610007723760027400671037300472047300472037300472027400671007723760002777610000122"],
  '1': [9, "000000000000000000000000000000000000000000000000000000001577300007777300006247300000047300000047300000047300000047300000047300000047300000012"],
  '2': [9, "00000000000000000000000000000000000000000000000000000000267773000672267102740047200210067100000574000005750000057500000576111004777777201222222"],
  '3': [9, "000000000000000000000000000000000000000000000000000000002677740007722671027400472000013760000067750000013671047100472027522671004777620000122"],
  '4': [9, "0000000000000000000000000000000000000000000000000000000000167300000577300003777300017647300057247300375257400777777730222257400000047300000012"],
  '5': [9, "000000000000000000000000000000000000000000000000000000006777770007511110017411000017777620027623770013100572037200472027623770004777620000122"],
  '6': [9, "000000000000000000000000000000000000000000000000000000001677720006722770027411461037777620047723770047300572037300472007622770003777620000122"],
  '7': [9, "0000000000000000000000000000000000000000000000000000000577777720111127600000057200000176000000572000002750000005710000027500000057100000022"],
  '8': [9, "000000000000000000000000000000000000000000000000000000004777730027622671047300472027623660006777750027623771047300472027522671005777730000122"],
  '9': [9, "000000000000000000000000000000000000000000000000000000003777620017623760037300471037300572017623772003777772026321670017623740004777500000121"],
  'd': [9, "00000000000000000000000000000000000000000000000000000000000047300012247300277777301762377303740057304730047303740057301762377300377777300012112"],
  'E': [8, "00000000000000000000000000000000000000000000000004777777047311110473000004742221047777750474222104730000047311110477777701222222"],
  'C': [10, "00000000000000000000000000000000000000000000000000000000000000047777400047522574017600007603730000230473000000037300002201760001760057522573000577774000001221"],
  'G': [11, "0000000000000000000000000000000000000000000000000000000000000000000004777762000475224771017600005730374001222004730067772037400126730176000067300575225773000577776730000122112"],
  'F': [8, "000000000000000000000000000000000000000000000000047777770473111104730000047422210477777404742221047300000473000004730000012"],
  'S': [9, "000000000000000000000000000000000000000000000000000000004777620027523760037300461027753100003677730000014771066000472047522671005777730000122"],
  'M': [12, "00000000000000000000000000000000000000000000000000000000000000000000000004772000377304774000577304777001777304767203767304747405747304736717547304734757247304731777047304730675047301200121012"],
  'I': [4, "000000000000000000000000047304730473047304730473047304730473012"],
  'X': [9, "000000000000000000000000000000000000000000000000000000047400177006720572001763740000477600000177300000577710002753750017610573057200167022000012"],
  'D': [10, "000000000000000000000000000000000000000000000000000000000000047777740004731257400473000670047300057204730004720473000572047300176004731267300477777300012222"],
  'P': [9, "000000000000000000000000000000000000000000000000000000047777730047312671047300472047422671047777730047422000047300000047300000047300000012"],
  '(': [5, "0000000000000000000000000001650047100760027400373004730037300274000760004710016500012"],
  ')': [5, "00000000000000000000000000650003730007600057100472004720047200571007600373006500021"],
  '-': [5, "0000000000000000000000000000000000000000000000000000000067730122"],
  ' ': [4, ""],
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
      const [width, shades] = font[c];
      for (let i = 0; i < shades.length; i++) if (shades[i] !== "0")
        ink.set((row - 9 + Math.floor(i / width)) * 256 + left + i % width, soft * 7 + +shades[i]);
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

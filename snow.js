// The snowfall colors on the ski page's map, from the files of tiles.py: ready-made pictures to zoom 7, and closer in
// drawn here from the number grids, just as worker/worker.js does for CalTopo. So the page needs no requests to that Worker.
globalThis.snowMap = (() => {
  const STORED_TO = 7, BASE = 7, SIDE = 258;   // as in worker/worker.js

  // fetch, for files of this site: GitHub now and then answers that one is unavailable, and has it again a moment later
  async function load(url, options, waits = [500, 1500]) {
    for (let i = 0; ; i++) {
      let got, error;
      try { got = await fetch(url, options) } catch (e) { error = e }
      const again = error ? globalThis.navigator?.onLine !== false : got.status >= 500 || got.status === 429;
      if (!again || i >= waits.length) { if (error) throw error; return got }
      await new Promise(done => setTimeout(done, waits[i] * (.75 + Math.random() / 2)));   // not all at once
    }
  }

  // The numbers of a file packed by tiles.pack
  async function unpack(zipped) {
    const b = new Uint8Array(await new Response(new Blob([zipped]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer());
    const n = b.length / 2, out = new Uint16Array(n);
    for (let i = 0; i < n; i++) out[i] = b[i] | b[n + i] << 8;
    return out;
  }
  // Undoes tiles.corners, in place
  function fill(v, wide) {
    for (let i = 0; i < v.length; i++) if (i % wide) v[i] += v[i - 1];
    for (let i = wide; i < v.length; i++) v[i] += v[i - wide];
    return v;
  }

  // All the numbers of one file of values/
  async function grid(zipped) {
    const values = fill(await unpack(zipped), SIDE);
    if (values.length !== SIDE * SIDE) throw Error("unreadable");
    return values;
  }

  // The color band of each of a tile's 256 x 256 pixels, 0 being none; one number when all are the same
  function paint(values, z, x, y, edges) {   // edges: where the bands start, in hundredths of an inch
    const scale = 2 ** (z - BASE), bandOf = v => { let b = 0; while (b < edges.length && v >= edges[b]) b++; return b };
    const place = t => {
      const cell = new Uint16Array(256), part = new Float64Array(256);
      for (let i = 0; i < 256; i++) { const v = ((t % scale) * 256 + i + .5) / scale + .5; cell[i] = Math.floor(v); part[i] = v - cell[i] }
      return [cell, part];
    };
    const [cx, px] = place(x), [cy, py] = place(y);
    let low = 65535, high = 0;
    for (let r = cy[0]; r <= cy[255] + 1; r++) for (let c = cx[0]; c <= cx[255] + 1; c++) { const v = values[r * SIDE + c]; if (v < low) low = v; if (v > high) high = v }
    if (bandOf(low) === bandOf(high)) return bandOf(low);
    const pixels = new Uint8Array(65536);
    for (let j = 0, p = 0; j < 256; j++) {
      const a = cy[j] * SIDE, b = a + SIDE, f = py[j];
      for (let i = 0; i < 256; i++, p++) {
        const c = cx[i], g = px[i];
        pixels[p] = bandOf((values[a + c] * (1 - g) + values[a + c + 1] * g) * (1 - f) + (values[b + c] * (1 - g) + values[b + c + 1] * g) * f);
      }
    }
    return pixels;
  }

  // A Leaflet layer. home: the address of tiles/ and values/; name: such as "mix-7day"; look: bands and colors of info.json
  function layer(home, name, { bands, colors }, options) {
    const edges = bands.map(b => b * 100), rgba = [[0, 0, 0, 0], ...colors.map(c => [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16)).concat(165))];
    const grids = new Map();
    let exists;
    async function get(path) {   // null where nothing is stored, which means no snow if this layer made it into the latest update
      const r = await load(home + path);
      if (r.ok) return r;
      if (r.status !== 404) throw Error(path + " " + r.status);
      const ok = await (exists ??= load(`${home}values/${name}/ok`).then(v => v.ok).catch(() => false));
      if (!ok) { exists = undefined; throw Error(name + " is missing") }
      return null;
    }
    function near(x, y) {
      const key = x + "/" + y;
      if (!grids.has(key)) {
        if (grids.size > 40) grids.delete(grids.keys().next().value);
        grids.set(key, get(`values/${name}/${key}.bin`).then(async r => r && grid(await r.arrayBuffer())).catch(e => { grids.delete(key); throw e }));
      }
      return grids.get(key);
    }
    async function draw(canvas, { x, y, z }) {
      if (z <= STORED_TO) {
        const r = await get(`tiles/${name}/${z}/${x}/${y}.png`);
        if (!r) return;
        const picture = await createImageBitmap(await r.blob());
        canvas.getContext("2d").drawImage(picture, 0, 0); picture.close();
        return;
      }
      const shift = 2 ** (z - BASE), values = await near(Math.floor(x / shift), Math.floor(y / shift)), got = values ? paint(values, z, x, y, edges) : 0;
      if (got === 0) return;
      const c = canvas.getContext("2d");
      if (typeof got === "number") { const [r, g, b, a] = rgba[got]; c.fillStyle = `rgba(${r},${g},${b},${a / 255})`; c.fillRect(0, 0, 256, 256); return }
      const image = c.createImageData(256, 256);
      for (let p = 0; p < 65536; p++) image.data.set(rgba[got[p]], p * 4);
      c.putImageData(image, 0, 0);
    }
    const Layer = L.GridLayer.extend({
      createTile(at, done) {
        const canvas = Object.assign(document.createElement("canvas"), { width: 256, height: 256 });
        draw(canvas, at).then(() => done(null, canvas), e => done(e, canvas));
        return canvas;
      }
    });
    return new Layer(options);
  }

  // Row and column on one of the forecast's grids, with fractions; whole numbers are the middles of cells. The same projections as in point.js
  function projector({ projection: P, transform: [a, , c, , e, f] }) {
    const rad = Math.PI / 180;
    if (P.polar) {
      const k = P.r * (1 + Math.sin(P.polar * rad));
      return (lat, lon) => { const rho = k * Math.tan(Math.PI / 4 - lat * rad / 2), turn = (lon - P.lon0) * rad;
        return [(P.y0 - rho * Math.cos(turn) - f) / e - .5, (P.x0 + rho * Math.sin(turn) - c) / a - .5] };
    }
    const n = Math.sin(P.lat * rad), t = v => Math.tan(Math.PI / 4 + v * rad / 2) ** n, F = P.r * Math.cos(P.lat * rad) * t(P.lat) / n, rho0 = F / t(P.lat0);
    return (lat, lon) => { const rho = F / t(lat), turn = n * ((((lon - P.lon0 + 540) % 360 + 360) % 360) - 180) * rad;
      return [(P.y0 + rho0 - rho * Math.cos(turn) - f) / e - .5, (P.x0 + rho * Math.sin(turn) - c) / a - .5] };
  }

  // The snow between any two times, from the files of between.py. homes: their folders, the first one wins where they overlap.
  // points: what point.js made for each of them, for the close view of single models
  function range(homes, { bands, colors }, options, points = []) {
    const FADE = 64, DETAIL = 8, MODEL_DETAIL = 9,   // a model's squares are larger to load, so the far view goes on a little longer
       rgba = new Uint32Array([0, ...colors.map(c => (165 << 24 | parseInt(c.slice(5, 7), 16) << 16 | parseInt(c.slice(3, 5), 16) << 8 | parseInt(c.slice(1, 3), 16)) >>> 0)]);
    const edges = bands.map(b => b - .025);   // half of what the amounts are rounded to, so that the edge of light snow does not follow the cells
    const ask = async url => { const r = await load(url); if (!r.ok) throw Error(url + " " + r.status); return r };
    const keep = (cache, most, key, make) => {
      let got = cache.get(key);
      if (got) cache.delete(key); else got = make().catch(e => { cache.delete(key); throw e });
      cache.set(key, got);
      if (cache.size > most) cache.delete(cache.keys().next().value);
      return got;
    };
    const areas = homes.map((home, n) => {
      const wholes = new Map(), squares = new Map(), single = new Map();
      let index;
      const ready = () => index ??= load(home + "index.json", { cache: "no-cache" }).then(r => { if (!r.ok) throw Error(home + " " + r.status); return r.json() })
        .then(ix => ({ ...ix, at: projector(ix), from: +new Date(ix.start), has: new Set(ix.tiles), v: "?v=" + encodeURIComponent(ix.start) })).catch(e => { index = undefined; throw e });
      return { ready,
        whole: (ix, i, model = "all") => keep(wholes, 16, model + i, async () => fill(await unpack(await (await ask(`${home}${model}-${i}.bin${ix.v}`)).arrayBuffer()), ix.wide[1])),
        model: (name, model) => keep(single, 32, model + name, () => points[n].totals(name, model)),
        square: (ix, name) => keep(squares, 48, name, async () => {   // every step of one square
          const v = await unpack(await (await ask(`${home}${name}.bin${ix.v}`)).arrayBuffer()), n = ix.tile ** 2, all = new Uint16Array(v.length + n);
          for (let i = n; i < all.length; i++) all[i] = all[i - n] + v[i - n];
          return all;
        }) };
    });
    // The steps around a moment, and how much of each
    const hourOf = (ix, time) => Math.min(Math.max((time - ix.from) / 36e5, 0), ix.hours.at(-1));
    function parts(ix, time) { return around(ix.hours, hourOf(ix, time)) }
    function around(hours, h) {
      let i = 0; while (i < hours.length - 2 && hours[i + 1] <= h) i++;
      const f = (h - hours[i]) / (hours[i + 1] - hours[i]);
      return [[i, 1 - f], [i + 1, f]].filter(p => p[1] > 1e-6);
    }
    const inches = new Map();   // the far view's numbers for the chosen times, so that its tiles share them
    // A single model's running total in the far view. Inside the first steps it grows as the best estimate does; after its last one, as much
    async function modelFar(area, ix, model, time) {
      const hours = ix.models[model], last = hours.at(-1), h = hourOf(ix, time);
      const mix = async h => {
        const [[v, w], [u, x] = [v, 0]] = await Promise.all(around(ix.hours, h).map(async ([i, w]) => [await area.whole(ix, i), w]));
        return i => v[i] * w + u[i] * x;
      };
      if (h > last) {
        const [end, now, then] = await Promise.all([area.whole(ix, hours.length - 1, model), mix(h), mix(last)]);
        return i => end[i] + now(i) - then(i);
      }
      const got = around(hours, h), sheets = await Promise.all(got.map(([i]) => area.whole(ix, i, model)));
      if (got.length < 2) return i => sheets[0][i];
      const [a, b] = got.map(([i]) => hours[i]), f = got[1][1];
      if (!ix.hours.includes(a + 1)) return i => sheets[0][i] * (1 - f) + sheets[1][i] * f;
      const [now, start, end] = await Promise.all([h, a, b].map(mix));
      return i => { const all = end(i) - start(i); return sheets[0][i] + (sheets[1][i] - sheets[0][i]) * (all > 2 ? (now(i) - start(i)) / all : f) };
    }
    function far(area, ix, [from, to, model]) {
      return keep(inches, 4, homes[areas.indexOf(area)] + from + "/" + to + model, async () => {
        if (model) {
          const [b, a] = await Promise.all([to, from].map(t => modelFar(area, ix, model, t))), out = new Float32Array(ix.wide[0] * ix.wide[1]);
          for (let i = 0; i < out.length; i++) out[i] = (b(i) - a(i)) * ix.unit;
          return { data: out, wide: ix.wide[1], high: ix.wide[0], top: 0, left: 0, step: ix.coarse };
        }
        const all = await Promise.all([...parts(ix, to), ...parts(ix, from).map(([i, w]) => [i, -w])].map(async ([i, w]) => [await area.whole(ix, i), w * ix.unit]));
        const out = new Float32Array(all[0][0].length);
        for (const [v, w] of all) for (let i = 0; i < out.length; i++) out[i] += v[i] * w;
        return { data: out, wide: ix.wide[1], high: ix.wide[0], top: 0, left: 0, step: ix.coarse };
      });
    }
    async function near(area, ix, [from, to, model], r0, r1, c0, c1) {
      const S = ix.tile, wide = c1 - c0 + 1, high = r1 - r0 + 1, data = new Float32Array(wide * high), jobs = [];
      const add = (v, use, unit, a, b) => { for (const [i, w] of use) for (let r = Math.max(r0, a * S); r <= Math.min(r1, a * S + S - 1); r++) for (let c = Math.max(c0, b * S); c <= Math.min(c1, b * S + S - 1); c++)
        data[(r - r0) * wide + c - c0] += v[(i * S + r - a * S) * S + c - b * S] * w * unit };
      const less = all => all.map(([i, w]) => [i, -w]), last = model && ix.models[model].at(-1), [h0, h1] = [from, to].map(t => hourOf(ix, t));
      let use = [...parts(ix, to), ...less(parts(ix, from))];
      if (model) {   // up to its last hour the model, after that the best estimate
        use = h1 > last ? [...parts(ix, to), ...less(around(ix.hours, Math.max(h0, last)))] : [];
        const own = [];
        if (h0 < last) for (let a = Math.floor(r0 / S); a <= Math.floor(r1 / S); a++) for (let b = Math.floor(c0 / S); b <= Math.floor(c1 / S); b++) own.push([a, b, area.model(a + "-" + b, model)]);
        for (const [a, b, job] of own) { const got = await job; if (got) add(got.data, [...around(got.hours, Math.min(h1, last)), ...less(around(got.hours, h0))], 1, a, b) }
        if (!use.length) return { data, wide, high, top: r0, left: c0, step: 1 };
      }
      for (let a = Math.floor(r0 / S); a <= Math.floor(r1 / S); a++) for (let b = Math.floor(c0 / S); b <= Math.floor(c1 / S); b++) if (ix.has.has(a + "-" + b)) jobs.push([a, b, area.square(ix, a + "-" + b)]);
      for (const [a, b, job] of jobs) add(await job, use, ix.unit, a, b);
      return { data, wide, high, top: r0, left: c0, step: 1 };
    }
    const STEP = 16, N = 256 / STEP + 1;
    async function picture({ x, y, z }, [from, to, asked]) {
      const world = 2 ** z, lon = t => t / world * 360 - 180, lat = t => Math.atan(Math.sinh(Math.PI * (1 - 2 * t / world))) * 180 / Math.PI;
      const sheets = [];
      for (const area of areas) {
        const ix = await area.ready(), model = ix.models?.[asked] && asked, span = [from, to, model], rows = new Float64Array(N * N), cols = new Float64Array(N * N), [H, W] = ix.shape;
        let r0 = Infinity, r1 = -Infinity, c0 = Infinity, c1 = -Infinity, whole = true, edge = Infinity;   // edge: how close to the sides of this grid
        for (let j = 0, k = 0; j < N; j++) for (let i = 0; i < N; i++, k++) {
          const [r, c] = ix.at(lat(y + j * STEP / 256), lon(x + i * STEP / 256));
          rows[k] = r; cols[k] = c; r0 = Math.min(r0, r); r1 = Math.max(r1, r); c0 = Math.min(c0, c); c1 = Math.max(c1, c);
          if (!(r >= 0 && c >= 0 && r <= H - 1 && c <= W - 1)) whole = false;
          edge = Math.min(edge, r, c, H - 1 - r, W - 1 - c);
        }
        if (!(r1 < 0 || c1 < 0 || r0 > H - 1 || c0 > W - 1)) {
          const cut = (v, n) => Math.min(Math.max(Math.floor(v), 0), n - 1);
          sheets.push({ rows, cols, H, W, from: z < (model ? MODEL_DETAIL : DETAIL) ? await far(area, ix, span) : await near(area, ix, span, cut(r0, H), cut(r1 + 1, H), cut(c0, W), cut(c1 + 1, W)) });
        }
        if (whole && edge >= FADE) break;
      }
      const out = new Uint32Array(65536);
      for (let j = 0; j < 256; j++) for (let i = 0; i < 256; i++) {
        const a = j / STEP | 0, b = i / STEP | 0, k = a * N + b, g = (j + .5) / STEP - a, f = (i + .5) / STEP - b;
        const mesh = m => (m[k] * (1 - f) + m[k + 1] * f) * (1 - g) + (m[k + N] * (1 - f) + m[k + N + 1] * f) * g;
        let v = NaN, main = 0;   // main: how much the first grid counts; it gives way to the next one at its edge, as fade() in tiles.py
        for (const s of sheets) {
          let r = mesh(s.rows), c = mesh(s.cols);
          if (!(r >= 0 && c >= 0 && r <= s.H - 1 && c <= s.W - 1)) continue;
          const r0 = r, c0 = c, { data, wide, high, top, left, step } = s.from, deep = Math.min(Math.min(r, c, s.H - 1 - r, s.W - 1 - c) / FADE, 1);
          r = Math.min(Math.max((r + .5) / step - .5 - top, 0), high - 1); c = Math.min(Math.max((c + .5) / step - .5 - left, 0), wide - 1);
          const p = Math.min(r | 0, Math.max(high - 2, 0)), q = Math.min(c | 0, Math.max(wide - 2, 0)), u = r - p, t = c - q, o = p * wide + q, down = high > 1 ? wide : 0, right = wide > 1 ? 1 : 0;
          const own = (data[o] * (1 - t) + data[o + right] * t) * (1 - u) + (data[o + down] * (1 - t) + data[o + down + right] * t) * u;
          if (v === v) { const share = (1 - main) * Math.min(Math.min(r0, c0, s.H - 1 - r0, s.W - 1 - c0) * 4 / FADE, 1); v += (own - v) * share / Math.max(share + main, 1e-9); break }
          v = own; main = deep;
          if (main === 1) break;
        }
        if (v === v) { let n = 0; while (n < bands.length && v >= edges[n]) n++; out[j * 256 + i] = rgba[n] }
      }
      return out;
    }
    const Layer = L.GridLayer.extend({
      span: [0, 0],
      createTile(at, done) {
        const canvas = Object.assign(document.createElement("canvas"), { width: 256, height: 256 });
        this._paint(canvas, at).then(() => done(null, canvas), e => done(e, canvas));
        return canvas;
      },
      async _paint(canvas, at) {   // the last call for a canvas wins
        const span = canvas.span = this.span, got = await picture(at, span);
        if (canvas.span === span) canvas.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(got.buffer), 256, 256), 0, 0);
      },
      // New times, painted over the tiles that are there, so the map does not blink
      setSpan(from, to, model) {
        this.span = [from, to, model];
        return Promise.all(Object.values(this._tiles ?? {}).map(t => this._paint(t.el, t.coords).catch(() => this.fire("tileerror"))));
      }
    });
    return new Layer(options);
  }
  return { load, layer, range, paint, unpack, fill, grid };
})();

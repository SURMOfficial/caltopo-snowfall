// Forecast for any point, from the files spots.py makes. Same sums as resorts.py, which also explains them.
// Works in the page and in Node: createPoint(url => Promise<ArrayBuffer>) with urls relative to the data folder.
globalThis.createPoint = load => {
  const TYPES = { uint8: Uint8Array, uint16: Uint16Array, int16: Int16Array };
  const cache = new Map(), clip = (v, a, b) => Math.min(Math.max(v, a), b);
  let index;
  const ready = () => index ??= load("index.json").then(b => JSON.parse(new TextDecoder().decode(b)));
  ready.reset = () => { index = undefined };

  function file(name, start) {
    const key = name + start;
    if (!cache.has(key)) cache.set(key, (async () => {
      const zipped = await load(`${name}.bin?v=${encodeURIComponent(start)}`);
      const raw = await new Response(new Blob([zipped]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
      const size = new DataView(raw).getUint32(0, true), head = JSON.parse(new TextDecoder().decode(new Uint8Array(raw, 4, size))), out = { grids: head.grids };
      for (const [k, a] of Object.entries(head.arrays))
        out[k] = { ...a, data: new TYPES[a.type](raw, 4 + size + a.at, a.shape.reduce((x, y) => x * y, 1)) };
      return out;
    })().catch(e => { cache.delete(key); throw e }));
    return cache.get(key);
  }

  function cell(ix, lat, lon) {   // row and column on the NBM's Lambert conformal map
    const P = ix.projection, rad = Math.PI / 180, n = Math.sin(P.lat * rad), t = a => Math.tan(Math.PI / 4 + a * rad / 2) ** n;
    const F = P.r * Math.cos(P.lat * rad) * t(P.lat) / n, rho = F / t(lat), rho0 = F / t(P.lat0);
    const turn = n * (((lon - P.lon0 + 540) % 360) - 180) * rad, [a, , c, , e, f] = ix.transform;
    return [Math.floor((P.y0 + rho0 - rho * Math.cos(turn) - f) / e), Math.floor((P.x0 + rho * Math.sin(turn) - c) / a)];
  }
  const tileOf = (ix, r, c) => r < 0 || c < 0 || r >= ix.shape[0] || c >= ix.shape[1] ? null : `${Math.floor(r / ix.tile)}-${Math.floor(c / ix.tile)}`;

  // value(i...) of the last two axes interpolated at lat, lon; `lead` is the offset of the leading axes
  function bilinear(a, x, y) {
    const [h, w] = a.shape.slice(-2), i = Math.floor(x), j = Math.floor(y), f = x - i, g = y - j, d = a.data;
    if (i < 0 || j < 0 || i + 1 >= w || j + 1 >= h) throw new Error("point outside its data");
    return lead => { const o = lead * h * w + j * w + i; return ((d[o] * (1 - f) + d[o + 1] * f) * (1 - g) + (d[o + w] * (1 - f) + d[o + w + 1] * f) * g) * a.scale };
  }
  const share = k => 1 / (1 + Math.exp((k - 274.15) / .8));
  const water = (snow, rain, temp, wetter, higher) =>   // inches falling as snow
    rain * wetter * clip((rain > .0025 ? clip(snow / rain, 0, 1) : 0) + share(temp - .0065 * higher) - share(temp), 0, 1) / 25.4;
  const running = a => { let t = 0; return [0, ...a.map(v => t += v)] };

  // When the snow falls inside each 6-hour step, as in timing.py: percents fallen by each hour, then by the halfway point; 0 is even. Null inside: not known
  const EARLY = 8, even = n => [...Array(n - 1).keys()].map(i => 2 * Math.round(50 * (i + 1) / n));
  function clock(T, steps, out, here, lat, lon) {
    const names = Object.keys(T.grids), all = {};
    const known = c => c[0] > 100 ? null : c, early = s => known(even(6).map((_, i) => here("early", s * 5 + i)));
    all.nbm = steps.map(s => s < EARLY ? early(s) : null);
    for (const m of names) {
      const g = T.grids[m], own = bilinear(T[`${m}-half`], (lon - g[0]) / g[2] - .5, (lat - g[1]) / g[3] - .5);
      all[m] = steps.map(s => s < EARLY ? all.nbm[s] : known([own(s - EARLY)]));
    }
    const keys = Object.keys(all), amount = (k, s) => (k === "nbm" ? 1 : 1 / names.length) * (out[k][s + 1] - out[k][s]);
    all.best = steps.map(s => {
      const with_ = keys.filter(k => all[k][s]), total = with_.reduce((t, k) => t + amount(k, s), 0);
      return with_.length ? all[with_[0]][s].map((_, i) => total >= .005 ? with_.reduce((t, k) => t + amount(k, s) * all[k][s][i], 0) / total
        : with_.reduce((t, k) => t + all[k][s][i], 0) / with_.length) : null;
    });
    const short = c => { if (!c) return 0; const p = c.map(Math.round), flat = even(p.length + 1); return p.every((v, i) => Math.abs(v - flat[i]) <= 2) ? 0 : p };
    return Object.fromEntries(Object.entries(all).map(([k, v]) => [k, v.map(short)]));
  }

  async function covered(lat, lon) { const ix = await ready(), t = tileOf(ix, ...cell(ix, lat, lon)); return !!t && ix.tiles.includes(t) }

  async function forecast(lat, lon, metres) {   // {m, best, low, high, nbm, ...} running totals every 6 hours
    const ix = await ready(), [r, c] = cell(ix, lat, lon), name = tileOf(ix, r, c);
    if (!name || !ix.tiles.includes(name)) throw new RangeError("outside the forecast area");
    const jobs = [file(name, ix.start)];
    let gx, gy;
    if (ix.gefs) { const g = ix.gefs.grid; gx = (lon - g[0]) / g[2] - .5; gy = (lat - g[1]) / g[3] - .5;
      jobs.push(file(`gefs-${Math.floor(gy / ix.block)}-${Math.floor(gx / ix.block)}`, ix.start)) }
    const [T, G] = await Promise.all(jobs), S = ix.tile, o = (r % S) * S + c % S;
    const here = (k, step = 0) => T[k].data[step * S * S + o] * T[k].scale;
    const rise = metres - here("height"), wet = clip(Math.exp(here("growth") * rise), .5, 2);
    const ratio = s => here("ratio", ix.hours.indexOf(Math.min(6 * s, ix.hours.at(-1))));
    const steps = [...Array(ix.week).keys()], at = {}, there = {};
    for (const m of ix.models) {
      const g = T.grids[m], x = (lon - g[0]) / g[2] - .5, y = (lat - g[1]) / g[3] - .5;
      const [snow, rain, temp] = ["snow", "precip", "temp"].map(f => bilinear(T[`${m}-${f}`], x, y)), w = here(`${m}-wetter`), h = here(`${m}-higher`);
      at[m] = steps.map(s => water(snow(s), rain(s), temp(s), w, h));
      there[m] = steps.map(s => water(snow(s), rain(s), temp(s), w * wet, h + rise));
    }
    const mean = (w, s) => ix.models.reduce((t, m) => t + w[m][s], 0) / ix.models.length;
    const sources = { nbm: steps.map(s => here("nbm", s) * (ix.models.length ? clip((mean(there, s) + .005) / (mean(at, s) + .005), .25, 4) : 1)) };
    for (const m of ix.models) sources[m] = steps.map(s => there[m][s] * ratio(s + 1));
    const out = {};
    for (const k in sources) out[k] = running(sources[k]);
    const best = running(steps.map(s => ix.models.length ? (sources.nbm[s] + mean(there, s) * ratio(s + 1)) / 2 : sources.nbm[s]));
    const all = Object.values(out), low = best.map((v, i) => Math.min(v, ...all.map(a => a[i]))), high = best.map((v, i) => Math.max(v, ...all.map(a => a[i])));
    if (G) {
      const x = gx - Math.floor(gx / ix.block) * ix.block, y = gy - Math.floor(gy / ix.block) * ix.block, n = G.snow.shape[1];
      const snow = bilinear(G.snow, x, y), rain = bilinear(G.precip, x, y), temp = bilinear(G.temp, x, y);
      const w = here("gefs-wetter") * wet, h = here("gefs-higher") + rise;
      const runs = [...Array(n).keys()].map(i => [...Array(ix.gefs.steps).keys()].map(s => water(snow(s * n + i), rain(s * n + i), temp(s), w, h) * ratio(s + 1)));
      out.gefs = running([...Array(ix.gefs.steps).keys()].map(s => runs.reduce((t, a) => t + a[s], 0) / n));
      const W = ix.week, b = best[W], down = b - low[W], up = high[W] - b, sums = runs.map(() => 0);
      for (let s = W; s < ix.gefs.steps; s++) {
        runs.forEach((a, i) => sums[i] += a[s]);
        const order = [...sums].sort((p, q) => p - q), avg = sums.reduce((p, q) => p + q) / n, q = f => { const k = f * (n - 1), i = Math.floor(k + 1e-9); return order[i] + ((order[i + 1] ?? order[i]) - order[i]) * Math.max(k - i, 0) };
        best.push(b + avg); low.push(Math.max(b + avg - Math.hypot(down, Math.max(avg - q(.1), 0)), 0)); high.push(b + avg + Math.hypot(up, Math.max(q(.9) - avg, 0)));
      }
    }
    for (let i = 1; i < best.length; i++) { low[i] = Math.max(low[i], low[i - 1]); high[i] = Math.max(high[i], high[i - 1]) }
    const timing = T.early && clock(T, steps, out, here, lat, lon);
    return { ...(timing && { timing }), m: Math.round(metres), best, low: low.map((v, i) => Math.min(v, best[i])), high, ...out };
  }
  return { ready, covered, forecast };
};

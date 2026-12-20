// Forecast for any point, from the files spots.py makes. Same sums as resorts.py, which also explains them.
// Works in the page and in Node: createPoint(url => Promise<ArrayBuffer>) with urls relative to the data folder.
globalThis.createPoint = load => {
  const TYPES = { uint8: Uint8Array, uint16: Uint16Array, int16: Int16Array, int8: Int8Array };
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

  function cell(ix, lat, lon) {   // row and column on the NBM's map: Lambert conformal, except in Alaska
    if (ix.projection.polar) {   // Alaska: polar stereographic
      const P = ix.projection, rad = Math.PI / 180, rho = P.r * (1 + Math.sin(P.polar * rad)) * Math.tan(Math.PI / 4 - lat * rad / 2);
      const turn = (lon - P.lon0) * rad, [a, , c, , e, f] = ix.transform;
      return [Math.floor((P.y0 - rho * Math.cos(turn) - f) / e), Math.floor((P.x0 + rho * Math.sin(turn) - c) / a)];
    }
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
  // Whether 6 hours bring real rain, as in terrain.py: at least 0.02 inches, and a fifth of all the water
  const rainy = (snow, rain, wetter) => { const all = rain * wetter, wet = all - snow * 25.4; return wet >= .5 && wet >= .2 * all };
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
      const known_ = keys.filter(k => all[k][s]), share = known_.map(k => amount(k, s) + .005), total = share.reduce((a, b) => a + b, 0);
      return known_.length ? all[known_[0]][s].map((_, i) => known_.reduce((t, k, n) => t + share[n] * all[k][s][i], 0) / total) : null;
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
    const steps = [...Array(ix.week).keys()], at = {}, there = {}, wetAt = {};
    for (const m of ix.models) {
      const g = T.grids[m], x = (lon - g[0]) / g[2] - .5, y = (lat - g[1]) / g[3] - .5;
      const [snow, rain, temp] = ["snow", "precip", "temp"].map(f => bilinear(T[`${m}-${f}`], x, y)), w = here(`${m}-wetter`), h = here(`${m}-higher`);
      at[m] = steps.map(s => water(snow(s), rain(s), temp(s), w, h));
      there[m] = steps.map(s => water(snow(s), rain(s), temp(s), w * wet, h + rise));
      wetAt[m] = steps.map(s => rainy(there[m][s], rain(s), w * wet));
    }
    const mean = (w, s) => ix.models.reduce((t, m) => t + w[m][s], 0) / ix.models.length;
    const chance = steps.map(s => ix.models.length ? Math.round(100 * ix.models.filter(m => wetAt[m][s]).length / ix.models.length) : null);   // percent of the models with rain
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
      for (let s = ix.week; s < ix.gefs.steps; s++) chance.push(Math.round(100 * [...Array(n).keys()].filter(i => rainy(water(snow(s * n + i), rain(s * n + i), temp(s), w, h), rain(s * n + i), w)).length / n));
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
    return { ...(timing && { timing }), ...((ix.models.length || G) && { rain: chance }), m: Math.round(metres), best, low: low.map((v, i) => Math.min(v, best[i])), high, ...out };
  }
  // Temperature (C), wind and gusts (m/s) at heights above one point, and cloud cover (%), from the files of air.py.
  // {start, hours, sky, levels: {name: {temp, wind, gust, from}}}: one value for each of the hours, sky only for the first of them.
  // "from" is where the wind comes from, in degrees clockwise from north
  let airIndex;
  async function air(lat, lon, heights) {
    const ix = await (airIndex ??= load("air/index.json").then(b => JSON.parse(new TextDecoder().decode(b))).catch(e => { airIndex = undefined; throw e }));
    const [r, c] = cell(ix, lat, lon), name = tileOf(ix, r, c);
    if (!name || !ix.tiles.includes(name)) throw new RangeError("outside the forecast area");
    const T = await file(`air/${name}`, ix.start + "-2")   /* 2: files with wind direction, not ones a browser kept from before */, S = ix.tile / ix.coarse, o = Math.floor(r % ix.tile / ix.coarse) * S + Math.floor(c % ix.tile / ix.coarse);
    const here = (k, i = 0) => T[k].data[i * S * S + o] * T[k].scale, ground = here("height"), g = T.grids.free;
    const x = (lon - g[0]) / g[2] - .5, y = (lat - g[1]) / g[3] - .5, n = ix.heights.length, open = { warm: bilinear(T.warm, x, y), blow: bilinear(T.blow, x, y), east: bilinear(T["to-east"], x, y), north: bilinear(T["to-north"], x, y) };
    // The open air at a height and hour, from its values at a few heights every 6 hours
    const free = (k, m, h) => {
      const i = clip((m - ix.heights[0]) / (ix.heights[1] - ix.heights[0]), 0, n - 1), lo = Math.min(Math.floor(i), n - 2);
      const at = s => open[k](s * n + lo) * (1 - i + lo) + open[k](s * n + lo + 1) * (i - lo);
      const s = Math.max(ix.free.findLastIndex(v => v <= h), 0), e = Math.min(s + 1, ix.free.length - 1), f = e > s ? clip((h - ix.free[s]) / (ix.free[e] - ix.free[s]), 0, 1) : 0;
      return at(s) * (1 - f) + at(e) * f;
    };
    // The wind near the ground, turned as much as the open air turns between there and the height; less when that is nearly calm
    const from = (e, n) => Math.atan2(-e, -n) * 180 / Math.PI, aloft = (m, h) => from(free("east", m, h), free("north", m, h)), round = a => (a % 360 + 360) % 360;
    const turn = (m, h) => (round(aloft(m, h) - aloft(ground, h) + 180) - 180) * clip(Math.min(...[m, ground].map(z => Math.hypot(free("east", z, h), free("north", z, h)))) / 3, 0, 1);
    // After the NWS blend ends: the 31-run average temperature, or else the GFS
    let average;
    try { const main = await ready(), G = main.gefs, grid = G.grid, gx = (lon - grid[0]) / grid[2] - .5, gy = (lat - grid[1]) / grid[3] - .5, i = Math.floor(gx / main.block), j = Math.floor(gy / main.block);
      if (main.start === ix.start) { const t = bilinear((await file(`gefs-${j}-${i}`, main.start)).temp, gx - i * main.block, gy - j * main.block);
        average = h => { const s = clip(Math.round(h / 6), 1, G.steps - 1); return (t(s - 1) + t(s)) / 2 - 273.15 } } } catch {}
    const near = ix.hours, last = near.at(-1), later = ix.free.filter(h => h > last), hours = [...near, ...later], recent = near.filter(h => h > last - 48 && h % 6 === 0);
    const mean = a => a.reduce((p, q) => p + q, 0) / a.length;
    const levels = Object.fromEntries(Object.entries(heights).map(([level, m]) => {
      const temp = near.map((h, i) => here("temp", i) + free("warm", m, h) - free("warm", ground, h)), blow = near.map(h => clip(free("blow", m, h) / Math.max(free("blow", ground, h), 1), .5, 2.5));
      const wind = near.map((h, i) => here("wind", i) * blow[i]), gust = near.map((h, i) => Math.max(here("gust", i) * blow[i], wind[i]));
      // Later days keep the usual difference between this place and the bigger model: by time of day for temperature
      const model = h => average ? average(h) : free("warm", m, h), of = (a, hs) => hs.map(h => a[near.indexOf(h)]);
      const offset = later.map(h => { const same = recent.filter(v => (h - v) % 24 === 0), hs = same.length ? same : recent; return mean(of(temp, hs)) - mean(hs.map(model)) });
      const calm = clip(mean(of(wind, recent)) / Math.max(mean(recent.map(h => free("blow", m, h))), 1), .2, 1.5), gusty = clip(mean(of(gust, recent)) / Math.max(mean(of(wind, recent)), .5), 1, 3);
      const after = later.map(h => free("blow", m, h) * calm);
      return [level, { temp: [...temp, ...later.map((h, i) => model(h) + offset[i])], wind: [...wind, ...after], gust: [...gust, ...after.map(v => v * gusty)],
        from: [...near.map((h, i) => round(from(here("east", i), here("north", i)) + turn(m, h))), ...later.map(h => round(aloft(m, h)))] }];
    }));
    return { start: ix.start, hours, levels, sky: near.slice(0, T.sky.shape[0]).map((_, i) => here("sky", i)) };
  }
  // How much more it snows or rains at a height than at the height of the map's cell there
  async function lift(lat, lon, metres) {
    const ix = await ready(), [r, c] = cell(ix, lat, lon), T = await file(tileOf(ix, r, c), ix.start), o = (r % ix.tile) * ix.tile + c % ix.tile, here = k => T[k].data[o] * T[k].scale;
    return clip(Math.exp(here("growth") * (metres - here("height"))), .5, 2);
  }
  // Running totals of one model for a whole map square, for the close view of the map: {hours, data: hours x cells}; null outside.
  // What forecast() gives at each cell's own height, with the hours inside the steps of clock(). The middle of a cell comes from the projection, backwards
  async function totals(name, model) {
    const ix = await ready();
    if (!ix.tiles.includes(name)) return null;
    const had = cache.has(name + ix.start), T = await file(name, ix.start), S = ix.tile, n = S * S, W = ix.week, G = model === "gefs", blocks = new Map();
    if (!had) cache.delete(name + ix.start);   // large; panning around would pile them up
    if (G ? !ix.gefs : model !== "nbm" && !ix.models.includes(model)) return null;
    const grid = G ? ix.gefs.grid : T.grids[model], [row, col] = name.split("-").map(v => v * S), P = ix.projection, rad = Math.PI / 180, [a, , c0, , e, f0] = ix.transform;
    const k = P.polar ? P.r * (1 + Math.sin(P.polar * rad)) : Math.sin(P.lat * rad), t = v => Math.tan(Math.PI / 4 + v * rad / 2) ** k;
    const F = P.polar ? 0 : P.r * Math.cos(P.lat * rad) * t(P.lat) / k, rho0 = P.polar ? 0 : F / t(P.lat0);
    const hours = [...Array(6 * EARLY + 1).keys()];
    for (let h = 6 * EARLY + 3; h <= 6 * W; h += 3) hours.push(h);
    const data = new Float32Array(hours.length * n), ratios = Array.from({ length: W }, (_, s) => ix.hours.indexOf(Math.min(6 * s + 6, ix.hours.at(-1))) * n);
    const spot = o => {   // column and row on the model's grid
      const x = c0 + (col + o % S + .5) * a - P.x0, y = f0 + (row + Math.floor(o / S) + .5) * e - P.y0;
      let lat, lon;
      if (P.polar) { lon = P.lon0 + Math.atan2(x, -y) / rad; lat = 90 - 2 * Math.atan(Math.hypot(x, y) / k) / rad }
      else { lon = P.lon0 + Math.atan2(x, rho0 - y) / rad / k; lat = 2 * Math.atan((F / Math.hypot(x, rho0 - y)) ** (1 / k)) / rad - 90 }
      if (lon > 0) lon -= 360;
      return [(lon - grid[0]) / grid[2] - .5, (lat - grid[1]) / grid[3] - .5];
    };
    const early = T.early, half = T[`${model}-half`], wetter = T[`${model}-wetter`], higher = T[`${model}-higher`];
    for (let o = 0; o < n; o++) {
      let from = T, x, y, snow, rain, temp, knows;
      if (model !== "nbm") {
        [x, y] = spot(o);
        if (G) {
          const i = Math.floor(x / ix.block), j = Math.floor(y / ix.block), key = `gefs-${j}-${i}`;
          if (!blocks.has(key)) blocks.set(key, await file(key, ix.start));
          from = blocks.get(key); x -= i * ix.block; y -= j * ix.block;
          [snow, rain, temp] = ["snow", "precip", "temp"].map(v => bilinear(from[v], x, y));
        } else { [snow, rain, temp] = ["snow", "precip", "temp"].map(v => bilinear(T[`${model}-${v}`], x, y)); knows = half && bilinear(half, x, y) }
      }
      const w = wetter && wetter.data[o] * wetter.scale, up = higher && higher.data[o] * higher.scale, runs = G ? from.snow.shape[1] : 1;
      let sum = 0, at = 1;
      for (let s = 0; s < W; s++) {
        let more = 0;
        if (model === "nbm") more = T.nbm.data[s * n + o] * T.nbm.scale;
        else {
          const warm = temp(s), extra = share(warm - .0065 * up) - share(warm);   // water(), with what the runs share worked out once
          for (let i = s * runs; i < (s + 1) * runs; i++) { const r = rain(i); if (r > 0) more += r * clip((r > .0025 ? clip(snow(i) / r, 0, 1) : 0) + extra, 0, 1) }
          more *= w / 25.4 / runs * T.ratio.data[ratios[s] + o] * T.ratio.scale;
        }
        if (s < EARLY) for (let i = 0; i < 5; i++) { const v = early ? early.data[(s * 5 + i) * n + o] * early.scale : 101; data[at++ * n + o] = sum + more * (v > 100 ? (i + 1) / 6 : v / 100) }
        else { const v = knows ? knows(s - EARLY) : 101; data[at++ * n + o] = sum + more * (v > 100 ? .5 : v / 100) }
        data[at++ * n + o] = sum += more;
      }
    }
    return { hours, data };
  }
  const square = async (lat, lon) => cell(await ready(), lat, lon).join();   // for the tests
  return { ready, covered, forecast, totals, air, lift, square };
};

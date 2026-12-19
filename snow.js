// The snowfall colors on the ski page's map, from the files of tiles.py: ready-made pictures to zoom 9, and closer in
// drawn here from the number grids, just as worker/worker.js does for CalTopo. So the page needs no requests to that Worker.
globalThis.snowMap = (() => {
  const STORED_TO = 9, BASE = 7, SIDE = 258;   // as in worker/worker.js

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
      const r = await fetch(home + path);
      if (r.ok) return r;
      if (r.status !== 404) throw Error(path + " " + r.status);
      const ok = await (exists ??= fetch(`${home}values/${name}/ok`).then(v => v.ok).catch(() => false));
      if (!ok) { exists = undefined; throw Error(name + " is missing") }
      return null;
    }
    function grid(x, y) {
      const key = x + "/" + y;
      if (!grids.has(key)) {
        if (grids.size > 40) grids.delete(grids.keys().next().value);
        grids.set(key, get(`values/${name}/${key}.bin`).then(async r => {
          if (!r) return null;
          const raw = await r.arrayBuffer();
          if (raw.byteLength !== SIDE * SIDE * 2) throw Error("unreadable");
          return new Uint16Array(raw);
        }).catch(e => { grids.delete(key); throw e }));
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
      const shift = 2 ** (z - BASE), values = await grid(Math.floor(x / shift), Math.floor(y / shift)), got = values ? paint(values, z, x, y, edges) : 0;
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
  return { layer, paint };
})();

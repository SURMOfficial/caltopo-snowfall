// Roads, trails, lifts, borders and names to lay over satellite pictures. Drawn by MapLibre from OpenFreeMap's
// OpenStreetMap data: light lines with a dark edge and white lettering, so they show on forest, snow and forecast colors.
globalThis.featureLayer = (() => {
  const CDN = "https://cdn.jsdelivr.net/npm/";
  const FILES = [["maplibre-gl@5.24.2/dist/maplibre-gl.js", "sha384-X6kbdejl82fAIaiA17OIV7LfhWyT6rQvwuUjE6h1+vcrMM+DMjVkzy6lgHDrNksF"], ["@maplibre/maplibre-gl-leaflet@0.1.4/leaflet-maplibre-gl.js", "sha384-tXYNKOHx4T02jMP7YYCtBxPIv1B5gaA5mcVPBzqMp6d7VzWzxJgI2aWF/nJLrQdS"]];
  const CSS = ["maplibre-gl@5.24.2/dist/maplibre-gl.css", "sha384-uTttxo/aOKbdE5RlD/SPzSDoDmNvGlUYPjONi2MN/b7c9HPSvW07OIuyP7uL6jxK"];
  const EDGE = "rgba(12,16,24,.75)", WHITE = "#fff";

  const is = (...classes) => ["in", ["get", "class"], ["literal", classes]];
  const size = (...stops) => ["interpolate", ["linear"], ["zoom"], ...stops];
  const name = ["coalesce", ["get", "name:en"], ["get", "name"]];
  const ROADS = [   // id, filter, first zoom, color, widths by zoom, dashes
    ["track", is("track"), 12, "#e6dfd0", [12, .6, 15, 1.6, 18, 3], [4, 2]],
    ["service", is("service"), 14, WHITE, [14, .6, 18, 4]],
    ["minor", is("minor", "unclassified", "residential"), 12, WHITE, [12, .6, 15, 2, 18, 7]],
    ["path", is("path"), 12, "#c9ff9e", [12, .9, 15, 1.8, 18, 3], [2, 1.5]],
    ["rail", is("rail"), 10, "#c9ced6", [10, .7, 15, 1.8, 18, 3], [6, 2]],
    ["tertiary", is("tertiary"), 10, WHITE, [10, .6, 14, 2, 18, 9]],
    ["secondary", is("secondary"), 9, "#fffbf0", [9, .7, 14, 2.6, 18, 11]],
    ["main", is("primary", "trunk"), 7, "#fff4d6", [7, .5, 11, 1.8, 14, 3.4, 18, 14]],
    ["motorway", is("motorway"), 5, "#ffefc2", [5, .6, 10, 2.2, 14, 4.2, 18, 18]],
    ["lift", is("aerialway"), 11, "#ff8f8f", [11, 1, 15, 2.2, 18, 3.5]]];
  const wider = (w, by) => w.map((v, i) => i % 2 ? v + by : v);
  const line = (id, layer, filter, minzoom, color, width, dash) => ({ id, type: "line", source: "osm", "source-layer": layer, minzoom, filter,
    layout: { "line-join": "round", "line-cap": dash ? "butt" : "round" }, paint: { "line-color": color, "line-width": size(...width), ...(dash && { "line-dasharray": dash }) } });
  const label = (id, layer, minzoom, text, sizes, { filter, layout, font = "Regular", color = WHITE } = {}) => ({ id, type: "symbol", source: "osm", "source-layer": layer, minzoom, ...(filter && { filter }),
    layout: { "text-field": text, "text-font": [`Noto Sans ${font}`], "text-size": size(...sizes), "text-max-width": 8, ...layout },
    paint: { "text-color": color, "text-halo-color": "rgba(10,14,22,.85)", "text-halo-width": 1.3, "text-halo-blur": .6 } });
  const dot = { "text-anchor": "top", "text-offset": [0, .15] };
  const along = { "symbol-placement": "line", "symbol-spacing": 350 };
  const height = ["case", ["has", "ele_ft"], ["concat", "\n", ["to-string", ["get", "ele_ft"]], " ft"], ""];
  const style = { version: 8, glyphs: "https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf",
    sources: { osm: { type: "vector", url: "https://tiles.openfreemap.org/planet" } },
    layers: [
      line("state", "boundary", ["all", ["==", ["get", "admin_level"], 4], ["!=", ["get", "maritime"], 1]], 3, "rgba(255,255,255,.75)", [3, .6, 10, 1.6], [4, 2]),
      line("country", "boundary", ["all", ["==", ["get", "admin_level"], 2], ["!=", ["get", "maritime"], 1]], 2, WHITE, [3, 1, 10, 2.4]),
      ...ROADS.map(([id, filter, from, , width]) => line(id + "-edge", "transportation", filter, from, EDGE, wider(width, 1.4))),
      ...ROADS.map(([id, filter, from, color, width, dash]) => line(id, "transportation", filter, from, color, width, dash)),
      label("water", "water_name", 8, name, [8, 11, 14, 14], { filter: ["==", ["geometry-type"], "Point"], font: "Italic", color: "#bfe4ff" }),
      label("stream", "waterway", 13, name, [13, 10.5, 16, 13], { layout: along, font: "Italic", color: "#bfe4ff" }),
      label("trail-name", "transportation_name", 13, name, [13, 10.5, 17, 13], { filter: is("path", "track"), layout: along, color: "#dcffc0" }),
      label("lift-name", "transportation_name", 13, name, [13, 10.5, 17, 13], { filter: is("aerialway"), layout: along, color: "#ffc2c2" }),
      label("street-name", "transportation_name", 13, name, [13, 10.5, 17, 14], { filter: ["!", is("path", "track", "aerialway", "motorway", "trunk", "primary")], layout: along }),
      label("route", "transportation_name", 8, ["get", "ref"], [8, 10, 14, 12.5], { filter: ["all", is("motorway", "trunk", "primary", "secondary"), ["has", "ref"]], layout: { ...along, "text-rotation-alignment": "viewport" }, font: "Bold", color: "#fff4d6" }),
      label("poi", "poi", 14, name, [14, 10.5, 17, 12.5], { filter: ["all", ["has", "name"], is("campsite", "lodging", "hospital", "fuel", "parking", "information", "railway", "shelter", "alpine_hut", "ranger_station", "ferry_terminal")], layout: { ...dot, "symbol-sort-key": ["get", "rank"] }, color: "#e7ebf1" }),
      label("park", "park", 9, name, [9, 10.5, 13, 13], { filter: ["==", ["geometry-type"], "Point"], font: "Italic", color: "#cfeec0" }),
      label("airport", "aerodrome_label", 10, name, [10, 10.5, 14, 13], { color: "#e7ebf1" }),
      label("peak", "mountain_peak", 11, ["concat", "▲ ", name, height], [11, 11.5, 15, 14], { filter: ["has", "name"], font: "Bold", layout: { "text-padding": ["interpolate", ["linear"], ["zoom"], 11, 26, 14, 6], "text-line-height": 1.15, "symbol-sort-key": ["get", "rank"] } }),
      label("village", "place", 10, name, [10, 11, 15, 16], { filter: is("village", "hamlet", "suburb", "neighbourhood") }),
      label("town", "place", 7, name, [7, 11, 14, 19], { filter: is("town"), font: "Bold" }),
      label("city", "place", 4, name, [4, 11, 12, 22], { filter: is("city"), layout: { "symbol-sort-key": ["get", "rank"] }, font: "Bold" }),
      label("region", "place", 4, name, [4, 11, 7, 16], { filter: is("state", "province"), layout: { "text-transform": "uppercase", "text-letter-spacing": .12 }, color: "rgba(255,255,255,.85)" })] };

  let files;
  const load = () => files ??= (async () => {
    const add = (tag, [path, integrity], more) => new Promise((done, fail) => document.head.append(Object.assign(document.createElement(tag), { crossOrigin: "anonymous", integrity, onload: done, onerror: () => fail(Error(path)), ...more(CDN + path) })));
    await Promise.all([add("link", CSS, href => ({ rel: "stylesheet", href })), (async () => { for (const f of FILES) await add("script", f, src => ({ src })) })()]);
  })().catch(e => { files = null; throw e });

  // A Leaflet layer, once the drawing library has loaded. `pane` is the map pane it is drawn in
  return async pane => { await load(); return L.maplibreGL({ style, pane, interactive: false, attributionControl: false }) };
})();

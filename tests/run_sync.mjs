// Two or more pretend devices against the real Worker code and a real SQLite database. Throws on the first failure.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { DatabaseSync } from "node:sqlite";
(0, eval)(await readFile("sync.js", "utf8"));
const worker = (await import("data:text/javascript," + encodeURIComponent(await readFile("worker/sync.js", "utf8")))).default;
const sql = new DatabaseSync(":memory:");
const DB = { prepare: text => { const s = sql.prepare(text); let a = []; return { bind(...v) { a = v; return this }, async first() { return s.get(...a) ?? null }, async run() { return { meta: { changes: Number(s.run(...a).changes) } } } } } };
let down = false;
const raw = (method, id, body) => worker.fetch(new Request("http://w/", { method, headers: { "X-List": id }, body }), { DB });
function device(list) {
  const m = new Map(), d = { list, seen: [], storage: { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: k => m.delete(k) } };
  d.sync = createSync({ url: "http://w/", storage: d.storage, read: () => d.list, apply: l => d.list = l, report: s => d.seen.push(s),
    send: async (u, o) => { if (down) throw new TypeError("offline"); return worker.fetch(new Request(u, { ...o, cache: undefined }), { DB }) } });
  return d;
}
assert.equal((await raw("GET", "a".repeat(64))).status, 404);   // the first request ever makes the table
const a = device(["x", "y"]), b = device([]), c = device(["mine"]);
await a.sync.create();
const code = a.sync.code();
assert.match(code, /^([0-9A-Z]{5}-){5}[0-9A-Z]$/);
assert.equal(await b.sync.join(code.toLowerCase().replaceAll("-", " ")), true);
assert.deepEqual(b.list, ["x", "y"]);
await c.sync.join(code); assert.deepEqual(c.list, ["mine", "x", "y"]);
await a.sync.sync(); assert.deepEqual(a.list, ["mine", "x", "y"]);
// changes on two devices at once: an addition, a removal, and one made while the other was saving
a.list = ["new", ...a.list]; b.list = ["y"]; await Promise.all([a.sync.sync(), b.sync.sync()]);
for (const d of [a, b, c, a]) await d.sync.sync();
for (const d of [a, b, c]) assert.deepEqual([...d.list].sort(), ["mine", "new", "y"]);
// offline changes are kept and sent later
down = true; a.list = a.list.filter(x => x !== "y"); await a.sync.sync(); assert.equal(a.seen.at(-1), "failed"); down = false;
await b.sync.sync(); await a.sync.sync(); await b.sync.sync(); assert.deepEqual([...b.list].sort(), ["mine", "new"]);
// a device that lost its list but kept the code and the base gets the list back, and removes nothing
a.list = null; await a.sync.sync(); await b.sync.sync();
for (const d of [a, b]) assert.deepEqual([...d.list].sort(), ["mine", "new"]);
// new devices with nothing saved, an empty list, or the same code again remove nothing either
for (const d of [device(null), device([]), b]) { await d.sync.join(code); await d.sync.sync(); await a.sync.sync(); for (const e of [d, a]) assert.deepEqual([...e.list].sort(), ["mine", "new"]); }
// a device can also take the synced list as it is: its own places go, the synced list stays the same
const e = device(["only here", "new"]);
assert.deepEqual([...await e.sync.peek(code)].sort(), ["mine", "new"]); assert.equal(await e.sync.peek("nonsense"), null); assert.deepEqual(e.list, ["only here", "new"]);
assert.equal(await e.sync.join(code, true), true); await a.sync.sync();
for (const d of [e, a]) assert.deepEqual([...d.list].sort(), ["mine", "new"]);
e.list = [...e.list, "later"]; await e.sync.sync(); await a.sync.sync(); assert.ok(a.list.includes("later"));
e.list = e.list.filter(x => x !== "later"); await e.sync.sync(); await a.sync.sync(); await b.sync.sync(); assert.deepEqual([...a.list].sort(), ["mine", "new"]);
// an emptied list is a real change
b.list = []; await b.sync.sync(); await a.sync.sync(); assert.deepEqual(a.list, []);
a.list = ["secret place"]; await a.sync.sync();
// the database holds neither the code nor anything readable
const row = JSON.stringify(sql.prepare("SELECT * FROM lists").all());
assert.ok(!row.includes("secret") && !row.includes(code) && !row.includes(code.replaceAll("-", "")));
assert.equal(await c.sync.join("00000-00000-00000-00000-00000-0"), false); assert.equal(await c.sync.join("nonsense"), false); assert.equal(c.sync.code(), code);
// stop: this device only; erase: every device, and lists already on them stay
c.sync.stop(); c.list = ["alone"]; await c.sync.sync(); await a.sync.sync(); assert.deepEqual(a.list, ["secret place"]);
await b.sync.sync(); await a.sync.erase(); await b.sync.sync();
assert.equal(b.seen.at(-1), "gone"); assert.equal(b.sync.code(), null); assert.deepEqual(b.list, ["secret place"]);
assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM lists").get().n, 0);
// a new list: the old one keeps its last changes under the old code, and other devices stay on it
const f = device(["old"]), g = device([]); await f.sync.create(); const first = f.sync.code(); await g.sync.join(first);
f.list = ["late", "old"]; down = true; await assert.rejects(f.sync.restart(["default"])); down = false;
assert.equal(f.sync.code(), first); assert.deepEqual(f.list, ["late", "old"]);
assert.equal(await f.sync.restart(["default"]), true); assert.notEqual(f.sync.code(), first); assert.deepEqual(f.list, ["default"]);
f.list = ["default", "more"]; await f.sync.sync(); await g.sync.sync();
assert.deepEqual(g.list, ["late", "old"]); assert.equal(g.sync.code(), first); assert.deepEqual([...await f.sync.peek(f.sync.code())].sort(), ["default", "more"]);
assert.equal(await f.sync.join(first, true), true); assert.deepEqual(f.list, ["late", "old"]);   // the old code brings it back
await f.sync.erase(); await g.sync.sync(); assert.equal(await g.sync.restart(["z"]), true); await g.sync.erase();
// the Worker refuses anything odd
const id = "b".repeat(64), put = (v, data) => raw("PUT", id, JSON.stringify({ version: v, data }));
assert.equal((await raw("GET", "short")).status, 400); assert.equal((await raw("POST", id, "x")).status, 405);
assert.equal((await raw("PUT", id, "{")).status, 400); assert.equal((await put(0, "<b>")).status, 400); assert.equal((await put(-1, "aa")).status, 400);
assert.equal((await put(0, "a".repeat(40000))).status, 413);
assert.equal((await put(0, "aa")).status, 200); assert.equal((await put(0, "bb")).status, 409); assert.equal((await put(1, "cc")).status, 200); assert.equal((await put(1, "dd")).status, 409);
assert.deepEqual(await (await raw("GET", id)).json(), { version: 2, data: "cc" });
console.log("ok");

// Cloudflare Worker "caltopo-snowfall-sync": keeps encrypted ski area lists, one row each, in the D1 database bound as DB.
// It never sees a sync code or a readable list: the page derives the id from the code and encrypts the list first.
const PAGE = "https://surmofficial.github.io";
const LIMIT = 32768;
const TABLE = "CREATE TABLE IF NOT EXISTS lists (id TEXT PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL, updated TEXT NOT NULL)";
const HEADERS = {
  "Access-Control-Allow-Origin": PAGE,
  "Access-Control-Allow-Methods": "GET, PUT, DELETE",
  "Access-Control-Allow-Headers": "Content-Type, X-List",
  "Access-Control-Max-Age": "86400",
  "Cache-Control": "no-store",
  "Vary": "Origin"
};
const reply = (status, body) => new Response(body ? JSON.stringify(body) : null, { status, headers: { ...HEADERS, "Content-Type": "application/json" } });

async function handle(request, db) {
  if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: HEADERS });
  const id = request.headers.get("X-List") || "";
  if (!/^[0-9a-f]{64}$/.test(id)) return reply(400);
  const find = () => db.prepare("SELECT version, data FROM lists WHERE id = ?1").bind(id).first();
  if (request.method === "GET") {
    const row = await find();
    return row ? reply(200, row) : reply(404);
  }
  if (request.method === "DELETE") {
    await db.prepare("DELETE FROM lists WHERE id = ?1").bind(id).run();
    return reply(204);
  }
  if (request.method !== "PUT") return reply(405);
  const text = await request.text();
  if (text.length > LIMIT) return reply(413);
  let sent;
  try { sent = JSON.parse(text); } catch { return reply(400); }
  if (!sent || !Number.isInteger(sent.version) || sent.version < 0 || typeof sent.data !== "string" || !/^[A-Za-z0-9+/=]+$/.test(sent.data)) return reply(400);
  // Saved only if nobody else has saved since the sender last read it
  const today = new Date().toISOString().slice(0, 10);
  const done = sent.version === 0
    ? await db.prepare("INSERT INTO lists (id, version, data, updated) VALUES (?1, 1, ?2, ?3) ON CONFLICT (id) DO NOTHING").bind(id, sent.data, today).run()
    : await db.prepare("UPDATE lists SET version = version + 1, data = ?2, updated = ?3 WHERE id = ?1 AND version = ?4").bind(id, sent.data, today, sent.version).run();
  return done.meta.changes ? reply(200, { version: sent.version + 1 }) : reply(409);
}

export default {
  async fetch(request, env) {
    try {
      return await handle(request, env.DB);
    } catch (e) {
      if (!/no such table/i.test(String(e))) return reply(503);
      await env.DB.prepare(TABLE).run();   // the first request ever
      return request.method === "GET" ? reply(404) : reply(503);
    }
  }
};

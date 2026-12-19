// Keeps a list the same on every device that has the same code. The list is encrypted with the code before it is sent.
// Works in the page and in Node. worker/sync.js is the other end.
globalThis.createSync = ({ url, storage, read, apply, report, send = (...a) => fetch(...a) }) => {
  const LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ", CODE = "sync-code", BASE = "sync-base";
  const encode = new TextEncoder(), same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
  const bytes = async text => new Uint8Array(await crypto.subtle.digest("SHA-256", encode.encode(text)));
  let busy = null, again = false;

  const tidy = text => {   // the code as typed, or null when it cannot be one
    const t = String(text).toUpperCase().replace(/[\s-]/g, "").replace(/O/g, "0").replace(/[IL]/g, "1");
    return t.length === 26 && [...t].every(c => LETTERS.includes(c)) ? t : null;
  };
  const show = code => code.match(/.{1,5}/g).join("-");
  const code = () => tidy(storage.getItem(CODE) || "");
  const random = () => [...crypto.getRandomValues(new Uint8Array(26))].map(b => LETTERS[b & 31]).join("");

  async function keys(c) {
    const id = [...await bytes("caltopo-snowfall list id " + c)].map(b => b.toString(16).padStart(2, "0")).join("");
    return { id, key: await crypto.subtle.importKey("raw", await bytes("caltopo-snowfall list key " + c), "AES-GCM", false, ["encrypt", "decrypt"]) };
  }
  async function lock(key, list) {
    const iv = crypto.getRandomValues(new Uint8Array(12)), sealed = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, encode.encode(JSON.stringify(list))));
    return btoa([...iv, ...sealed].map(b => String.fromCharCode(b)).join(""));
  }
  async function unlock(key, data) {
    const all = Uint8Array.from(atob(data), c => c.charCodeAt(0));
    const list = JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt({ name: "AES-GCM", iv: all.slice(0, 12) }, key, all.slice(12))));
    if (!Array.isArray(list) || !list.every(x => typeof x === "string")) throw new Error("not a list");
    return list;
  }
  async function call(method, id, body) {
    const r = await send(url, { method, cache: "no-store", headers: { "X-List": id, ...(body && { "Content-Type": "application/json" }) }, body: body && JSON.stringify(body) });
    if (![200, 204, 404, 409].includes(r.status)) throw Object.assign(new Error("sync " + r.status), { status: r.status });
    return { status: r.status, body: r.status === 200 ? await r.json() : null };
  }

  // What changed here since `base`, applied to what the other devices have. Without a base, everything on both is kept.
  function merge(base, local, remote) {
    const was = new Set(base || []), here = new Set(local), there = new Set(remote);
    return [...local.filter(x => !was.has(x) && !there.has(x)), ...remote.filter(x => here.has(x) || !was.has(x))];
  }
  const base = () => { try { return JSON.parse(storage.getItem(BASE)) } catch { return null } };

  async function round(c) {
    const { id, key } = await keys(c);
    for (let i = 0; i < 5; i++) {
      const got = await call("GET", id), old = base();
      if (code() !== c) return;
      if (got.status === 404 && old) { forget(); report("gone"); return }
      const remote = got.body ? await unlock(key, got.body.data) : [], version = got.body ? got.body.version : 0;
      if (code() !== c) return;
      // Nothing may wait between here and apply. No list at all (null) is not an emptied one: it removes nothing
      const saved = read(), local = saved ?? [], next = got.body ? merge(saved && old, local, remote) : local;
      if (!saved || !same(next, local)) apply(next);
      if (got.body && same(next, remote)) { storage.setItem(BASE, JSON.stringify(next)); report("done"); return }
      const put = await call("PUT", id, { version, data: await lock(key, next) });
      if (put.status === 200) { if (code() === c) { storage.setItem(BASE, JSON.stringify(next)); report("done") } return }
    }
    throw new Error("sync kept changing");
  }
  function sync() {
    const c = code();
    if (!c) return Promise.resolve();
    if (busy) { again = true; return busy }
    report("busy");
    busy = round(c).catch(e => report("failed", e)).finally(() => { busy = null; if (again) { again = false; return sync() } });
    return busy;
  }
  function forget() { storage.removeItem(CODE); storage.removeItem(BASE) }

  return {
    code: () => code() && show(code()), tidy, merge, sync, stop: forget,
    async create() { if (busy) await busy; storage.removeItem(BASE); storage.setItem(CODE, random()); await sync() },
    // Leaves the current list under its code, with the last changes saved, and starts another with a new code.
    // Throws when either cannot be saved; then nothing changes here. False when the code changed meanwhile
    async restart(list) {
      if (busy) await busy;
      const old = code();
      if (old) { await round(old); if (code() !== old) return false }
      const c = random(), { id, key } = await keys(c), put = await call("PUT", id, { version: 0, data: await lock(key, list) });
      if (put.status !== 200) throw new Error("sync not saved");
      if (code() !== old) return false;
      storage.setItem(CODE, c); storage.setItem(BASE, JSON.stringify(list)); apply(list); report("done");
      return true;
    },
    async peek(text) {   // the list with this code, or null when there is none
      const c = tidy(text);
      if (!c) return null;
      const { id, key } = await keys(c), got = await call("GET", id);
      return got.body ? unlock(key, got.body.data) : null;
    },
    // Adds this device's list to the one with this code, or with `replace` takes that one as it is. False when there is none
    async join(text, replace) {
      const c = tidy(text), theirs = await this.peek(text);
      if (!theirs) return false;
      if (busy) await busy;
      storage.removeItem(BASE); storage.setItem(CODE, c);
      if (replace) { apply(theirs); storage.setItem(BASE, JSON.stringify(theirs)) }
      await sync();
      return true;
    },
    async erase() { if (busy) await busy; const c = code(); if (c) { await call("DELETE", (await keys(c)).id); forget() } }
  };
};

// Several named lists kept as one plain array of texts, so that they sync and merge like a single list:
// "id" is a place on the first list, "@key/id" one on another list, "@key=Name" a list's name ("@=Name" the first one's),
// and "@-" says that the first list was deleted.
globalThis.listBook = (() => {
  const MAIN = "My list";
  const of = text => { const m = /^@([a-z0-9]*)([=/-])([^]*)$/.exec(text); return m ? { key: m[1], kind: m[2], rest: m[3] } : { key: "", kind: "/", rest: text } };
  const tag = (key, id) => key ? `@${key}/${id}` : id, belongs = key => x => of(x).key === key;
  const clean = name => String(name).replace(/\s+/g, " ").trim().slice(0, 40);
  function read(raw) {   // [{key, name, ids}], the first list first and the others by name
    const all = new Map([["", { key: "", name: "", ids: [] }]]); let gone = false;
    for (const x of raw) {
      const { key, kind, rest } = of(x);
      if (kind === "-") { gone = true; continue }
      if (!all.has(key)) all.set(key, { key, name: "", ids: [] });
      const list = all.get(key);
      if (kind === "=") list.name ||= rest; else list.ids.push(rest);
    }
    const first = all.get(""), rest = [...all.values()].slice(1);
    if (gone && !first.ids.length && rest.length) all.delete("");
    for (const l of all.values()) l.name ||= l.key ? "Untitled list" : MAIN;
    return [...(all.has("") ? [first] : []), ...rest.sort((a, b) => a.name.localeCompare(b.name) || (a.key < b.key ? -1 : 1))];
  }
  // A name that no other list has
  const free = (raw, name, key) => { const taken = new Set(read(raw).filter(l => l.key !== key).map(l => l.name)), base = clean(name) || "New list"; let out = base; for (let n = 2; taken.has(out); n++) out = base + " " + n; return out };
  // The places of one list become `ids`. Places this page does not know stay, as a newer version may have added them
  const put = (raw, key, ids, known = () => true) => [...ids.map(id => tag(key, id)), ...raw.filter(x => { const e = of(x); return e.key !== key || e.kind !== "/" || !known(e.rest) })];
  const rename = (raw, key, name) => [`@${key}=${free(raw, name, key)}`, ...raw.filter(x => { const e = of(x); return e.key !== key || e.kind !== "=" })];
  function add(raw, name, ids) {
    const used = new Set(raw.map(x => of(x).key)); let key;
    do key = [...crypto.getRandomValues(new Uint8Array(6))].map(b => (b % 36).toString(36)).join(""); while (used.has(key));
    return { key, raw: [`@${key}=${free(raw, name, key)}`, ...ids.map(id => tag(key, id)), ...raw] };
  }
  const drop = (raw, key) => [...(key ? [] : ["@-"]), ...raw.filter(x => !belongs(key)(x))];
  function merge(raw, from, to, remove) {   // adds the places of one list to another
    const lists = read(raw), a = lists.find(l => l.key === from), b = lists.find(l => l.key === to);
    if (!a || !b || from === to) return raw;
    const next = put(raw, to, [...new Set([...b.ids, ...a.ids])]);
    return remove ? drop(next, from) : next;
  }
  const places = raw => [...new Set(raw.map(of).filter(e => e.kind === "/").map(e => e.rest))];
  return { MAIN, of, tag, clean, read, free, put, rename, add, drop, merge, places };
})();

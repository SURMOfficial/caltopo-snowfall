// Several lists in one synced array. Throws on the first failure.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
(0, eval)(await readFile("sync.js", "utf8"));
const B = listBook, show = raw => B.read(raw).map(l => [l.name, ...l.ids]);
const { merge: sync } = createSync({ storage: {}, read() {}, apply() {}, report() {} });
// the list people already have becomes the first one
let raw = ["a", "b", "~Cabin%2F1~40_-105_2000~40_-105_2500"];
assert.deepEqual(show(raw), [["My list", "a", "b", "~Cabin%2F1~40_-105_2000~40_-105_2500"]]);
assert.deepEqual(show([]), [["My list"]]);
const two = B.add(raw, "  Colorado \n trips ", ["b", "c"]); raw = two.raw;
assert.deepEqual(show(raw).slice(1), [["Colorado trips", "b", "c"]]);
// changing one leaves the other alone, and keeps a place this page does not know
raw = B.put([...raw, B.tag(two.key, "unknown")], two.key, ["c", "d"], id => id !== "unknown");
assert.deepEqual(show(raw)[1], ["Colorado trips", "c", "d", "unknown"]); assert.equal(show(raw)[0].length, 4);
// names: renamed, never twice the same, and a list without places keeps its name
raw = B.rename(raw, "", "Home"); raw = B.rename(raw, two.key, "Home"); assert.deepEqual(B.read(raw).map(l => l.name), ["Home", "Home 2"]);
const empty = B.add(raw, "Empty", []); assert.deepEqual(show(empty.raw)[1], ["Empty"]);
// merging keeps both or removes the one that was added
let both = B.merge(["a", "b", "@k=K", "@k/b", "@k/c"], "k", "", false); assert.deepEqual(show(both), [["My list", "a", "b", "c"], ["K", "b", "c"]]);
both = B.merge(["a", "b", "@k=K", "@k/b", "@k/c"], "", "k", true); assert.deepEqual(show(both), [["K", "b", "c", "a"]]);
assert.deepEqual(B.merge(raw, "nothing", "", true), raw);
// deleting the first list keeps it away, until an older device puts a place on it again
assert.deepEqual(show(B.drop(["a", "@k=K"], "")), [["K"]]); assert.deepEqual(show([...B.drop(["a", "@k=K"], ""), "z"])[0], ["My list", "z"]);
// two devices change different lists at once: both changes stay
const base = ["a", "@k=K", "@k/b"], one = B.put(base, "k", ["b", "c"]), other = B.rename(B.put(base, "", ["a", "d"]), "k", "Kay");
const joined = sync(base, one, other); assert.deepEqual(show(joined).map(l => [l[0], ...l.slice(1).sort()]), [["My list", "a", "d"], ["Kay", "b", "c"]]);
assert.deepEqual(B.places(joined).sort(), ["a", "b", "c", "d"]);
console.log("ok");

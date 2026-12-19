// Runs the page's own sums for past snow: node run_fell.mjs ski.html, with the cases on standard input
import { readFileSync } from "node:fs";
const page = readFileSync(process.argv[2], "utf8");
const pick = (from, to) => { const a = page.indexOf(from), b = page.indexOf(to, a); if (a < 0 || b < 0) throw Error("not found: " + from); return page.slice(a, b); };
const code = "const HOUR=3600e3;let now;" + pick("const at=(a,start", "const curvesOf") + pick("const curvesOf", "\n") + "\n" + pick("function fell(", "const amount=")
  + "return (d,at_,hours)=>{now=at_;return fell(d,hours,'middle')[0]??null}";
const fell = new Function(code)();
console.log(JSON.stringify(JSON.parse(readFileSync(0, "utf8")).map(([d, at, hours]) => fell(d, at, hours))));

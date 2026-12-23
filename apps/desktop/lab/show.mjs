import { readFileSync } from "node:fs";
const cut = (t, n = 700) => { t = typeof t === "string" ? t : JSON.stringify(t); return t.length > n ? t.slice(0, n) + `…(${t.length})` : t; };
for (const line of readFileSync(process.argv[2], "utf8").split("\n").filter(Boolean)) {
  const r = JSON.parse(line); const b = r.body ?? {};
  console.log(`\n### ${r.method} ${r.url} -> ${r.status}`, cut({ ...r.headers, host: undefined }, 900));
  const { messages, system, tools, input, instructions, ...rest } = b;
  console.log("rest", cut(rest, 1500));
  if (system) for (const s of [].concat(system)) console.log("  system:", cut(s.text ?? s, 400));
  if (instructions) console.log("  instructions:", cut(instructions, 400));
  for (const m of messages ?? input ?? []) console.log("  -", m.role ?? m.type, [].concat(m.content ?? m).map((c) => cut(c, 500)).join("\n      "));
  console.log("  tools:", (tools ?? []).map((t) => t.name ? (t.type ? t.type + ":" : "") + t.name + (t.tools ? "{" + t.tools.map((x) => x.name) + "}" : "") : t.type).join(", "));
  if (r.status !== 200) console.log("  answer", cut(r.answer));
}

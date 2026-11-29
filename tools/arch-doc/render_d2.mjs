// Render D2 sources to SVG with the pinned @terrastruct/d2 (WASM; no network, no browser).
// Used only by render.py. Input on stdin (JSON):
//   {"files": {"<path>": "<d2 source>", ...}, "diagrams": ["<entry path>", ...],
//    "options": {compile and render options}, "fonts": {"regular": "<ttf>", ...}}
// Output on stdout (JSON): {"<entry path>": {"svg": "..."} | {"error": "..."}}.
// The fonts are used to MEASURE labels only (render.py strips D2's embedded fonts afterwards).
import { readFileSync } from "node:fs";
import { D2 } from "@terrastruct/d2";

const input = JSON.parse(readFileSync(0, "utf8"));
const fonts = {};
for (const [k, key] of [["regular", "fontRegular"], ["bold", "fontBold"], ["italic", "fontItalic"], ["semibold", "fontSemibold"]]) {
  if (input.fonts && input.fonts[k]) fonts[key] = readFileSync(input.fonts[k]).toString("base64"); // the WASM side takes []byte as base64 JSON
}
const d2 = new D2();
const out = {};
for (const entry of input.diagrams) {
  try {
    const r = await d2.compile({ fs: input.files, inputPath: entry, options: { ...input.options, ...fonts } });
    out[entry] = { svg: await d2.render(r.diagram, { ...r.renderOptions, ...input.options, noXMLTag: true }) };
  } catch (e) {
    out[entry] = { error: String((e && e.message) || e).slice(0, 2000) };
  }
}
// The D2 worker keeps the event loop alive: exit once stdout has been flushed.
process.stdout.write(JSON.stringify(out), () => process.exit(0));

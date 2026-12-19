// PRD-10 AC-6: run docs/compare.js under Node.js on a docs/ folder for one filter set.
//   node tests/web/run_compare.cjs <docs dir> '<filters as JSON>'
// Prints {"rows": [row ids], "files": {compare.csv, compare.md, compare.tex, compare.bib}} as JSON.
"use strict";
const fs = require("fs");
const path = require("path");
const LWC = require(path.resolve(__dirname, "../../docs/compare.js"));
const docs = process.argv[2];
const f = JSON.parse(process.argv[3] || "{}");
const spec = JSON.parse(fs.readFileSync(path.join(docs, "spec.json"), "utf8"));
const all = LWC.parseCSV(fs.readFileSync(path.join(docs, "data/implementations.csv"), "utf8"));
const bib = fs.readFileSync(path.join(docs, "data/included.bib"), "utf8");
const rs = LWC.rows(all, f, spec);
process.stdout.write(JSON.stringify({rows: rs.map(r => r.row_id), files: LWC.render(rs, spec, bib)}));

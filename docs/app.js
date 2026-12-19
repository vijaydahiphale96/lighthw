/* PRD-10 FR-6b: the page around docs/compare.js (filters, table, copy and download).
 * Reads only its own files (spec.json, data/*.csv, data/included.bib). Filters live in the URL
 * hash so a table can be shared; nothing is stored or sent anywhere. */
(function () {
  "use strict";
  const $ = id => document.getElementById(id);
  const form = $("filters");
  const NUM = new Set(["year", "datapath", "area", "fmax", "tput", "tput_f", "tpa", "energy"]);
  const SHOW = ["ref", "year", "cipher", "variant", "arch", "datapath", "device", "group", "protection", "area", "unit",
    "fmax", "tput", "tput_f", "tpa", "energy", "stage", "pages", "source"];
  let spec, all, bib, paperOf = {}, doiOf = {}, current = [], files = null, sortCol = null, sortDir = 1;

  async function text(path) {
    const r = await fetch(path, {credentials: "omit", cache: "no-cache"});
    if (!r.ok) throw new Error(path + ": " + r.status);
    return r.text();
  }

  function fillSelect(name, values, labels) {
    const s = form.elements[name];
    s.replaceChildren(new Option("any", ""));
    for (const v of values) s.add(new Option(labels ? labels(v) : v, v));
  }

  function whereOptions() {
    const p = form.elements.platform.value;
    const w = spec.options.where;
    const vals = p ? w[p] : w.asic.concat(w.fpga);
    const asic = new Set(w.asic);
    const keep = form.elements.where.value;
    fillSelect("where", vals, v => asic.has(v) ? v + " nm (ASIC)" : v);
    if (vals.includes(keep)) form.elements.where.value = keep;
  }

  function filters() {
    const f = {};
    for (const k of spec.filters) {
      const v = (form.elements[k] && form.elements[k].value || "").trim();
      if (v) f[k] = v;
    }
    return f;
  }

  function setHash(f) {
    const q = new URLSearchParams(f).toString();
    history.replaceState(null, "", q ? "#" + q : location.pathname);
  }

  function readHash() {
    const q = new URLSearchParams(location.hash.slice(1));
    for (const [k, v] of q) if (form.elements[k]) form.elements[k].value = v;
  }

  function cell(r, id) {
    const td = document.createElement("td");
    const v = r[id] || "";
    if (id === "ref" && v) {
      const doi = doiOf[paperOf[r.row_id]];
      if (doi) {
        const a = document.createElement("a");
        a.href = "https://doi.org/" + doi;
        a.rel = "noopener noreferrer";
        a.textContent = v;
        td.append(a);
      } else td.textContent = v;
    } else td.textContent = v;
    if (NUM.has(id)) td.className = "num";
    if (id === "source" || id === "pages") td.className = "wrap";
    return td;
  }

  function draw() {
    const head = $("table").tHead, body = $("table").tBodies[0];
    const name = Object.fromEntries(spec.columns.map(c => [c[0], c[1]]));
    const tr = document.createElement("tr");
    for (const id of SHOW) {
      const th = document.createElement("th");
      th.textContent = name[id];
      th.scope = "col";
      if (sortCol === id) th.setAttribute("aria-sort", sortDir > 0 ? "ascending" : "descending");
      th.addEventListener("click", () => { sortDir = sortCol === id ? -sortDir : 1; sortCol = id; draw(); });
      tr.append(th);
    }
    head.replaceChildren(tr);
    let rs = current.slice();
    if (sortCol) {
      const key = r => NUM.has(sortCol) ? (r[sortCol] === "" ? Infinity : parseFloat(r[sortCol])) : (r[sortCol] || "");
      rs.sort((a, b) => { const x = key(a), y = key(b); return (x < y ? -1 : x > y ? 1 : 0) * sortDir; });
    }
    const frag = document.createDocumentFragment();
    for (const r of rs) {
      const row = document.createElement("tr");
      for (const id of SHOW) row.append(cell(r, id));
      frag.append(row);
    }
    body.replaceChildren(frag);
  }

  function update() {
    const f = filters();
    setHash(f);
    current = LWC.rows(all, f, spec);
    try {
      files = LWC.render(current, spec, bib);
    } catch (e) { files = null; $("count").textContent = "Error: " + e.message; return; }
    const papers = new Set(current.map(r => paperOf[r.row_id])).size;
    $("count").textContent = current.length + " rows from " + papers + " papers";
    for (const b of ["copy-tex", "copy-md", "dl-bib", "dl-tex", "dl-csv"]) $(b).disabled = !current.length;
    draw();
  }

  async function copy(t, btn) {
    const old = btn.textContent;
    try { await navigator.clipboard.writeText(t); btn.textContent = "Copied"; }
    catch (e) {
      const ta = document.createElement("textarea");
      ta.value = t; document.body.append(ta); ta.select();
      btn.textContent = document.execCommand("copy") ? "Copied" : "Copy failed";
      ta.remove();
    }
    setTimeout(() => { btn.textContent = old; }, 1500);
  }

  function download(name, t) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([t], {type: "text/plain;charset=utf-8"}));
    a.download = name;
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  function citation() {
    const p = spec.paper, d = spec.dataset;
    const who = p.authors.length ? p.authors.join(", ") : "[authors pending]";
    const where = p.eprint ? "IACR ePrint " + p.eprint : "preprint, ePrint ID pending";
    $("cite-text").textContent = who + ". " + p.title + ". " + p.year + " (" + where + "). Dataset: " + d.name +
      ", version " + d.version + ", DOI " + (d.doi || "pending") + ".";
    if (spec.repo_url) { $("repo-link").href = spec.repo_url; $("repo-link").hidden = false; }
    if (spec.checklist) {
      $("checklist-link").href = "checklist/" + spec.checklist + ".pdf";
      $("checklist-link").textContent = "Reporting checklist (" + spec.checklist + ", one page)";
    }
  }

  async function main() {
    spec = JSON.parse(await text("spec.json"));
    const [impl, papers, b] = await Promise.all([text("data/implementations.csv"), text("data/papers.csv"),
      text("data/included.bib")]);
    all = LWC.parseCSV(impl);
    bib = b;
    for (const r of all) paperOf[r.row_id] = r.paper_id;
    for (const p of LWC.parseCSV(papers)) doiOf[p.cand_id] = p.doi;
    citation();
    const o = spec.options;
    fillSelect("primitive", o.primitive, v => v === "ascon" ? "Ascon" : "lightweight block cipher");
    fillSelect("cipher", o.cipher);
    fillSelect("variant", o.variant);
    fillSelect("platform", o.platform, v => v.toUpperCase());
    fillSelect("arch", o.arch);
    fillSelect("protection", o.protection);
    if (o.year.length) {
      for (const k of ["year_from", "year_to"]) { form.elements[k].min = o.year[0]; form.elements[k].max = o.year[1]; }
    }
    $("footer").textContent = spec.footer;
    readHash();
    whereOptions();
    readHash();
    form.addEventListener("input", e => { if (e.target.name === "platform") whereOptions(); update(); });
    form.addEventListener("reset", () => setTimeout(() => { whereOptions(); update(); }, 0));
    $("copy-tex").addEventListener("click", e => copy(files["compare.tex"], e.target));
    $("copy-md").addEventListener("click", e => copy(files["compare.md"], e.target));
    $("dl-bib").addEventListener("click", () => download("compare.bib", files["compare.bib"]));
    $("dl-tex").addEventListener("click", () => download("compare.tex", files["compare.tex"]));
    $("dl-csv").addEventListener("click", () => download("compare.csv", files["compare.csv"]));
    update();
  }

  main().catch(e => { $("count").textContent = "Could not load the dataset: " + e.message; });
})();

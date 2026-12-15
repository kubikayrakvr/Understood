// The text of a PDF in reading order. A PDF only says where to draw which letters, so lines and paragraphs are worked out here.
"use strict";
(function (root) {
  const load = () => root.pdfjsLib ? Promise.resolve() : new Promise((ok, no) => {   // big, so only when it's needed
    const s = document.createElement("script"); s.src = "pdfjs/pdf.min.js"; s.onload = ok; s.onerror = no; document.head.append(s);
  });

  async function open(bytes) {
    await load();
    const doc = await root.pdfjsLib.getDocument({ data: bytes, isEvalSupported: false, useSystemFonts: false, disableFontFace: true, verbosity: 0 }).promise;
    return { doc, pages: doc.numPages, cache: [] };
  }

  // The lines of one page: [{t, x, y, size, end}], in the order they were written, which follows columns in most papers.
  function linesOf(items) {
    const out = [];
    let cur = null;
    for (const it of items) {
      if (it.str === undefined) continue;
      const [a, b, , d, x, y] = it.transform, size = Math.hypot(a, b) || Math.abs(d) || it.height;
      if (Math.abs(b) > Math.abs(a)) continue;   // sideways: margin stamps, axis labels
      const same = cur && Math.abs(y - cur.y) < Math.max(size, cur.size) * 0.6 && x > cur.end - cur.size * 2 && x - cur.end < cur.size * 6;   // sub- and superscripts stay in their line
      if (!it.str.trim()) { if (same && it.str) cur.t += " "; if (it.hasEOL && cur) cur.closed = true; continue; }
      if (!same || (cur.closed && Math.abs(y - cur.y) > size * 0.6)) { cur = { t: "", x, y, size, end: x }; out.push(cur); }
      else if (x - cur.end > size * 0.2 && !cur.t.endsWith(" ")) cur.t += " ";
      cur.t += it.str; cur.end = x + it.width; cur.closed = !!it.hasEOL;
      if (size > cur.size) { cur.size = size; cur.y = y; }
    }
    return out.map(l => ({ ...l, t: l.t.replace(/\s+/g, " ").trim() })).filter(l => l.t);
  }

  async function page(pdf, n) {
    if (pdf.cache[n]) return pdf.cache[n];
    const p = await pdf.doc.getPage(n), c = await p.getTextContent(), h = p.view[3] - p.view[1];
    const lines = linesOf(c.items);
    for (const l of lines) l.edge = l.y - p.view[1] < h * 0.09 || l.y - p.view[1] > h * 0.91;
    p.cleanup();
    const stamp = c.items.map(i => i.str || "").find(s => /arXiv:\d{4}\.\d{4,5}(v\d+)?\s*\[/.test(s));
    return pdf.cache[n] = { lines, arxiv: stamp ? /arXiv:(\S+)/.exec(stamp)[1] : "" };
  }

  // Text from page `from` up to `to`, or until there's room for no more. {text, last}: the last page that went in.
  async function text(pdf, from, to, room) {
    const pages = [];
    let size = 0, n = from;
    for (; n <= to; n++) {
      const p = await page(pdf, n); pages.push(p.lines);
      size += p.lines.reduce((s, l) => s + l.t.length + 1, 0);
      if (size > room) { n++; break; }
    }
    return { text: join(pages), last: n - 1 };
  }

  function join(pages) {
    // Running heads, page numbers and footers: the same words at the edge of several pages.
    const bare = t => t.replace(/\d+/g, "#").toLowerCase(), seen = new Map();
    for (const ls of pages) for (const k of new Set(ls.filter(l => l.edge).map(l => bare(l.t)))) seen.set(k, (seen.get(k) || 0) + 1);
    const ticks = t => t.length > 24 && (t.match(/\p{L}/gu) || []).length < t.length * 0.15 && (t.match(/\d+/g) || []).length > 8;   // the numbers along a plot
    const lines = pages.flatMap(ls => ls.filter(l => !ticks(l.t) && !(l.edge && (/^\W*\d{1,4}\W*$/.test(l.t) || seen.get(bare(l.t)) > 2 || (pages.length > 1 && seen.get(bare(l.t)) === pages.length)))));
    const sizes = new Map();
    for (const l of lines) { const k = Math.round(l.size * 2) / 2; sizes.set(k, (sizes.get(k) || 0) + l.t.length); }
    const body = [...sizes].sort((a, b) => b[1] - a[1])[0]?.[0] || 10;
    const head = l => l.size > body * 1.12 && l.t.length < 120;
    let out = "", prev = null;
    for (const l of lines) {
      if (!prev) out = l.t;
      else {
        const gap = prev.y - l.y, jump = gap < -1 || gap > prev.size * 6;   // next column or page
        const ended = /[.!?:;”")\]]$/.test(prev.t);
        const apart = head(l) !== head(prev) || Math.abs(l.size - prev.size) > body * 0.15 || (jump ? ended : gap > Math.max(l.size, prev.size) * 1.75) ||
          (ended && l.x - prev.x > body * 0.7 && l.x - prev.x < body * 4) || /^([•▪●–-]|\(?\d{1,2}[.)]|[a-z]\))\s/.test(l.t) || /^(references|bibliography|abstract|kaynakça|kaynaklar|özet)$/i.test(l.t) || /^(references|abstract|özet)$/i.test(prev.t);
        if (apart) out += (head(l) ? "\n\n" : "\n") + l.t;
        else if (/[a-zçğıöşü]-$/.test(prev.t) && /^[a-zçğıöşü]/.test(l.t)) out = out.slice(0, -1) + l.t;
        else out += " " + l.t;
      }
      prev = l;
    }
    return out;
  }

  // The document's own title if it's a real one, else the biggest words on the first page, else the file's name.
  async function title(pdf, name) {
    const info = (await pdf.doc.getMetadata().catch(() => ({}))).info || {}, t = String(info.Title || "").replace(/\s+/g, " ").trim();
    if (t.length > 5 && /\s/.test(t) && !/untitled|^microsoft |\.(docx?|pptx?|tex|dvi|indd|pdf)$|^arxiv:/i.test(t)) return t.slice(0, 200);
    const ls = (await page(pdf, 1)).lines.filter(l => /[^\W\d]{3}/.test(l.t)), max = Math.max(0, ...ls.map(l => l.size));
    const i = ls.findIndex(l => l.size > max * 0.97);
    const big = []; for (let k = i; k >= 0 && k < ls.length && ls[k].size > max * 0.97 && big.length < 4; k++) big.push(ls[k].t);
    const s = big.join(" ");
    return s.length > 4 && s.length < 200 ? s : String(name || "").replace(/\.pdf$/i, "").replace(/[_-]+/g, " ").trim().slice(0, 200);
  }

  // Pages that are pictures have no text; some old fonts give only symbols.
  const readable = t => t.length > 200 && (t.match(/\p{L}/gu) || []).length > t.replace(/\s/g, "").length * 0.5;

  // "12-20", "7" or "" -> [from, to]
  function range(s, pages) {
    const m = /^\s*(\d+)\s*(?:[-–]\s*(\d+))?\s*$/.exec(s || "");
    if (!m) return null;
    const a = Math.min(Math.max(1, +m[1]), pages), b = Math.min(m[2] ? +m[2] : a, pages);
    return b < a ? [b, a] : [a, b];
  }

  const api = { open, page, text, title, readable, range, join, linesOf };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Pdf = api;
})(typeof window !== "undefined" ? window : globalThis);

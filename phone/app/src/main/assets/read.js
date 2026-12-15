// What was shared from another app: a passage, a link, or both. And the readable text of a web page.
"use strict";
(function (root) {
  const tidy = s => String(s || "").replace(/[ \t ]+/g, " ").replace(/ *\n */g, "\n").replace(/\n{3,}/g, "\n\n").trim();

  // {text} long enough to learn from, {url, marked} to read first, or {topic}: a word or a question.
  function sort(shared) {
    const raw = String(shared.text || ""), subject = tidy(shared.subject).replace(/\s+/g, " ").slice(0, 200);
    const link = /https?:\/\/[^\s<>"”]+/.exec(raw), rest = tidy(raw.replace(/https?:\/\/[^\s<>"”]+/g, ""));
    if (rest.length >= 280 || (!link && rest.length >= 120)) return { text: rest, title: subject || opening(rest) };
    if (!link) return { topic: rest.replace(/\s+/g, " ") };
    const quoted = /^["“«](.+)["”»]$/s.exec(rest);
    return { url: link[0].replace(/[).,;]+$/, ""), title: subject || (quoted ? "" : rest.slice(0, 200)), marked: quoted ? quoted[1].trim() : "" };
  }
  function opening(t) {
    const first = t.split(/(?<=[.!?])\s|\n/)[0], w = first.split(/\s+/);
    return first.length <= 60 ? first.replace(/[.:]$/, "") : w.slice(0, 8).join(" ").slice(0, 60).replace(/[,;:]$/, "") + "…";
  }

  // Where to read a link: a paper's PDF has a web version too.
  function sources(url) {
    const m = /^https?:\/\/(?:www\.|export\.)?arxiv\.org\/(?:pdf|abs|html)\/((?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?\/\d{7})(?:v\d+)?)/.exec(url);
    return m ? ["https://arxiv.org/html/" + m[1], "https://arxiv.org/pdf/" + m[1], "https://arxiv.org/abs/" + m[1]] : [url];
  }

  // The article in a page, without menus and such. null when there's too little to learn from.
  function article(html, url) {
    const d = new DOMParser().parseFromString(html, "text/html");   // scripts don't run and nothing is loaded
    d.querySelectorAll("math").forEach(m => {
      const tex = (m.getAttribute("alttext") || m.querySelector("annotation")?.textContent || m.textContent).replace(/^\{\\displaystyle([\s\S]*)\}$/, "$1").replace(/\s+/g, " ").trim();
      m.replaceWith(d.createTextNode(tex ? ` $${tex}$ ` : ""));
    });
    const h1 = tidy(d.querySelector("h1")?.textContent).replace(/\s+/g, " ");
    let title = tidy(d.querySelector("h1.ltx_title, meta[property='og:title']")?.getAttribute?.("content") || d.querySelector("h1")?.textContent || d.title).replace(/\s+/g, " ").replace(/^Title:\s*/, "").slice(0, 200);
    if (h1.length > 5 && title.startsWith(h1)) title = h1.slice(0, 200);   // without the site's name
    d.querySelectorAll("li").forEach(x => { const a = x.querySelector("a[href^='#']"); if (a && tidy(a.textContent) === tidy(x.textContent)) x.remove(); });   // tables of contents
    d.querySelectorAll("script,style,noscript,template,nav,header,footer,aside,form,button,select,svg,iframe,figure table,sup.reference,.mw-editsection,.reflist,.navbox,.infobox,.ltx_bibliography,.ltx_authors,.ltx_note,.ltx_role_footnote,cite .ltx_tag,[role=navigation],[role=banner],[role=contentinfo],.headerlink,.vector-menu,[aria-hidden=true],[hidden]").forEach(x => x.remove());
    const score = x => [...x.querySelectorAll("p")].reduce((n, p) => n + p.textContent.length, 0);
    const best = list => list.map(x => [score(x), x]).sort((a, b) => b[0] - a[0])[0];
    const abs = d.querySelector("blockquote.abstract");
    let from = abs;
    if (!from) {
      const b = best([...d.querySelectorAll("article, main, [role=main]")]);
      from = b && b[0] >= 300 ? b[1] : d.body;
    }
    const BLOCK = "h1,h2,h3,h4,p,li,pre,blockquote,dd,dt,tr";
    const out = [];
    const walk = x => {
      for (const c of x.children) {
        if (c.tagName === "PRE") { out.push(c.textContent.trim()); continue; }
        if (c.matches(BLOCK) && !c.querySelector(BLOCK)) { const t = tidy(c.textContent).replace(/\s+/g, " "); if (t) out.push(/^H\d$/.test(c.tagName) ? "\n" + t : c.tagName === "LI" ? "- " + t : t); }
        else if (c.querySelector(BLOCK)) walk(c);
        else if (!c.matches("ul,ol,table,a")) { const t = tidy(c.textContent).replace(/\s+/g, " "); if (t.length > 80) out.push(t); }
      }
    };
    walk(from);
    const text = out.length ? out.join("\n") : tidy(from.textContent);
    return fit(abs ? tidy(abs.textContent).replace(/^Abstract:\s*/, "") : text, 250, title);
  }

  // Long texts: without the references, and from the start as far as a request can carry.
  const ROOM = 30000;
  function fit(text, least, title) {
    text = tidy(text);
    const refs = /\n\s*(?:\d+\.?\s*)?(references|bibliography|acknowledge?ments?|see also|kaynakça|kaynaklar)\s*\n/i.exec(text.slice(text.length / 3 | 0));
    if (refs) text = text.slice(0, (text.length / 3 | 0) + refs.index).trim();
    if (text.length < (least || 1)) return null;
    const whole = text.length <= ROOM;
    if (!whole) { const cut = text.slice(0, ROOM), at = Math.max(cut.lastIndexOf("\n"), cut.lastIndexOf(". ") + 1); text = cut.slice(0, at > ROOM / 2 ? at : ROOM).trim(); }
    return { text, whole, title: title || "" };
  }

  const api = { sort, sources, article, fit, ROOM };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Read = api;
})(typeof window !== "undefined" ? window : globalThis);

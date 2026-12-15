// Formulas as formulas: LaTeX inside sentences, and snippets of LaTeX files, drawn with KaTeX (bundled, works offline).
// Whatever can't be drawn stays readable as the text it was.
"use strict";
(function (root) {
  const katex = root.katex || (typeof require !== "undefined" ? require("./katex/katex.min.js") : null);
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function draw(tex, display) {
    try { return katex.renderToString(tex.trim(), { displayMode: !!display, throwOnError: true, strict: "ignore", trust: false, maxExpand: 200 }); }
    catch (e) { return null; }
  }

  // "$5 and $10" is money; $x_k$, $f(y)$ and $0.5$ are formulas.
  const formula = c => /[\\^_=<>+]/.test(c) || (/[A-Za-z]/.test(c) && !/[A-Za-z]{4,}/.test(c)) || /^-?[\d.,]+$/.test(c);
  const CMD = "frac|dfrac|tfrac|sqrt|sum|int|prod|partial|nabla|alpha|beta|gamma|delta|epsilon|varepsilon|eta|theta|kappa|lambda|mu|nu|xi|pi|rho|sigma|tau|phi|varphi|chi|psi|omega|Gamma|Delta|Theta|Lambda|Sigma|Phi|Psi|Omega|cdot|times|leq|le|geq|ge|neq|ne|approx|propto|infty|hat|bar|dot|ddot|tilde|vec|mathbf|mathrm|mathcal|mathbb|text|left|log|ln|exp|sin|cos|tan|min|max|arg|lim|in|to|rightarrow|implies|top";
  const BRACES = "\\{(?:[^{}]|\\{(?:[^{}]|\\{[^{}]*\\})*\\})*\\}", PIECE = `(?:[^\\s{}]|${BRACES})`;
  const BARE = `[\\w.()|'+\\-*/=]{0,40}(?:\\\\(?:${CMD})(?![a-zA-Z])|[\\^_](?=\\{))${PIECE}*(?:\\s*[=+\\-<>*/]\\s*${PIECE}+)*`;
  const INLINE = new RegExp(`\\$\\$([^$]+)\\$\\$|\\$(?!\\s)([^$\\n]+?)(?<!\\s)\\$(?!\\d)|\\\\\\(([\\s\\S]+?)\\\\\\)|\\\\\\[([\\s\\S]+?)\\\\\\]|(${BARE})`, "g");

  // A sentence, safe to put in the page, with its formulas drawn.
  function inline(text) {
    text = String(text ?? "");
    if (!/[$\\]|[\^_]\{/.test(text)) return esc(text);
    let out = "", at = 0, m;
    INLINE.lastIndex = 0;
    while ((m = INLINE.exec(text))) {
      let tex = m[1] ?? m[2] ?? m[3] ?? m[4] ?? m[5], after = "";
      if (m[2] !== undefined && !formula(m[2])) { INLINE.lastIndex = m.index + 1; continue; }
      if (m[5] !== undefined) { after = /[.,;:!?]*$/.exec(tex)[0]; tex = tex.slice(0, tex.length - after.length); }
      const html = draw(tex, false);
      if (html) { out += esc(text.slice(at, m.index)) + html + after; at = INLINE.lastIndex; }
      else if (m[2] !== undefined) INLINE.lastIndex = m.index + 1;
    }
    return out + esc(text.slice(at));
  }

  // Is this snippet from a LaTeX document, and not code that merely contains some?
  function isLatex(code) {
    const rows = code.split("\n").map(r => r.trim()).filter(Boolean);
    const tex = rows.filter(r => /^\\(begin|end|item|(sub)*section|paragraph|chapter|label|caption|text\w*|emph|frac|\[|\]|\()/.test(r) || /^\$\$/.test(r)).length;
    const prog = rows.filter(r => /[;{]$|^(import|from|def|class|return|if|for|while|print|const|let|var|#include)\b.*[(:;=]|\w\(\s*[rfbu]{0,2}["']|=\s*[rfb]{0,2}["']/.test(r) && !/^\\/.test(r)).length;
    if (prog) return false;
    return tex > 0 || rows.some(r => (r.match(/\$[^$]+\$/g) || []).some(x => /[\\^_=]/.test(x)));
  }

  const ENVS = "equation|align|alignat|gather|multline|eqnarray|displaymath|math|flalign";
  // Words of a LaTeX document, without the commands around them.
  function words(t) {
    const kept = [];   // drawn pieces, out of the way while the commands around them go
    const keep = html => "\u0001" + (kept.push(html) - 1) + "\u0001";
    t = t.replace(/\$(?!\s)([^$]+?)(?<!\s)\$|\\\(([\s\S]+?)\\\)/g, (all, a, b) => { const h = draw(a ?? b, false); return h ? keep(h) : all; });
    for (let k = 0; k < 3; k++) t = t.replace(/\\(textbf|emph|textit|texttt|underline)\{([^{}]*)\}/g, (_, c, x) => {
      const tag = c === "textbf" ? "b" : c === "texttt" ? "code" : "i";
      return keep(`<${tag}>`) + x + keep(`</${tag}>`);
    });
    t = t.replace(/\\(label|ref|cite|eqref|vspace|hspace|includegraphics)\*?(\[[^\]]*\])?\{[^{}]*\}/g, "")
      .replace(/\\(noindent|centering|newpage|maketitle|par|bigskip|medskip|smallskip|hline)\b/g, "")
      .replace(/\\([%&#_${}])/g, "$1").replace(/~/g, " ").replace(/---?/g, "–").replace(/``|''/g, '"').replace(/\\\\(\[[^\]]*\])?/g, " ");
    return esc(t.replace(/\s+/g, " ").trim()).replace(/\u0001(\d+)\u0001/g, (_, i) => kept[+i]);
  }

  // Part of a LaTeX document as it would look on paper. Snippets are often cut in the middle of an environment.
  function page(code) {
    let s = code.replace(/(^|[^\\])%.*$/gm, "$1");
    const first = re => { const m = re.exec(s); return m ? m.index : Infinity; };
    const end = new RegExp(`\\\\end\\{(${ENVS})(\\*?)\\}`).exec(s);
    if (end && end.index < first(new RegExp(`\\\\begin\\{(${ENVS})\\*?\\}`))) s = `\\begin{${end[1]}${end[2]}}` + s;
    else if (first(/(?<!\\)\\\]/) < first(/(?<!\\)\\\[/)) s = "\\[" + s;
    const MATH = new RegExp(`\\\\begin\\{(${ENVS})\\*?\\}([\\s\\S]*?)(?:\\\\end\\{\\1\\*?\\}|$)|(?<!\\\\)\\\\\\[([\\s\\S]*?)(?:\\\\\\]|$)|\\$\\$([\\s\\S]*?)(?:\\$\\$|$)`, "g");
    let out = "", at = 0, m;
    while ((m = MATH.exec(s))) {
      if (!m[0]) break;
      out += prose(s.slice(at, m.index)); at = MATH.lastIndex;
      out += big(m[1] || "", m[2] ?? m[3] ?? m[4]);
    }
    return out + prose(s.slice(at));
  }
  function big(env, tex) {
    tex = tex.replace(/\\(label|tag)\*?\{[^{}]*\}|\\(nonumber|notag)\b/g, "").replace(/(\\\\\s*)+$/, "").trim();
    if (!tex) return "";
    if (env === "eqnarray") tex = tex.replace(/&\s*(=|<|>|\\leq?|\\geq?|\\approx)\s*&/g, "&$1 ");
    if (env === "alignat") tex = tex.replace(/^\s*\{\d+\}/, "");
    const html = draw(/&|\\\\/.test(tex) && !/^\\begin/.test(tex) ? `\\begin{aligned}${tex}\\end{aligned}` : tex, true);
    return `<div class="eq">${html || `<code>${esc(tex)}</code>`}</div>`;
  }
  function prose(t) {
    t = t.replace(/\\(begin|end)\{[^{}]*\}(\[[^\]]*\])?/g, "\n");
    return t.split(/(?=\\item\b)|(?=\\(?:sub)*(?:section|paragraph|chapter)\*?\{)|\n\s*\n/).map(x => {
      const head = /^\s*\\(?:sub)*(?:section|paragraph|chapter)\*?\{((?:[^{}]|\{[^{}]*\})*)\}/.exec(x);
      if (head) { const rest = words(x.slice(head[0].length)); return `<p><b>${words(head[1])}</b></p>${rest ? `<p>${rest}</p>` : ""}`; }
      const item = /^\s*\\item\b\s*(?:\[([^\]]*)\])?/.exec(x), w = words(item ? x.slice(item[0].length) : x);
      return !w ? "" : item ? `<p class="li">${item[1] ? words(item[1]) + " " : ""}${w}</p>` : `<p>${w}</p>`;
    }).join("");
  }

  const api = { inline, isLatex, page };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Tex = api;
})(typeof window !== "undefined" ? window : globalThis);

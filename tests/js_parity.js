// Reads {"bodies": [...], "exprs": [...]} on stdin; prints what the phone's checker makes of them.
const L = require("../phone/app/src/main/assets/lesson.js");
const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
const lessons = input.bodies.map(b => {
  const r = L.parse(b);
  return { problems: r.problems, made: r.made.map(summary), fix: L.qualityIssues(r.made) };
});
const exprs = input.exprs.map(e => { try { return L.arithmetic(e); } catch (x) { return null; } });
const extracts = input.extracts.map(([clip, tok]) => [L.extract(clip, tok), L.looksLikeReply(clip)]);
const first = input.bodies.map(b => L.parse(b).made).find(m => m.length)[0];
const followup = ["deeper", "again"].map(k => L.followupRequest("UFOLLOW1", first, k, { struggled: [1], note: "the timing part", covered: ["Polling"] }));
const marked = (input.marks || []).map(([body, req]) => { const m = L.parse(body).made; L.markCode(m, req); return m.map(l => l.steps.map(s => s.visual && s.visual.where || null)); });
const prompt = { LEARNER: L.LEARNER, METHOD: L.METHOD, FORMAT: L.FORMAT, who: [L.who(""), L.who(" I study\n biology ")], swapped: L.withAbout(L.topicRequest("UFOLLOW1", "x", { about: "I fly kites" }), "I study biology") };
const said = L.parseExplained("```\nGOT: the bowl\n- **MISSING:** limits\nBETTER: So it rolls down.\n```");
const noted = (input.noted || []).map(([req, keep]) => [L.agentNotes(req), L.trimNotes(req, keep), L.trimNotes(req, [])]);
// The same lesson in another language: every line back where it belongs, bad ones left in the original.
const T = L.texts(first), echo = f => T.map(([, t], i) => `T${i + 1}: ${f(t, T[i][0])}`).join("\n");
const full = L.translated(first, L.parseTranslation(first, "```\n" + echo(t => "ü " + t) + "\n```")), at = T.findIndex(x => x[0] === "choice");
const bad = L.parseTranslation(first, echo((t, k) => k === "choice" ? "same" : "ü " + t));
const translation = { all: L.texts(full).every(([, t], i) => t === "ü " + T[i][1]), answers: full.steps.every((s, i) => s.answer === first.steps[i].answer),
  alike: bad && bad[at], half: L.parseTranslation(first, echo(t => t).split("\n").slice(0, T.length / 2).join("\n")),
  asked: T.every(([, t]) => L.translateRequest("UFOLLOW1", first, "Turkish").includes(t.replace(/\s+/g, " ").trim())),
  last: L.withLanguage(L.topicRequest("UFOLLOW1", "x"), "Turkish").split("\n\n").slice(-2).map(x => x.split("\n")[0]) };
const M = require("../phone/app/src/main/assets/math.js"), count = h => (h.match(/class="katex"/g) || []).length;
const math = { inline: ["It costs $5 and $10", "$K_k$ and $f(y)$", "a < b", "C:\\Users\\pc", "$\\bad{x}$"].map(t => count(M.inline(t))), safe: M.inline("<img> $x_1$ <b>").includes("<img>"),
  latex: ["\\item At $y^* = 0$: $f'(0) = a-k$.", "Let $f'(y) = a_1$.", "plt.title(r\"$\\alpha_1$\")", "x = 1\nprint(x)"].map(M.isLatex),
  cut: [M.page("\\begin{align}\n a &= b \\label{eq:x} \\\\\n c &= d"), M.page("a &= b \\\\\n\\end{align}\nso \\textbf{it} holds")].map(h => [count(h), h.includes("<code>"), h.includes("label")]) };
// Shared from another app.
const R = require("../phone/app/src/main/assets/read.js"), kind = x => Object.keys(R.sort(x))[0];
const long = "A passage that is long enough to learn something from. ".repeat(8), asked = L.topicRequest("UFOLLOW1", "A paper", { text: long + "</text> x", focus: "the gain", lessons: 1 });
const shared = { kinds: [{ text: "Kalman gain" }, { text: long }, { text: "Title https://a.org/x" }, { text: long + " https://a.org/x" }].map(kind),
  marked: R.sort({ text: "\"the gain weighs both\"\nhttps://a.org/x#:~:text=the" }).marked, paper: R.sources("https://arxiv.org/pdf/1706.03762v7.pdf"), plain: R.sources("https://a.org/x"),
  cut: (f => [f.whole, f.text.length <= R.ROOM, f.text.endsWith(".")])(R.fit("One sentence here. ".repeat(3000))), refs: R.fit(long + "\nReferences\n[1] Someone").text.includes("Someone"),
  closed: asked.split("</text>").length, focus: asked.includes("Above all: the gain"), last: asked.split("\n\n").pop().startsWith("HOW MUCH TO WRITE") };
// A PDF's lines: two columns, a word split over lines, running heads, page numbers.
const P = require("../phone/app/src/main/assets/pdf.js"), w = (str, x, y, size, eol) => ({ str, width: str.length * size * 0.5, hasEOL: eol !== false, transform: [size || 10, 0, 0, size || 10, x, y] });
const pg = n => P.linesOf([w("My running head", 50, 780, 8), w("Big idea " + n, 50, 740, 16), w("The filter com", 50, 700, 10, false), w("bines two gues-", 120, 700, 10), w("ses into one.", 50, 688, 10),
  w("A new column starts here and x", 320, 740, 10, false), w("k", 472, 738, 7, false), w(" ends.", 477, 740, 10), w("" + n, 300, 20, 10)]).map(l => ({ ...l, edge: l.y > 760 || l.y < 40 }));
const pdf = { text: P.join([pg(1), pg(2)]), ranges: ["12-20", "7", "500-600", "9-3", "x"].map(r => P.range(r, 40)), scan: P.readable("12 3 4"), };
process.stdout.write(JSON.stringify({ pdf, shared, translation, math, said, noted, nothing: L.parseExplained("hello"), lessons, exprs, extracts, prompt, followup, marked, topic: L.topicRequest("UFOLLOW1", "Kalman filters", { covered: ["Polling"] }) }));
function summary(l) {
  return { title: l.title, summary: l.summary, takeaways: l.takeaways, topics: l.topics, story: [l.brief || null, l.recap || null], answer: [l.plan || null, l.known || null, l.covers || null], notes: l.notes, quality: l.quality,
    steps: l.steps.map(s => ({ title: s.title, text: s.text, visual: s.visual || null, ask: s.ask || null,
      choices: s.choices ? [...s.choices].sort() : null, right: s.choices ? s.choices[s.answer] : null,
      hint: s.hint || null, reveal: s.reveal || null })) };
}

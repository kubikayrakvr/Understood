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
process.stdout.write(JSON.stringify({ said, noted, nothing: L.parseExplained("hello"), lessons, exprs, extracts, prompt, followup, marked, topic: L.topicRequest("UFOLLOW1", "Kalman filters", { covered: ["Polling"] }) }));
function summary(l) {
  return { title: l.title, summary: l.summary, takeaways: l.takeaways, topics: l.topics, story: [l.brief || null, l.recap || null], answer: [l.plan || null, l.known || null, l.covers || null], notes: l.notes, quality: l.quality,
    steps: l.steps.map(s => ({ title: s.title, text: s.text, visual: s.visual || null, ask: s.ask || null,
      choices: s.choices ? [...s.choices].sort() : null, right: s.choices ? s.choices[s.answer] : null,
      hint: s.hint || null, reveal: s.reveal || null })) };
}

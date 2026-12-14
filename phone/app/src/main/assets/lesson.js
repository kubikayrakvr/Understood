// Reading and checking Gemini's reply on the phone, so lessons can be made away from the computer.
// A line-for-line port of understood/lesson.py; tests/test_understood.py runs both on the same replies.
"use strict";
(function (root) {
  const KEYS = ["LESSON", "SUMMARY", "STEP", "TEXT", "FLOW", "BARS", "CODE", "CAPTION", "ASK", "RIGHT", "WRONG",
    "HINT", "REVEAL", "CALC", "TAKEAWAY", "ANSWER", "CHOICE", "TITLE", "QUESTION"];
  const LINE = new RegExp("^\\s*(?:[-*•>]\\s+|\\d+[.)]\\s+)?(?:\\*\\*|__)?\\s*(" + KEYS.join("|") +
    ")\\s*(?:\\*\\*|__)?\\s*:\\s*(?:\\*\\*|__)?\\s?(.*)$", "i");
  const ALIAS = { TITLE: "LESSON", QUESTION: "ASK", ANSWER: "RIGHT", CHOICE: "WRONG" };

  const lines = s => s.replace(/\r\n?/g, "\n");

  function extract(clip, token) {
    clip = lines(clip);
    const start = new RegExp("^[ \\t`*_>]*" + token + "[ \\t`*_]*$", "m").exec(clip);
    const endRe = new RegExp("^[ \\t`*_>]*END-" + token + "[ \\t`*_]*$", "gm");
    let end = null, m;
    while ((m = endRe.exec(clip))) end = m;
    if (!start || !end || end.index <= start.index + start[0].length) return null;
    const body = clip.slice(start.index + start[0].length, end.index).trim();
    return body || null;
  }

  function looksLikeReply(clip) {
    clip = lines(clip);
    if (/WHO I AM|REPLY FORMAT|FIX REQUEST/.test(clip)) return false;   // our own request
    return (/^\W*LESSON\W*:/im.test(clip) && (clip.match(/^\W*STEP\W*:/gim) || []).length >= 3) ||
      (clip.trimStart().startsWith("{") && clip.includes('"steps"'));
  }

  function unmark(s) {
    s = s.replace(/\\([\\`*_{}\[\]()#+\-.!>|=~])/g, "$1");
    s = s.replace(/\*\*(.+?)\*\*|__(.+?)__/g, (_, a, b) => a || b);
    return s.trim();
  }

  function bars(v) {
    const items = v.split(/;|,(?!\d{3}\b)/).filter(x => x.trim());
    const labels = [], values = [];
    let unit = "";
    for (const it of items) {
      const m = /^\s*(.+?)\s*[=:]\s*(-?[\d.]+)\s*(\S{0,8})\s*$/.exec(it);
      if (!m) return null;
      const n = Number(m[2]);
      if (!isFinite(n)) return null;
      labels.push(m[1]); values.push(n);
      unit = unit || m[3];
    }
    return { type: "bars", labels, values, unit };
  }

  function parseText(body) {
    const lessons = [];
    let les = null, step = null, field = null;
    const newLesson = title => { les = { title, summary: "", steps: [], takeaways: [] }; step = null; lessons.push(les); };
    const newStep = (title = "") => { if (!les) newLesson(""); step = { title, text: "" }; les.steps.push(step); };
    for (const raw of lines(body).split("\n")) {
      if (raw.trim().startsWith("```")) continue;
      const m = LINE.exec(raw);
      if (!m) {
        if (field === "CODE" && step && step.visual && step.visual.type === "code") step.visual.code += raw.trimEnd() + "\n";
        else if (raw.trim() && field) {
          const target = field === "LESSON" || field === "SUMMARY" ? les : step;
          const key = { LESSON: "title", SUMMARY: "summary", TEXT: "text", ASK: "ask", HINT: "hint", REVEAL: "reveal", STEP: "title" }[field];
          if (target && key) target[key] = ((target[key] || "") + " " + unmark(raw)).trim();
        }
        continue;
      }
      const up = m[1].toUpperCase(), key = ALIAS[up] || up, val = unmark(m[2]);
      field = key;
      if (key === "LESSON") { newLesson(val); continue; }
      if (key === "SUMMARY") { if (!les) newLesson(""); les.summary = val; continue; }
      if (key === "TAKEAWAY") { if (les && val) les.takeaways.push(val); continue; }
      if (key === "STEP" || !step || (key === "TEXT" && step.text)) {
        newStep(key === "STEP" ? val : "");
        if (key === "STEP") continue;
      }
      if (key === "TEXT") step.text = val;
      else if (key === "FLOW") step.visual = { type: "flow", items: val.split(/->|→|=>/).map(x => x.trim()).filter(Boolean) };
      else if (key === "BARS") step.visual = bars(val) || { type: "bars" };
      else if (key === "CODE") step.visual = { type: "code", code: val ? val + "\n" : "" };
      else if (key === "CAPTION") { if (step.visual && typeof step.visual === "object") step.visual.caption = val; }
      else if (key === "ASK") step.ask = val;
      else if (key === "RIGHT") { (step.choices ||= []).unshift(val); step.answer = 0; }
      else if (key === "WRONG") (step.choices ||= []).push(val);
      else if (key === "HINT" || key === "REVEAL" || key === "CALC") step[key.toLowerCase()] = val;
    }
    for (const l of lessons) for (const s of l.steps) if (s.choices && !("answer" in s)) s.answer = -1;
    return lessons.filter(l => l.steps.length || l.title);
  }

  function loads(text) {
    text = text.trim().replace(/^﻿/, "").replace(/^`{3}(?:json)?\s*|\s*`{3}$/gi, "").trim();
    const i = text.indexOf("{");
    if (i < 0) throw new Error("no JSON object found");
    text = text.slice(i, text.lastIndexOf("}") + 1);
    const a1 = text.replace(/\\[ \t]*\r?\n/g, "\n").replace(/(?<!\\)\\([*_`#\[\]()>+-])/g, "$1");
    let err;
    for (const t of [text, a1, a1.replace(/,(\s*[}\]])/g, "$1")]) {
      try { return JSON.parse(t); } catch (e) { err = e; }
    }
    throw new Error("the JSON is broken (" + err.message + ")");
  }

  // ------------------------------------------------------------- checking
  // Safe arithmetic: numbers, + - * / // % ** and brackets, nothing else.
  function arithmetic(expr) {
    if (typeof expr !== "string" || expr.length > 120) throw new Error("bad");
    const src = expr.replace(/×/g, "*").replace(/÷/g, "/");
    const toks = src.match(/\d+\.?\d*(?:e[+-]?\d+)?|\.\d+|\*\*|\/\/|[-+*/%()]|\S/gi) || [];
    let k = 0;
    const peek = () => toks[k], take = () => toks[k++];
    // Same precedence as Python: ** binds tighter than a leading minus (-2**2 == -4), and 2**-1 works.
    function atom() {
      const t = take();
      if (t === "(") { const v = sum(); if (take() !== ")") throw new Error("bad"); return v; }
      if (t !== undefined && /^(\d|\.)/.test(t)) return Number(t);
      throw new Error("bad");
    }
    function power() {
      const b = atom();
      if (peek() === "**") { take(); const e = unary(); if (Math.abs(e) > 64) throw new Error("bad"); return b ** e; }
      return b;
    }
    function unary() {
      if (peek() === "-") { take(); return -unary(); }
      if (peek() === "+") { take(); return unary(); }
      return power();
    }
    function product() {
      let v = unary();
      while (["*", "/", "//", "%"].includes(peek())) {
        const op = take(), r = unary();
        if ((op === "/" || op === "//" || op === "%") && r === 0) throw new Error("bad");
        v = op === "*" ? v * r : op === "/" ? v / r : op === "//" ? Math.floor(v / r) : ((v % r) + r) % r;
      }
      return v;
    }
    function sum() {
      let v = product();
      while (peek() === "+" || peek() === "-") v = take() === "+" ? v + product() : v - product();
      return v;
    }
    const v = sum();
    if (k !== toks.length || !isFinite(v)) throw new Error("bad");
    return v;
  }

  function num(s) {
    const found = s.match(/-?\d[\d,]*(?:\.\d+)?|-?\.\d+/g) || [];
    if (found.length !== 1) return null;
    const n = Number(found[0].replace(/,/g, ""));
    return isFinite(n) ? n : null;
  }
  const S = (v, limit) => typeof v === "string" && v.trim().length > 0 && v.length <= limit;
  const close = (a, b) => Math.abs(a - b) <= Math.max(1e-6 * Math.max(Math.abs(a), Math.abs(b)), 1e-9);

  function visual(v, notes, n) {
    if (!v || typeof v !== "object") return null;
    const cap = S(v.caption, 140) ? v.caption : "";
    if (v.type === "bars") {
      const { labels, values } = v;
      if (Array.isArray(labels) && Array.isArray(values) && labels.length >= 2 && labels.length === values.length &&
          labels.length <= 6 && labels.every(x => S(x, 30)) &&
          values.every(x => typeof x === "number" && isFinite(x) && x >= 0))
        return { type: "bars", caption: cap, labels, values, unit: S(v.unit, 8) ? v.unit : "" };
    } else if (v.type === "flow") {
      const items = v.items;
      if (Array.isArray(items) && items.length >= 2 && items.length <= 5 && items.every(x => S(x, 40)))
        return { type: "flow", caption: cap, items };
    } else if (v.type === "code") {
      if (S(v.code, 600) && (v.code.match(/\n/g) || []).length < 12) return { type: "code", caption: cap, code: v.code.trimEnd() };
    }
    notes.push(`Step ${n}: dropped a picture that didn't make sense.`);
    return null;
  }

  function check(o, balanced = true) {
    const problems = [], notes = [];
    if (!o || typeof o !== "object" || Array.isArray(o)) return [null, ["The reply must be a lesson."]];
    const title = o.title;
    if (!S(title, 90)) problems.push("The LESSON: line (the title) is missing or longer than 60 characters.");
    const stepsIn = o.steps;
    if (!Array.isArray(stepsIn) || stepsIn.length < 4 || stepsIn.length > 16) {
      problems.push("A lesson needs 4 to 14 steps.");
      return [null, problems];
    }
    const steps = [];
    stepsIn.forEach((s, idx) => {
      const n = idx + 1;
      if (!s || typeof s !== "object") { problems.push(`Step ${n} is not an object.`); return; }
      if (!S(s.text, 700)) { problems.push(`Step ${n}: TEXT is missing or too long (max 350 characters).`); return; }
      const step = { title: S(s.title, 90) ? s.title.trim() : "", text: s.text.trim() };
      const vis = s.visual ? visual(s.visual, notes, n) : null;
      if (vis) step.visual = vis;
      if (s.ask !== undefined && s.ask !== null && s.ask !== "") {
        const choices = s.choices;
        let answer = s.answer;
        if (typeof answer === "string" && /^\s*\d+\s*$/.test(answer)) answer = parseInt(answer, 10);
        const ok = S(s.ask, 240) && Array.isArray(choices) && choices.length >= 2 && choices.length <= 3 &&
          choices.every(c => S(c, 160)) && new Set(choices.map(c => c.trim().toLowerCase())).size === choices.length &&
          Number.isInteger(answer) && answer >= 0 && answer < choices.length && S(s.reveal, 800);
        if (!ok) { problems.push(`Step ${n}: a question needs one RIGHT, one or two different WRONG choices, and a REVEAL.`); return; }
        if (s.calc) {
          let value = null;
          try { value = arithmetic(s.calc); } catch (e) { value = null; }
          if (value !== null) {
            const hits = choices.map((c, i) => [num(c), i]).filter(([x]) => x !== null && close(x, value)).map(([, i]) => i);
            if (hits.length === 1 && hits[0] !== answer) {
              notes.push(`Step ${n}: the answer key was wrong; corrected by recomputing ${s.calc}.`);
              answer = hits[0];
            } else if (hits.length !== 1) {
              problems.push(`Step ${n}: ${s.calc} = ${+value.toPrecision(6)}, which matches none of the choices.`);
              return;
            }
          }
        }
        Object.assign(step, {
          ask: s.ask.trim(), choices: choices.map(c => c.trim()), answer,
          hint: S(s.hint, 300) ? s.hint.trim() : "Look again at what the previous step showed.", reveal: s.reveal.trim(),
        });
      }
      steps.push(step);
    });
    const asked = steps.filter(s => "ask" in s).length;
    if (asked < 3) problems.push("Most steps should ask me something; fewer than 3 usable questions came through.");
    const lost = steps.length < 4 || steps.length < 0.75 * stepsIn.length;
    if (lost) problems.push(`Only ${steps.length} of ${stepsIn.length} steps were usable.`);
    if (lost || asked < 3 || !S(title, 90)) return [null, problems];
    const quality = qualityOf(steps);
    const takeaways = (o.takeaways || []).filter(t => S(t, 200)).map(t => t.trim()).slice(0, 5);
    const lesson = { title: title.trim(), summary: S(o.summary, 240) ? o.summary.trim() : "", steps, takeaways, notes: notes.concat(problems), quality };
    if (balanced) balance(lesson);
    return [lesson, problems];
  }

  const STOP = new Set(`this that with from have what when where which while there their they them then than into
only also because about would could should does make makes made just more most some each every other these those
your yours very much many such been being were will after before same like used using`.split(/\s+/));
  const words = s => new Set((s.toLowerCase().match(/[a-z0-9]+/g) || []).filter(w => w.length >= 4 && !STOP.has(w)));

  // Signs of a weak lesson that a fix would improve. Soft: the lesson still works without fixing them.
  function qualityOf(steps) {
    const out = [];
    if (steps.length < 6) out.push(`Only ${steps.length} steps: build the idea up over 7-10 steps instead of stating it.`);
    steps.forEach((s, idx) => {
      if (!s.choices) return;
      const n = idx + 1, right = s.choices[s.answer], wrong = s.choices.filter((_, i) => i !== s.answer);
      const longest = Math.max(...wrong.map(w => w.length));
      if (right.length >= 1.6 * longest && right.length - longest >= 20)
        out.push(`Step ${n}: the right choice is much longer and more detailed than the wrong one, which gives it away. Make them alike.`);
      const text = words(s.text), rw = words(right);
      if (rw.size >= 2) {
        const share = [...rw].filter(w => text.has(w)).length / rw.size;
        const other = Math.max(0, ...wrong.map(w => { const ww = words(w); return [...ww].filter(x => text.has(x)).length / Math.max(1, ww.size); }));
        if (share >= 0.6 && share - other >= 0.4) out.push(`Step ${n}: the TEXT already states the answer. Let me predict it instead.`);
      }
    });
    return out;
  }

  // Worth one fix round? Only when a lesson is too short or has two or more weak spots.
  function qualityIssues(made) {
    const issues = [];
    for (const l of made) {
      const q = l.quality || [];
      if (q.some(x => x.startsWith("Only ")) || q.length >= 2) issues.push(...q.map(x => made.length > 1 ? `"${l.title}": ${x}` : x));
    }
    return issues;
  }

  function balance(lesson) {
    // Deterministic shuffle so the right answer isn't always first.
    let h = 2166136261;
    for (const ch of JSON.stringify(lesson.steps)) h = Math.imul(h ^ ch.charCodeAt(0), 16777619) >>> 0;
    const rnd = () => (h = Math.imul(h ^ (h >>> 15), 2246822507) >>> 0, (h ^= h >>> 13) >>> 0) / 4294967296;
    for (const s of lesson.steps) {
      if (!s.choices) continue;
      const right = s.choices[s.answer];
      for (let i = s.choices.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [s.choices[i], s.choices[j]] = [s.choices[j], s.choices[i]]; }
      s.answer = s.choices.indexOf(right);
    }
  }

  function parse(body) {
    body = lines(body);
    let raws;
    if (body.trimStart().replace(/^`+/, "").replace(/^json/i, "").trimStart().startsWith("{")) {
      try { raws = [loads(body)]; } catch (e) { return { made: [], problems: [e.message[0].toUpperCase() + e.message.slice(1) + "."] }; }
    } else {
      raws = parseText(body);
      if (!raws.length) return { made: [], problems: ["I couldn't find any lesson: start each one with a LESSON: line."] };
    }
    const made = [], problems = [];
    for (const raw of raws) {
      const [l, probs] = check(raw);
      const name = raws.length > 1 && raw.title ? `"${raw.title}"` : "";
      if (l) made.push(l);
      else problems.push(...probs.map(p => name ? `${name}: ${p}` : p));
    }
    return { made, problems };
  }

  function fixRequest(token, problems, previous) {
    const parts = ["FIX REQUEST\nMy app checked the lesson below and found these problems:\n- " + problems.slice(0, 12).join("\n- ")];
    if (previous) parts.push("THE LESSON\n<lesson>\n" + previous.trim().slice(0, 30000) + "\n</lesson>");
    parts.push(`Send the whole corrected reply: ${token} alone on the first line, END-${token} alone on the last line, ` +
      "the same labelled lines in between (LESSON:, STEP:, TEXT:, ASK:, RIGHT:, WRONG:, HINT:, REVEAL:, ...). " +
      "Keep what was fine and fix only what's listed. Recheck every answer. Write the reply inside one code block.");
    return parts.join("\n\n");
  }

  function finish(lesson, source) {
    const d = new Date(), p = n => String(n).padStart(2, "0");
    lesson.id = Array.from({ length: 12 }, () => "0123456789abcdef"[Math.floor(Math.random() * 16)]).join("");
    lesson.created = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
    lesson.source = source;
    delete lesson.quality;
    return lesson;
  }

  const api = { extract, looksLikeReply, parseText, parse, check, arithmetic, fixRequest, finish, qualityIssues };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Lesson = api;
})(typeof window !== "undefined" ? window : globalThis);

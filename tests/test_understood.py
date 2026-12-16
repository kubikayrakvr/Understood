import hashlib
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from understood import changes, jobs, lesson, qr, scan, why
from understood.net import PhoneLink
from understood.state import State

USER_LIBRARY = Path(os.getenv("LOCALAPPDATA", "")) / "Understood" / "library.json"


def step(**kw):
    s = {"title": "Q", "text": "A small situation.", "ask": "Which?", "choices": ["Alpha", "Beta"],
         "answer": 0, "hint": "Look again.", "reveal": "Because."}
    s.update(kw)
    return s


def reply(steps, **kw):
    return json.dumps({"title": "Waiting for events", "summary": "s", "steps": steps,
                       "takeaways": ["one", "two"], **kw})


class LessonTests(unittest.TestCase):
    def test_good_lesson(self):
        steps = [step(ask=f"Q{i}?") for i in range(6)] + [{"title": "Look", "text": "Just read this."}]
        (l,), problems = lesson.parse(reply(steps))
        self.assertEqual(problems, [])
        self.assertEqual(len(l["steps"]), 7)
        self.assertNotIn("ask", l["steps"][-1])
        for s in l["steps"][:6]:
            self.assertEqual(s["choices"][s["answer"]], "Alpha")

    def test_markers_and_gemini_copy_damage(self):
        body = reply([step(ask=f"Q{i}?") for i in range(5)]).replace('"s"', '"a\\_b"') + ","
        clip = f"UABC123\n```json\n{body}\n```\nEND-UABC123"
        raw = lesson.extract(clip, "UABC123")
        (l,), _ = lesson.parse(raw)
        self.assertEqual(l["summary"], "a_b")
        self.assertIsNone(lesson.extract("just my request text", "UABC123"))

    def test_calc_corrects_key(self):
        steps = [step(ask=f"Q{i}?") for i in range(4)] + [
            step(ask="Fee?", choices=["76", "75"], answer=1, calc="380//5")]
        (l,), _ = lesson.parse(reply(steps))
        s = l["steps"][-1]
        self.assertEqual(s["choices"][s["answer"]], "76")
        self.assertTrue(any("corrected" in n for n in l["notes"]))

    def test_calc_reads_numbers_inside_words(self):
        # From a real Gemini reply: the choices carry units and words around the number.
        steps = [step(ask=f"Q{i}?") for i in range(4)] + [
            step(ask="Cups?", choices=["1 fresh cup", "8 fresh cups"], answer=0, calc="8 / 8"),
            step(ask="Checks?", choices=["Around 500 checks", "Around 2 checks"], answer=0, calc="1000 / 2")]
        (l,), problems = lesson.parse(reply(steps))
        self.assertEqual(problems, [])
        self.assertEqual(len(l["steps"]), 6)

    def test_broken_steps_ask_for_fix(self):
        steps = [step(ask=f"Q{i}?") for i in range(3)] + [step(choices=["Same", "same"]), step(answer=4)]
        made, problems = lesson.parse(reply(steps))
        self.assertEqual(made, [])                       # 3/5 usable is too few: ask Gemini to fix
        self.assertTrue(any("Step 4" in p for p in problems))
        self.assertIn("UX1", lesson.fix_request("UX1", problems))

    def test_bad_visual_dropped_not_fatal(self):
        steps = [step(ask=f"Q{i}?", visual={"type": "bars", "labels": ["a"], "values": [1, 2]}) for i in range(4)]
        (l,), _ = lesson.parse(reply(steps))
        self.assertNotIn("visual", l["steps"][0])

    def test_request_is_conceptual(self):
        r = lesson.request("UTOK", [("lab/main.asm", "new file", "L1  MOV AL, 1")], ["Polling"])
        self.assertTrue(r.startswith("Put UTOK"))
        self.assertIn("FILE lab/main.asm", r)
        self.assertIn("guided discovery", r)
        self.assertIn("Polling", r)

    @unittest.skipUnless(USER_LIBRARY.is_file(), "no earlier library on this machine")
    def test_old_lessons_convert(self):
        books = json.loads(USER_LIBRARY.read_text(encoding="utf8"))["books"]
        converted = [lesson.from_old_deck(b) for b in books if b.get("deck")]
        self.assertTrue(converted and all(c and len(c["steps"]) >= 3 for c in converted))


def text_lesson(title="Waiting for events", n=5, extra=""):
    steps = "".join(
        f"STEP: Question {i}?\nTEXT: The CPU checks a \"ready\" flag, then it's done.\n"
        f"ASK: Which one, {i}?\nRIGHT: The flag\nWRONG: The clock\nHINT: Look.\nREVEAL: Because \"ready\" means data.\n"
        for i in range(n))
    return f"LESSON: {title}\nSUMMARY: s\n{steps}{extra}TAKEAWAY: one\nTAKEAWAY: two\n"


class TextFormatTests(unittest.TestCase):
    def test_quotes_and_apostrophes_are_harmless(self):
        made, probs = lesson.parse(text_lesson())
        self.assertEqual(probs, [])
        s = made[0]["steps"][0]
        self.assertIn('"ready"', s["text"])
        self.assertEqual(s["choices"][s["answer"]], "The flag")

    def test_copy_button_markdown(self):
        md = "```\nUTOK\n" + text_lesson().replace("STEP:", "**STEP:**").replace("RIGHT:", "- RIGHT:") \
            .replace("The flag", "The \\_ready\\_ flag") + "END-UTOK\n```"
        made, probs = lesson.parse(lesson.extract(md, "UTOK"))
        s = made[0]["steps"][0]
        self.assertEqual(s["choices"][s["answer"]], "The _ready_ flag")
        self.assertEqual(len(made[0]["steps"]), 5)

    def test_several_lessons_and_one_broken(self):
        broken = "LESSON: Broken one\nSTEP: Only\nTEXT: one step\n"
        made, probs = lesson.parse(text_lesson("First") + text_lesson("Second") + broken)
        self.assertEqual([l["title"] for l in made], ["First", "Second"])
        self.assertTrue(probs and probs[0].startswith('"Broken one"'))

    def test_visuals_wrapped_lines_and_code(self):
        extra = ("STEP: Picture\nTEXT: Look at this\nand this wrapped line.\nBARS: Left = 25%; Straight = 65%; Right = 10%\n"
                 "CAPTION: Choices\nSTEP: Code\nCODE:\nIN  AL, DX\nSHR AL, 1\nCAPTION: the shift\n"
                 "TEXT: Here.\nSTEP: Flow\nTEXT: f\nFLOW: Sensor -> Flag -> CPU\n")
        made, _ = lesson.parse(text_lesson(extra=extra))
        steps = {s["title"]: s for s in made[0]["steps"]}
        self.assertEqual(steps["Picture"]["text"], "Look at this and this wrapped line.")
        self.assertEqual(steps["Picture"]["visual"]["values"], [25, 65, 10])
        self.assertEqual(steps["Picture"]["visual"]["unit"], "%")
        self.assertEqual(steps["Code"]["visual"]["code"], "IN  AL, DX\nSHR AL, 1")
        self.assertEqual(steps["Code"]["text"], "Here.")
        self.assertEqual(steps["Flow"]["visual"]["items"], ["Sensor", "Flag", "CPU"])

    def test_reply_without_markers_but_not_our_request(self):
        self.assertTrue(lesson.looks_like_reply(text_lesson()))
        req = lesson.request("UTOK", [("a/b.py", "new file", "L1  x = 1")], [])
        self.assertFalse(lesson.looks_like_reply(req))
        self.assertIsNone(lesson.extract(req, "UTOK"))

    def test_nothing_found(self):
        made, probs = lesson.parse("Sure! Here is an explanation of polling...")
        self.assertEqual(made, [])
        self.assertIn("LESSON:", probs[0])


FIXTURES = Path(__file__).parent / "fixtures"
REAL_REPLIES = {"gemini_single.txt": "UTEST1234", "gemini_two_lessons.txt": "UTEST5678", "gemini_calc_words.txt": "U843799E7",
                "gemini_series.txt": "U70B1C001", "gemini_plan.txt": "U70B1C001",
                "gemini_story.txt": "U70B1C001", "gemini_needless_calc.txt": "U6A5B234A"}


def py_summary(l):
    return {"title": l["title"], "summary": l["summary"], "takeaways": l["takeaways"], "topics": l["topics"],
            "story": [l.get("brief"), l.get("recap")], "answer": [l.get("plan"), l.get("known"), l.get("covers")], "notes": l["notes"],
            "quality": l["quality"],
            "steps": [{"title": s["title"], "text": s["text"], "visual": s.get("visual"), "ask": s.get("ask"),
                       "choices": sorted(s["choices"]) if "choices" in s else None,
                       "right": s["choices"][s["answer"]] if "choices" in s else None,
                       "hint": s.get("hint"), "reveal": s.get("reveal")} for s in l["steps"]]}


class RealReplyTests(unittest.TestCase):
    """Replies Gemini actually wrote, copied with its copy button."""

    def test_all_parse_cleanly(self):
        counts = {}
        for name, tok in REAL_REPLIES.items():
            made, probs = lesson.parse(lesson.extract((FIXTURES / name).read_bytes().decode("utf8"), tok))
            self.assertEqual(probs, [], name)
            counts[name] = len(made)
        self.assertEqual(counts["gemini_two_lessons.txt"], 2)
        self.assertEqual(counts["gemini_series.txt"], 3)

    def test_lessons_open_with_a_brief_and_end_with_a_recap(self):
        made, problems = lesson.parse(lesson.extract((FIXTURES / "gemini_story.txt").read_text(encoding="utf8"), "U70B1C001"))
        self.assertEqual((len(made), problems), (3, []))
        self.assertTrue(all(l["brief"].endswith(".") and l["recap"].endswith(".") and l["covers"] for l in made))
        again, _ = lesson.check(dict(made[0]), balance=False)
        self.assertEqual((again["brief"], again["recap"]), (made[0]["brief"], made[0]["recap"]))
        self.assertEqual(lesson._sentences("One two. Three four. Five six.", 22), "One two. Three four.")

    def test_reply_says_which_parts_of_the_answer_it_teaches(self):
        raw = (Path(__file__).parent / "fixtures" / "gemini_plan.txt").read_text(encoding="utf-8")
        made, problems = lesson.parse(lesson.extract(raw, "U70B1C001"))
        self.assertEqual((len(made), problems), (3, []))
        plan = made[0]["plan"]
        self.assertEqual((len(plan), made[0]["known"]), (7, plan[:4]))
        self.assertEqual([l["covers"] for l in made], [[plan[5]], [plan[4]], [plan[6]]])
        again, _ = lesson.check(dict(made[0]), balance=False)      # kept when the computer re-checks it
        self.assertEqual((again["plan"], again["covers"]), (plan, made[0]["covers"]))

    def test_series_keeps_its_order_and_brings_topics(self):
        made, _ = lesson.parse(lesson.extract((FIXTURES / "gemini_series.txt").read_text(encoding="utf8"), "U70B1C001"))
        self.assertTrue(all(len(l["topics"]) == 3 and len(l["steps"]) >= 6 for l in made))
        done = [lesson.finish(l, "", i) for i, l in enumerate(made)]
        self.assertEqual([l["title"] for l in sorted(done, key=lambda l: l["created"], reverse=True)],
                         [l["title"] for l in done])


@unittest.skipUnless(shutil.which("node"), "Node.js isn't installed")
class PhoneParityTests(unittest.TestCase):
    """The phone checks Gemini's replies with a JavaScript copy of lesson.py; both must agree."""

    def test_phone_and_computer_agree(self):
        raw = [(FIXTURES / n).read_bytes().decode("utf8") for n in REAL_REPLIES]   # line endings untouched
        bodies = [lesson.extract(r, tok) for r, tok in zip(raw, REAL_REPLIES.values())]
        bodies += [r.replace("\r\r\n", "\r") for r in raw]   # old-Mac line ends, markers included
        bodies += [text_lesson(), text_lesson("First") + text_lesson("Second") + "LESSON: Broken\nSTEP: x\nTEXT: y\n",
                   text_lesson(extra="STEP: Picture\nTEXT: Look\nwrapped.\nBARS: A = 25%; B = 1,000; C = 2.5\nCAPTION: c\n"
                                     "STEP: Code\nCODE:\nIN  AL, DX\n\nSHR AL, 1\nCAPTION: s\nTEXT: Here.\n"
                                     "STEP: F\nTEXT: f\nFLOW: A -> B → C\n"),
                   "```\n" + text_lesson().replace("STEP:", "**STEP:**").replace("RIGHT:", "- RIGHT:")
                   .replace("The flag", "The \\_ready\\_ flag") + "```",
                   text_lesson(extra="STEP: M\nTEXT: Here $x\\_k = \\{1\\}$, \\(a^2\\) and \\[0\\] for $5 or **$y_1$ b**.\n"),
                   text_lesson(extra="STEP: N\nTEXT: t\nASK: How many?\nRIGHT: about 76 ms\nWRONG: 75 ms\nREVEAL: r\nCALC: 380//5\n"),
                   text_lesson(extra="STEP: Bad\nTEXT: t\nASK: How many?\nRIGHT: 3\nWRONG: 4\nREVEAL: r\nCALC: 2+2+2\n"),
                   text_lesson(n=2), "Sure! Here's an explanation.", reply([step(ask=f"Q{i}?") for i in range(5)]),
                   text_lesson().replace("RIGHT: The flag\n", "", 1)]
        noted = lesson.request("UTOK", [("a/b.py", "", "L1  x = 1"), ("a/c.py", "", "L1  y = 1")], [],
                               notes="[b.py]\nI asked: one\nThe agent said: two\n[c.py]\nThe agent said: three")
        exprs = ["3*(8-2)", "-2**2", "2**-1", "7//2", "-7//2", "-7 % 3", "1/0", "2**100", "import os", "(1+2", "1e3/4",
                 "380 // 5", "2 ×3", "8 ÷ 4", "--3", ".5*4"]
        req = lesson.request("UTOK", [("a/b.py", "new file", "L1  x = 1")], [])
        extracts = [[req, "UTOK"], ["noise\n**UTOK**\nLESSON: x\n`END-UTOK`\n", "UTOK"],
                    [lesson.fix_request("UTOK", ["p"], text_lesson()), "UTOK"], [text_lesson(), "UTOK"],
                    [text_lesson().replace("\n", "\r"), "UTOK"], ["X\r\nUTOK\r\n" + text_lesson() + "END-UTOK\r\n", "UTOK"]]
        marks = [code_marks(), notebook_marks()]
        out = subprocess.run(["node", str(Path(__file__).parent / "js_parity.js")],
                             input=json.dumps({"bodies": bodies, "exprs": exprs, "extracts": extracts, "marks": marks, "noted": [[noted, ["b.py"]]]}),
                             capture_output=True, text=True, encoding="utf8", check=True)
        js = json.loads(out.stdout)
        self.assertGreaterEqual(sum(len(x["made"]) for x in js["lessons"]), 10)   # not vacuous
        for b, got in zip(bodies, js["lessons"]):
            made, probs = lesson.parse(b)
            self.assertEqual(got["problems"], probs, b[:60])
            self.assertEqual(got["made"], [py_summary(l) for l in made], b[:60])
            self.assertEqual(got["fix"], lesson.quality_issues(made), b[:60])
        for e, got in zip(exprs, js["exprs"]):
            try:
                want = lesson.arithmetic(e)
            except (ValueError, ZeroDivisionError, OverflowError, SyntaxError, RecursionError):
                want = None
            if want is None or got is None:
                self.assertEqual(got, want, e)
            else:
                self.assertAlmostEqual(got, want, msg=e)
        made, _ = lesson.parse(marks[0][0])
        lesson.mark_code(made, marks[0][1])
        # What my agent said can be read, trimmed to the files that stay, or left out entirely.
        text, some, none = js["noted"][0]
        self.assertEqual(text, "[b.py]\nI asked: one\nThe agent said: two\n[c.py]\nThe agent said: three")
        self.assertIn("<notes>\n[b.py]\nI asked: one\nThe agent said: two\n</notes>\n\nFILE a/b.py", some)
        self.assertEqual(none, lesson.request("UTOK", [("a/b.py", "", "L1  x = 1"), ("a/c.py", "", "L1  y = 1")], []))
        self.assertEqual(js["said"], {"got": ["the bowl"], "missing": ["limits"], "wrong": [], "better": "So it rolls down."})
        self.assertIsNone(js["nothing"])
        self.assertEqual(js["translation"], {"all": True, "answers": True, "alike": None, "half": None, "asked": True,
                                             "last": ["LANGUAGE", "HOW MUCH TO WRITE"]})
        self.assertEqual(js["pdf"]["text"], "\n\n".join(f"Big idea {n}\nThe filter combines two guesses into one.\nA new column starts here and x k ends." for n in (1, 2)))
        self.assertEqual(js["pdf"]["ranges"], [[12, 20], [7, 7], [40, 40], [3, 9], None])
        self.assertFalse(js["pdf"]["scan"])
        self.assertEqual(js["shared"], {"kinds": ["topic", "text", "url", "text"], "marked": "the gain weighs both",
                                        "paper": [f"https://arxiv.org/{k}/1706.03762v7" for k in ("html", "pdf", "abs")],
                                        "plain": ["https://a.org/x"], "cut": [False, True, True], "refs": False,
                                        "closed": 2, "focus": True, "last": True})
        self.assertEqual(js["math"], {"inline": [0, 2, 0, 0, 0], "safe": False, "latex": [True, True, False, False],
                                      "cut": [[1, False, False], [1, False, False]]})
        self.assertEqual(js["marked"][0], [[s.get("visual", {}).get("where") for s in l["steps"]] for l in made])
        made, _ = lesson.parse(marks[1][0])
        lesson.mark_code(made, marks[1][1])
        self.assertEqual(js["marked"][1], [[s.get("visual", {}).get("where") for s in l["steps"]] for l in made])
        # The phone writes its own follow-up requests with the same teaching instructions.
        self.assertEqual(js["prompt"].pop("who"), [lesson.who(), lesson.who("I study biology")])
        swapped = js["prompt"].pop("swapped")
        self.assertIn(lesson.who("I study biology") + "\n\nHOW TO TEACH", swapped)
        self.assertNotIn("kites", swapped)
        self.assertEqual(js["prompt"], {"LEARNER": lesson.LEARNER, "METHOD": lesson.METHOD, "FORMAT": lesson.FORMAT})
        self.assertIsNone(lesson.extract(js["topic"], "UFOLLOW1"))
        self.assertFalse(lesson.looks_like_reply(js["topic"]))
        self.assertIn("Kalman filters", js["topic"])
        for req in js["followup"]:
            self.assertIsNone(lesson.extract(req, "UFOLLOW1"))      # never mistaken for Gemini's reply
            self.assertFalse(lesson.looks_like_reply(req))
            self.assertIn("(I struggled here)", req)
            self.assertIn("IN PARTICULAR\nthe timing part", req)
        self.assertIn("next idea", js["followup"][0])
        self.assertIn("different angle", js["followup"][1])
        for (clip, tok), (body, looks) in zip(extracts, js["extracts"]):
            self.assertEqual(body, lesson.extract(clip, tok))
            self.assertEqual(looks, lesson.looks_like_reply(clip))


def code_marks():
    """A reply that shows one real snippet (re-indented, comment changed) and one invented one, and its request."""
    req = lesson.request("UTOK", [("a/other.py", "new file", "L1  nothing = here()"),
                                  ("a/loop.py", "changed around line 9", "L8  def run(x):\nL9      while not ready(x):  # spin\nL10          sleep(0.1)")], [])
    body = text_lesson(n=6, extra="STEP: Real\nTEXT: t\nCODE:\n    while not ready(x):\n\n        sleep(0.1)  # wait\n"
                                  "STEP: Made up\nTEXT: t\nCODE:\nwhile True:\n    poll_everything()\n")
    return [body, req]


def notebook_marks():
    req = lesson.request("UTOK", [("a/train.ipynb", "changed around cell 3",
                                   "# %% cell 1\nL2  import torch\n# %% cell 3\nL7  loss = kl(p, q)\nL8  loss.backward()")], [])
    return [text_lesson(n=6, extra="STEP: Real\nTEXT: t\nCODE:\nloss = kl(p, q)\nloss.backward()\n"), req]


class CodePartTests(unittest.TestCase):
    def test_notebook_snippets_name_their_cell(self):
        body, req = notebook_marks()
        (l,), _ = lesson.parse(body)
        lesson.mark_code([l], req)
        self.assertEqual(l["steps"][-1]["visual"]["where"], "train.ipynb, cell 3")
        self.assertIn("(changed around cell 3; a notebook:", req)

    def test_snippets_are_traced_to_my_file_or_flagged(self):
        body, req = code_marks()
        (l,), _ = lesson.parse(body)
        lesson.mark_code([l], req)
        real, fake = l["steps"][-2]["visual"], l["steps"][-1]["visual"]
        self.assertEqual(real["where"], "loop.py, line 9")
        self.assertEqual(real["code"], "while not ready(x):\n    sleep(0.1)  # wait")
        self.assertEqual(fake["where"], lesson.NOT_EXACT)
        again, _ = lesson.check(l, balance=False)                  # survives the trip back to the computer
        self.assertEqual(again["steps"][-2]["visual"]["where"], "loop.py, line 9")

    def test_code_requests_end_with_the_code_part_and_size(self):
        for kw, srcs in (({}, 1), ({}, 2), ({"older": True}, 1)):
            req = lesson.request("UTOK", [(f"a/{i}.py", "", "L1  x = 1") for i in range(srcs)], [], **kw)
            self.assertIn("FROM THE IDEA TO MY CODE", req)
            self.assertGreater(req.index("HOW MUCH TO WRITE"), req.rindex("</source>"))


class QualityTests(unittest.TestCase):
    def test_one_good_lesson_saves_the_trip(self):
        made, _ = lesson.parse(text_lesson("Thin", n=5) + text_lesson("Full", n=7))
        self.assertEqual(lesson.quality_issues(made), [])
        self.assertTrue(lesson.quality_issues(made[:1]))

    def test_long_right_answer_and_giveaway_are_flagged(self):
        long_right = text_lesson(n=7).replace("RIGHT: The flag", "RIGHT: The flag, because the device sets it only after the data is latched", 2)
        (l,), _ = lesson.parse(long_right)
        self.assertEqual(sum("much longer" in q for q in l["quality"]), 2)
        self.assertTrue(lesson.quality_issues([l]))          # two weak spots: worth a fix

    def test_one_small_issue_is_not_worth_a_round_trip(self):
        one = text_lesson(n=7).replace("RIGHT: The flag", "RIGHT: The flag, because the device sets it only after the data is latched", 1)
        (l,), _ = lesson.parse(one)
        self.assertEqual(len(l["quality"]), 1)
        self.assertEqual(lesson.quality_issues([l]), [])

    def test_short_lesson_is_worth_a_fix(self):
        (l,), _ = lesson.parse(text_lesson(n=5))
        self.assertTrue(lesson.quality_issues([l])[0].startswith("Only 5 steps"))


class AgentNotesTests(unittest.TestCase):
    """What's taken from my coding agents' chats: only talk around edits to the file, without private parts."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.file = self.home / "code" / "ring.py"
        self.cand = mock.Mock(path=str(self.file), label="code/ring.py", file=mock.Mock(mtime=time.time()))

    def log(self, where, rows):
        f = self.home / where
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n", encoding="utf-8")

    @staticmethod
    def claude(kind, content, **kw):
        return {"type": kind, "timestamp": "2026-12-15T10:00:00Z", "message": {"role": kind, "content": content}, **kw}

    def test_claude_code(self):
        text = lambda s: [{"type": "text", "text": s}]
        edit = lambda p: [{"type": "tool_use", "name": "Edit", "input": {"file_path": str(p)}}]
        self.log(".claude/projects/x/a.jsonl", [
            self.claude("user", text("My landlord called about the rent, what do I say to them?")),
            self.claude("assistant", text("Tell them you'll pay on Friday because the bank is closed.")),
            self.claude("user", text("<system-reminder>secret things</system-reminder>Make the buffer stop losing samples, please")),
            self.claude("assistant", edit(self.file)),
            self.claude("user", [{"type": "tool_result", "content": "ok"}]),
            self.claude("assistant", text("Done. I used a ring buffer instead of a list, because a list grows without end. "
                                          "Mail bob@example.com about it because he asked. The password is hunter2 because reasons.")),
            self.claude("user", text("Now change the other file so that it matches")),
            self.claude("assistant", edit(self.home / "code" / "other.py")),
            self.claude("assistant", text("Changed the other file because you asked."))])
        got = why.notes([self.cand], self.home)
        self.assertEqual(got, "[ring.py]\nI asked: Make the buffer stop losing samples, please\n"
                              "The agent said: Done. I used a ring buffer instead of a list, because a list grows without end.")

    def test_codex(self):
        item = lambda **p: {"type": "response_item", "timestamp": "2026-12-15T10:00:00Z", "payload": p}
        self.log(".codex/sessions/2026/12/15/r.jsonl", [
            {"type": "session_meta", "payload": {"cwd": str(self.home / "code")}},
            item(type="message", role="user", content=[{"type": "input_text", "text": "Keep only the newest readings in memory"}]),
            item(type="custom_tool_call", name="exec", input="*** Begin Patch\n*** Update File: ring.py\n+x = 1\n*** End Patch"),
            item(type="message", role="assistant", content=[{"type": "output_text", "text":
                 "I overwrite the oldest reading, so that memory stays constant however long it runs. That is the whole change."}])])
        self.assertIn("The agent said: I overwrite the oldest reading, so that memory stays constant", why.notes([self.cand], self.home))

    def test_looking_is_not_changing(self):
        cmd = lambda c: [{"type": "tool_use", "name": "Bash", "input": {"command": c}}]
        said = [{"type": "text", "text": "It loses samples because the index wraps too early, so the newest one is overwritten first."}]
        for command, hit in (("cat code/ring.py", False), ("sed -i s/a/b/ code/ring.py", True), ("sed -i s/a/b/ code/spring.py", False)):
            self.log(".claude/projects/x/a.jsonl", [self.claude("user", "Why does the buffer lose samples?"),
                                                    self.claude("assistant", cmd(command)), self.claude("assistant", said)])
            self.assertEqual(bool(why.notes([self.cand], self.home)), hit, command)

    def test_private_parts_are_dropped(self):
        for s in ("Call +90 532 123 45 67.", "It runs on 192.168.1.20.", "Use key AKIA1234567890ABCDEFGH12.", "See https://x.y/z.",
                  "My student id is 20190012.", "Ada wants it."):
            with mock.patch("understood.why._my_names", return_value="Ada|Lovelace"):
                self.assertEqual(why.clean(s + " Fine.", 300), "Fine.", s)
        self.assertEqual(why.clean(r"Look at C:\Users\me\One Drive - Uni\x\net.py now.", 300), "Look at net.py now.")

    def test_off_unless_switched_on(self):
        state = mock.Mock(d={"agent_notes": False})
        with mock.patch("understood.why.notes", return_value="x") as notes:
            self.assertEqual((jobs.agent_notes(state, []), notes.called), ("", False))
            state.d["agent_notes"] = True
            self.assertEqual(jobs.agent_notes(state, []), "x")


class ChangeTests(unittest.TestCase):
    def test_candidates_and_taught(self):
        with tempfile.TemporaryDirectory() as d:
            st = State(Path(d, "data"))
            ws = Path(d, "ws")
            ws.mkdir()
            (ws / "a.py").write_text("\n".join(f"x{i} = {i}" for i in range(20)))
            (ws / "tiny.py").write_text("x = 1\n")
            c = changes.candidates([str(ws)], st.d["taught"])
            self.assertEqual([x.label for x in c], ["ws/a.py"])
            changes.mark_taught(st, c[0])
            self.assertEqual(changes.candidates([str(ws)], st.d["taught"]), [])
            text = (ws / "a.py").read_text().replace("x5 = 5", "x5 = 50\ny = 1\nz = 2")
            (ws / "a.py").write_text(text)
            c = changes.candidates([str(ws)], st.d["taught"])
            self.assertEqual(c[0].first_change, 5)
            self.assertFalse(c[0].is_new)

    def notebook(self, path, cells, output="x", count=1):
        path.write_text(json.dumps({"nbformat": 4, "metadata": {}, "cells": [
            {"cell_type": k, "source": s.splitlines(True), **({"outputs": [{"text": output}], "execution_count": count}
                                                             if k == "code" else {})} for k, s in cells]}), encoding="utf-8")

    def test_notebooks_are_read_as_code_and_notes(self):
        with tempfile.TemporaryDirectory() as d:
            nb, taught = Path(d, "train.ipynb"), {}
            cells = [("markdown", "## Why KL\n![p](data:image/png;base64,AAAA)"), ("code", "import torch\nlr = 3e-4"),
                     ("code", "login('hf_" + "a" * 30 + "')\nloss = kl(p, q)")]
            self.notebook(nb, cells, output="OUTPUT" * 100_000)           # bigger than a code file may be
            (c,) = changes.candidates([d], taught)
            ((_, note, src),) = changes.bundle([c])
            self.assertEqual(note, "new file")
            self.assertEqual(src, "# %% cell 1\nL2  # ## Why KL\nL3  # ![p]()\n# %% cell 2\nL5  import torch\nL6  lr = 3e-4\n"
                                  "# %% cell 3\nL8  login('<redacted>')\nL9  loss = kl(p, q)")
            taught[c.path] = {"hash": c.file.digest, "source": c.file.text}
            self.notebook(nb, cells, output="other output", count=9)      # only ran it again
            self.assertEqual(changes.candidates([d], taught), [])
            self.notebook(nb, cells[:2] + [("code", "a = 1\nb = 2\nc = 3")] + cells[2:])
            (c,) = changes.candidates([d], taught)
            self.assertEqual(changes.bundle([c])[0][1], "changed around cell 3")
            nb.write_text("{broken", encoding="utf-8")
            self.assertEqual(changes.candidates([d], {}), [])

    def test_ros_files(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d, "ws")
            for rel in ("src/car/msg/State.msg", "src/car/launch/car.launch.xml", "src/car/urdf/car.urdf.xacro",
                        "src/car/package.xml", "install/car/share/car/urdf/car.urdf.xacro", "devel/include/State.h"):
                p = ws / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("\n".join(f"float64 v{i}" for i in range(9)))
            (ws / "install" / "COLCON_IGNORE").touch()
            (ws / "devel" / ".catkin").touch()
            names = [Path(c.label).name for c in changes.candidates([str(ws)], {})]
            self.assertEqual(sorted(names[:2]) + names[2:], ["car.launch.xml", "car.urdf.xacro", "State.msg"])
            shutil.rmtree(ws / "src/car/launch")
            shutil.rmtree(ws / "src/car/urdf")
            self.assertEqual(changes.candidates([str(ws)], {}), [])       # a message alone isn't worth a lesson

    def test_decimals_are_not_ids(self):
        rows = list(scan.clean_lines('<inertia ixx="0.00012345678"/>\nid = 24011079'))
        self.assertEqual(rows, [(1, '<inertia ixx="0.00012345678"/>'), (2, "id = <number>")])

    def test_secrets_are_redacted_and_the_code_stays(self):
        cases = {
            'TOKEN = "ya29.a0AfH6SMBx1234567890abcdef"': 'TOKEN = "<redacted>"',
            'auth_token = "abcd1234efgh5678ijkl"': 'auth_token = "<redacted>"',
            'pwd = "MyPa55word!"': 'pwd = "<redacted>"',
            'headers = {"Authorization": "Basic dXNlcjpwYXNz"}': 'headers = {"Authorization": "Basic <redacted>"}',
            'hook = "https://hooks.slack.com/services/T000/B000/XXXXXXXX"': 'hook = "https://hooks.slack.com/<redacted>"',
            'sifre = "gizli123"': 'sifre = "<redacted>"',
            '\u015fifre = "gizli123"': '\u015fifre = "<redacted>"',
            'parola: "Ankara06!"': 'parola: "<redacted>"',
            'export DB_PASSWORD=hunter2': 'export DB_PASSWORD=<redacted>',
            'login(password="hunter2")': 'login(password="<redacted>")',
            'config["password"] = "hunter2"': 'config["password"] = "<redacted>"',
            'url = "postgres://admin:hunter2@db.example.com/prod"': 'url = "postgres://<redacted>@db.example.com/prod"',
            'stripe.api_key = "sk_' 'live_51HabcdefghijklmnopqrstuvwX"': 'stripe.api_key = "<redacted>"',
            'login("hf_abcdefghijklmnopqrstuvwxyz")': 'login("<redacted>")',
            'mail = "ada@example.com"': 'mail = "<email>"',
            # Nothing secret here: these stay as they are, so the lesson can still explain them.
            'client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])': None,
            'headers = {"Authorization": f"Bearer {token}"}': None,
            'if password == stored_password:': None,
            'token = get_token()': None,
            'f(password=password)': None,
        }
        for line, want in cases.items():
            self.assertEqual(dict(scan.clean_lines(line)), {1: want or line}, line)

    def test_private_key_blocks_are_dropped(self):
        text = "a = 1\n-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA\n-----END RSA PRIVATE KEY-----\nb = 2"
        self.assertEqual([l for _, l in scan.clean_lines(text)], ["a = 1", "b = 2"])

    def test_bundle_shares_budget(self):
        with tempfile.TemporaryDirectory() as d:
            for i in range(8):
                Path(d, f"f{i}.py").write_text("\n".join(f"v{i}_{k} = {k} * 2" for k in range(600)))
            cands = changes.candidates([d], {})
            parts = changes.bundle(cands)
            self.assertEqual(len(parts), 6)
            self.assertLessEqual(sum(len(s) for _, _, s in parts), 37_000)

    def test_redaction_still_applies(self):
        lines = dict(scan.clean_lines("MOV AL, 5 ; ogrenci no 24011079\nMOV BL, 6", asm=True))
        self.assertEqual(lines[1], "MOV AL, 5")


def free_port(kind=socket.SOCK_STREAM):
    s = socket.socket(socket.AF_INET, kind)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class PhoneLinkTests(unittest.TestCase):
    """Plays the phone's side of the protocol against the real desktop server."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.state = State(Path(cls.tmp.name))
        cls.state.add_lesson(lesson.finish(lesson.parse(reply([step(ask=f"Q{i}?") for i in range(4)]))[0][0], "ws/a.py"))
        cls.decision = True
        cls.port, cls.udp = free_port(), free_port(socket.SOCK_DGRAM)
        cls.link = PhoneLink(cls.state, lambda name: cls.decision, port=cls.port, discovery_port=cls.udp)
        cls.link.start()
        time.sleep(0.2)

    @classmethod
    def tearDownClass(cls):
        cls.link.stop()
        cls.tmp.cleanup()

    def http(self, method, path, token=None, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None)
        if token:
            req.add_header("Authorization", "Bearer " + token)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, None

    def test_discovery(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(2)
        s.sendto(b"UNDERSTOOD?", ("127.0.0.1", self.udp))
        data, _ = s.recvfrom(512)
        s.close()
        hello = json.loads(data)
        self.assertEqual(hello["app"], "understood")
        self.assertEqual(hello["id"], self.state.d["id"])

    def test_pair_then_pick_up(self):
        self.assertEqual(self.http("GET", "/lessons")[0], 401)
        code, r = self.http("POST", "/pair", body={"device": "Test Phone"})
        self.assertEqual(code, 200)
        code, r = self.http("GET", "/lessons", token=r["token"])
        self.assertEqual(code, 200)
        self.assertEqual(len(r["lessons"]), 1)
        dev = next(d for d in self.state.d["devices"].values() if d["name"] == "Test Phone")
        self.assertIsNotNone(dev["last_sync"])

    def test_phone_makes_lessons_from_prepared_request(self):
        ws = Path(self.tmp.name, "ws")
        ws.mkdir(exist_ok=True)
        (ws / "loop.py").write_text("\n".join(f"while not ready_{i}():\n    pass" for i in range(10)))
        self.state.d["folders"] = [str(ws)]
        code, r = self.http("POST", "/pair", body={"device": "Bus Phone"})
        tok = r["token"]
        _, first = self.http("GET", "/lessons", token=tok)
        job = first["job"]
        self.assertEqual(job["files"], ["ws/loop.py"])
        self.assertTrue(job["request"].startswith(f"Put {job['token']} alone"))
        self.assertEqual(self.http("GET", "/lessons", token=tok)[1]["job"]["token"], job["token"])   # stable

        # On the bus: the phone's own checker made this; it comes back once on Wi-Fi.
        (made,), _ = lesson.parse(text_lesson("Waiting on a ready flag"))
        made = lesson.finish(made, "ws/loop.py")
        junk = {"id": "x", "title": "Junk", "steps": []}
        self.assertEqual(self.http("POST", "/made", body={"token": job["token"], "lessons": [made, junk]})[0], 401)
        code, r = self.http("POST", "/made", token=tok, body={"token": job["token"], "lessons": [made, junk]})
        self.assertEqual(r["saved"], [made["id"]])
        stored = json.loads((self.state.lessons_dir / f"{made['id']}.json").read_text(encoding="utf8"))
        self.assertEqual(stored["steps"][0]["choices"], made["steps"][0]["choices"])   # phone's order kept
        self.assertEqual(stored["made_on"], "phone")
        self.assertIn(str(ws / "loop.py"), self.state.d["taught"])

        _, after = self.http("GET", "/lessons", token=tok)
        self.assertIsNone(after["job"])                       # nothing left to learn from
        self.assertIn(made["id"], [l["id"] for l in after["lessons"]])
        # Sending again (phone retried after a dropped connection) doesn't duplicate.
        self.http("POST", "/made", token=tok, body={"token": job["token"], "lessons": [made]})
        self.assertEqual(sum(l["id"] == made["id"] for l in self.state.lessons()), 1)
        self.state.d["folders"] = []

    def test_feedback_shapes_requests_and_skip_drops_code(self):
        ws = Path(self.tmp.name, "ws2")
        ws.mkdir(exist_ok=True)
        (ws / "isr.c").write_text("\n".join(f"void isr_{i}(void) {{ flag = 1; }}" for i in range(10)))
        self.state.d["folders"] = [str(ws)]
        tok = self.http("POST", "/pair", body={"device": "Feedback Phone"})[1]["token"]
        items = [{"lesson": "Interrupts", "step": "Why keep the handler short?", "kind": "confusing"},
                 {"lesson": "x", "step": "y", "kind": "rude"}]
        self.assertEqual(self.http("POST", "/feedback", body={"items": items})[0], 401)
        self.assertEqual(self.http("POST", "/feedback", token=tok, body={"items": items})[1]["saved"], 1)
        _, r = self.http("GET", "/lessons", token=tok)
        self.assertIn('Confusing: "Why keep the handler short?"', r["job"]["request"])
        self.assertIsInstance(r["app_version"], int)

        self.assertFalse(self.http("POST", "/skip", token=tok, body={"token": "UNOPE"})[1]["ok"])
        self.assertTrue(self.http("POST", "/skip", token=tok, body={"token": r["job"]["token"]})[1]["ok"])
        self.assertIsNone(self.http("GET", "/lessons", token=tok)[1]["job"])
        self.assertIn(str(ws / "isr.c"), self.state.d["taught"])
        self.state.d["folders"] = []

    def test_older_code_is_offered_until_taught(self):
        ws = Path(self.tmp.name, "old")
        (ws / "copy").mkdir(parents=True, exist_ok=True)
        body = "\n".join(f"gain_{i} = error * {i}" for i in range(60))
        for rel in ("pid.py", "copy/pid.py", "test_pid.py"):
            (ws / rel).write_text(body)
            os.utime(ws / rel, (time.time() - 200 * 86400,) * 2)
        self.state.d["folders"] = [str(ws)]
        tok = self.http("POST", "/pair", body={"device": "Curious Phone"})[1]["token"]
        _, r = self.http("GET", "/lessons", token=tok)
        self.assertIsNone(r["job"])                       # nothing changed lately...
        self.assertEqual(len(r["explore"]), 1)            # ...but one old file; its copy and the test don't count
        offer = r["explore"][0]
        self.assertEqual(self.http("GET", "/lessons", token=tok)[1]["explore"], [offer])   # stable
        with mock.patch("understood.jobs.WORDING", "newer"):      # better instructions: written again...
            self.assertNotEqual(self.http("GET", "/lessons", token=tok)[1]["explore"][0]["token"], offer["token"])
        self.state.d["about"] = "I study biology"
        _, r = self.http("GET", "/lessons", token=tok)
        self.assertEqual(r["about"], "I study biology")
        self.assertIn("WHO I AM\nI study biology. I let", r["explore"][0]["request"])
        self.state.d["about"] = ""
        # ...while a reply to the old one, already on its way, still counts
        (made,), _ = lesson.parse(text_lesson("Why errors fade"))
        self.http("POST", "/made", token=tok, body={"token": offer["token"],
                  "lessons": [{**lesson.finish(made, "old/pid.py"), "series": " Control\n loops ", "lang": "tr"}]})
        self.assertEqual([l.get("lang") for l in self.state.lessons() if l["id"] == made["id"]], ["tr"])
        self.assertEqual([l.get("series") for l in self.state.lessons() if l["id"] == made["id"]], ["Control loops"])
        self.assertEqual(self.http("GET", "/lessons", token=tok)[1]["explore"], [])
        self.state.remove_lesson(made["id"])
        self.state.d["folders"] = []

    def test_phone_removes_a_lesson(self):
        (made,), _ = lesson.parse(text_lesson("To be removed"))
        made = lesson.finish(made, "ws/x.py")
        self.state.add_lesson(made)
        tok = self.http("POST", "/pair", body={"device": "Tidy Phone"})[1]["token"]
        self.assertEqual(self.http("POST", "/remove", body={"ids": [made["id"]]})[0], 401)
        _, r = self.http("POST", "/remove", token=tok, body={"ids": [made["id"], "nope", "../understood"]})
        self.assertEqual(r["removed"], [made["id"]])
        self.assertNotIn(made["id"], [l["id"] for l in self.http("GET", "/lessons", token=tok)[1]["lessons"]])
        self.assertTrue((self.state.base / "removed" / f"{made['id']}.json").is_file())   # kept aside

    def test_serves_phone_app(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/app", timeout=5) as r:
            body = r.read()
            self.assertEqual(r.headers["Content-Type"], "application/vnd.android.package-archive")
        self.assertTrue(body.startswith(b"PK"))

    def test_declined(self):
        type(self).decision = False
        try:
            self.assertEqual(self.http("POST", "/pair", body={"device": "Stranger"})[0], 403)
        finally:
            type(self).decision = True


class QrTests(unittest.TestCase):
    """The install address as a QR code on the computer's Phone screen."""
    URL = "http://192.168.1.20:47820/app"

    def test_size_grows_with_the_text_and_stops_at_version_6(self):
        self.assertEqual(len(qr.make("a" * 14)), 21)
        self.assertEqual(len(qr.make("a" * 15)), 25)
        self.assertEqual(len(qr.make(self.URL)), 29)
        self.assertEqual(len(qr.make("a" * 106)), 41)
        self.assertIsNone(qr.make("a" * 107))

    def test_finders_timing_and_dark_module(self):
        m = qr.make(self.URL)
        n = len(m)
        ring = [[r in (0, 6) or c in (0, 6) or (2 <= r <= 4 and 2 <= c <= 4) for c in range(7)] for r in range(7)]
        for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):
            self.assertEqual([row[c0:c0 + 7] for row in m[r0:r0 + 7]], ring)
        self.assertEqual([m[6][i] for i in range(8, n - 8)], [i % 2 == 0 for i in range(8, n - 8)])
        self.assertTrue(m[n - 8][8])

    def test_format_info_says_level_m_and_both_copies_agree(self):
        m = qr.make(self.URL)
        n = len(m)
        first = [m[i][8] for i in range(6)] + [m[7][8], m[8][8], m[8][7]] + [m[8][14 - i] for i in range(9, 15)]
        second = [m[8][n - 1 - i] for i in range(8)] + [m[n - 15 + i][8] for i in range(8, 15)]
        self.assertEqual(first, second)
        bits = sum(b << i for i, b in enumerate(first)) ^ 0x5412
        self.assertEqual(bits >> 13, 0b00)   # level M
        self.assertEqual(bits, qr._format_bits(bits >> 10 & 7) ^ 0x5412)

    def test_error_correction_checks_out(self):
        for text in (self.URL, "b" * 60, "c" * 100):   # one, two and four blocks
            version = len(qr.make(text)) // 4 - 4
            ecn, dn, blocks = qr._BLOCKS[version]
            words = qr._codewords(text.encode(), version)
            data, ecs = words[:dn * blocks], words[dn * blocks:]
            for b in range(blocks):
                block = data[b::blocks] + ecs[b::blocks]
                for i in range(ecn):   # every root of the generator is a root of the codeword
                    acc = 0
                    for w in block:
                        acc = qr._mul(acc, qr._EXP[i]) ^ w
                    self.assertEqual(acc, 0, (text[:10], b, i))

    def test_known_code(self):
        # this exact grid was read back correctly by a QR scanner (zbar) when the change was made
        bits = "".join("1" if x else "0" for row in qr.make(self.URL) for x in row)
        self.assertEqual(hashlib.sha256(bits.encode()).hexdigest(),
                         "f2e39af1f3f796709a7a618a8a0d525078aecb44a21a1f7cc24b9681f675c680")


class PickedUpTests(unittest.TestCase):
    """The computer only says a lesson is on the phone once a phone has fetched it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = State(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def made(self, ago_s, **kw):
        return {"created": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - ago_s)), **kw}

    def test_waiting_until_a_phone_syncs(self):
        new = self.made(0)
        self.assertFalse(self.s.picked_up(new))   # no phone at all
        self.s.d["devices"]["t"] = {"name": "Pixel", "last_sync": time.time() - 600}
        self.assertFalse(self.s.picked_up(new))
        self.assertTrue(self.s.picked_up(self.made(3600)))
        self.s.d["devices"]["u"] = {"name": "Other", "last_sync": time.time() + 5}
        self.assertTrue(self.s.picked_up(new))   # any phone counts

    def test_made_on_the_phone_or_no_time(self):
        self.assertTrue(self.s.picked_up(self.made(0, made_on="phone")))
        self.assertTrue(self.s.picked_up({"created": "garbage"}))
        self.assertTrue(self.s.picked_up({}))


if __name__ == "__main__":
    unittest.main()

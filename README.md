# Understood

Short lessons on your phone about the ideas behind the code you (or your coding agent) wrote:
one small question per screen, made for a bus ride with music on.

Your computer notices which code changed. Gemini (the free website, no API key) writes the lesson.
Your phone picks it up over Wi-Fi.

You need a computer with Python 3.10 or newer, an Android phone (8.0 or newer) and a Google account for Gemini.
Windows is tested; Linux should work but hasn't been tried yet.

## Set up once

1. Download this project (**Code > Download ZIP**, then unpack it, or `git clone`) and run `Understood.pyw` (double-click it).
   There's nothing else to install. On Linux, run `python3 Understood.pyw`; some systems need the `python3-tk` package.
2. Pick the folders your projects live in.
3. Click **Phone** and follow the three steps: open the address it shows in Chrome on your phone,
   install the app, tap **Connect**, then click **Allow** on the computer.
   If Windows asks whether Python can use private networks, allow it.
4. Optional: in **Folders**, tick "Start quietly when I log in" so your phone can always pick up lessons.

Do this on each computer you code on (Windows or Linux). One phone can connect to several computers.

## Each time

**On your phone (anywhere, e.g. on the bus).** When your computer has new code, the phone picks up a
ready-made request the next time it's on the same Wi-Fi (and tells you once). Tap **Make lessons with Gemini**:
the Gemini app opens with everything filled in. Send it, tap **Copy** under the reply, and come back.
The first lesson opens by itself; they go back to your computer the next time you're home.

**On your computer.** Click **Make lessons**. Everything you changed since last time goes into one request
(up to the 6 most recent files), and Gemini picks 1-3 ideas worth learning. Gemini opens in your browser with
the request copied: paste it, send, and click the copy button under the reply. Your phone picks the
lessons up on the same Wi-Fi.

If a reply doesn't pass the checks, Understood writes a short fix request for Gemini; one more paste.
If it passes but teaches thinly (too few steps, a question that gives its answer away), you're offered
one round to improve it, or you can keep it as it is.

**Shaping what you get (phone).** On the new-code card, tap a file to leave it out, or add one line about
what you want to understand. **Not interested in this code** skips it until it changes again. While learning,
**Too easy** / **Confusing** under a step tells future requests how to pitch the next lessons.

**A lesson** opens with a short introduction, asks one small question per screen around a single running example, and
ends by tying the whole idea together.

**Two tabs (phone).** **Your code** holds lessons made from your files; **General** holds lessons on topics.
A dot on the other tab means something is waiting there. Lessons are grouped by the file or topic they came from:
tap one to see its lessons in order, or **Edit** there to remove some. Completed ones move to **Finished**.

- *Your code*: lessons start with the idea, without code. The last few steps move to the real lines in your file:
  recognising the idea there, the decision behind it, and whether it was a good one. Each snippet is labelled with
  its file and line; if Gemini changed the lines, it says **An example, not your exact code**.
  With no new code, the tab offers files you've had for a while but never studied.
- *General*: pick a suggestion (ideas your finished lessons lead to) or type any topic. One trip to Gemini brings
  back a short series, taken in order. This works without the computer.
  Your question decides what the lessons cover: Gemini first lists the parts of a full answer, and each lesson says
  which parts it teaches. Parts that didn't fit are listed on the topic's page, one tap away. If the answer missed your
  point, say what's missing there and the next lessons start with that.

**Let it do the tapping (phone, optional).** Tap **Do these steps for me** on the waiting card, or the status line
at the top. With the *Gemini helper* on, one tap on **Make lessons** does the rest: temporary chat, Send, Copy, and back
to the first lesson. Gemini has to stay on screen meanwhile; tap the green label to stop.

- It uses Android's accessibility permission, which Android describes as full control of the screen. Understood's own
  code (`Helper.java`) limits it: it only looks while it's making lessons, and only at Gemini's window.
- Some phones (Xiaomi among them) kill the helper when you swipe Understood away, and leave it looking switched on. The app
  notices and shows the way: switch the helper off and on, and allow **Autostart** so it doesn't happen again.
- It finds buttons by their internal names and place, so Gemini's language doesn't matter. If Gemini's layout changes
  and a button isn't found, it tells you which one to tap and carries on from there.
- Google may not like automated tapping in its apps. It's off until you turn it on.
- Android 13 and newer may grey the switch out for apps installed outside a store. Try it once, then open
  App info > ⋮ > **Allow restricted settings**.

**About you.** Say what you do (status line on the phone, or **Folders** on the computer) and lessons use examples from
your world. It's part of the request Gemini gets. Leave it empty if you like.

**Chat history.** Gemini can't be opened straight into a temporary chat by another app, so Understood reminds
you to tap it (the dotted pencil at the top right). Turn the reminder off by tapping the status line on the phone.

**Daily nudge (optional).** Pick the time you usually ride, and the phone sends one notification around then: only when
a lesson or review is ready and you haven't learned yet that day. Ignore four in a row and it stops until you open the app.

**When English gets in the way.** The button at the top of a lesson switches it to your language and back. The first time,
Gemini translates the lesson; after that it switches right away, also offline. Your answers stay, and technical terms keep
their English name in parentheses. The settings on the phone have the language, and a switch to get new lessons in it from
the start. The app's own buttons stay in English, and so do lessons you make on the computer.

**Learn from something you're reading.** Share a page or a link with Understood, or select text and pick Understood in the
menu that pops up (some apps hide it behind ⋮). Or paste a link or a passage where you'd type a topic. Say what you
don't get, or leave it empty, and it becomes lessons under **General**. The phone reads the page itself and sends its text to Gemini. For arXiv papers it uses the web version.
Pages that need a login or build themselves with scripts can't be read: select the text there instead.

**PDFs.** Share a PDF file, or tap **Or choose a PDF** under the topic box. For long ones you can say which pages. PDFs
don't store formulas as formulas, so those may come out scrambled; scans have no text to read.

**Formulas.** LaTeX is drawn as formulas, in sentences and in snippets from LaTeX files (tap Source to see the code).

**Explain it in your own words.** At the end of a lesson, say the idea in a sentence or two (typed or dictated, in any
language). Gemini tells you what you have, what's missing, and what's wrong.

**Why your agent wrote it that way (optional).** Under **Folders** on the computer, let Understood use what was said
around your coding agent's edits (Claude Code and Codex keep their chats on your computer). For files that changed, it
takes what you asked for and how the agent explained its change, and drops sentences with names, addresses, links, keys
or numbers that could identify you. The filter can't catch everything private, so the phone shows you the text on the
new-code card, where you can leave it out. If you make lessons on the computer, it's in the request you paste.

**Reviews.** Questions from finished lessons come back after 1, 3, 7, 16 and 35 days (a miss starts over).
When some are due, a **Review** card shows up at the top: up to 5 questions, about a minute.

**Updates.** When the computer has a newer phone app (after `build_apk.bat`), the phone shows a banner;
tap it, and the browser downloads the new version for you to install.

## Where things live

- Lessons and settings: `%LOCALAPPDATA%\Understood` on Windows, `~/.local/share/understood` on Linux.
  Lessons from the earlier version are converted automatically the first time it runs.
- Gemini's last reply is kept in `last_reply.txt` there, in case a lesson fails and you want to see why.
- Code is only read, never changed. Lines that look like passwords, keys, emails or ID numbers
  are removed before anything is sent to Gemini.

## For development

Formulas are drawn by [KaTeX](https://katex.org) (MIT license), bundled in `phone/app/src/main/assets/katex`,
and PDFs are read by [pdf.js](https://mozilla.github.io/pdf.js/) (Apache 2.0), version 6.5.438 packed into one script with esbuild in `assets/pdfjs`.

- Tests: `python -m unittest tests.test_understood` (with Node.js installed, this also checks that the phone's
  copy of the reply checker, `phone/app/src/main/assets/lesson.js`, agrees with `understood/lesson.py`)
- Phone app: `phone/` (plain Java and a WebView, no libraries). `build_apk.bat` builds it and puts it at
  `understood/Understood.apk` (with its version in `Understood.json`), which the desktop serves to phones at `http://<computer>:47820/app`.
- To try the lesson player in a desktop browser, open `phone/app/src/main/assets/player.html`
  (a stand-in for the phone's code lets it run without a phone).
- Building needs Android Studio (or a JDK 17+ and the Android SDK). The app is signed with your own debug key, so a phone
  that has the version from this repository needs that one removed first, which also removes its lessons and progress.

## License

[MIT](LICENSE). The bundled KaTeX and pdf.js keep their own licenses, next to their files.

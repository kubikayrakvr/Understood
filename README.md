# Understood

## Why I made this

Recently, with the increase of my workload and the big increase in the performance of LLMs, I have started to depend a lot on them to write the code I work on. It works, but at some point I noticed I didn't really understand half of what I was building.
I don't mean the syntax, I mean the actual ideas and theoretical information behind it.

I did want to learn them, but the ease of just telling an agent what to do and relaxing kind of got in the way. I also get intimidated by walls of text, and I usually don't understand what I'm reading if more than one technical term I don't know stacks on top of each other.

I'm on the bus a lot though, about 3 to 4 hours a day, just listening to music and being unproductive. So I wanted something hassle free that I could do there to learn more about the technical work I do, and that's pretty much what this is.

## What it is

Understood takes the code you (or your agent) wrote and turns the ideas behind it into short lessons on your phone.
One small question per screen, nothing long to read. You can also give it a topic, an article or a PDF, so it works
even when you haven't written any code.

![Three screens of the phone app: the next lesson, a question with a small chart, and a question about real lines of code](docs/screenshots.png)

*The next lesson, a question about the idea, and later the same idea in your own code.*

Your computer notices what changed, Gemini writes the lessons, and your phone picks them up over Wi-Fi.
It uses the normal free Gemini, so there's no API key and nothing to pay for.

You need:

- a computer with Python 3.10 or newer (I use it on Windows; Linux should work, but I haven't tried it yet)
- an Android phone, 8.0 or newer
- a Google account for Gemini

## Setting it up

You only do this once per computer, and one phone can connect to several computers.

1. Download the project (**Code > Download ZIP**, then unpack it) and double-click `Understood.pyw`. There's nothing else
   to install. On Linux, run `python3 Understood.pyw`; you might need the `python3-tk` package.
2. Pick the folders your projects are in. It won't look for code anywhere else.
3. Click **Phone** and follow the steps: scan the QR code with your phone's camera (or type the address it shows
   into Chrome), install the app, tap **Connect**, then click **Allow** on the computer. If Windows asks whether Python can use private networks, allow it.
4. If you don't want to think about it again, tick "Start quietly when I log in" under **Folders**.

## Using it

**From your phone.** When there's new code, your phone picks it up the next time it's on the same Wi-Fi as your computer.
After that you don't need the computer. Tap **Make lessons with Gemini** and the Gemini app opens with everything filled in.
Send it, tap **Copy** under the reply and come back. The first lesson opens by itself.

**From your computer.** Click **Make lessons**. Gemini opens in your browser with the request already copied, so you just
paste it, send it and copy the reply. The lessons show up on your phone.

Sometimes Gemini gets something wrong. Understood checks every reply, and if there's a problem it writes the message
to send back, so it's just one more paste.

**Or let it do the tapping.** If even that is too much, turn on the *Gemini helper* (tap **Do these steps for me**).
Then one tap on **Make lessons** does the whole thing. Read [the part about the helper](#about-the-gemini-helper) first though.

## What the lessons are like

Each one starts with a short intro, goes through one example with small questions, and ties it all together at the end.
There are two kinds:

- **Your code**: starts with just the idea, no code. Only the last few steps get to the real lines in your file: where the
  idea is, why it was done that way and whether that was a good call. If you have no new code, it suggests older
  files you never studied.
- **General**: anything you want to learn about. Type a topic and you get a short series on it. If it didn't fit everything,
  the topic's page lists what's left, and you can also say what it missed.

If something is **Too easy** or **Confusing**, tap that under the step and the next lessons adjust. You can also leave
files out, or write what you want to understand about them.

## Other things it can do

- **Learn from something you're reading.** Share a page, a link, some selected text or a PDF with Understood, or paste a link
  where you'd type a topic. Pages that need a login usually don't work, so select the text there instead. Scanned PDFs
  don't work either, and formulas in PDFs can come out scrambled.
- **Read it in your own language.** I try to learn things in English, but sometimes it gets in the way. The button at the top
  of a lesson switches it to your language and back. Technical terms keep their English name next to them.
- **Explain it back.** At the end of a lesson you can explain the idea in your own words, and Gemini tells you what you
  got right and what's missing.
- **Reviews.** Questions from old lessons come back after 1, 3, 7, 16 and 35 days. It's 5 questions at most,
  about a minute.
- **A daily nudge.** Pick the time you're usually on the bus and it sends one notification around then, only if there's
  something to do. Ignore it four times in a row and it stops until you open the app.
- **Examples from your world.** Say what you do, and the lessons use examples you'd actually know.
- **Why your agent did it that way.** It can also use what you and your agent (Claude Code or Codex) said about a change.
  This is off until you turn it on under **Folders**.
- **Formulas** show up as real formulas, not raw LaTeX.

## About the Gemini helper

It's optional and off by default. A few things to know before you turn it on:

- It needs Android's accessibility permission, and the warning for that looks scary because it means full control of the
  screen. The helper only looks at Gemini's window, and only while it's making lessons. The code is in
  [Helper.java](phone/app/src/main/java/com/understood/app/Helper.java) if you want to check.
- Google may not like apps tapping around in Gemini, so using it is your call.
- Gemini has to stay on screen while it works. Tap the green label to stop it.
- If Gemini's layout changes and it can't find a button, it tells you which one to tap and continues from there.
- Some phones (mine is a Xiaomi) kill it when you swipe the app away. If that happens, switch the helper off and on again and
  allow **Autostart**.
- On Android 13 and newer the switch might be greyed out. Try it once, then go to App info > ⋮ > **Allow restricted settings**.

## Your code and privacy

- It only looks for code in the folders you pick, and everything inside them. Nothing is picked for you, and you can add or
  remove folders any time under **Folders**.
- Inside those it only opens code files: Python, Jupyter notebooks, C/C++, CUDA, Arduino, assembly, Verilog/VHDL, MATLAB,
  JavaScript/TypeScript, Java, Kotlin, C#, Go, Rust, shell scripts and a few more, plus ROS launch, URDF/Xacro and
  message files. The full list is at the top of [scan.py](understood/scan.py).
- From notebooks it takes the code and your notes, never the outputs.
- It skips hidden folders, things like `node_modules`, `venv` and `build`, and files with "secret", "password" or
  "credential" in their name.
- It only reads your code, it never changes it.
- The code a lesson is about does get sent to Gemini. Passwords, tokens, keys, webhook links, emails and ID numbers are
  replaced with `<redacted>` first (the rest of the line stays, so the lesson can still explain it), and private key
  blocks are left out. No filter catches everything though, so don't add folders you wouldn't want to send.
- The one exception to the folders is your agent chats, and only if you turn that on. Then it also reads `.claude/projects`
  and `.codex/sessions` in your user folder. It filters those too, and your phone shows you the text so you can leave it out.
  If you make the lessons on the computer, it's in the request you paste.
- Other apps can't open Gemini straight into a temporary chat, so if you don't want these in your history, tap the dotted
  pencil at the top right before sending. The helper does this for you.
- Your lessons and settings stay on your own devices: `%LOCALAPPDATA%\Understood` on Windows,
  `~/.local/share/understood` on Linux, and in the app on your phone.

## If you want to work on it

- The desktop side is plain Python, and the phone app in `phone/` is plain Java with a WebView.
- Run the tests with `python -m unittest tests.test_understood`. If you have Node.js, they also check that the phone's
  `lesson.js` agrees with `understood/lesson.py`.
- `build_apk.bat` builds the phone app. You need Android Studio, or JDK 17+ and the Android SDK. After that, connected phones
  offer the update by themselves.
- Sign your builds with your own release key (below). Android only updates an app in place when the new build has the
  same key as the old one, so with one key kept for good, every update keeps the lessons and progress on the phone.
  Without a key, the build falls back to Android's debug key, which differs per computer.
- You can try the lesson screen without a phone by opening `phone/app/src/main/assets/player.html` in a browser.
- If a lesson fails and you want to know why, Gemini's last reply is in `last_reply.txt`, next to your lessons.

### Signing the phone app

You do this once. Create a key and keep it outside the project folder (back it up too: if you lose it, the next update
means reinstalling the app):

```
keytool -genkeypair -v -keystore "%USERPROFILE%\understood-release.jks" -alias understood -keyalg RSA -keysize 4096 -validity 10000
```

Then create `phone/keystore.properties` (it's in `.gitignore`, so it never gets committed):

```
storeFile=C:/Users/you/understood-release.jks
storePassword=the password you picked
keyAlias=understood
keyPassword=the password you picked
```

Instead of the file you can set `UNDERSTOOD_KEYSTORE`, `UNDERSTOOD_KEYSTORE_PASSWORD`, `UNDERSTOOD_KEY_ALIAS` and
`UNDERSTOOD_KEY_PASSWORD`. The first build with the new key can't update an app that was signed with a different key, so
before you reinstall, open **Your computers > Move my progress to a reinstalled app** on the phone, copy your progress,
and paste it back after reinstalling. Your lessons come back from the computer by themselves. If your phone's app
doesn't have that button yet, build once more before setting up the key, so the phone updates in place and gets it.

Formulas are drawn by [KaTeX](https://katex.org) (MIT) and PDFs are read by [pdf.js](https://mozilla.github.io/pdf.js/)
(Apache 2.0, version 6.5.438, packed into one file with esbuild).

## License

[MIT](LICENSE), so do what you want with it. KaTeX and pdf.js keep their own licenses, next to their files.

package com.understood.app;

import android.accessibilityservice.AccessibilityService;
import android.content.Context;
import android.content.Intent;
import android.content.res.Configuration;
import android.content.res.Resources;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * Optional: does the tapping in Gemini (temporary chat, Send, Copy) and comes back.
 *
 * It looks at the screen only between start() and finish(), and only when the window in front is Gemini's.
 * Buttons are recognised by their internal names and their place, never by words in one language. The one word it
 * needs ("Copy") comes from Android's own translations. When it can't find a button it says which one to tap and
 * carries on after you did.
 */
public class Helper extends AccessibilityService {
    private static final String[] GEMINI = {"com.google.android.googlequicksearchbox", "com.google.android.apps.bard"};
    private static final int EVERY = 700, OPENING = 20_000, BY_HAND = 120_000, REPLY = 6 * 60_000;

    private static volatile Helper running;

    private enum Stage { IDLE, OPEN, SWITCHING, SEND, SENDING, REPLY, BACK }

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final Runnable tick = this::tick;
    private Stage stage = Stage.IDLE;
    private long since;             // when this stage began
    private boolean temporary, byHand;
    private String start = "";      // how the request begins, to be sure it's ours in the box
    private String toolbar = "", seen = "";
    private java.util.regex.Pattern ending;   // the line our request asks Gemini to finish with
    private int same, away;
    private TextView pill;
    private volatile Set<String> copyWords = new HashSet<>();

    static boolean on() { return running != null; }

    /** Switched on in Android's settings, whether or not it's running now. */
    static boolean allowed(Context c) {
        String on = android.provider.Settings.Secure.getString(c.getContentResolver(), android.provider.Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES);
        if (on != null) for (String s : on.split(":"))
            if (new android.content.ComponentName(c, Helper.class).equals(android.content.ComponentName.unflattenFromString(s))) return true;
        return false;
    }

    /** Call right after opening Gemini with this request. */
    static void start(String request, boolean temporary) {
        Helper h = running;
        if (h != null) h.ui.post(() -> h.begin(request, temporary));
    }

    @Override protected void onServiceConnected() {
        running = this;
        new Thread(() -> copyWords = wordsForCopy()).start();
    }
    @Override public boolean onUnbind(Intent i) { running = null; finish(); return super.onUnbind(i); }
    @Override public void onDestroy() { running = null; finish(); super.onDestroy(); }
    @Override public void onInterrupt() { }
    @Override public void onAccessibilityEvent(AccessibilityEvent e) { }   // it looks by itself, only while working

    /** "Copy" in every language Android has, since Gemini's language can differ from the phone's. */
    private Set<String> wordsForCopy() {
        Set<String> out = new HashSet<>();
        for (String tag : Resources.getSystem().getAssets().getLocales()) {
            Configuration c = new Configuration();
            c.setLocale(Locale.forLanguageTag(tag));
            out.add(createConfigurationContext(c).getString(android.R.string.copy).trim().toLowerCase(Locale.ROOT));
        }
        out.remove("");
        return out;
    }

    private void begin(String request, boolean temp) {
        finish();
        start = squash(request).substring(0, Math.min(60, squash(request).length()));
        java.util.regex.Matcher m = java.util.regex.Pattern.compile("END-U[0-9A-F]{8}").matcher(request);
        ending = m.find() ? java.util.regex.Pattern.compile("(?m)^[\\s`*]*" + m.group() + "[\\s`*]*$") : null;
        temporary = temp;
        byHand = false;
        away = 0;
        showPill();
        go(Stage.OPEN);
        ui.postDelayed(tick, EVERY);
    }

    private void finish() {
        ui.removeCallbacks(tick);
        stage = Stage.IDLE;
        if (pill != null) {
            try { getSystemService(WindowManager.class).removeView(pill); } catch (IllegalArgumentException ignored) { }
            pill = null;
        }
    }

    private void go(Stage s) { stage = s; since = SystemClock.elapsedRealtime(); same = 0; seen = ""; }
    private long spent() { return SystemClock.elapsedRealtime() - since; }

    private void tick() {
        if (stage == Stage.IDLE) return;
        try { look(); }
        catch (RuntimeException e) { finish(); say("Stopped helping. Finish in Gemini yourself, then come back."); }
        if (stage != Stage.IDLE) ui.postDelayed(tick, EVERY);
    }

    private void look() {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (stage == Stage.BACK) { comeBack(root); return; }
        List<AccessibilityNodeInfo> all = new ArrayList<>();
        if (isGemini(root)) collect(root, all, 0);
        AccessibilityNodeInfo box = null;
        for (AccessibilityNodeInfo n : all) if (n.isEditable() && (box == null || holdsRequest(n))) box = n;
        if (box == null) {
            // Still opening, or you went somewhere else: then leave everything alone.
            if (stage == Stage.OPEN ? spent() > OPENING : stage != Stage.REPLY && ++away > 12 || stage == Stage.REPLY && !isGemini(root) && ++away > 6) {
                finish();
                say("Stopped helping with Gemini.");
            }
            if (stage != Stage.REPLY || all.isEmpty()) return;
        } else away = 0;

        switch (stage) {
            case OPEN:
                if (!holdsRequest(box)) { if (spent() > OPENING) askYou("Paste the request and send it. I'll take it from there.", all); return; }
                if (!temporary) { go(Stage.SEND); return; }
                AccessibilityNodeInfo t = temporaryButton(all);
                toolbar = toolbarOf(all);
                if (t != null && press(t)) go(Stage.SWITCHING);
                else if (spent() > 5000) askYou("Tap the dotted pencil at the top, then Send. I'll take it from there.", all);
                return;
            case SWITCHING:
                if (holdsRequest(box) && !toolbarOf(all).equals(toolbar)) go(Stage.SEND);
                else if (spent() > 5000) askYou("Check that this is a temporary chat, then tap Send. I'll take it from there.", all);
                return;
            case SEND:
                if (byHand) {
                    if (!holdsRequest(box)) go(Stage.REPLY);
                    else if (spent() > BY_HAND) finish();
                    return;
                }
                if (spent() < EVERY) return;   // let the screen settle first
                AccessibilityNodeInfo s = named(all, "send_button");
                if (s != null && holdsRequest(box) && press(s)) go(Stage.SENDING);
                else if (spent() > 5000) askYou("Tap Send. I'll take it from there.", all);
                return;
            case SENDING:
                if (!holdsRequest(box)) go(Stage.REPLY);
                else if (spent() > 6000) askYou("Tap Send. I'll take it from there.", all);
                return;
            case REPLY:
                reply(all, box);
                return;
            default:
        }
    }

    /** Follow the reply down to its end, wait until it stops growing, then press the Copy button under it. */
    private void reply(List<AccessibilityNodeInfo> all, AccessibilityNodeInfo box) {
        StringBuilder sb = new StringBuilder();
        for (AccessibilityNodeInfo n : all) if (n.getText() != null) sb.append(n.getText()).append('\n');
        String now = sb.toString();
        same = now.equals(seen) ? same + 1 : 0;
        seen = now;
        boolean more = scrollDown(all, box);
        // The last line being there means it's complete. Without it Gemini may only be pausing, so wait much longer.
        boolean complete = ending != null && ending.matcher(now).find();
        if (spent() > 4000 && (complete ? same >= 1 : same >= 22) && (!more || same >= 12)) {
            AccessibilityNodeInfo c = copyButton(all);
            if (c != null && press(c)) { go(Stage.BACK); return; }
        }
        if (!byHand && same >= 50 && spent() > 60_000) {   // long since finished, and still no Copy button
            byHand = true;
            note(all);
            say("I can't find the Copy button. Tap Copy under the reply, then go back to Understood.");
        }
        if (spent() > REPLY) { finish(); say("Gemini is taking long. Copy the reply when it's done, then come back."); }
    }

    private void comeBack(AccessibilityNodeInfo root) {
        if (root != null && getPackageName().contentEquals(String.valueOf(root.getPackageName()))) { finish(); return; }
        if (same++ == 0) {
            Intent i = getPackageManager().getLaunchIntentForPackage(getPackageName());
            if (i != null) startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } else if (same > 5) {   // some phones don't let an app bring itself to the front
            finish();
            say("Copied. Go back to Understood.");
        }
    }

    private void askYou(String what, List<AccessibilityNodeInfo> all) {
        note(all);
        byHand = true;
        say(what);
        go(Stage.SEND);
    }

    /* ---------------------------------------------------------------- finding things */

    private static boolean isGemini(AccessibilityNodeInfo root) {
        if (root == null) return false;
        for (String p : GEMINI) if (p.contentEquals(String.valueOf(root.getPackageName()))) return true;
        return false;
    }

    private static void collect(AccessibilityNodeInfo n, List<AccessibilityNodeInfo> out, int depth) {
        if (n == null || depth > 60 || out.size() > 4000) return;
        if (n.isVisibleToUser()) out.add(n);
        for (int i = 0; i < n.getChildCount(); i++) collect(n.getChild(i), out, depth + 1);
    }

    private static String squash(CharSequence s) { return s == null ? "" : s.toString().replaceAll("\\s+", " ").trim(); }
    private boolean holdsRequest(AccessibilityNodeInfo box) { return box != null && squash(box.getText()).startsWith(start); }
    private static String id(AccessibilityNodeInfo n) { String s = n.getViewIdResourceName(); return s == null ? "" : s.substring(s.indexOf('/') + 1); }
    private static Rect place(AccessibilityNodeInfo n) { Rect r = new Rect(); n.getBoundsInScreen(r); return r; }

    private static AccessibilityNodeInfo named(List<AccessibilityNodeInfo> all, String part) {
        AccessibilityNodeInfo hit = null;
        for (AccessibilityNodeInfo n : all) if (id(n).contains(part) && (hit == null || !id(hit).contains(part + "_compose"))) hit = n;
        return hit;
    }

    /** The button right beside the account picture, in Gemini's top bar (on its other side in right-to-left languages). */
    private static AccessibilityNodeInfo temporaryButton(List<AccessibilityNodeInfo> all) {
        AccessibilityNodeInfo account = named(all, "account_menu"), best = null;
        if (account == null) return null;
        Rect a = place(account);
        int near = a.width();   // it touches the picture; anything further away is something else
        for (AccessibilityNodeInfo n : all) {
            Rect r = place(n);
            if (!n.isClickable() || n.equals(account) || r.width() > a.width() * 3 / 2 || Math.abs(r.centerY() - a.centerY()) > a.height() / 2) continue;
            int gap = Math.max(a.left - r.right, r.left - a.right);
            if (gap >= -4 && gap < near) { near = gap; best = n; }
        }
        return best;
    }

    private static String toolbarOf(List<AccessibilityNodeInfo> all) {
        AccessibilityNodeInfo account = named(all, "account_menu");
        int bottom = account == null ? 0 : place(account).bottom;
        StringBuilder sb = new StringBuilder();
        for (AccessibilityNodeInfo n : all) {
            Rect r = place(n);
            if (r.bottom <= bottom && (n.isClickable() || n.getContentDescription() != null || n.getText() != null))
                sb.append(n.getContentDescription()).append('|').append(n.getText()).append('|').append(r.toShortString()).append(';');
        }
        return sb.toString();
    }

    private AccessibilityNodeInfo copyButton(List<AccessibilityNodeInfo> all) {
        AccessibilityNodeInfo best = null;
        int bestScore = 0, lowest = -1;
        for (AccessibilityNodeInfo n : all) {
            if (n.isEditable()) continue;
            String label = squash(n.getContentDescription() != null ? n.getContentDescription() : n.getText()).toLowerCase(Locale.ROOT);
            int score = id(n).contains("copy") ? 3 : copyWords.contains(label) ? 2 : 0;
            if (score == 0 && !label.isEmpty() && label.length() < 40)
                for (String w : copyWords) if (label.startsWith(w) && (w.length() > 3 || w.charAt(0) > 0x2E80)) { score = 1; break; }
            int y = place(n).centerY();
            if (score > 0 && (score > bestScore || score == bestScore && y > lowest)) { best = n; bestScore = score; lowest = y; }
        }
        return best;
    }

    /** Scrolls the conversation, never the box or the side menu. False when it's at the end. */
    private static boolean scrollDown(List<AccessibilityNodeInfo> all, AccessibilityNodeInfo box) {
        AccessibilityNodeInfo list = null;
        int size = 0;
        for (AccessibilityNodeInfo n : all) {
            if (!n.isScrollable() || String.valueOf(n.getClassName()).contains("Pager") || String.valueOf(n.getClassName()).contains("Horizontal")) continue;
            Rect r = place(n);
            if (box != null && Rect.intersects(r, place(box)) && r.height() < place(box).height() * 2) continue;
            if (r.width() * r.height() > size) { size = r.width() * r.height(); list = n; }
        }
        return list != null && list.performAction(AccessibilityNodeInfo.ACTION_SCROLL_FORWARD);
    }

    /** Presses the node, or whichever part of it takes the tap (labels often sit inside or around the real button). */
    private static boolean press(AccessibilityNodeInfo n) {
        AccessibilityNodeInfo p = n;
        for (int i = 0; p != null && i < 3; i++, p = p.getParent())
            if (p.isClickable() && place(p).width() <= place(n).width() * 3) return p.isEnabled() && p.performAction(AccessibilityNodeInfo.ACTION_CLICK);
        List<AccessibilityNodeInfo> inside = new ArrayList<>();
        collect(n, inside, 0);
        for (AccessibilityNodeInfo c : inside) if (c.isClickable()) return c.isEnabled() && c.performAction(AccessibilityNodeInfo.ACTION_CLICK);
        return false;
    }

    /* ---------------------------------------------------------------- talking to you */

    private void say(String t) { Toast.makeText(this, t, Toast.LENGTH_LONG).show(); }

    /** Says what's going on, stops on a tap, and keeps the screen awake while Gemini writes. */
    private void showPill() {
        float d = getResources().getDisplayMetrics().density;
        pill = new TextView(this);
        pill.setText("Understood is working with Gemini  ·  Stop");
        pill.setTextColor(Color.WHITE);
        pill.setTextSize(14);
        pill.setPadding((int) (18 * d), (int) (11 * d), (int) (18 * d), (int) (11 * d));
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(0xF01F5C50);
        bg.setCornerRadius(24 * d);
        pill.setBackground(bg);
        pill.setOnClickListener(v -> { finish(); say("Stopped. Gemini is all yours."); });
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON, PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.CENTER_HORIZONTAL;
        lp.y = (int) (96 * d);
        try { getSystemService(WindowManager.class).addView(pill, lp); }
        catch (RuntimeException e) { pill = null; }
    }

    /** When a button isn't where it should be: the screen's structure (no words from it), kept on the phone to fix this class with. */
    private void note(List<AccessibilityNodeInfo> all) {
        StringBuilder sb = new StringBuilder("stage " + stage + ", Android " + Build.VERSION.SDK_INT + "\n");
        for (AccessibilityNodeInfo n : all)
            sb.append(n.getClassName()).append(" #").append(id(n)).append(n.isClickable() ? " tap" : "").append(n.isScrollable() ? " scroll" : "")
              .append(n.getContentDescription() != null ? " label" : "").append(' ').append(place(n).toShortString()).append('\n');
        File dir = getExternalFilesDir(null);
        if (dir == null) return;
        try (FileOutputStream f = new FileOutputStream(new File(dir, "gemini_screen.txt"))) { f.write(sb.toString().getBytes(StandardCharsets.UTF_8)); }
        catch (IOException ignored) { }
    }
}

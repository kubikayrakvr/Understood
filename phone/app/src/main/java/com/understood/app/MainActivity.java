package com.understood.app;

import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;
import android.window.OnBackInvokedDispatcher;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.util.List;

public class MainActivity extends Activity {
    private WebView web;
    private Link link;
    private volatile boolean syncing;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        link = new Link(this);
        if ((getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0)
            WebView.setWebContentsDebuggingEnabled(true);  // debug builds only
        web = new WebView(this);
        web.setBackgroundColor(Color.TRANSPARENT);
        WebSettings ws = web.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setAllowFileAccess(false);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                return true;   // the lesson player never navigates away
            }
        });
        web.addJavascriptInterface(new Bridge(), "Android");
        web.loadUrl("file:///android_asset/player.html");
        setContentView(web);
        SyncJob.schedule(this);

        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::handleBack);
        }
    }

    private void handleBack() {
        web.evaluateJavascript("window.back && window.back()", v -> { if (!"true".equals(v)) finish(); });
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() { handleBack(); }

    @Override
    protected void onResume() {
        super.onResume();
        if (web != null) web.evaluateJavascript("window.resumed && window.resumed()", null);
    }

    private static final int PICK_PDF = 7;

    private void openFile(String uri) {
        new Thread(() -> {
            try { js("onPage", Share.file(this, uri).toString()); } catch (Exception e) { js("onPage", "{\"error\":\"file\"}"); }
        }).start();
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != PICK_PDF || result != RESULT_OK || data == null || data.getData() == null) return;
        js("pickedPdf", data.getData().toString());
    }

    /** Coming back from Gemini: the page checks the clipboard for its reply (only possible while focused). */
    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus && web != null) web.evaluateJavascript("window.focused && window.focused()", null);
    }

    private void js(String fn, String json) {
        String arg = JSONObject.quote(json);
        runOnUiThread(() -> web.evaluateJavascript("window." + fn + " && window." + fn + "(" + arg + ")", null));
    }

    @SuppressWarnings("deprecation")
    private long version() {
        try {
            android.content.pm.PackageInfo i = getPackageManager().getPackageInfo(getPackageName(), 0);
            return Build.VERSION.SDK_INT >= 28 ? i.getLongVersionCode() : i.versionCode;
        } catch (PackageManager.NameNotFoundException e) { return 0; }
    }

    private void askNotifications() {
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
            runOnUiThread(() -> requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1));
    }

    /** Everything the lesson player can ask the phone to do. */
    final class Bridge {
        @JavascriptInterface public String lessons() { return link.lessonsJson(); }
        @JavascriptInterface public String progress() { return link.progress(); }
        @JavascriptInterface public void saveProgress(String json) { link.saveProgress(json); }

        @JavascriptInterface public String status() {
            try {
                JSONArray pcs = link.computers(), out = new JSONArray();
                for (int i = 0; i < pcs.length(); i++) {
                    JSONObject p = pcs.getJSONObject(i);
                    out.put(new JSONObject().put("id", p.optString("id")).put("name", p.optString("name"))
                            .put("host", p.optString("host")).put("port", p.optInt("port", Link.DEFAULT_PORT))
                            .put("lastSync", p.optLong("lastSync", 0)).put("appVersion", p.optLong("appVersion", 0))
                            .put("about", p.optString("about")));
                }
                return new JSONObject().put("computers", out).put("syncing", syncing).put("version", version()).toString();
            } catch (JSONException e) { return "{\"computers\":[],\"syncing\":false}"; }
        }

        @JavascriptInterface public void sync() { runSync(false); }

        /** Hand back lessons made here if the computer happens to be reachable; says nothing if it isn't. */
        @JavascriptInterface public void quietSync() { runSync(true); }

        private void runSync(boolean quiet) {
            if (syncing) return;
            syncing = true;
            new Thread(() -> {
                StringBuilder err = new StringBuilder();
                List<String> added = link.sync(err);
                link.takeNewJobNotice();   // seen in the app: no need to notify about it later
                syncing = false;
                try {
                    js("onSynced", new JSONObject().put("added", new JSONArray(added)).put("quiet", quiet)
                            .put("error", err.length() > 0 ? err.toString() : JSONObject.NULL).toString());
                } catch (JSONException ignored) { }
            }).start();
        }

        /** What the daily nudge may say, and when: see Nudge. */
        @JavascriptInterface public void nudge(String json) { Nudge.update(MainActivity.this, json); }

        @JavascriptInterface public void allowNotifications() { askNotifications(); }

        @JavascriptInterface public String jobs() { return link.jobsJson(); }

        @JavascriptInterface public String explore() { return link.exploreJson(); }

        /** A reminder that stays visible on top of Gemini for a moment. */
        @JavascriptInterface public void say(String text) {
            runOnUiThread(() -> Toast.makeText(MainActivity.this, text, Toast.LENGTH_LONG).show());
        }

        @JavascriptInterface public String saveLessons(String json, String pcId, String token) {
            try { link.saveLocal(new JSONArray(json), pcId, token); return "ok"; }
            catch (IOException | JSONException e) { return "error: " + e.getMessage(); }
        }

        @JavascriptInterface public void forget(String pcId) { link.forget(pcId); }

        @JavascriptInterface public void feedback(String json) {
            try { link.addFeedback(new JSONObject(json)); } catch (JSONException ignored) { }
        }

        @JavascriptInterface public void removeLesson(String id) { link.removeLesson(id); runSync(true); }

        @JavascriptInterface public void skip(String pcId, String token) { link.skip(pcId, token); runSync(true); }

        /** A newer app is on the computer: download it in the browser, which then offers to install it. */
        @JavascriptInterface public void update(String host, int port) {
            runOnUiThread(() -> {
                try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("http://" + host + ":" + port + "/app"))); }
                catch (android.content.ActivityNotFoundException ignored) { }
            });
        }

        /** Text on the clipboard, or "" (Android only allows this while the app is in front). */
        @JavascriptInterface public String clipboard() {
            java.util.concurrent.FutureTask<String> read = new java.util.concurrent.FutureTask<>(() -> {
                ClipboardManager cm = getSystemService(ClipboardManager.class);
                ClipData c = cm == null ? null : cm.getPrimaryClip();
                if (c == null || c.getItemCount() == 0) return "";
                CharSequence s = c.getItemAt(0).coerceToText(MainActivity.this);
                return s == null ? "" : s.toString();
            });
            runOnUiThread(read);
            try { return read.get(2, java.util.concurrent.TimeUnit.SECONDS); }
            catch (Exception e) { return ""; }
        }

        @JavascriptInterface public void copy(String text) {
            runOnUiThread(() -> {
                ClipboardManager cm = getSystemService(ClipboardManager.class);
                if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("Understood", text));
            });
        }

        @JavascriptInterface public void discover() {
            new Thread(() -> {
                JSONArray out = new JSONArray();
                JSONArray paired = link.computers();
                for (JSONObject o : link.discover(2500)) {
                    boolean isPaired = false;
                    for (int i = 0; i < paired.length(); i++)
                        isPaired |= paired.optJSONObject(i).optString("id").equals(o.optString("id"));
                    try { out.put(o.put("paired", isPaired)); } catch (JSONException ignored) { }
                }
                js("onDiscovered", out.toString());
            }).start();
        }

        @JavascriptInterface public void pair(String id) {
            new Thread(() -> {
                for (JSONObject o : link.discover(1500)) {
                    if (o.optString("id").equals(id)) { doPair(o.optString("host"), o.optInt("port", Link.DEFAULT_PORT)); return; }
                }
                js("onPaired", "{\"ok\":false,\"error\":\"That computer stopped answering. Search again.\"}");
            }).start();
        }

        @JavascriptInterface public void pairAddress(String host) {
            new Thread(() -> {
                try {
                    String h = host.trim().replaceFirst("^https?://", "").replaceFirst("/.*$", "");
                    int port = Link.DEFAULT_PORT;
                    int colon = h.lastIndexOf(':');
                    if (colon > 0) { port = Integer.parseInt(h.substring(colon + 1)); h = h.substring(0, colon); }
                    link.hello(h, port);
                    doPair(h, port);
                } catch (Exception e) {
                    js("onPaired", "{\"ok\":false,\"error\":\"Nothing answered at " + host.replace("\"", "") + ". Check the address and that Understood is running.\"}");
                }
            }).start();
        }

        private void doPair(String host, int port) {
            try {
                JSONObject pc = link.pair(host, port);
                askNotifications();
                js("onPaired", new JSONObject().put("ok", true).put("name", pc.getString("name")).toString());
            } catch (Exception e) {
                String msg = "declined".equals(e.getMessage()) ? "The computer didn't allow it." : "Couldn't connect: " + e.getMessage();
                js("onPaired", "{\"ok\":false,\"error\":" + JSONObject.quote(msg) + "}");
            }
        }

        /** Text or a link another app shared with Understood: {text, subject}, or "". */
        @JavascriptInterface public String shared() { return Share.take(MainActivity.this); }

        @JavascriptInterface public void readPage(String url) {
            new Thread(() -> {
                try { js("onPage", Share.page(MainActivity.this, url).toString()); } catch (Exception e) { js("onPage", "{\"error\":\"site\"}"); }
            }).start();
        }

        @JavascriptInterface public void readFile(String uri) { openFile(uri); }

        /** Let the person choose a PDF; it arrives like a shared one. */
        @JavascriptInterface public void pickPdf() {
            runOnUiThread(() -> {
                try { startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("application/pdf"), PICK_PDF); }
                catch (ActivityNotFoundException e) { Toast.makeText(MainActivity.this, "No app here can show your files. Share the PDF to Understood instead.", Toast.LENGTH_LONG).show(); }
            });
        }

        /** A piece of the PDF being read, as base64; "" at the end. */
        @JavascriptInterface public String pdfPart(int from, int size) {
            try (java.io.RandomAccessFile f = new java.io.RandomAccessFile(Share.pdfFile(MainActivity.this), "r")) {
                byte[] b = new byte[(int) Math.max(0, Math.min(Math.min(size, 1 << 20), f.length() - from))];
                f.seek(from);
                f.readFully(b);
                return android.util.Base64.encodeToString(b, android.util.Base64.NO_WRAP);
            } catch (IOException e) { return ""; }
        }

        @JavascriptInterface public void pdfDone() { Share.pdfFile(MainActivity.this).delete(); }

        /** Hand a question to Gemini, with the lesson step as context. */
        @JavascriptInterface public void ask(String text) { toGemini(text, false, false); }

        /** The same for a lesson request, and the helper (if it's on) does the tapping there. */
        @JavascriptInterface public void askAuto(String text, boolean temporary) { toGemini(text, true, temporary); }

        /** "asleep": allowed in the settings, but the phone shut it down and didn't start it again. Otherwise "on", "off", or "locked" where Android wants an extra yes for apps installed outside a store. */
        @JavascriptInterface public String auto() { return Helper.on() ? "on" : Helper.allowed(MainActivity.this) ? "asleep" : Build.VERSION.SDK_INT >= 33 ? "locked" : "off"; }

        @JavascriptInterface public void autoSettings() {
            runOnUiThread(() -> startActivity(new Intent(android.provider.Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        }

        /** Where the phone maker lets an app start by itself, as far as that's known; else the app's own settings. */
        @JavascriptInterface public void keepAlive() {
            runOnUiThread(() -> {
                try {
                    startActivity(new Intent().setClassName("com.miui.securitycenter", "com.miui.permcenter.autostart.AutoStartManagementActivity"));
                } catch (ActivityNotFoundException | SecurityException e) { appSettings(); }
            });
        }

        @JavascriptInterface public boolean xiaomi() { return "xiaomi".equalsIgnoreCase(Build.MANUFACTURER); }

        @JavascriptInterface public void appSettings() {
            runOnUiThread(() -> startActivity(new Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.parse("package:" + getPackageName()))));
        }

        private void toGemini(String text, boolean auto, boolean temporary) {
            runOnUiThread(() -> {
                ClipboardManager cm = getSystemService(ClipboardManager.class);
                if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("Question for Gemini", text));
                Intent send = new Intent(Intent.ACTION_SEND).setType("text/plain")
                        .putExtra(Intent.EXTRA_TEXT, text).setPackage("com.google.android.apps.bard");
                try {
                    startActivity(send);
                    if (auto) Helper.start(text, temporary);
                } catch (ActivityNotFoundException e) {
                    Toast.makeText(MainActivity.this, "Copied. Paste it into Gemini.", Toast.LENGTH_LONG).show();
                    startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("https://gemini.google.com/app")));
                }
            });
        }
    }
}

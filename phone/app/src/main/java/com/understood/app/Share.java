package com.understood.app;

import android.app.Activity;
import android.content.ClipData;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.provider.OpenableColumns;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.URL;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** "Share" and the text-selection menu in other apps: keeps what was shared and opens Understood with it. */
public class Share extends Activity {
    private static final int MAX_TEXT = 200_000, MAX_PAGE = 3_000_000, MAX_PDF = 60_000_000;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        Intent in = getIntent();
        CharSequence text = in.getCharSequenceExtra(Intent.ACTION_PROCESS_TEXT.equals(in.getAction())
                ? Intent.EXTRA_PROCESS_TEXT : Intent.EXTRA_TEXT);
        String subject = in.getStringExtra(Intent.EXTRA_SUBJECT);
        if (text != null && text.toString().trim().length() > 0) {
            String t = text.toString();
            try {
                getSharedPreferences("share", MODE_PRIVATE).edit().putString("shared", new JSONObject()
                        .put("text", t.substring(0, Math.min(t.length(), MAX_TEXT)))
                        .put("subject", subject == null ? "" : subject).toString()).commit();
            } catch (JSONException ignored) { }
        }
        // The one lesson screen there is, not a second one inside the app that shared.
        Intent open = new Intent(this, MainActivity.class).setAction(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        @SuppressWarnings("deprecation") Uri file = in.getParcelableExtra(Intent.EXTRA_STREAM);
        if (file != null && "content".equals(file.getScheme())) {   // a PDF: read there, while this app may
            try {
                getSharedPreferences("share", MODE_PRIVATE).edit().putString("shared", new JSONObject().put("file", file.toString()).toString()).commit();
                open.setClipData(ClipData.newRawUri("", file));
                open.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            } catch (JSONException ignored) { }
        }
        try { startActivity(open); }
        catch (SecurityException e) { startActivity(open.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP)); }
        finish();
    }

    /** The PDF being read. There's one at a time; the page fetches it in pieces. */
    static File pdfFile(Context c) { return new File(c.getCacheDir(), "reading.pdf"); }

    /** A PDF another app shared, or one picked here: {pdf: size, name}, or {error}. */
    static JSONObject file(Context c, String uri) throws JSONException {
        JSONObject out = new JSONObject();
        Uri u = Uri.parse(uri);
        if (!"content".equals(u.getScheme())) return out.put("error", "file");
        try (Cursor q = c.getContentResolver().query(u, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (q != null && q.moveToFirst() && q.getString(0) != null) out.put("name", q.getString(0));
        } catch (RuntimeException ignored) { }
        try (InputStream in = c.getContentResolver().openInputStream(u)) {
            return in == null ? out.put("error", "file") : keep(c, in, out);
        } catch (IOException | RuntimeException e) { return out.put("error", "file"); }
    }

    private static JSONObject keep(Context c, InputStream in, JSONObject out) throws IOException, JSONException {
        long size = 0;
        try (FileOutputStream to = new FileOutputStream(pdfFile(c))) {
            byte[] buf = new byte[65_536];
            for (int n; (n = in.read(buf)) > 0; ) {
                if ((size += n) > MAX_PDF) return out.put("error", "size");
                to.write(buf, 0, n);
            }
        }
        return out.put("pdf", size);
    }

    /** What was shared, once; "" when there's nothing new. */
    static String take(Context c) {
        android.content.SharedPreferences p = c.getSharedPreferences("share", MODE_PRIVATE);
        String s = p.getString("shared", "");
        if (!s.isEmpty()) p.edit().remove("shared").commit();
        return s;
    }

    /** A web page as {url, html}, a PDF as {url, pdf: size} (see pdfFile), or {url, error: "kind" | "size" | "site" | "offline"}. Only public addresses. */
    static JSONObject page(Context ctx, String address) throws JSONException {
        JSONObject out = new JSONObject().put("url", address);
        HttpURLConnection c = null;
        try {
            URL url = new URL(address);
            for (int hop = 0; ; hop++) {
                if (hop > 6 || !url.getProtocol().matches("https?")) return out.put("error", "site");
                for (InetAddress a : InetAddress.getAllByName(url.getHost()))
                    if (a.isSiteLocalAddress() || a.isLoopbackAddress() || a.isLinkLocalAddress() || a.isAnyLocalAddress())
                        return out.put("error", "site");
                c = (HttpURLConnection) url.openConnection();
                c.setConnectTimeout(10_000);
                c.setReadTimeout(15_000);
                c.setInstanceFollowRedirects(false);
                c.setRequestProperty("User-Agent", "Mozilla/5.0 (Linux; Android 11; Mobile)");
                c.setRequestProperty("Accept", "text/html,text/plain;q=0.9,*/*;q=0.5");
                String next = c.getResponseCode() / 100 == 3 ? c.getHeaderField("Location") : null;
                if (next == null) break;
                c.disconnect();
                url = new URL(url, next);
            }
            if (c.getResponseCode() != 200) return out.put("error", "site");
            String type = String.valueOf(c.getContentType()).toLowerCase(java.util.Locale.ROOT);
            if (type.contains("pdf") || (type.contains("octet-stream") && url.getPath().toLowerCase(java.util.Locale.ROOT).endsWith(".pdf"))) {
                try (InputStream in = c.getInputStream()) { return keep(ctx, in, out); }
            }
            if (!type.contains("html") && !type.contains("text/plain")) return out.put("error", "kind");
            ByteArrayOutputStream body = new ByteArrayOutputStream();
            try (InputStream in = c.getInputStream()) {
                byte[] buf = new byte[16_384];
                for (int n; body.size() < MAX_PAGE && (n = in.read(buf)) > 0; ) body.write(buf, 0, n);
            }
            byte[] b = body.toByteArray();
            String head = type + " " + new String(b, 0, Math.min(b.length, 2048), StandardCharsets.ISO_8859_1);
            Matcher m = Pattern.compile("charset=[\"']?([\\w-]+)", Pattern.CASE_INSENSITIVE).matcher(head);
            Charset cs = StandardCharsets.UTF_8;
            if (m.find()) try { cs = Charset.forName(m.group(1)); } catch (IllegalArgumentException ignored) { }
            return out.put(type.contains("html") ? "html" : "text", new String(b, cs));
        } catch (IOException e) {
            return out.put("error", "offline");
        } finally {
            if (c != null) c.disconnect();
        }
    }
}

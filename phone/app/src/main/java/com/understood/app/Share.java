package com.understood.app;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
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
    private static final int MAX_TEXT = 200_000, MAX_PAGE = 3_000_000;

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
        startActivity(new Intent(this, MainActivity.class).setAction(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP));
        finish();
    }

    /** What was shared, once; "" when there's nothing new. */
    static String take(Context c) {
        android.content.SharedPreferences p = c.getSharedPreferences("share", MODE_PRIVATE);
        String s = p.getString("shared", "");
        if (!s.isEmpty()) p.edit().remove("shared").commit();
        return s;
    }

    /** A web page as {url, html}, or {url, error: "pdf" | "kind" | "site" | "offline"}. Only public addresses. */
    static JSONObject page(String address) throws JSONException {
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
            if (type.contains("pdf")) return out.put("error", "pdf");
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

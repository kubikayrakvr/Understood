package com.understood.app;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;

/** Talks to Understood on your computers: discovery, pairing and picking up lessons. */
final class Link {
    static final int DISCOVERY_PORT = 47821;
    static final int DEFAULT_PORT = 47820;
    private static final Object LOCK = new Object();

    private final Context ctx;
    private final SharedPreferences prefs;

    Link(Context ctx) {
        this.ctx = ctx.getApplicationContext();
        this.prefs = this.ctx.getSharedPreferences("understood", Context.MODE_PRIVATE);
    }

    // ---------------------------------------------------------------- storage
    File lessonsDir() {
        File d = new File(ctx.getFilesDir(), "lessons");
        d.mkdirs();
        return d;
    }

    String lessonsJson() {
        JSONArray out = new JSONArray();
        File[] files = lessonsDir().listFiles();
        if (files != null) for (File f : files) {
            if (!f.getName().endsWith(".json")) continue;
            try {
                out.put(new JSONObject(new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8)));
            } catch (IOException | JSONException ignored) { }
        }
        return out.toString();
    }

    JSONArray computers() {
        try { return new JSONArray(prefs.getString("computers", "[]")); }
        catch (JSONException e) { return new JSONArray(); }
    }

    void saveComputers(JSONArray a) { prefs.edit().putString("computers", a.toString()).apply(); }

    String progress() { return prefs.getString("progress", "{}"); }

    // ---------------------------------------------------------------- requests for Gemini, made on the computer
    /** pcId -> {token, files, request, created}: what each computer wants Gemini to turn into lessons. */
    JSONObject jobs() {
        try { return new JSONObject(prefs.getString("jobs", "{}")); }
        catch (JSONException e) { return new JSONObject(); }
    }

    String jobsJson() {
        JSONArray out = new JSONArray();
        JSONObject all = jobs();
        JSONArray pcs = computers();
        for (int i = 0; i < pcs.length(); i++) {
            JSONObject pc = pcs.optJSONObject(i);
            JSONObject j = pc == null ? null : all.optJSONObject(pc.optString("id"));
            if (j == null) continue;
            try { out.put(new JSONObject(j.toString()).put("pc", pc.optString("id")).put("pcName", pc.optString("name"))); }
            catch (JSONException ignored) { }
        }
        return out.toString();
    }

    /** Requests on older code, for when nothing has changed: [{token, files, request, pc, pcName}]. */
    String exploreJson() {
        JSONArray out = new JSONArray(), pcs = computers();
        JSONObject all = explore();
        for (int i = 0; i < pcs.length(); i++) {
            JSONObject pc = pcs.optJSONObject(i);
            JSONArray list = pc == null ? null : all.optJSONArray(pc.optString("id"));
            for (int k = 0; list != null && k < list.length(); k++) {
                try { out.put(new JSONObject(list.getJSONObject(k).toString()).put("pc", pc.optString("id")).put("pcName", pc.optString("name"))); }
                catch (JSONException ignored) { }
            }
        }
        return out.toString();
    }

    private JSONObject explore() {
        try { return new JSONObject(prefs.getString("explore", "{}")); }
        catch (JSONException e) { return new JSONObject(); }
    }

    /** A request this phone hasn't announced yet ("main.asm and 2 more"), or null. */
    String takeNewJobNotice() {
        JSONObject all = jobs();
        java.util.Set<String> seen = new java.util.HashSet<>(prefs.getStringSet("seenJobs", new java.util.HashSet<>()));
        String notice = null;
        java.util.Iterator<String> it = all.keys();
        while (it.hasNext()) {
            JSONObject j = all.optJSONObject(it.next());
            if (j == null || seen.contains(j.optString("token"))) continue;
            seen.add(j.optString("token"));
            JSONArray files = j.optJSONArray("files");
            int n = files == null ? 0 : files.length();
            if (n == 0) continue;
            String first = files.optString(0).replaceAll(".*/", "");
            notice = n == 1 ? first : first + " and " + (n - 1) + " more";
        }
        prefs.edit().putStringSet("seenJobs", seen).apply();
        return notice;
    }

    /** Lessons made on this phone from a computer's request. Kept as "local" until that computer has them. */
    void saveLocal(JSONArray made, String pcId, String token) throws IOException, JSONException {
        synchronized (LOCK) {
            for (int i = 0; i < made.length(); i++) {
                JSONObject l = made.getJSONObject(i);
                String id = l.getString("id").replaceAll("[^A-Za-z0-9_-]", "");
                l.put("from", pcId).put("local", true).put("token", token);
                writeLesson(new File(lessonsDir(), id + ".json"), l);
            }
            JSONObject all = jobs();
            JSONObject j = all.optJSONObject(pcId);
            if (j != null && token.equals(j.optString("token"))) { all.remove(pcId); prefs.edit().putString("jobs", all.toString()).apply(); }
        }
    }

    void forget(String pcId) {
        synchronized (LOCK) {
            JSONArray all = computers(), keep = new JSONArray();
            for (int i = 0; i < all.length(); i++) {
                JSONObject pc = all.optJSONObject(i);
                if (pc != null && !pc.optString("id").equals(pcId)) keep.put(pc);
            }
            saveComputers(keep);
            JSONObject jobs = jobs();
            jobs.remove(pcId);
            JSONObject older = explore();
            older.remove(pcId);
            prefs.edit().putString("jobs", jobs.toString()).putString("explore", older.toString()).apply();
        }
    }

    private static JSONObject readLesson(File f) {
        try { return new JSONObject(new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8)); }
        catch (IOException | JSONException e) { return null; }
    }

    private static void writeLesson(File f, JSONObject l) throws IOException {
        File tmp = new File(f.getPath() + ".tmp");
        try (FileOutputStream o = new FileOutputStream(tmp)) { o.write(l.toString().getBytes(StandardCharsets.UTF_8)); }
        if (!tmp.renameTo(f)) { f.delete(); if (!tmp.renameTo(f)) throw new IOException("couldn't save lesson"); }
    }

    /** Hand lessons made on this phone to the computer whose request they came from. */
    private void uploadLocal(JSONObject pc) {
        File[] files = lessonsDir().listFiles();
        if (files == null) return;
        java.util.Map<String, List<File>> byToken = new java.util.HashMap<>();
        for (File f : files) {
            JSONObject l = readLesson(f);
            if (l == null || !l.optBoolean("local") || !pc.optString("id").equals(l.optString("from"))) continue;
            byToken.computeIfAbsent(l.optString("token"), k -> new ArrayList<>()).add(f);
        }
        for (java.util.Map.Entry<String, List<File>> e : byToken.entrySet()) {
            try {
                JSONArray ls = new JSONArray();
                for (File f : e.getValue()) ls.put(readLesson(f));
                JSONObject r = new JSONObject(http("POST", base(pc) + "/made", pc.optString("token"),
                        new JSONObject().put("token", e.getKey()).put("lessons", ls).toString(), 15000));
                JSONArray saved = r.optJSONArray("saved");
                java.util.Set<String> ok = new java.util.HashSet<>();
                for (int i = 0; saved != null && i < saved.length(); i++) ok.add(saved.optString(i));
                for (File f : e.getValue()) {
                    JSONObject l = readLesson(f);
                    if (l != null && ok.contains(l.optString("id"))) { l.remove("local"); writeLesson(f, l); }
                }
            } catch (IOException | JSONException ignored) { }   // try again next time
        }
    }

    // ---------------------------------------------------------------- things to tell the computers
    /** pcId -> {"feedback": [...], "skips": [token, ...]}, sent with the next sync. */
    private JSONObject outbox() {
        try { return new JSONObject(prefs.getString("outbox", "{}")); }
        catch (JSONException e) { return new JSONObject(); }
    }

    private JSONObject outboxFor(JSONObject all, String pcId) throws JSONException {
        JSONObject o = all.optJSONObject(pcId);
        if (o == null) { o = new JSONObject(); all.put(pcId, o); }
        if (o.optJSONArray("feedback") == null) o.put("feedback", new JSONArray());
        if (o.optJSONArray("skips") == null) o.put("skips", new JSONArray());
        if (o.optJSONArray("removes") == null) o.put("removes", new JSONArray());
        return o;
    }

    /** "Too easy" or "Confusing" on a step: every computer hears it, so its next requests are pitched better. */
    void addFeedback(JSONObject item) {
        synchronized (LOCK) {
            try {
                JSONObject all = outbox();
                JSONArray pcs = computers();
                for (int i = 0; i < pcs.length(); i++) {
                    JSONArray f = outboxFor(all, pcs.getJSONObject(i).optString("id")).getJSONArray("feedback");
                    f.put(item);
                    while (f.length() > 30) f.remove(0);
                }
                prefs.edit().putString("outbox", all.toString()).apply();
            } catch (JSONException ignored) { }
        }
    }

    /** Don't make lessons from this code: it goes away here now and on the computer at the next sync. */
    void skip(String pcId, String token) {
        synchronized (LOCK) {
            try {
                JSONObject all = outbox();
                outboxFor(all, pcId).getJSONArray("skips").put(token);
                JSONObject jobs = jobs();
                JSONObject j = jobs.optJSONObject(pcId);
                if (j != null && token.equals(j.optString("token"))) jobs.remove(pcId);
                prefs.edit().putString("outbox", all.toString()).putString("jobs", jobs.toString()).apply();
            } catch (JSONException ignored) { }
        }
    }

    /** Removed here: gone from this phone now, and from the computer it came from at the next sync. */
    void removeLesson(String id) {
        synchronized (LOCK) {
            id = id.replaceAll("[^A-Za-z0-9_-]", "");
            File f = new File(lessonsDir(), id + ".json");
            JSONObject l = readLesson(f);
            f.delete();
            if (l == null || l.optBoolean("local") || l.optString("from").isEmpty()) return;
            try {
                JSONObject all = outbox();
                outboxFor(all, l.optString("from")).getJSONArray("removes").put(id);
                prefs.edit().putString("outbox", all.toString()).apply();
            } catch (JSONException ignored) { }
        }
    }

    private java.util.Set<String> removing() {
        java.util.Set<String> out = new java.util.HashSet<>();
        JSONObject all = outbox();
        java.util.Iterator<String> it = all.keys();
        while (it.hasNext()) {
            JSONObject o = all.optJSONObject(it.next());
            JSONArray r = o == null ? null : o.optJSONArray("removes");
            for (int i = 0; r != null && i < r.length(); i++) out.add(r.optString(i));
        }
        return out;
    }

    private void flushOutbox(JSONObject pc) {
        JSONObject all = outbox();
        JSONObject o = all.optJSONObject(pc.optString("id"));
        if (o == null) return;
        try {
            JSONArray f = o.optJSONArray("feedback");
            if (f != null && f.length() > 0) {
                http("POST", base(pc) + "/feedback", pc.optString("token"), new JSONObject().put("items", f).toString(), 8000);
                o.put("feedback", new JSONArray());
            }
            JSONArray rm = o.optJSONArray("removes");
            if (rm != null && rm.length() > 0) {
                http("POST", base(pc) + "/remove", pc.optString("token"), new JSONObject().put("ids", rm).toString(), 8000);
                o.put("removes", new JSONArray());
            }
            JSONArray s = o.optJSONArray("skips");
            while (s != null && s.length() > 0) {
                http("POST", base(pc) + "/skip", pc.optString("token"), new JSONObject().put("token", s.getString(0)).toString(), 8000);
                s.remove(0);
            }
        } catch (IOException | JSONException ignored) { }   // the rest goes next time
        try { all.put(pc.optString("id"), o); } catch (JSONException ignored) { }
        prefs.edit().putString("outbox", all.toString()).apply();
    }

    private static String base(JSONObject pc) {
        return "http://" + pc.optString("host") + ":" + pc.optInt("port", DEFAULT_PORT);
    }

    void saveProgress(String json) { prefs.edit().putString("progress", json).apply(); }

    // ---------------------------------------------------------------- discovery
    /** Broadcast on the Wi-Fi and collect every Understood computer that answers. */
    List<JSONObject> discover(int waitMs) {
        List<JSONObject> found = new ArrayList<>();
        try (DatagramSocket s = new DatagramSocket()) {
            s.setBroadcast(true);
            s.setSoTimeout(400);
            byte[] msg = "UNDERSTOOD?".getBytes(StandardCharsets.US_ASCII);
            InetAddress all = InetAddress.getByName("255.255.255.255");
            long end = System.currentTimeMillis() + waitMs;
            int sent = 0;
            while (System.currentTimeMillis() < end) {
                if (sent < 3) { s.send(new DatagramPacket(msg, msg.length, all, DISCOVERY_PORT)); sent++; }
                byte[] buf = new byte[512];
                DatagramPacket p = new DatagramPacket(buf, buf.length);
                try {
                    s.receive(p);
                    JSONObject o = new JSONObject(new String(p.getData(), 0, p.getLength(), StandardCharsets.UTF_8));
                    if (!"understood".equals(o.optString("app"))) continue;
                    o.put("host", p.getAddress().getHostAddress());
                    boolean dup = false;
                    for (JSONObject f : found) dup |= f.optString("id").equals(o.optString("id"));
                    if (!dup) found.add(o);
                } catch (SocketTimeoutException ignored) {
                } catch (JSONException ignored) { }
            }
        } catch (IOException ignored) { }
        return found;
    }

    // ---------------------------------------------------------------- http
    private static String http(String method, String url, String token, String body, int timeoutMs) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(Math.min(timeoutMs, 4000));
        c.setReadTimeout(timeoutMs);
        c.setRequestMethod(method);
        if (token != null) c.setRequestProperty("Authorization", "Bearer " + token);
        if (body != null) {
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/json");
            try (OutputStream o = c.getOutputStream()) { o.write(body.getBytes(StandardCharsets.UTF_8)); }
        }
        int code = c.getResponseCode();
        InputStream in = code < 400 ? c.getInputStream() : c.getErrorStream();
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        if (in != null) try (InputStream i = in) {
            byte[] b = new byte[8192];
            int n;
            while ((n = i.read(b)) > 0) buf.write(b, 0, n);
        }
        String text = buf.toString("UTF-8");
        if (code == 401) throw new IOException("unpaired");
        if (code == 403) throw new IOException("declined");
        if (code >= 400) throw new IOException("HTTP " + code);
        return text;
    }

    /** Ask a computer to accept this phone. The user clicks Allow on the computer. */
    JSONObject pair(String host, int port) throws IOException, JSONException {
        String device = android.os.Build.MANUFACTURER + " " + android.os.Build.MODEL;
        device = device.substring(0, 1).toUpperCase() + device.substring(1);
        JSONObject r = new JSONObject(http("POST", "http://" + host + ":" + port + "/pair", null,
                new JSONObject().put("device", device).toString(), 130_000));
        JSONObject pc = new JSONObject()
                .put("id", r.getString("id")).put("name", r.getString("name"))
                .put("host", host).put("port", r.optInt("port", port)).put("token", r.getString("token"));
        synchronized (LOCK) {
            JSONArray all = computers(), keep = new JSONArray();
            for (int i = 0; i < all.length(); i++)
                if (!all.getJSONObject(i).optString("id").equals(pc.getString("id"))) keep.put(all.get(i));
            keep.put(pc);
            saveComputers(keep);
        }
        return pc;
    }

    JSONObject hello(String host, int port) throws IOException, JSONException {
        return new JSONObject(http("GET", "http://" + host + ":" + port + "/hello", null, null, 3000));
    }

    /** Lessons deleted on a computer disappear here too. Untagged (older) lessons go only when every computer answered. */
    private void removeDeleted(java.util.Map<String, java.util.Set<String>> listed, boolean allReached) {
        java.util.Set<String> all = new java.util.HashSet<>();
        for (java.util.Set<String> s : listed.values()) all.addAll(s);
        File[] files = lessonsDir().listFiles();
        if (files == null) return;
        for (File f : files) {
            String id = f.getName().replaceFirst("\\.json$", "");
            if (!f.getName().endsWith(".json")) continue;
            JSONObject l = readLesson(f);
            if (l != null && l.optBoolean("local")) continue;   // made here, not handed over yet
            String from = l == null ? "" : l.optString("from");
            boolean gone = from.isEmpty() ? (allReached && !listed.isEmpty() && !all.contains(id))
                                          : (listed.containsKey(from) && !listed.get(from).contains(id));
            if (gone) f.delete();
        }
    }

    /** Pick up lessons from every paired computer that's reachable, and hand back lessons made here. Returns titles of new lessons. */
    List<String> sync(StringBuilder error) {
        List<String> added = new ArrayList<>();
        synchronized (LOCK) {
            JSONArray pcs = computers();
            List<JSONObject> discovered = null;
            int reached = 0;
            java.util.Map<String, java.util.Set<String>> listed = new java.util.HashMap<>();
            java.util.Set<String> gone = removing();
            for (int i = 0; i < pcs.length(); i++) {
                JSONObject pc = pcs.optJSONObject(i);
                if (pc == null) continue;
                String body = null;
                try {
                    uploadLocal(pc);
                    flushOutbox(pc);
                    body = fetch(pc);
                } catch (IOException e) {
                    if ("unpaired".equals(e.getMessage())) { error.append(pc.optString("name")).append(" forgot this phone. Connect again."); continue; }
                    // Address may have changed (DHCP): look for it by id.
                    if (discovered == null) discovered = discover(1500);
                    for (JSONObject d : discovered) {
                        if (d.optString("id").equals(pc.optString("id"))) {
                            try {
                                pc.put("host", d.getString("host")).put("port", d.optInt("port", DEFAULT_PORT));
                                uploadLocal(pc);
                                flushOutbox(pc);
                                body = fetch(pc);
                            } catch (IOException | JSONException ignored) { }
                        }
                    }
                }
                if (body == null) continue;
                reached++;
                try {
                    JSONObject r = new JSONObject(body);
                    pc.put("lastSync", System.currentTimeMillis()).put("name", r.optString("name", pc.optString("name")))
                            .put("appVersion", r.optLong("app_version", 0)).put("about", r.optString("about"));
                    JSONObject jobs = jobs();
                    JSONObject job = r.optJSONObject("job");
                    JSONArray skipping = outboxFor(outbox(), pc.optString("id")).getJSONArray("skips");
                    for (int k = 0; job != null && k < skipping.length(); k++)
                        if (job.optString("token").equals(skipping.optString(k))) job = null;   // not told yet
                    if (job != null) jobs.put(pc.optString("id"), job); else jobs.remove(pc.optString("id"));
                    JSONArray older = r.optJSONArray("explore");
                    prefs.edit().putString("jobs", jobs.toString()).putString("explore",
                            explore().put(pc.optString("id"), older == null ? new JSONArray() : older).toString()).apply();
                    JSONArray ls = r.getJSONArray("lessons");
                    java.util.Set<String> ids = new java.util.HashSet<>();
                    listed.put(pc.optString("id"), ids);
                    for (int k = 0; k < ls.length(); k++) {
                        JSONObject l = ls.getJSONObject(k);
                        String id = l.getString("id").replaceAll("[^A-Za-z0-9_-]", "");
                        ids.add(id);
                        File f = new File(lessonsDir(), id + ".json");
                        if (f.exists() || gone.contains(id)) continue;   // removed here; the computer hears soon
                        l.put("from", pc.optString("id"));
                        writeLesson(f, l);
                        added.add(l.optString("title", "New lesson"));
                    }
                } catch (JSONException | IOException ignored) { }
            }
            saveComputers(pcs);
            removeDeleted(listed, reached == pcs.length());
            if (pcs.length() > 0 && reached == 0 && error.length() == 0)
                error.append("Your computer isn't reachable right now. Lessons you already have work offline.");
        }
        return added;
    }

    private String fetch(JSONObject pc) throws IOException {
        return http("GET", base(pc) + "/lessons", pc.optString("token"), null, 8000);
    }
}

package com.understood.app;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.Calendar;

/**
 * One notification a day at the time you picked, only if there's something ready and you haven't learned yet that day.
 * After four in a row that you didn't open the app for, it goes quiet until you do.
 *
 * The page keeps "nudge" up to date: {time: "08:10", lesson, minutes, reviewAt, reviews, lastDone}.
 */
public class Nudge extends BroadcastReceiver {
    private static final String CHANNEL = "nudge", RING = "com.understood.app.NUDGE";
    private static final int GIVE_UP = 4;

    private static SharedPreferences prefs(Context c) { return c.getSharedPreferences("understood", Context.MODE_PRIVATE); }

    /** From the page, whenever something about it changed. The app is open, so any ignored ones are forgotten. */
    static void update(Context c, String json) {
        prefs(c).edit().putString("nudge", json).putInt("nudgesIgnored", 0).apply();
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (nm != null) nm.cancel(3);
        schedule(c);
    }

    static void schedule(Context c) {
        AlarmManager am = c.getSystemService(AlarmManager.class);
        if (am == null) return;
        PendingIntent ring = PendingIntent.getBroadcast(c, 3, new Intent(c, Nudge.class).setAction(RING),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        am.cancel(ring);
        String[] t = read(c).optString("time").split(":");
        if (t.length != 2) return;
        Calendar at = Calendar.getInstance();
        try {
            at.set(Calendar.HOUR_OF_DAY, Integer.parseInt(t[0]));
            at.set(Calendar.MINUTE, Integer.parseInt(t[1]));
        } catch (NumberFormatException e) { return; }
        at.set(Calendar.SECOND, 0);
        if (at.getTimeInMillis() <= System.currentTimeMillis() + 1000) at.add(Calendar.DAY_OF_YEAR, 1);
        am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at.getTimeInMillis(), ring);   // a few minutes late is fine
    }

    private static JSONObject read(Context c) {
        try { return new JSONObject(prefs(c).getString("nudge", "{}")); }
        catch (JSONException e) { return new JSONObject(); }
    }

    @Override
    public void onReceive(Context c, Intent i) {
        if (RING.equals(i.getAction())) ring(c);
        schedule(c);   // tomorrow's; also after a restart, an update or a new time zone
    }

    private static void ring(Context c) {
        JSONObject n = read(c);
        int ignored = prefs(c).getInt("nudgesIgnored", 0);
        Calendar today = Calendar.getInstance();
        today.set(Calendar.HOUR_OF_DAY, 0); today.set(Calendar.MINUTE, 0); today.set(Calendar.SECOND, 0);
        if (ignored >= GIVE_UP || n.optLong("lastDone") >= today.getTimeInMillis()) return;
        String title, text;
        if (!n.optString("lesson").isEmpty()) {
            title = n.optString("lesson");
            text = "About " + n.optInt("minutes", 6) + " minutes, ready offline";
        } else if (n.optLong("reviewAt") > 0 && n.optLong("reviewAt") <= System.currentTimeMillis()) {
            title = "Quick review";
            text = "A minute, so what you learned stays";
        } else return;   // nothing ready: say nothing
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (nm == null) return;
        nm.createNotificationChannel(new NotificationChannel(CHANNEL, "Daily nudge", NotificationManager.IMPORTANCE_DEFAULT));
        PendingIntent open = PendingIntent.getActivity(c, 0, new Intent(c, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        nm.notify(3, new Notification.Builder(c, CHANNEL).setSmallIcon(R.drawable.ic_stat)
                .setContentTitle(title).setContentText(text).setContentIntent(open).setAutoCancel(true).build());
        prefs(c).edit().putInt("nudgesIgnored", ignored + 1).apply();
    }
}

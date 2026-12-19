package com.bigfatfish.mobile;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.Calendar;
import java.util.TimeZone;

/**
 * Schedules exact-as-possible (but permission-free) reminders.
 *
 * Only the next occurrence of each enabled reminder is scheduled.  A repeating
 * reminder reschedules itself from ReminderReceiver after firing.  Stored JSON
 * is used by BootReceiver to restore alarms after reboot/time changes.
 */
public final class ReminderScheduler {
    public static final String ACTION_REMINDER = "com.bigfatfish.mobile.action.REMINDER";
    public static final String EXTRA_ID = "reminder_id";
    public static final String EXTRA_KIND = "reminder_kind";
    public static final String EXTRA_TITLE = "reminder_title";
    public static final String EXTRA_MESSAGE = "reminder_message";
    public static final String EXTRA_TIME = "reminder_time";
    public static final String EXTRA_DAYS = "reminder_days";
    public static final String EXTRA_ONCE_AT = "reminder_once_at";

    private static final String PREFS = "bf_native";
    private static final String KEY_JSON = "reminders_json";
    private static final Object LOCK = new Object();

    private ReminderScheduler() {
    }

    public static void sync(Context context, String json) {
        synchronized (LOCK) {
            SharedPreferences prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
            String old = prefs.getString(KEY_JSON, "[]");
            cancelJson(context, old);
            prefs.edit().putString(KEY_JSON, json == null ? "[]" : json).apply();
            scheduleJson(context, json == null ? "[]" : json);
        }
    }

    public static void rescheduleStored(Context context) {
        synchronized (LOCK) {
            SharedPreferences prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
            String json = prefs.getString(KEY_JSON, "[]");
            cancelJson(context, json);
            scheduleJson(context, json);
        }
    }

    /** Called by ReminderReceiver after a loop alarm fires. */
    public static void rescheduleAfterAlarm(Context context, String id) {
        synchronized (LOCK) {
            SharedPreferences prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
            JSONObject item = findReminder(prefs.getString(KEY_JSON, "[]"), id);
            if (item == null) return;
            if (!"loop".equals(item.optString("kind", ""))) return;
            scheduleLoop(ContextProvider.of(context), item, false);
        }
    }

    private static JSONObject findReminder(String json, String id) {
        try {
            JSONArray array = new JSONArray(json);
            for (int i = 0; i < array.length(); i++) {
                JSONObject item = array.optJSONObject(i);
                if (item != null && id.equals(item.optString("id", ""))) return item;
            }
        } catch (Throwable ignored) {
        }
        return null;
    }

    private static void cancelJson(Context context, String json) {
        try {
            JSONArray array = new JSONArray(json);
            for (int i = 0; i < array.length(); i++) {
                JSONObject item = array.optJSONObject(i);
                if (item == null) continue;
                cancelAlarm(context, item.optString("id", ""));
            }
        } catch (Throwable ignored) {
        }
    }

    private static void cancelAlarm(Context context, String id) {
        if (id == null || id.isEmpty()) return;
        AlarmManager alarmManager = context.getSystemService(AlarmManager.class);
        if (alarmManager == null) return;
        Intent intent = new Intent(context, ReminderReceiver.class);
        intent.setAction(ACTION_REMINDER);
        intent.putExtra(EXTRA_ID, id);
        PendingIntent pending = PendingIntent.getBroadcast(
                context, requestCode(id), intent,
                PendingIntent.FLAG_NO_CREATE | PendingIntent.FLAG_IMMUTABLE);
        if (pending != null) {
            alarmManager.cancel(pending);
            pending.cancel();
        }
    }

    private static void scheduleJson(Context context, String json) {
        try {
            JSONArray array = new JSONArray(json);
            for (int i = 0; i < array.length(); i++) {
                JSONObject item = array.optJSONObject(i);
                if (item == null) continue;
                if (!"loop".equals(item.optString("kind", ""))
                        && !"once".equals(item.optString("kind", ""))) continue;
                if ("loop".equals(item.optString("kind", ""))) {
                    scheduleLoop(context, item, true);
                } else {
                    scheduleOnce(context, item);
                }
            }
        } catch (Throwable ignored) {
        }
    }

    private static void scheduleOnce(Context context, JSONObject item) {
        long onceAt = item.optLong("onceAt", 0L);
        if (onceAt <= System.currentTimeMillis() + 500L) return;
        scheduleAt(context, item, onceAt);
    }

    private static void scheduleLoop(Context context, JSONObject item, boolean allowPastCheck) {
        long triggerAt;
        if (item.optInt("minutes", 0) > 0) {
            triggerAt = nextIntervalTrigger(item);
        } else {
            triggerAt = nextLoopTrigger(item);
        }
        if (triggerAt <= 0L) return;
        scheduleAt(context, item, triggerAt);
    }

    /**
     * Interval reminders are anchored to their creation time.  Re-syncing the
     * alarm list (page navigation, app restart, reboot) therefore keeps the
     * same cadence instead of pushing the next reminder another N minutes out.
     */
    private static long nextIntervalTrigger(JSONObject item) {
        int minutes = Math.max(1, Math.min(7 * 24 * 60, item.optInt("minutes", 60)));
        long intervalMs = minutes * 60000L;
        long now = System.currentTimeMillis();
        long anchor = item.optLong("createdAt", 0L);
        if (anchor <= 0L || anchor > now + 60000L) anchor = now;
        long steps = (now - anchor) / intervalMs + 1L;
        if (steps < 1L) steps = 1L;
        return anchor + steps * intervalMs;
    }

    private static void scheduleAt(Context context, JSONObject item, long triggerAt) {
        AlarmManager alarmManager = context.getSystemService(AlarmManager.class);
        if (alarmManager == null) return;
        String id = item.optString("id", "");
        if (id.isEmpty()) return;
        Intent intent = new Intent(context, ReminderReceiver.class);
        intent.setAction(ACTION_REMINDER);
        intent.putExtra(EXTRA_ID, id);
        intent.putExtra(EXTRA_KIND, item.optString("kind", ""));
        intent.putExtra(EXTRA_TITLE, item.optString("title", "提醒"));
        intent.putExtra(EXTRA_MESSAGE, item.optString("message", ""));
        intent.putExtra(EXTRA_TIME, item.optString("time", "09:30"));
        JSONArray days = item.optJSONArray("days");
        if (days != null) {
            int[] dayValues = new int[days.length()];
            for (int i = 0; i < days.length(); i++) dayValues[i] = days.optInt(i, -1);
            intent.putExtra(EXTRA_DAYS, dayValues);
        }
        intent.putExtra(EXTRA_ONCE_AT, item.optLong("onceAt", 0L));
        PendingIntent pending = PendingIntent.getBroadcast(
                context, requestCode(id), intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        try {
            boolean exact = Build.VERSION.SDK_INT < 31 || alarmManager.canScheduleExactAlarms();
            if (exact) {
                alarmManager.setExactAndAllowWhileIdle(
                        AlarmManager.RTC_WAKEUP, triggerAt, pending);
            } else {
                alarmManager.setAndAllowWhileIdle(
                        AlarmManager.RTC_WAKEUP, triggerAt, pending);
            }
        } catch (SecurityException ignored) {
            try {
                alarmManager.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerAt, pending);
            } catch (Throwable ignoredAgain) {
            }
        } catch (Throwable ignored) {
        }
    }

    private static long nextLoopTrigger(JSONObject item) {
        int hour;
        int minute;
        String time = item.optString("time", "09:30");
        String[] parts = time.split(":");
        try {
            hour = Integer.parseInt(parts[0]);
            minute = Integer.parseInt(parts[1]);
        } catch (Throwable error) {
            return 0L;
        }
        boolean[] selected = new boolean[7];
        boolean any = false;
        JSONArray days = item.optJSONArray("days");
        if (days != null) {
            for (int i = 0; i < days.length(); i++) {
                int day = days.optInt(i, -1);
                if (day >= 0 && day <= 6) {
                    selected[day] = true;
                    any = true;
                }
            }
        }
        if (!any) return 0L;
        Calendar now = Calendar.getInstance();
        for (int add = 0; add < 8; add++) {
            Calendar candidate = (Calendar) now.clone();
            candidate.add(Calendar.DAY_OF_YEAR, add);
            candidate.set(Calendar.HOUR_OF_DAY, hour);
            candidate.set(Calendar.MINUTE, minute);
            candidate.set(Calendar.SECOND, 0);
            candidate.set(Calendar.MILLISECOND, 0);
            // Calendar.SUNDAY == 1 and our days array uses 0 for Sunday.
            int ourDay = candidate.get(Calendar.DAY_OF_WEEK) - 1;
            if (selected[ourDay]
                    && candidate.getTimeInMillis() > System.currentTimeMillis() + 500L) {
                return candidate.getTimeInMillis();
            }
        }
        return 0L;
    }

    public static int requestCode(String id) {
        int value = Math.abs(String.valueOf(id).hashCode());
        return value == 0 ? 1 : value;
    }

    /**
     * Tiny helper so a future refactor can pass a non-Context provider without
     * changing the scheduling code; today it simply returns the value.
     */
    private static final class ContextProvider {
        static Context of(Context context) {
            return context;
        }
    }
}

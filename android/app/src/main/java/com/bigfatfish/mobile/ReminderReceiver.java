package com.bigfatfish.mobile;

import android.app.NotificationManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** Fires the visible reminder and, for a loop reminder, schedules the next one. */
public class ReminderReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent == null) return;
        Notifications.ensureChannels(context);
        String id = intent.getStringExtra(ReminderScheduler.EXTRA_ID);
        if (id == null || id.isEmpty()) return;
        String kind = intent.getStringExtra(ReminderScheduler.EXTRA_KIND);
        String title = intent.getStringExtra(ReminderScheduler.EXTRA_TITLE);
        String message = intent.getStringExtra(ReminderScheduler.EXTRA_MESSAGE);
        String text = message == null ? "" : message.trim();
        if (text.isEmpty()) {
            String name = title == null || title.trim().isEmpty() ? "提醒" : title.trim();
            text = "到时间啦，记得：" + name;
        }
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        if (manager != null) {
            try {
                manager.notify(Notifications.reminderNotificationId(id),
                        Notifications.buildReminder(context, id, title, text));
            } catch (Throwable ignored) {
            }
        }
        if ("loop".equals(kind)) {
            ReminderScheduler.rescheduleAfterAlarm(context, id);
        }
        // The floating pet bubble is independent of the in-app WebView; the
        // app page receives the same text below for its own bubble and speech.
        PetOverlayService.dispatchExternalCommand("speak", text, "");
        MainActivity.notifyReminderFired(id, title, text, kind);
    }
}

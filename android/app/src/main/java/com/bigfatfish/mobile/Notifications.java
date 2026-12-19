package com.bigfatfish.mobile;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.graphics.drawable.Icon;

/** Notification channels and notification builders for reminders and the pet. */
public final class Notifications {
    public static final String CHANNEL_REMINDERS = "bf_reminders";
    public static final String CHANNEL_OVERLAY = "bf_overlay";
    public static final int OVERLAY_NOTIFICATION_ID = 4101;

    private Notifications() {
    }

    public static void ensureChannels(Context context) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        if (manager == null) return;
        NotificationChannel reminders = new NotificationChannel(
                CHANNEL_REMINDERS, "提醒", NotificationManager.IMPORTANCE_HIGH);
        reminders.setDescription("到时间后提醒你添加的内容");
        reminders.enableVibration(true);
        manager.createNotificationChannel(reminders);
        NotificationChannel overlay = new NotificationChannel(
                CHANNEL_OVERLAY, "桌面悬浮宠物", NotificationManager.IMPORTANCE_LOW);
        overlay.setDescription("保持桌面悬浮宠物在后台运行");
        overlay.setShowBadge(false);
        manager.createNotificationChannel(overlay);
    }

    public static PendingIntent openAppIntent(Context context, int requestCode, String page) {
        Intent intent = new Intent(context, MainActivity.class);
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        if (page != null) intent.putExtra(MainActivity.EXTRA_OPEN_PAGE, page);
        return PendingIntent.getActivity(context, requestCode, intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    public static Notification buildOverlay(Context context) {
        Intent stop = new Intent(context, OverlayActionReceiver.class);
        stop.setAction(OverlayActionReceiver.ACTION_STOP_OVERLAY);
        PendingIntent stopPending = PendingIntent.getBroadcast(context, 6101, stop,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Notification.Action stopAction = new Notification.Action.Builder(
                Icon.createWithResource(context, R.drawable.ic_stat_bf),
                "收起", stopPending).build();
        return new Notification.Builder(context, CHANNEL_OVERLAY)
                .setSmallIcon(R.drawable.ic_stat_bf)
                .setContentTitle(context.getString(R.string.app_name) + " · 桌面陪伴中")
                .setContentText("点击互动 · 长按拖动")
                .setContentIntent(openAppIntent(context, 6100, "m-pet.html"))
                .setOngoing(true)
                .setCategory(Notification.CATEGORY_SERVICE)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .addAction(stopAction)
                .build();
    }

    public static Notification buildReminder(Context context, String id,
                                             String title, String message) {
        String content = message == null || message.isEmpty()
                ? "到时间啦，记得看看提醒。" : message;
        return new Notification.Builder(context, CHANNEL_REMINDERS)
                .setSmallIcon(R.drawable.ic_stat_bf)
                .setContentTitle("大肥鱼提醒")
                .setContentText(content)
                .setStyle(new Notification.BigTextStyle().bigText(content))
                .setContentIntent(openAppIntent(context,
                        reminderRequestCode(id), "m-reminder.html"))
                .setAutoCancel(true)
                .setCategory(Notification.CATEGORY_REMINDER)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .setShowWhen(true)
                .build();
    }

    public static int reminderNotificationId(String id) {
        return 500000 + (Math.abs(String.valueOf(id).hashCode()) % 100000);
    }

    public static int reminderRequestCode(String id) {
        return 600000 + (Math.abs(String.valueOf(id).hashCode()) % 100000);
    }
}

package com.bigfatfish.mobile;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.provider.Settings;

/** Restores the schedules after reboot, package update, clock changes or exact-alarm access grant. */
public class BootReceiver extends BroadcastReceiver {
    /** Internal watchdog action: re-check a wanted overlay after task removal. */
    public static final String ACTION_RESTORE_OVERLAY =
            "com.bigfatfish.mobile.action.RESTORE_OVERLAY";

    /**
     * Keep the pinned pet independent from the Activity/task. A foreground
     * service may be restarted at boot or by our task-removed watchdog; the
     * explicit overlay permission is the user's opt-in. Package replacement
     * is deliberately NOT used: Sony's Android12 build logged startForeground
     * "not allowed due to bg restriction" for that broadcast in round32.
     * START_NOT_STICKY and force-stop still win when the user turns pin off
     * or explicitly stops the app in system settings.
     */
    static void restoreOverlayIfWanted(Context context) {
        if (context == null) return;
        SharedPreferences prefs = context.getSharedPreferences("bf_native", Context.MODE_PRIVATE);
        if (!prefs.getBoolean("overlay_wanted", false)) return;
        if (!Settings.canDrawOverlays(context)) return;
        // Round32 Sony verification: the task-removed watchdog normally wakes
        // this receiver in the SAME process where the foreground service is
        // still alive. Do not call startForegroundService again in that case:
        // Android12 rejects the repeated promotion from background. Only a
        // genuine process restart (running=false in the new process) starts it.
        if (PetOverlayService.isRunning()) return;
        try {
            Intent service = new Intent(context, PetOverlayService.class);
            context.startForegroundService(service);
        } catch (Throwable ignored) {
            // The next app resume still retries from MainActivity; never let
            // an OEM background-start restriction crash the boot receiver.
        }
    }

    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent == null) return;
        Notifications.ensureChannels(context);
        // Retire any old DownloadManager-persisted completion rows at boot as
        // well as app start, without touching the model files themselves.
        LocalModelManager.cleanupLegacyDownloadNotifications(context);
        ReminderScheduler.rescheduleStored(context);
        String action = intent.getAction();
        if (Intent.ACTION_BOOT_COMPLETED.equals(action)
                || ACTION_RESTORE_OVERLAY.equals(action)) {
            restoreOverlayIfWanted(context);
        }
    }
}
